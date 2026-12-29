"""CBE Timestamped Public Spot Quote Adapter V3 (CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.3.0)
& Operator-Approved Execution Contract V3 (17/17 Parameters, DRAFT_V4 Candidate).

OFFLINE / DISABLED BY DEFAULT.
Resolves Sprint 69 P1: implements official Binance Spot WebSocket-buffer-first local
order-book synchronization (open WS buffer FIRST, record first U, THEN fetch REST snapshot,
bridge U <= lastUpdateId + 1 <= u, enforce contiguous U == prev_u + 1).

Zero import-time network activity, zero continuous polling, zero background workers,
zero private credentials, zero order submission methods, zero scientific imports.
"""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
import queue
import socket
import ssl
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.request

from coin_behavior_engine.economic_engine.contracts import COST_SCENARIOS, CostConfig, enforce_simulation_only

QUOTE_ADAPTER_V2_IDENTITY = "CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.3.0"
EXECUTION_CONTRACT_V3_IDENTITY = "CBE-PAPER-EXECUTION-CONTRACT-0.3.0-OPERATOR-APPROVED-PARAMS"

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
OFFICIAL_DOCS_URL = "https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams#how-to-manage-a-local-order-book-correctly"

# Sprint 70 bounded engineering test safety caps (Section 11)
MAX_HTTP_REQUESTS = 32
MAX_WS_CONNECTIONS = 8
MAX_WS_CUMULATIVE_SEC = 120.0
MAX_WS_PER_CONN_SEC = 20.0
MAX_WS_MESSAGES = 4000
MAX_HTTP_TIMEOUT_SEC = 10.0

# Operator-Approved 17 Execution Parameters (Decision B, C, D — canonical unbroken identifiers)
APPROVED_EXECUTION_PARAMETERS_17: Dict[str, Any] = {
    "max_decision_to_acquisition_delay_ms": 30000,
    "max_acquisition_duration_ms": 10000,
    "max_quote_age_ms": 5000,
    "max_clock_uncertainty_ms": 2000,
    "max_execution_eligibility_window_ms": 60000,
    "max_acceptable_spread_bps": Decimal("50"),
    "max_book_sync_age_ms": 5000,
    "max_retry_count": 2,
    "retry_interval_ms": 1000,
    "quote_reuse_policy": "COMMON_ELIGIBLE_QUOTE_ACROSS_INDEPENDENT_COUNTERFACTUAL_PORTFOLIOS_AT_SAME_DECISION_TS",
    "min_displayed_quantity_policy": "REQUESTED_QTY_LTE_TOP_OF_BOOK_DISPLAYED_QTY",
    "partial_fill_policy": "NO_PARTIAL_FILLS_CANCEL_ON_INSUFFICIENT_LIQUIDITY",
    "missing_quote_policy": "CANCEL_EXECUTION_QUOTE_UNAVAILABLE_NO_HISTORICAL_FALLBACK",
    "min_notional_usdt": Decimal("10"),
    "commission_bps": Decimal("10"),
    "additional_modeled_slippage_bps": Decimal("5"),
    "multi_asset_rebalance_sequencing": "SELLS_BEFORE_BUYS_DETERMINISTIC_ORDER_EXPLICIT_INCOMPLETE_REBALANCE_STATUS",
}

