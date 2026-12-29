"""CBE Public Spot Bid/Ask Quote Adapter (CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.1.0).

OFFLINE / DISABLED BY DEFAULT.
Public spot top-of-book quote interface ONLY (https://data-api.binance.vision/api/v3/ticker/bookTicker).
Zero import-time network activity, zero continuous polling, zero background workers,
zero private exchange credentials, zero order submission methods, zero scientific imports.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from coin_behavior_engine.economic_engine.contracts import COST_SCENARIOS, CostConfig, enforce_simulation_only

QUOTE_ADAPTER_IDENTITY = "CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.1.0"
QUOTE_ADAPTER_ENABLED = False
QUOTE_NETWORK_ENABLED = False
CONTINUOUS_QUOTE_COLLECTION_ENABLED = False

ALLOWED_QUOTE_INSTRUMENTS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
ALLOWED_VENUE = "BINANCE_SPOT"
ALLOWED_MARKET_TYPE = "SPOT"
PUBLIC_BOOK_TICKER_ENDPOINT = "https://data-api.binance.vision/api/v3/ticker/bookTicker"
PUBLIC_SERVER_TIME_ENDPOINT = "https://data-api.binance.vision/api/v3/time"
DOCUMENTATION_URL = "https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints#symbol-order-book-ticker"

# Bounded connectivity test hard caps (Section 13)
MAX_TOTAL_OUTBOUND_REQUESTS = 16
MAX_ATTEMPTS_PER_INSTRUMENT = 3
MAX_PER_REQUEST_TIMEOUT_SEC = 10.0

# Synthetic-test-only default thresholds (clearly labeled SYNTHETIC_TEST_ONLY; not operator-approved protocol locks)
SYNTHETIC_MAX_REQUEST_DURATION_SEC = 5.0
SYNTHETIC_MAX_QUOTE_AGE_SEC = 30.0
SYNTHETIC_MAX_DECISION_TO_QUOTE_DELAY_SEC = 300.0
SYNTHETIC_MAX_CLOCK_UNCERTAINTY_SEC = 2.0


class QuoteAdapterAuthorizationError(PermissionError):
    """Raised fail-closed when network fetch or adapter activation is unauthorized."""


class QuoteValidationError(ValueError):
    """Raised when a quote violates fail-closed structural, causal, or numeric rules."""


@dataclass(frozen=True)
class PublicSpotQuote:
    instrument: str
    venue: str
    market_type: str
    bid_price: Optional[Decimal]
    bid_quantity: Optional[Decimal]
    ask_price: Optional[Decimal]
    ask_quantity: Optional[Decimal]
    exchange_event_timestamp: Optional[str]  # Strictly None if venue REST bookTicker omits it
    request_started_at_utc: str
    response_received_at_utc: str
    monotonic_request_duration: float
    source_endpoint_identity: str
    quote_identity: str
    timestamp_quality: str  # EXCHANGE_EVENT_TIMESTAMP | LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS
    validation_status: str
    failure_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in ("bid_price", "bid_quantity", "ask_price", "ask_quantity"):
            if d[k] is not None:
                d[k] = str(d[k])
        return d


def _parse_strict_decimal(val: Any, field_name: str) -> Decimal:
    """Parse exact Decimal directly from string/int without binary float conversion."""
    if val is None or isinstance(val, bool) or isinstance(val, float):
        raise QuoteValidationError(f"INVALID_NON_DECIMAL_TYPE_{field_name}")
    try:
        dec = Decimal(str(val).strip())
    except (InvalidOperation, ValueError) as exc:
        raise QuoteValidationError(f"MALFORMED_DECIMAL_{field_name}") from exc
    if not dec.is_finite():
        raise QuoteValidationError(f"NON_FINITE_{field_name}")
    return dec


def _parse_utc_iso(ts_str: str) -> datetime:
    if not isinstance(ts_str, str) or not ts_str.endswith("Z"):
        raise QuoteValidationError("MALFORMED_UTC_TIMESTAMP")
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError as exc:
        raise QuoteValidationError("MALFORMED_UTC_TIMESTAMP") from exc


def validate_public_spot_quote(
    quote: PublicSpotQuote,
    *,
    expected_instrument: str,
    decision_completed_at_utc: Optional[str] = None,
    evaluation_now_utc: Optional[str] = None,
    clock_uncertainty_sec: float = 0.0,
    max_request_duration_sec: float = SYNTHETIC_MAX_REQUEST_DURATION_SEC,
    max_quote_age_sec: float = SYNTHETIC_MAX_QUOTE_AGE_SEC,
    max_decision_to_quote_delay_sec: float = SYNTHETIC_MAX_DECISION_TO_QUOTE_DELAY_SEC,
    max_clock_uncertainty_sec: float = SYNTHETIC_MAX_CLOCK_UNCERTAINTY_SEC,
    seen_quote_ids: Optional[set] = None,
) -> Tuple[bool, Optional[str]]:
    """Fail-closed validation of a top-of-book spot quote."""
    if quote.instrument not in ALLOWED_QUOTE_INSTRUMENTS or quote.instrument != expected_instrument:
        return False, "UNKNOWN_OR_MISMATCHED_INSTRUMENT"
    if quote.venue != ALLOWED_VENUE:
        return False, "UNEXPECTED_VENUE"
    if quote.market_type != ALLOWED_MARKET_TYPE:
        return False, "UNEXPECTED_MARKET_TYPE"
    if quote.bid_price is None:
        return False, "MISSING_BID_PRICE"
    if quote.ask_price is None:
        return False, "MISSING_ASK_PRICE"
    if quote.bid_quantity is None or quote.ask_quantity is None:
        return False, "MISSING_DISPLAYED_QUANTITY"
    if (not quote.bid_price.is_finite()) or (not quote.ask_price.is_finite()):
        return False, "NON_FINITE_PRICE"
    if quote.bid_price <= Decimal("0") or quote.ask_price <= Decimal("0"):
        return False, "NONPOSITIVE_PRICE"
    if quote.bid_quantity < Decimal("0") or quote.ask_quantity < Decimal("0"):
        return False, "NEGATIVE_QUANTITY"
    if quote.bid_price >= quote.ask_price:
        return False, "CROSSED_OR_LOCKED_MARKET"
    if quote.monotonic_request_duration < 0.0 or quote.monotonic_request_duration > max_request_duration_sec:
        return False, "EXCESSIVE_OR_INVALID_REQUEST_LATENCY"
    if clock_uncertainty_sec < 0.0 or clock_uncertainty_sec > max_clock_uncertainty_sec:
        return False, "UNACCEPTABLE_CLOCK_UNCERTAINTY"

    try:
        req_dt = _parse_utc_iso(quote.request_started_at_utc)
        rec_dt = _parse_utc_iso(quote.response_received_at_utc)
        if quote.exchange_event_timestamp is not None:
            _parse_utc_iso(quote.exchange_event_timestamp)
    except QuoteValidationError as exc:
        return False, str(exc)

    if rec_dt < req_dt:
        return False, "RESPONSE_RECEIVED_BEFORE_REQUEST_START"

    if decision_completed_at_utc is not None:
        try:
            dec_dt = _parse_utc_iso(decision_completed_at_utc)
        except QuoteValidationError:
            return False, "MALFORMED_DECISION_TIMESTAMP"
        if req_dt < dec_dt or rec_dt < dec_dt:
            return False, "PRE_DECISION_QUOTE_REJECTED"
        delay_sec = (rec_dt - dec_dt).total_seconds()
        if delay_sec > max_decision_to_quote_delay_sec:
            return False, "QUOTE_OUTSIDE_EXECUTION_WINDOW"

    if evaluation_now_utc is not None:
        try:
            now_dt = _parse_utc_iso(evaluation_now_utc)
        except QuoteValidationError:
            return False, "MALFORMED_EVALUATION_TIMESTAMP"
        age_sec = (now_dt - rec_dt).total_seconds()
        if age_sec > max_quote_age_sec:
            return False, "STALE_QUOTE_REJECTED"

    if seen_quote_ids is not None and quote.quote_identity in seen_quote_ids:
        return False, "DUPLICATE_QUOTE_IDENTITY_REJECTED"

    return True, None


def evaluate_prospective_execution_v2(
    *,
    instrument: str,
    side: str,
    requested_qty: Decimal,
    available_cash_usdt: Decimal,
    available_asset_qty: Decimal,
    decision_completed_at_utc: str,
    evaluation_now_utc: str,
    quote: Optional[PublicSpotQuote],
    cost: CostConfig = COST_SCENARIOS["SCENARIO_BASE_COST"],
    include_additional_slippage: bool = True,
    clock_uncertainty_sec: float = 0.0,
    seen_quote_ids: Optional[set] = None,
) -> Dict[str, Any]:
    """Evaluate a synthetic post-decision execution strictly without historical-price fallbacks."""
    enforce_simulation_only(is_simulated=True, allow_real_order=False)

    if quote is None:
        return {"eligible": False, "status": "CANCELLED", "reason": "EXECUTION_QUOTE_UNAVAILABLE"}

    ok, err = validate_public_spot_quote(
        quote,
        expected_instrument=instrument,
        decision_completed_at_utc=decision_completed_at_utc,
        evaluation_now_utc=evaluation_now_utc,
        clock_uncertainty_sec=clock_uncertainty_sec,
        seen_quote_ids=seen_quote_ids,
    )
    if not ok:
        return {"eligible": False, "status": "CANCELLED", "reason": err}

    if requested_qty <= Decimal("0"):
        return {"eligible": False, "status": "CANCELLED", "reason": "NONPOSITIVE_REQUESTED_QTY"}

    # Top-of-book displayed liquidity check (fail closed — never invent deeper order-book levels)
    if side == "BUY":
        if requested_qty > quote.ask_quantity:
            return {
                "eligible": False,
                "status": "CANCELLED",
                "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY",
                "top_of_book_limitation": "TOP_OF_BOOK_LIQUIDITY_LIMITATION",
            }
        ref_price = quote.ask_price
    elif side == "SELL":
        if requested_qty > quote.bid_quantity:
            return {
                "eligible": False,
                "status": "CANCELLED",
                "reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY",
                "top_of_book_limitation": "TOP_OF_BOOK_LIQUIDITY_LIMITATION",
            }
        if requested_qty > available_asset_qty:
            return {"eligible": False, "status": "CANCELLED", "reason": "INSUFFICIENT_ASSET_QUANTITY"}
        ref_price = quote.bid_price
    else:
        return {"eligible": False, "status": "CANCELLED", "reason": "INVALID_SIDE"}

    # Explicit spread vs additional modeled slippage separation (zero double counting)
    spread = quote.ask_price - quote.bid_price
    mid = (quote.ask_price + quote.bid_price) / Decimal("2")
    half_spread = spread / Decimal("2")
    slip_rate = cost.slippage_rate if include_additional_slippage else Decimal("0")

    if side == "BUY":
        fill_price = ref_price * (Decimal("1") + slip_rate)
        gross_notional = requested_qty * fill_price
        commission = gross_notional * cost.commission_rate
        total_cash_required = gross_notional + commission
        if total_cash_required > available_cash_usdt:
            return {"eligible": False, "status": "CANCELLED", "reason": "INSUFFICIENT_CASH"}
        cash_after = available_cash_usdt - total_cash_required
        asset_after = available_asset_qty + requested_qty
    else:
        fill_price = ref_price * (Decimal("1") - slip_rate)
        gross_notional = requested_qty * fill_price
        commission = gross_notional * cost.commission_rate
        cash_after = available_cash_usdt + gross_notional - commission
        asset_after = available_asset_qty - requested_qty

    additional_slippage_usdt = abs(fill_price - ref_price) * requested_qty

    return {
        "eligible": True,
        "status": "SYNTHETIC_FILLED",
        "instrument": instrument,
        "side": side,
        "requested_qty": str(requested_qty),
        "reference_price": str(ref_price),
        "fill_price": str(fill_price),
        "observed_bid": str(quote.bid_price),
        "observed_ask": str(quote.ask_price),
        "observed_spread": str(spread),
        "observed_half_spread": str(half_spread),
        "mid_price_reference_only": str(mid),
        "additional_modeled_slippage_bps": str(cost.slippage_bps if include_additional_slippage else Decimal("0")),
        "additional_slippage_usdt": str(additional_slippage_usdt),
        "commission_bps": str(cost.commission_bps),
        "commission_usdt": str(commission),
        "gross_notional_usdt": str(gross_notional),
        "cash_after_usdt": str(cash_after),
        "asset_qty_after": str(asset_after),
        "spread_and_slippage_separated": True,
        "quote_identity": quote.quote_identity,
    }


class PublicSpotQuoteAdapter:
    """Disabled-by-default public spot quote adapter with strict outbound request budgeting."""

    identity = QUOTE_ADAPTER_IDENTITY

    def __init__(
        self,
        *,
        enabled: bool = QUOTE_ADAPTER_ENABLED,
        network_enabled: bool = QUOTE_NETWORK_ENABLED,
        max_total_requests: int = MAX_TOTAL_OUTBOUND_REQUESTS,
        max_attempts_per_instrument: int = MAX_ATTEMPTS_PER_INSTRUMENT,
        timeout_sec: float = MAX_PER_REQUEST_TIMEOUT_SEC,
        http_fetcher: Optional[Callable[[str, float], Tuple[int, str]]] = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.network_enabled = bool(network_enabled)
        self.max_total_requests = min(int(max_total_requests), MAX_TOTAL_OUTBOUND_REQUESTS)
        self.max_attempts_per_instrument = min(int(max_attempts_per_instrument), MAX_ATTEMPTS_PER_INSTRUMENT)
        self.timeout_sec = min(float(timeout_sec), MAX_PER_REQUEST_TIMEOUT_SEC)
        self._http_fetcher = http_fetcher
        self.outbound_request_count = 0
        self.attempts_by_instrument: Dict[str, int] = {}

    def _default_fetch(self, url: str, timeout: float) -> Tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": "CBE-Public-Spot-Quote-Adapter/0.1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(8192).decode("utf-8")

    def fetch_top_of_book(self, instrument: str) -> PublicSpotQuote:
        if not self.enabled:
            raise QuoteAdapterAuthorizationError("QUOTE_ADAPTER_DISABLED_BY_DEFAULT")
        if not self.network_enabled and self._http_fetcher is None:
            raise QuoteAdapterAuthorizationError("QUOTE_NETWORK_ACCESS_UNAUTHORIZED")
        if instrument not in ALLOWED_QUOTE_INSTRUMENTS:
            raise QuoteValidationError(f"UNKNOWN_INSTRUMENT: {instrument}")

        prev_att = self.attempts_by_instrument.get(instrument, 0)
        if prev_att >= self.max_attempts_per_instrument:
            raise QuoteAdapterAuthorizationError(f"PER_INSTRUMENT_REQUEST_BUDGET_EXCEEDED:{instrument}")
        if self.outbound_request_count >= self.max_total_requests:
            raise QuoteAdapterAuthorizationError("TOTAL_OUTBOUND_REQUEST_BUDGET_EXCEEDED")

        qs = urllib.parse.urlencode({"symbol": instrument})
        url = f"{PUBLIC_BOOK_TICKER_ENDPOINT}?{qs}"

        self.outbound_request_count += 1
        self.attempts_by_instrument[instrument] = prev_att + 1

        req_start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t0 = time.monotonic()
        fetcher = self._http_fetcher or self._default_fetch

        try:
            http_status, raw_body = fetcher(url, self.timeout_sec)
            duration = round(time.monotonic() - t0, 6)
            rec_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except urllib.error.HTTPError as exc:
            duration = round(time.monotonic() - t0, 6)
            rec_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            reason = "HTTP_429_RATE_LIMITED" if exc.code == 429 else f"HTTP_ERROR_{exc.code}"
            return PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=hashlib.sha256(f"{instrument}:{req_start_utc}:{reason}".encode()).hexdigest()[:24],
                timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
                validation_status="FAILED",
                failure_reason=reason,
            )
        except TimeoutError:
            duration = round(time.monotonic() - t0, 6)
            rec_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=hashlib.sha256(f"{instrument}:{req_start_utc}:TIMEOUT".encode()).hexdigest()[:24],
                timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
                validation_status="FAILED",
                failure_reason="NETWORK_TIMEOUT",
            )
        except Exception as exc:
            duration = round(time.monotonic() - t0, 6)
            rec_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=hashlib.sha256(f"{instrument}:{req_start_utc}:ERR".encode()).hexdigest()[:24],
                timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
                validation_status="FAILED",
                failure_reason=f"FETCH_ERROR:{type(exc).__name__}",
            )

        if http_status == 429:
            return PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=hashlib.sha256(f"{instrument}:{req_start_utc}:429".encode()).hexdigest()[:24],
                timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
                validation_status="FAILED",
                failure_reason="HTTP_429_RATE_LIMITED",
            )

        try:
            payload = json.loads(raw_body)
            if not isinstance(payload, dict) or payload.get("symbol") != instrument:
                raise QuoteValidationError("MALFORMED_OR_MISMATCHED_SYMBOL_PAYLOAD")
            bid_p = _parse_strict_decimal(payload.get("bidPrice"), "bidPrice")
            bid_q = _parse_strict_decimal(payload.get("bidQty"), "bidQty")
            ask_p = _parse_strict_decimal(payload.get("askPrice"), "askPrice")
            ask_q = _parse_strict_decimal(payload.get("askQty"), "askQty")
            # Binance REST bookTicker does not provide an exchange event timestamp; represent truthfully as None
            ex_ts_raw = payload.get("time") or payload.get("E")
            ex_ts_iso = (
                datetime.fromtimestamp(int(ex_ts_raw) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if ex_ts_raw is not None
                else None
            )
            ts_quality = "EXCHANGE_EVENT_TIMESTAMP" if ex_ts_iso is not None else "LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS"
            qid = hashlib.sha256(f"{instrument}:{bid_p}:{ask_p}:{rec_utc}:{duration}".encode()).hexdigest()[:24]
            q = PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=bid_p,
                bid_quantity=bid_q,
                ask_price=ask_p,
                ask_quantity=ask_q,
                exchange_event_timestamp=ex_ts_iso,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=qid,
                timestamp_quality=ts_quality,
                validation_status="VALID",
                failure_reason=None,
            )
            ok, err = validate_public_spot_quote(q, expected_instrument=instrument)
            if not ok:
                return PublicSpotQuote(**{**asdict(q), "validation_status": "INVALID", "failure_reason": err})
            return q
        except Exception as exc:
            return PublicSpotQuote(
                instrument=instrument,
                venue=ALLOWED_VENUE,
                market_type=ALLOWED_MARKET_TYPE,
                bid_price=None,
                bid_quantity=None,
                ask_price=None,
                ask_quantity=None,
                exchange_event_timestamp=None,
                request_started_at_utc=req_start_utc,
                response_received_at_utc=rec_utc,
                monotonic_request_duration=duration,
                source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
                quote_identity=hashlib.sha256(f"{instrument}:{req_start_utc}:PARSE".encode()).hexdigest()[:24],
                timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
                validation_status="INVALID",
                failure_reason=f"MALFORMED_RESPONSE:{exc}",
            )
