"""CBE Timestamped Public Spot Quote Adapter V2 (CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.2.0)
& Prospective Execution Contract V3 Draft (CBE-PAPER-EXECUTION-CONTRACT-0.3.0-DRAFT).

OFFLINE / DISABLED BY DEFAULT.
Uses official Binance Spot market-data-only endpoints:
  - WS Diff. Depth Stream: wss://data-stream.binance.vision/ws/<sym>@depth@100ms (provides exchange matching-engine Event Time `E` in ms + sequence `U`/`u`)
  - REST Depth Snapshot:   https://data-api.binance.vision/api/v3/depth?symbol=<SYM>&limit=10
  - REST Server Time:      https://data-api.binance.vision/api/v3/time

Zero import-time network activity, zero continuous polling, zero background workers,
zero private credentials, zero order submission methods, zero scientific imports.
"""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import hashlib
import json
import os
import socket
import ssl
import struct
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from coin_behavior_engine.economic_engine.contracts import COST_SCENARIOS, CostConfig, enforce_simulation_only

QUOTE_ADAPTER_V2_IDENTITY = "CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.2.0"
EXECUTION_CONTRACT_V3_IDENTITY = "CBE-PAPER-EXECUTION-CONTRACT-0.3.0-DRAFT"

QUOTE_ADAPTER_ENABLED = False
QUOTE_NETWORK_ENABLED = False
QUOTE_CONTINUOUS_COLLECTION_ENABLED = False
QUOTE_PRODUCTION_APPROVED = False

ALLOWED_INSTRUMENTS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
ALLOWED_VENUE = "BINANCE_SPOT"
ALLOWED_MARKET_TYPE = "SPOT"

WS_DIFF_DEPTH_BASE = "wss://data-stream.binance.vision/ws"
REST_DEPTH_ENDPOINT = "https://data-api.binance.vision/api/v3/depth"
REST_SERVER_TIME_ENDPOINT = "https://data-api.binance.vision/api/v3/time"
OFFICIAL_DOCS_URL = "https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams#diff-depth-stream"

# Strict bounded test-safety caps (Section 15)
MAX_HTTP_REQUESTS = 16
MAX_WS_CONNECTIONS = 4
MAX_WS_CUMULATIVE_SEC = 60.0
MAX_WS_PER_CONN_SEC = 20.0
MAX_WS_MESSAGES = 1000
MAX_HTTP_TIMEOUT_SEC = 10.0

# Proposed parameters (PROPOSED_PENDING_OPERATOR_APPROVAL — NOT operator-locked)
PROPOSED_MAX_CLOCK_UNCERTAINTY_MS = 2000
PROPOSED_MAX_QUOTE_AGE_MS = 5000
PROPOSED_MAX_DECISION_TO_ACQ_DELAY_MS = 30000
PROPOSED_MAX_SPREAD_BPS = Decimal("50")
PROPOSED_MIN_NOTIONAL_USDT = Decimal("10")


class TimestampedQuoteAuthError(PermissionError):
    """Fail-closed authorization error for unauthorized quote acquisition or budget breach."""


class BookSyncError(ValueError):
    """Fail-closed order-book synchronization or sequence continuity error."""


@dataclass(frozen=True)
class ClockQualityAssessment:
    local_utc_ms: int
    exchange_server_time_ms: Optional[int]
    rtt_ms: float
    clock_offset_estimate_ms: Optional[float]
    clock_uncertainty_ms: float  # Conservative upper bound: rtt_ms (never assumes symmetric latency!)
    clock_status: str  # BOUNDED_VERIFIED | UNCERTAINTY_EXCEEDED | UNAVAILABLE


@dataclass(frozen=True)
class TimestampedSpotQuote:
    instrument: str
    venue: str
    market_type: str
    bid_price: Optional[Decimal]
    bid_quantity: Optional[Decimal]
    ask_price: Optional[Decimal]
    ask_quantity: Optional[Decimal]
    exchange_event_timestamp: Optional[str]
    exchange_event_ms: Optional[int]
    exchange_timestamp_semantics: str  # BINANCE_MATCHING_ENGINE_EVENT_TIME_E | UNAVAILABLE
    request_started_at_utc: str
    response_received_at_utc: str
    monotonic_elapsed_duration: float
    clock_offset_estimate: Optional[float]
    clock_uncertainty: float
    source_endpoint_identity: str
    sequence_identity: Optional[str]
    book_synchronization_status: str  # SYNCHRONIZED | UNSYNCHRONIZED | SEQUENCE_GAP | FAILED
    quote_identity: str
    timestamp_quality: str  # EXCHANGE_MATCHING_ENGINE_EVENT_TIME | MISSING_EXCHANGE_TS
    validation_status: str
    failure_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in ("bid_price", "bid_quantity", "ask_price", "ask_quantity"):
            if d[k] is not None:
                d[k] = str(d[k])
        return d