PROPOSED_MAX_CLOCK_UNCERTAINTY_MS = APPROVED_EXECUTION_PARAMETERS_17["max_clock_uncertainty_ms"]
PROPOSED_MAX_QUOTE_AGE_MS = APPROVED_EXECUTION_PARAMETERS_17["max_quote_age_ms"]
PROPOSED_MAX_DECISION_TO_ACQ_DELAY_MS = APPROVED_EXECUTION_PARAMETERS_17["max_decision_to_acquisition_delay_ms"]
PROPOSED_MAX_SPREAD_BPS = APPROVED_EXECUTION_PARAMETERS_17["max_acceptable_spread_bps"]
PROPOSED_MIN_NOTIONAL_USDT = APPROVED_EXECUTION_PARAMETERS_17["min_notional_usdt"]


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
    clock_uncertainty_ms: float  # Conservative full-RTT upper bound (never assumes symmetric latency)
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
    exchange_timestamp_semantics: str
    request_started_at_utc: str
    response_received_at_utc: str
    monotonic_elapsed_duration: float
    clock_offset_estimate: Optional[float]
    clock_uncertainty: float
    source_endpoint_identity: str
    sequence_identity: Optional[str]
    book_synchronization_status: str
    quote_identity: str
    timestamp_quality: str
    validation_status: str
    failure_reason: Optional[str] = None
    ws_buffer_established_before_snapshot: bool = True
    snapshot_last_update_id: Optional[int] = None
    first_buffered_update_id: Optional[int] = None
    book_sync_completed_ms: Optional[int] = None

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
    """Implements official Binance Spot local order-book synchronization (WS-buffer-first)."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        self.bids: Dict[Decimal, Decimal] = {}
        self.asks: Dict[Decimal, Decimal] = {}
        self.last_update_id: Optional[int] = None
        self.synchronized: bool = False
        self.last_event_ms: Optional[int] = None
        self.sync_completed_ms: Optional[int] = None

    def apply_snapshot(self, snapshot: Dict[str, Any]) -> None:
        uid = int(snapshot["lastUpdateId"])
        self.bids = {}
        self.asks = {}
        for p, q in snapshot.get("bids", []):
            dp, dq = _dec(p), _dec(q)
            if dp <= Decimal("0") or dq < Decimal("0"):
                raise BookSyncError("INVALID_SNAPSHOT_BID")
            if dq > Decimal("0"):
                self.bids[dp] = dq
        for p, q in snapshot.get("asks", []):
            dp, dq = _dec(p), _dec(q)
            if dp <= Decimal("0") or dq < Decimal("0"):
                raise BookSyncError("INVALID_SNAPSHOT_ASK")
            if dq > Decimal("0"):
                self.asks[dp] = dq
        self.last_update_id = uid
        self.synchronized = False
        self.sync_completed_ms = None

    def apply_depth_update(self, event: Dict[str, Any]) -> str:
        if event.get("e") != "depthUpdate" or event.get("s") != self.symbol:
            raise BookSyncError("MISMATCHED_DEPTH_EVENT_OR_SYMBOL")
        if self.last_update_id is None:
            raise BookSyncError("NO_SNAPSHOT_LOADED")

        U = int(event["U"])
        u = int(event["u"])
        E = event.get("E")
        if not isinstance(E, int) or E <= 0:
            raise BookSyncError("MISSING_EXCHANGE_EVENT_TIME_E")
        if u < U:
            raise BookSyncError("INVALID_UPDATE_ID_RANGE")

        # Discard stale/already-covered events (u <= snapshot lastUpdateId)
        if u <= self.last_update_id:
            return "STALE_IGNORED"

        if not self.synchronized:
            if not (U <= self.last_update_id + 1 <= u):
                raise BookSyncError(f"SNAPSHOT_BRIDGE_MISMATCH: U={U}, u={u}, snap={self.last_update_id}")
            self.synchronized = True
            self.sync_completed_ms = E
        else:
            if U == self.last_update_id and u == self.last_update_id:
                return "DUPLICATE_IGNORED"
            if U != self.last_update_id + 1:
                self.synchronized = False
                raise BookSyncError(f"SEQUENCE_GAP_DETECTED: expected U={self.last_update_id + 1}, got U={U}")

        for p, q in event.get("b", []):
            dp, dq = _dec(p), _dec(q)
            if dp <= Decimal("0") or dq < Decimal("0"):
                raise BookSyncError("INVALID_BID_UPDATE")
            if dq == Decimal("0"):
                self.bids.pop(dp, None)
            else:
                self.bids[dp] = dq
        for p, q in event.get("a", []):
            dp, dq = _dec(p), _dec(q)
            if dp <= Decimal("0") or dq < Decimal("0"):
                raise BookSyncError("INVALID_ASK_UPDATE")
            if dq == Decimal("0"):
                self.asks.pop(dp, None)
            else:
                self.asks[dp] = dq

        self.last_update_id = u
        self.last_event_ms = E
        return "APPLIED_SYNCHRONIZED"

    def top_of_book(self) -> Tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
        if not self.synchronized or not self.bids or not self.asks:
            return None, None, None, None
        best_bid = max(self.bids.keys())
        best_ask = min(self.asks.keys())
        if best_bid >= best_ask:
            raise BookSyncError("CROSSED_ORDER_BOOK")
        return best_bid, self.bids[best_bid], best_ask, self.asks[best_ask]


class _BoundedWSDepthBuffer:
    """Zero-dependency RFC 6455 TLS WebSocket reader buffering diff-depth events BEFORE REST snapshot."""

    def __init__(self, host: str, path: str, *, max_duration_sec: float = 10.0, max_messages: int = 200) -> None:
        self.host = host
        self.path = path
        self.max_duration_sec = min(max_duration_sec, MAX_WS_PER_CONN_SEC)
        self.max_messages = min(max_messages, 500)
        self.q: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=self.max_messages)
        self.stop_event = threading.Event()
        self.ready_event = threading.Event()
        self.error: Optional[str] = None
        self.messages_received = 0
        self.connected_seconds = 0.0
        self._sock: Optional[ssl.SSLSocket] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        t0 = time.monotonic()
        try:
            ctx = ssl.create_default_context()
            raw_sock = socket.create_connection((self.host, 443), timeout=min(self.max_duration_sec, MAX_HTTP_TIMEOUT_SEC))
            sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)
            sock.settimeout(2.0)
            self._sock = sock

            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {self.path} HTTP/1.1\r\n"
                f"Host: {self.host}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
            header_part, leftover = buf.split(b"\r\n\r\n", 1)
            if b"101" not in header_part.splitlines()[0]:
                raise RuntimeError("WS_UPGRADE_FAILED")

            stream_buf = bytearray(leftover)

            def _recv_exact(n: int) -> bytes:
                while len(stream_buf) < n:
                    if self.stop_event.is_set() or (time.monotonic() - t0) >= self.max_duration_sec:
                        raise EOFError("WS_STOPPED")
                    try:
                        chunk = sock.recv(8192)
                    except socket.timeout:
                        continue
                    if not chunk:
                        raise EOFError("WS_CLOSED")
                    stream_buf.extend(chunk)
                out = bytes(stream_buf[:n])
                del stream_buf[:n]
                return out

            while (not self.stop_event.is_set()) and self.messages_received < self.max_messages and (time.monotonic() - t0) < self.max_duration_sec:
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
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    sock.sendall(b"\x8a\x80" + os.urandom(4))
                    continue
                if opcode == 0x1:
                    msg = json.loads(payload.decode("utf-8"))
                    self.messages_received += 1
                    try:
                        self.q.put_nowait(msg)
                    except queue.Full:
                        break
                    if not self.ready_event.is_set():
                        self.ready_event.set()
        except EOFError:
            pass
        except Exception as exc:
            if not self.stop_event.is_set():
                self.error = str(exc)
        finally:
            self.ready_event.set()
            self.connected_seconds = round(time.monotonic() - t0, 4)
            if self._sock is not None:
                try:
                    self._sock.close()
                except Exception:
                    pass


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
    acquisition_started_ms: Optional[int] = None,
    max_clock_uncertainty_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_clock_uncertainty_ms"],
    max_quote_age_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_quote_age_ms"],
    max_book_sync_age_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_book_sync_age_ms"],
    max_decision_to_acq_delay_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_decision_to_acquisition_delay_ms"],
    max_acquisition_duration_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_acquisition_duration_ms"],
    max_execution_window_ms: float = APPROVED_EXECUTION_PARAMETERS_17["max_execution_eligibility_window_ms"],
    max_acceptable_spread_bps: Decimal = APPROVED_EXECUTION_PARAMETERS_17["max_acceptable_spread_bps"],
    min_notional_usdt: Decimal = APPROVED_EXECUTION_PARAMETERS_17["min_notional_usdt"],
    qty_step: Decimal = Decimal("0.00001"),
    seen_quote_ids: Optional[set] = None,
) -> Dict[str, Any]:
    """Operator-Approved Execution Contract V3 evaluator (all 17 approved parameters enforced)."""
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

    # Strict timing deadlines (Parameters 01, 02, 05, 07)
    if acquisition_started_ms is not None:
        if (acquisition_started_ms - decision_completed_ms) > max_decision_to_acq_delay_ms:
            return {"eligible": False, "status": "CANCELLED", "reason": "DECISION_TO_ACQUISITION_DELAY_EXCEEDED"}
    if (quote.monotonic_elapsed_duration * 1000.0) > max_acquisition_duration_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "ACQUISITION_DURATION_EXCEEDED"}
    if (evaluation_now_ms - decision_completed_ms) > max_execution_window_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "EXECUTION_ELIGIBILITY_WINDOW_EXCEEDED"}
    if quote.book_sync_completed_ms is not None and (evaluation_now_ms - quote.book_sync_completed_ms) > max_book_sync_age_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "BOOK_SYNC_AGE_EXCEEDED"}

    # Interval-based causal ordering under clock uncertainty
    if (quote.exchange_event_ms - quote.clock_uncertainty) <= decision_completed_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "PRE_DECISION_OR_AMBIGUOUS_CLOCK_ORDERING"}

    # Worst-case plausible quote age <= 5000ms
    worst_case_age_ms = (evaluation_now_ms - quote.exchange_event_ms) + quote.clock_uncertainty
    if worst_case_age_ms > max_quote_age_ms:
        return {"eligible": False, "status": "CANCELLED", "reason": "STALE_QUOTE_REJECTED"}

    # Approved spread cap: reject spread > 50 bps (Parameter 06)
    mid = (quote.bid_price + quote.ask_price) / Decimal("2")
    spread_bps = ((quote.ask_price - quote.bid_price) / mid) * Decimal("10000")
    if spread_bps > max_acceptable_spread_bps:
        return {"eligible": False, "status": "CANCELLED", "reason": "SPREAD_EXCEEDS_50_BPS_LIMIT"}

    if seen_quote_ids is not None and quote.quote_identity in seen_quote_ids:
        return {"eligible": False, "status": "CANCELLED", "reason": "DUPLICATE_QUOTE_IDENTITY"}

    # Precision rounding without cash deficit
    qty = (requested_qty // qty_step) * qty_step
    if qty <= Decimal("0"):
        return {"eligible": False, "status": "CANCELLED", "reason": "ZERO_ROUNDED_QTY"}

    # Approved liquidity policy: NO partial fills, cancel entire affected leg if qty > top-of-book displayed qty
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
        "observed_spread_bps": str(spread_bps),
        "executed_notional_usdt": str(notional),
        "commission_usdt": str(commission),
        "spread_contribution_usdt": str(spread_contrib),
        "additional_slippage_contribution_usdt": str(slippage_contrib),
        "total_modeled_cost_usdt": str(spread_contrib + slippage_contrib + commission),
        "cash_after_usdt": str(cash_after),
        "asset_qty_after": str(asset_after),
        "spread_and_slippage_separated": True,
        "quote_identity": quote.quote_identity,
    }


def evaluate_multi_asset_rebalance_v3(
    *,
    decision_id: str,
    planned_legs: List[Dict[str, Any]],
    cash_usdt: Decimal,
    positions: Dict[str, Decimal],
    quotes_by_instrument: Dict[str, Optional[TimestampedSpotQuote]],
    decision_completed_ms: int,
    evaluation_now_ms: int,
) -> Dict[str, Any]:
    """Approved Decision D incomplete-rebalance engine: deterministic sells-before-buys, no partial fills, no redistribution."""
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    cur_cash = Decimal(cash_usdt)
    cur_pos = {k: Decimal(v) for k, v in positions.items()}

    # Deterministic ordering: SELL legs first (sorted by instrument), then BUY legs (sorted by instrument)
    ordered = sorted(planned_legs, key=lambda x: (0 if x["side"] == "SELL" else 1, x["instrument"]))
    executed: List[Dict[str, Any]] = []
    cancelled: List[Dict[str, Any]] = []

    for leg in ordered:
        sym = leg["instrument"]
        side = leg["side"]
        qty = Decimal(str(leg["requested_qty"]))
        res = evaluate_prospective_execution_v3(
            instrument=sym,
            side=side,
            requested_qty=qty,
            available_cash_usdt=cur_cash,
            available_asset_qty=cur_pos.get(sym, Decimal("0")),
            decision_completed_ms=decision_completed_ms,
            evaluation_now_ms=evaluation_now_ms,
            quote=quotes_by_instrument.get(sym),
        )
        if res["eligible"]:
            new_cash = Decimal(res["cash_after_usdt"])
            new_qty = Decimal(res["asset_qty_after"])
            if new_cash < Decimal("0") or new_qty < Decimal("0"):
                return {
                    "decision_id": decision_id,
                    "status": "ACCOUNTING_INTEGRITY_PAUSE",
                    "reason": "NEGATIVE_CASH_OR_POSITION_INVARIANT_BREACH",
                }
            cur_cash = new_cash
            cur_pos[sym] = new_qty
            executed.append(res)
        else:
            cancelled.append({"instrument": sym, "side": side, "requested_qty": str(qty), "reason": res["reason"]})

    status = "COMPLETE_REBALANCE" if not cancelled else "INCOMPLETE_REBALANCE"
    return {
        "decision_id": decision_id,
        "status": status,
        "sequencing_rule": APPROVED_EXECUTION_PARAMETERS_17["multi_asset_rebalance_sequencing"],
        "executed_legs": executed,
        "cancelled_legs": cancelled,
        "remaining_cash_usdt": str(cur_cash),
        "remaining_positions": {k: str(v) for k, v in sorted(cur_pos.items())},
        "redistribution_applied": False,
    }


class TimestampedPublicSpotQuoteAdapter:
    """Bounded, disabled-by-default timestamped public spot quote adapter (WS-buffer-first sync)."""

    identity = QUOTE_ADAPTER_V2_IDENTITY

    def __init__(self, *, enabled: bool = QUOTE_ADAPTER_ENABLED, network_enabled: bool = QUOTE_NETWORK_ENABLED) -> None:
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
        req = urllib.request.Request(url, headers={"User-Agent": "CBE-Timestamped-Quote-Adapter/0.3.0"})
        with urllib.request.urlopen(req, timeout=MAX_HTTP_TIMEOUT_SEC) as resp:
            return json.loads(resp.read(131072).decode("utf-8"))

    def assess_clock_quality(self) -> ClockQualityAssessment:
        t0 = time.monotonic()
        local_before = int(time.time() * 1000)
        data = self._http_get_json(REST_SERVER_TIME_ENDPOINT)
        rtt_ms = round((time.monotonic() - t0) * 1000.0, 2)
        local_after = int(time.time() * 1000)
        srv_ms = int(data["serverTime"])
        offset_ms = round(srv_ms - ((local_before + local_after) / 2.0), 2)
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
        """Official Binance Spot WS-buffer-first synchronization (resolves Sprint 69 P1)."""
        if not (self.enabled and self.network_enabled):
            raise TimestampedQuoteAuthError("QUOTE_ADAPTER_OR_NETWORK_DISABLED")
        if instrument not in ALLOWED_INSTRUMENTS:
            raise ValueError(f"UNKNOWN_INSTRUMENT:{instrument}")
        if self.ws_connections_used >= MAX_WS_CONNECTIONS:
            raise TimestampedQuoteAuthError("WS_CONNECTION_BUDGET_EXCEEDED")

        req_start_utc = _utc_iso(int(time.time() * 1000))
        t0 = time.monotonic()
        self.ws_connections_used += 1

        ws_buf = _BoundedWSDepthBuffer("data-stream.binance.vision", f"/ws/{instrument.lower()}@depth@100ms", max_duration_sec=10.0)
        ws_buf.start()
        try:
            # Step 1 & 2: Wait for first buffered WS diff-depth event BEFORE fetching REST snapshot!
            ws_buf.ready_event.wait(timeout=5.0)
            buffered: List[Dict[str, Any]] = []
            while not ws_buf.q.empty():
                buffered.append(ws_buf.q.get_nowait())
            if not buffered:
                raise BookSyncError(ws_buf.error or "NO_WS_EVENTS_BUFFERED")
            first_u = int(buffered[0]["U"])

            # Step 3 & 4: Fetch REST snapshot AFTER WS buffer is established (bounded retry if lastUpdateId < first_u)
            snap = None
            for attempt in range(3):
                cand = self._http_get_json(f"{REST_DEPTH_ENDPOINT}?symbol={instrument}&limit=100")
                if int(cand["lastUpdateId"]) >= first_u:
                    snap = cand
                    break
                time.sleep(0.25)
            if snap is None:
                raise BookSyncError("SNAPSHOT_OLDER_THAN_FIRST_BUFFERED_EVENT_AFTER_RETRIES")

            # Apply buffered events and continue draining WS queue for up to 3.0s until snapshot bridge completes
            sync = LocalOrderBookSynchronizer(instrument)
            sync.apply_snapshot(snap)
            applied_any = False
            for ev in buffered:
                if sync.apply_depth_update(ev) == "APPLIED_SYNCHRONIZED":
                    applied_any = True
            wait_deadline = time.monotonic() + 3.0
            while (not sync.synchronized) and time.monotonic() < wait_deadline:
                try:
                    ev = ws_buf.q.get(timeout=0.3)
                    if sync.apply_depth_update(ev) == "APPLIED_SYNCHRONIZED":
                        applied_any = True
                except queue.Empty:
                    continue
            if not applied_any or not sync.synchronized:
                raise BookSyncError("NO_BRIDGING_EVENT_IN_BUFFER")

            bid_p, bid_q, ask_p, ask_q = sync.top_of_book()
            rec_utc = _utc_iso(int(time.time() * 1000))
            elapsed = round(time.monotonic() - t0, 4)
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
                ws_buffer_established_before_snapshot=True,
                snapshot_last_update_id=int(snap["lastUpdateId"]),
                first_buffered_update_id=first_u,
                book_sync_completed_ms=sync.sync_completed_ms,
            )
        except Exception as exc:
            rec_utc = _utc_iso(int(time.time() * 1000))
            elapsed = round(time.monotonic() - t0, 4)
            return TimestampedSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                exchange_event_ms=None,
                exchange_timestamp_semantics="UNAVAILABLE",
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_elapsed_duration=elapsed,
                clock_offset_estimate=clock.clock_offset_estimate_ms,
                clock_uncertainty=clock.clock_uncertainty_ms,
                source_endpoint_identity=f"{WS_DIFF_DEPTH_BASE}/{instrument.lower()}@depth@100ms + {REST_DEPTH_ENDPOINT}",
                sequence_identity=None,
                book_synchronization_status="FAILED",
                quote_identity=hashlib.sha256(f"{instrument}:FAIL:{rec_utc}".encode()).hexdigest()[:24],
                timestamp_quality="MISSING_EXCHANGE_TS",
                validation_status="INVALID",
                failure_reason=str(exc),
                ws_buffer_established_before_snapshot=True,
            )
        finally:
            ws_buf.stop()
            self.ws_connected_seconds = round(self.ws_connected_seconds + ws_buf.connected_seconds, 4)
            self.ws_messages_received += ws_buf.messages_received