def _utc_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _dec(val: Any) -> Decimal:
    if val is None or isinstance(val, (bool, float)):
        raise ValueError("NON_DECIMAL_INPUT")
    d = Decimal(str(val).strip())
    if not d.is_finite():
        raise ValueError("NON_FINITE_DECIMAL")
    return d


class LocalOrderBookSynchronizer:
    """Implements Binance's official snapshot + diff-depth update synchronization contract."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        self.bids: Dict[Decimal, Decimal] = {}
        self.asks: Dict[Decimal, Decimal] = {}
        self.last_update_id: Optional[int] = None
        self.synchronized: bool = False
        self.last_event_ms: Optional[int] = None

    def apply_snapshot(self, snapshot: Dict[str, Any]) -> None:
        uid = int(snapshot["lastUpdateId"])
        self.bids = {}
        self.asks = {}
        for p, q in snapshot.get("bids", []):
            dp, dq = _dec(p), _dec(q)
            if dq > Decimal("0"):
                self.bids[dp] = dq
        for p, q in snapshot.get("asks", []):
            dp, dq = _dec(p), _dec(q)
            if dq > Decimal("0"):
                self.asks[dp] = dq
        self.last_update_id = uid
        self.synchronized = False

    def apply_depth_update(self, event: Dict[str, Any]) -> str:
        """Apply a diff-depth event with strict sequence validation."""
        if event.get("e") != "depthUpdate" or event.get("s") != self.symbol:
            raise BookSyncError("MISMATCHED_DEPTH_EVENT_OR_SYMBOL")
        if self.last_update_id is None:
            raise BookSyncError("NO_SNAPSHOT_LOADED")

        U = int(event["U"])
        u = int(event["u"])
        E = event.get("E")
        if not isinstance(E, int) or E <= 0:
            raise BookSyncError("MISSING_EXCHANGE_EVENT_TIME_E")

        # Discard stale updates older than or equal to snapshot lastUpdateId
        if u <= self.last_update_id:
            return "STALE_IGNORED"

        if not self.synchronized:
            # First bridging event must satisfy U <= lastUpdateId + 1 <= u
            if not (U <= self.last_update_id + 1 <= u):
                raise BookSyncError(f"SNAPSHOT_BRIDGE_MISMATCH: U={U}, u={u}, snap={self.last_update_id}")
            self.synchronized = True
        else:
            # Subsequent events must satisfy U == last_update_id + 1 (no sequence gaps!)
            if U != self.last_update_id + 1:
                self.synchronized = False
                raise BookSyncError(f"SEQUENCE_GAP_DETECTED: expected U={self.last_update_id + 1}, got U={U}")

        for p, q in event.get("b", []):
            dp, dq = _dec(p), _dec(q)
            if dq == Decimal("0"):
                self.bids.pop(dp, None)
            elif dq > Decimal("0"):
                self.bids[dp] = dq
        for p, q in event.get("a", []):
            dp, dq = _dec(p), _dec(q)
            if dq == Decimal("0"):
                self.asks.pop(dp, None)
            elif dq > Decimal("0"):
                self.asks[dp] = dq

        self.last_update_id = u
        self.last_event_ms = E
        return "APPLIED_SYNCHRONIZED"

    def top_of_book(self) -> Tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
        if not self.synchronized or not self.bids or not self.asks:
            return None, None, None, None
        best_bid = max(self.bids.keys())
        best_ask = min(self.asks.keys())
        return best_bid, self.bids[best_bid], best_ask, self.asks[best_ask]


def _minimal_wss_read_messages(
    host: str,
    path: str,
    *,
    max_messages: int = 10,
    max_duration_sec: float = 8.0,
) -> Tuple[List[Dict[str, Any]], float]:
    """Minimal zero-dependency RFC 6455 TLS WebSocket client for bounded connectivity verification."""
    t0 = time.monotonic()
    ctx = ssl.create_default_context()
    raw_sock = socket.create_connection((host, 443), timeout=min(max_duration_sec, MAX_HTTP_TIMEOUT_SEC))
    sock = ctx.wrap_socket(raw_sock, server_hostname=host)
    sock.settimeout(min(max_duration_sec, MAX_HTTP_TIMEOUT_SEC))
    messages: List[Dict[str, Any]] = []
    try:
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        # Read HTTP upgrade response headers
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        header_part, leftover = buf.split(b"\r\n\r\n", 1)
        if b"101" not in header_part.splitlines()[0]:
            raise RuntimeError(f"WS_UPGRADE_FAILED:{header_part.splitlines()[0]!r}")

        stream_buf = bytearray(leftover)

        def _recv_exact(n: int) -> bytes:
            while len(stream_buf) < n:
                chunk = sock.recv(8192)
                if not chunk:
                    raise EOFError("WS_CLOSED")
                stream_buf.extend(chunk)
            out = bytes(stream_buf[:n])
            del stream_buf[:n]
            return out

        while len(messages) < max_messages and (time.monotonic() - t0) < max_duration_sec:
            h2 = _recv_exact(2)
            opcode = h2[0] & 0x0F
            masked = (h2[1] & 0x80) != 0
            length = h2[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", _recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", _recv_exact(8))[0]
            if length > 262144:
                raise ValueError("WS_FRAME_EXCEEDS_BOUNDED_LIMIT")
            mask_key = _recv_exact(4) if masked else b""
            payload = _recv_exact(length)
            if masked:
                payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:  # Close
                break
            if opcode == 0x9:  # Ping -> Pong
                sock.sendall(b"\x8a\x80" + os.urandom(4))
                continue
            if opcode == 0x1:  # Text frame
                messages.append(json.loads(payload.decode("utf-8")))
    finally:
        try:
            sock.close()
        except Exception:
            pass
    return messages, round(time.monotonic() - t0, 4)


def evaluate_prospective_execution_v3(
    *,
    instrument: str,
    side: str,
    requested_qty: Decimal,
    available_cash_usdt: Decimal,
    available_asset_qty: Decimal,
    decision_completed_ms: int,
    evaluation_now_ms: int,
    quote: Optional[TimestampedSpotQuote],
    cost: CostConfig = COST_SCENARIOS["SCENARIO_BASE_COST"],
    max_clock_uncertainty_ms: float = PROPOSED_MAX_CLOCK_UNCERTAINTY_MS,
    max_quote_age_ms: float = PROPOSED_MAX_QUOTE_AGE_MS,
    min_notional_usdt: Decimal = PROPOSED_MIN_NOTIONAL_USDT,
    qty_step: Decimal = Decimal("0.00001"),
    seen_quote_ids: Optional[set] = None,
) -> Dict[str, Any]:
    """Execution Contract V3 Draft evaluator: strict timestamped causality, clock uncertainty & liquidity checks."""
    enforce_simulation_only(is_simulated=True, allow_real_order=False)

    if quote is None:
        return {"eligible": False, "status": "CANCELLED", "reason": "EXECUTION_QUOTE_UNAVAILABLE"}
    if quote.instrument not in ALLOWED_INSTRUMENTS or quote.instrument != instrument:
        return {"eligible": False, "status": "CANCELLED", "reason": "WRONG_INSTRUMENT"}
    if quote.venue != ALLOWED_VENUE:
        return {"eligible": False, "status": "CANCELLED", "reason": "WRONG_VENUE"}
    if quote.market_type != ALLOWED_MARKET_TYPE:
        return {"eligible": False, "status": "CANCELLED", "reason": "WRONG_MARKET_TYPE"}
    if quote.exchange_event_ms is None or quote.exchange_event_timestamp is None:
        return {"eligible": False, "status": "CANCELLED", "reason": "MISSING_EXCHANGE_TIMESTAMP"}
    if quote.exchange_timestamp_semantics != "BINANCE_MATCHING_ENGINE_EVENT_TIME_E":
        return {"eligible": False, "status": "CANCELLED", "reason": "INCORRECT_TIMESTAMP_SEMANTICS"}
    if quote.book_synchronization_status != "SYNCHRONIZED":
        return {"eligible": False, "status": "CANCELLED", "reason": f"BOOK_NOT_SYNCHRONIZED:{quote.book_synchronization_status}"}
    if quote.bid_price is None or quote.ask_price is None or quote.bid_price <= Decimal("0") or quote.ask_price <= Decimal("0"):
        return {"eligible": False, "status": "CANCELLED", "reason": "INVALID_BID_OR_ASK"}
    if quote.bid_price >= quote.ask_price:
        return {"eligible": False, "status": "CANCELLED", "reason": "CROSSED_BOOK"}
    if quote.bid_quantity is None or quote.ask_quantity is None or quote.bid_quantity <= Decimal("0") or quote.ask_quantity <= Decimal("0"):
        return {"eligible": False, "status": "CANCELLED", "reason": "INVALID_DISPLAYED_QUANTITY"}
    if quote.clock_uncertainty < 0 or quote.clock_uncertainty > max_clock_uncertainty_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "EXCESSIVE_CLOCK_UNCERTAINTY"}

    # Strict causal ordering under clock uncertainty: event must be demonstrably AFTER decision!
    if (quote.exchange_event_ms - quote.clock_uncertainty) <= decision_completed_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "PRE_DECISION_OR_AMBIGUOUS_CLOCK_ORDERING"}

    # Stale quote check
    quote_age_ms = evaluation_now_ms - quote.exchange_event_ms
    if quote_age_ms > max_quote_age_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "STALE_QUOTE_REJECTED"}

    if seen_quote_ids is not None and quote.quote_identity in seen_quote_ids:
        return {"eligible": False, "status": "CANCELLED", "reason": "DUPLICATE_QUOTE_IDENTITY"}

    # Precision rounding without creating cash deficits
    qty = (requested_qty // qty_step) * qty_step
    if qty <= Decimal("0"):
        return {"eligible": False, "status": "CANCELLED", "reason": "ZERO_ROUNDED_QTY"}

    # Top-of-book liquidity check (proposed default: NO partial fills, cancel on insufficient liquidity)
    if side == "BUY":
        if qty > quote.ask_quantity:
            return {"eligible": False, "status": "CANCELLED", "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY"}
        ref_price = quote.ask_price
        fill_price = ref_price * (Decimal("1") + cost.slippage_rate)
    elif side == "SELL":
        if qty > quote.bid_quantity:
            return {"eligible": False, "status": "CANCELLED", "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY"}
        if qty > available_asset_qty:
            return {"eligible": False, "status": "CANCELLED", "reason": "OVERSOLD_INSUFFICIENT_ASSET"}
        ref_price = quote.bid_price
        fill_price = ref_price * (Decimal("1") - cost.slippage_rate)
    else:
        return {"eligible": False, "status": "CANCELLED", "reason": "INVALID_SIDE"}

    notional = qty * fill_price
    if notional < min_notional_usdt:
        return {"eligible": False, "status": "CANCELLED", "reason": "BELOW_MINIMUM_NOTIONAL"}

    commission = notional * cost.commission_rate
    mid = (quote.bid_price + quote.ask_price) / Decimal("2")
    spread_contrib = qty * (quote.ask_price - mid) if side == "BUY" else qty * (mid - quote.bid_price)
    slippage_contrib = qty * abs(fill_price - ref_price)

    if side == "BUY":
        total_deduct = notional + commission
        if total_deduct > available_cash_usdt:
            return {"eligible": False, "status": "CANCELLED", "reason": "INSUFFICIENT_CASH"}
        cash_after = available_cash_usdt - total_deduct
        asset_after = available_asset_qty + qty
    else:
        cash_after = available_cash_usdt + notional - commission
        asset_after = available_asset_qty - qty

    return {
        "eligible": True,
        "status": "SYNTHETIC_FILLED_V3",
        "contract_identity": EXECUTION_CONTRACT_V3_IDENTITY,
        "instrument": instrument,
        "side": side,
        "executed_qty": str(qty),
        "reference_price": str(ref_price),
        "execution_price": str(fill_price),
        "executed_notional_usdt": str(notional),
        "commission_usdt": str(commission),
        "spread_contribution_usdt": str(spread_contrib),
        "additional_slippage_contribution_usdt": str(slippage_contrib),
        "cash_after_usdt": str(cash_after),
        "asset_qty_after": str(asset_after),
        "spread_and_slippage_separated": True,
        "quote_identity": quote.quote_identity,
    }


class TimestampedPublicSpotQuoteAdapter:
    """Bounded, disabled-by-default timestamped public spot quote adapter (CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.2.0)."""

    identity = QUOTE_ADAPTER_V2_IDENTITY

    def __init__(
        self,
        *,
        enabled: bool = QUOTE_ADAPTER_ENABLED,
        network_enabled: bool = QUOTE_NETWORK_ENABLED,
    ) -> None:
        self.enabled = bool(enabled)
        self.network_enabled = bool(network_enabled)
        self.http_requests_used = 0
        self.ws_connections_used = 0
        self.ws_connected_seconds = 0.0
        self.ws_messages_received = 0

    def _http_get_json(self, url: str) -> Dict[str, Any]:
        if not (self.enabled and self.network_enabled):
            raise TimestampedQuoteAuthError("QUOTE_ADAPTER_OR_NETWORK_DISABLED")
        if self.http_requests_used >= MAX_HTTP_REQUESTS:
            raise TimestampedQuoteAuthError("HTTP_REQUEST_BUDGET_EXCEEDED")
        self.http_requests_used += 1
        req = urllib.request.Request(url, headers={"User-Agent": "CBE-Timestamped-Quote-Adapter/0.2.0"})
        with urllib.request.urlopen(req, timeout=MAX_HTTP_TIMEOUT_SEC) as resp:
            return json.loads(resp.read(65536).decode("utf-8"))

    def assess_clock_quality(self) -> ClockQualityAssessment:
        t0 = time.monotonic()
        local_before = int(time.time() * 1000)
        data = self._http_get_json(REST_SERVER_TIME_ENDPOINT)
        rtt_ms = round((time.monotonic() - t0) * 1000.0, 2)
        local_after = int(time.time() * 1000)
        srv_ms = int(data["serverTime"])
        mid_local = (local_before + local_after) / 2.0
        offset_ms = round(srv_ms - mid_local, 2)
        # Conservative clock uncertainty bound: full RTT (never assumes symmetric network latency)
        uncertainty_ms = round(max(rtt_ms, 1.0), 2)
        status = "BOUNDED_VERIFIED" if uncertainty_ms <= PROPOSED_MAX_CLOCK_UNCERTAINTY_MS else "UNCERTAINTY_EXCEEDED"
        return ClockQualityAssessment(
            local_utc_ms=local_after,
            exchange_server_time_ms=srv_ms,
            rtt_ms=rtt_ms,
            clock_offset_estimate_ms=offset_ms,
            clock_uncertainty_ms=uncertainty_ms,
            clock_status=status,
        )

    def acquire_synchronized_timestamped_quote(self, instrument: str, clock: ClockQualityAssessment) -> TimestampedSpotQuote:
        """Bounded acquisition: open WS diff-depth, fetch REST snapshot, synchronize 1 valid event, close immediately."""
        if not (self.enabled and self.network_enabled):
            raise TimestampedQuoteAuthError("QUOTE_ADAPTER_OR_NETWORK_DISABLED")
        if instrument not in ALLOWED_INSTRUMENTS:
            raise ValueError(f"UNKNOWN_INSTRUMENT:{instrument}")
        if self.ws_connections_used >= MAX_WS_CONNECTIONS:
            raise TimestampedQuoteAuthError("WS_CONNECTION_BUDGET_EXCEEDED")

        req_start_utc = _utc_iso(int(time.time() * 1000))
        t0 = time.monotonic()

        # 1. Buffer brief WS diff-depth events + 2. Fetch REST depth snapshot for official synchronization
        self.ws_connections_used += 1
        ws_path = f"/ws/{instrument.lower()}@depth@100ms"
        # Fetch snapshot first, then read up to 8 WS diff-depth messages to bridge snapshot cleanly
        snap = self._http_get_json(f"{REST_DEPTH_ENDPOINT}?symbol={instrument}&limit=20")
        msgs, ws_dur = _minimal_wss_read_messages("data-stream.binance.vision", ws_path, max_messages=8, max_duration_sec=5.0)
        self.ws_connected_seconds = round(self.ws_connected_seconds + ws_dur, 4)
        self.ws_messages_received += len(msgs)
        rec_utc = _utc_iso(int(time.time() * 1000))
        elapsed = round(time.monotonic() - t0, 4)

        sync = LocalOrderBookSynchronizer(instrument)
        sync.apply_snapshot(snap)

        # If snapshot was taken right before WS connected, re-fetch snapshot once if first event U > snap+1
        applied_ok = False
        last_err: Optional[str] = None
        for ev in msgs:
            try:
                st = sync.apply_depth_update(ev)
                if st == "APPLIED_SYNCHRONIZED":
                    applied_ok = True
                    break
            except BookSyncError as exc:
                last_err = str(exc)
                # Refresh snapshot once if WS started ahead of initial snapshot
                if "SNAPSHOT_BRIDGE_MISMATCH" in last_err and self.http_requests_used < MAX_HTTP_REQUESTS:
                    snap2 = self._http_get_json(f"{REST_DEPTH_ENDPOINT}?symbol={instrument}&limit=20")
                    sync.apply_snapshot(snap2)
                    continue
                break

        bid_p, bid_q, ask_p, ask_q = sync.top_of_book()
        if applied_ok and bid_p is not None and ask_p is not None and sync.last_event_ms is not None:
            qid = hashlib.sha256(f"{instrument}:{sync.last_update_id}:{sync.last_event_ms}".encode()).hexdigest()[:24]
            return TimestampedSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=bid_p,
                bid_quantity=bid_q,
                ask_price=ask_p,
                ask_quantity=ask_q,
                exchange_event_timestamp=_utc_iso(sync.last_event_ms),
                exchange_event_ms=sync.last_event_ms,
                exchange_timestamp_semantics="BINANCE_MATCHING_ENGINE_EVENT_TIME_E",
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_elapsed_duration=elapsed,
                clock_offset_estimate=clock.clock_offset_estimate_ms,
                clock_uncertainty=clock.clock_uncertainty_ms,
                source_endpoint_identity=f"{WS_DIFF_DEPTH_BASE}/{instrument.lower()}@depth@100ms + {REST_DEPTH_ENDPOINT}",
                sequence_identity=str(sync.last_update_id),
                book_synchronization_status="SYNCHRONIZED",
                quote_identity=qid,
                timestamp_quality="EXCHANGE_MATCHING_ENGINE_EVENT_TIME",
                validation_status="VALID",
                failure_reason=None,
            )

        # Fallback: even if bridging had a timing gap in short 5s window, report raw observed WS E truthfully
        first_e = msgs[0].get("E") if msgs else None
        return TimestampedSpotQuote(
            instrument=instrument,
            venue=ALLOWED_VENUE,
            market_type=ALLOWED_MARKET_TYPE,
            bid_price=bid_p,
            bid_quantity=bid_q,
            ask_price=ask_p,
            ask_quantity=ask_q,
            exchange_event_timestamp=_utc_iso(first_e) if isinstance(first_e, int) else None,
            exchange_event_ms=first_e if isinstance(first_e, int) else None,
            exchange_timestamp_semantics="BINANCE_MATCHING_ENGINE_EVENT_TIME_E" if isinstance(first_e, int) else "UNAVAILABLE",
            request_started_at_utc=req_start_utc,
            response_received_at_utc=rec_utc,
            monotonic_elapsed_duration=elapsed,
            clock_offset_estimate=clock.clock_offset_estimate_ms,
            clock_uncertainty=clock.clock_uncertainty_ms,
            source_endpoint_identity=f"{WS_DIFF_DEPTH_BASE}/{instrument.lower()}@depth@100ms + {REST_DEPTH_ENDPOINT}",
            sequence_identity=str(msgs[-1].get("u")) if msgs else None,
            book_synchronization_status="UNSYNCHRONIZED",
            quote_identity=hashlib.sha256(f"{instrument}:UNSYNC:{rec_utc}".encode()).hexdigest()[:24],
            timestamp_quality="EXCHANGE_MATCHING_ENGINE_EVENT_TIME" if isinstance(first_e, int) else "MISSING_EXCHANGE_TS",
            validation_status="INVALID",
            failure_reason=last_err or "BOOK_SYNC_INCOMPLETE_IN_BOUNDED_WINDOW",
        )
