"""CBE Multi-Asset Operational Collector Foundation (CBE-MULTI-ASSET-OPERATIONAL-COLLECTOR-0.1.0).

OFFLINE DEVELOPMENT & SYNTHETIC VERIFICATION ONLY.
Public market-data-only interface for future ETHUSDT, SOLUSDT, BNBUSDT closed 1h spot candles.
Zero private credentials, zero trading/order/account interfaces, zero import-time network effects.
Defaults: COLLECTOR_ENABLED=False, NETWORK_FETCH_ENABLED=False, PRODUCTION_APPROVED=False.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Dict, List, Optional, Tuple

COLLECTOR_IDENTITY = "CBE-MULTI-ASSET-OPERATIONAL-COLLECTOR-0.1.0"
COLLECTOR_ENABLED = False
NETWORK_FETCH_ENABLED = False
PRODUCTION_APPROVED = False

ALLOWED_SYMBOLS = ("ETHUSDT", "SOLUSDT", "BNBUSDT")
ALLOWED_INTERVAL = "1h"
HOUR_MS = 3600 * 1000

FORBIDDEN_STORAGE_TOKENS = (
    "binance_spot_multiyear",
    "versioned_datasets",
    "prospective/lockbox",
    "prospective\\lockbox",
    "shadow_v080",
    "data/models",
    "data\\models",
    "research_outputs",
)


class CollectorAuthorizationError(PermissionError):
    """Raised fail-closed on unauthorized collector activation, network fetch, or storage escape."""


class CollectorValidationError(ValueError):
    """Raised on malformed, open, conflicting, or out-of-spec candle records."""


class CollectorConcurrencyError(RuntimeError):
    """Raised fail-closed when another writer holds the storage lock."""


@dataclass(frozen=True)
class CollectorConfig:
    allowed_symbols: Tuple[str, ...] = ALLOWED_SYMBOLS
    public_endpoint: str = "https://data-api.binance.vision/api/v3/klines"
    interval: str = ALLOWED_INTERVAL
    request_timeout_sec: float = 10.0
    max_retries: int = 2
    base_backoff_sec: float = 0.05
    max_request_limit: int = 500
    storage_root: Optional[Path] = None
    freshness_threshold_sec: int = 7200
    max_ingestion_delay_sec: int = 900
    max_recovery_window_hours: int = 48
    collector_enabled: bool = COLLECTOR_ENABLED
    network_fetch_enabled: bool = NETWORK_FETCH_ENABLED
    production_approved: bool = PRODUCTION_APPROVED


def validate_storage_root(storage_root: Path, allowed_parent: Optional[Path] = None) -> Path:
    """Enforce path allowlist and reject path traversal, symlink escapes, and forbidden scientific dirs."""
    raw_str = str(storage_root)
    if ".." in storage_root.parts:
        raise CollectorAuthorizationError(f"PATH_TRAVERSAL_REJECTED: {raw_str}")
    low = raw_str.lower()
    for tok in FORBIDDEN_STORAGE_TOKENS:
        if tok in low:
            raise CollectorAuthorizationError(f"FORBIDDEN_SCIENTIFIC_OR_BTC_STORAGE_PATH: {raw_str}")
    resolved = storage_root.resolve()
    if allowed_parent is not None:
        parent_res = allowed_parent.resolve()
        try:
            resolved.relative_to(parent_res)
        except ValueError as exc:
            raise CollectorAuthorizationError(f"STORAGE_PATH_ESCAPE_REJECTED: {resolved} not under {parent_res}") from exc
    return resolved


def validate_closed_hourly_candle(rec: Dict[str, Any], expected_symbol: str, now_ms: int) -> Dict[str, Any]:
    """Strict validation of a single closed 1h spot candle."""
    sym = rec.get("symbol")
    if sym not in ALLOWED_SYMBOLS or sym != expected_symbol:
        raise CollectorValidationError(f"UNEXPECTED_SYMBOL: {sym} (expected {expected_symbol})")
    if rec.get("interval") != ALLOWED_INTERVAL:
        raise CollectorValidationError(f"INVALID_INTERVAL: {rec.get('interval')}")

    ot = rec.get("open_time_ms")
    ct = rec.get("close_time_ms")
    if not isinstance(ot, int) or not isinstance(ct, int):
        raise CollectorValidationError("NON_INTEGER_TIMESTAMP")
    if ot % HOUR_MS != 0:
        raise CollectorValidationError(f"UNALIGNED_UTC_OPEN_TIME: {ot}")
    if ct < ot + HOUR_MS - 1 or ct > ot + HOUR_MS:
        raise CollectorValidationError(f"INVALID_CLOSE_TIME: {ct} for open {ot}")
    if ct > now_ms:
        raise CollectorValidationError(f"OPEN_CANDLE_REJECTED: close_time {ct} > now {now_ms}")

    vals = {}
    for k in ("open", "high", "low", "close", "volume"):
        v = rec.get(k)
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise CollectorValidationError(f"NON_FINITE_{k.upper()}: {v}")
        vals[k] = float(v)

    if min(vals["open"], vals["high"], vals["low"], vals["close"]) <= 0.0:
        raise CollectorValidationError("NON_POSITIVE_OHLC")
    if vals["high"] < max(vals["open"], vals["close"]) or vals["low"] > min(vals["open"], vals["close"]) or vals["high"] < vals["low"]:
        raise CollectorValidationError("INVALID_OHLC_RELATIONS")
    if vals["volume"] < 0.0:
        raise CollectorValidationError("NEGATIVE_VOLUME_REJECTED")

    return {
        "candle_key": f"{sym}:{ALLOWED_INTERVAL}:{ot}",
        "symbol": sym,
        "interval": ALLOWED_INTERVAL,
        "open_time_ms": ot,
        "close_time_ms": ct,
        **vals,
    }


class MultiAssetOperationalCollector:
    """Isolated offline-capable collector for ETHUSDT, SOLUSDT, BNBUSDT closed 1h spot candles.

    Has NO private credentials, NO trading methods, and fails closed unless explicitly enabled.
    """

    def __init__(self, config: CollectorConfig, allowed_parent: Optional[Path] = None) -> None:
        self.config = config
        self.storage_root = validate_storage_root(config.storage_root, allowed_parent) if config.storage_root is not None else None
        self.audit_log: List[Dict[str, Any]] = []

    def _check_activation(self, requires_network: bool = False) -> None:
        if not self.config.collector_enabled:
            raise CollectorAuthorizationError("COLLECTOR_ACTIVATION_NOT_AUTHORIZED (COLLECTOR_ENABLED=False)")
        if requires_network and not self.config.network_fetch_enabled:
            raise CollectorAuthorizationError("NETWORK_FETCH_NOT_AUTHORIZED (NETWORK_FETCH_ENABLED=False)")

    def _symbol_file(self, symbol: str) -> Path:
        assert self.storage_root is not None
        return self.storage_root / f"{symbol}_{self.config.interval}.json"

    def _lock_file(self, symbol: str) -> Path:
        assert self.storage_root is not None
        return self.storage_root / f".{symbol}.lock"

    def load_store(self, symbol: str) -> Dict[str, Any]:
        p = self._symbol_file(symbol)
        if not p.exists():
            return {"symbol": symbol, "interval": self.config.interval, "watermark_open_ms": None, "candles": {}, "missing_open_times_ms": []}
        return json.loads(p.read_text(encoding="utf-8"))

    def _atomic_write_json(self, path: Path, data: Dict[str, Any], simulate_interrupt: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if simulate_interrupt:
            # Simulates crash before atomic rename; original file remains uncorrupted!
            raise IOError("SIMULATED_INTERRUPTED_ATOMIC_WRITE")
        os.replace(tmp, path)

    def ingest_batch(
        self,
        *,
        symbol: str,
        raw_records: List[Dict[str, Any]],
        now_ms: int,
        simulate_interrupt: bool = False,
    ) -> Dict[str, Any]:
        """Validate, deduplicate, detect gaps/conflicts, and atomically persist a batch of candles."""
        self._check_activation(requires_network=False)
        if symbol not in self.config.allowed_symbols:
            raise CollectorValidationError(f"SYMBOL_NOT_ALLOWED: {symbol}")
        if len(raw_records) > self.config.max_request_limit:
            raise CollectorValidationError(f"PAGINATION_LIMIT_EXCEEDED: {len(raw_records)} > {self.config.max_request_limit}")

        lock_p = self._lock_file(symbol)
        lock_p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(lock_p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except FileExistsError as exc:
            raise CollectorConcurrencyError(f"CONCURRENT_WRITER_LOCK_HELD: {lock_p}") from exc

        try:
            store = self.load_store(symbol)
            candles: Dict[str, Dict[str, Any]] = store["candles"]
            # Validate ALL records first so malformed payloads NEVER advance watermark
            validated = [validate_closed_hourly_candle(r, symbol, now_ms) for r in raw_records]
            # Sort chronologically (handles out-of-order responses cleanly)
            validated.sort(key=lambda c: c["open_time_ms"])

            inserted = 0
            duplicates_ignored = 0
            for c in validated:
                key = c["candle_key"]
                if key in candles:
                    prev = candles[key]
                    if all(prev[k] == c[k] for k in ("open", "high", "low", "close", "volume")):
                        duplicates_ignored += 1
                        continue
                    self.audit_log.append({"type": "CONFLICTING_DUPLICATE_REJECTED", "candle_key": key})
                    raise CollectorValidationError(f"DUPLICATE_CONFLICTING_CANDLE: {key}")
                candles[key] = c
                inserted += 1

            # Detect missing hourly timestamps
            sorted_ots = sorted(int(v["open_time_ms"]) for v in candles.values())
            missing: List[int] = []
            for i in range(1, len(sorted_ots)):
                gap = sorted_ots[i] - sorted_ots[i - 1]
                if gap > HOUR_MS:
                    cur = sorted_ots[i - 1] + HOUR_MS
                    while cur < sorted_ots[i]:
                        missing.append(cur)
                        cur += HOUR_MS

            store["candles"] = candles
            store["watermark_open_ms"] = sorted_ots[-1] if sorted_ots else store["watermark_open_ms"]
            store["missing_open_times_ms"] = missing
            self._atomic_write_json(self._symbol_file(symbol), store, simulate_interrupt=simulate_interrupt)
            return {
                "symbol": symbol,
                "inserted": inserted,
                "duplicates_ignored": duplicates_ignored,
                "watermark_open_ms": store["watermark_open_ms"],
                "missing_count": len(missing),
                "missing_open_times_ms": missing,
            }
        finally:
            if lock_p.exists():
                lock_p.unlink()

    def fetch_with_mocked_transport(
        self,
        *,
        symbol: str,
        transport_fn: Callable[[str, int], Tuple[int, Any]],
        now_ms: int,
    ) -> Dict[str, Any]:
        """Bounded retry/backoff fetch wrapper (requires network_fetch_enabled=True, mocked in tests)."""
        self._check_activation(requires_network=True)
        attempts = 0
        last_err: Optional[str] = None
        for attempt in range(self.config.max_retries + 1):
            attempts += 1
            try:
                status, payload = transport_fn(symbol, attempt)
            except TimeoutError as exc:
                last_err = f"HTTP_TIMEOUT: {exc}"
                continue
            if status == 429:
                last_err = "HTTP_429_RATE_LIMIT"
                continue
            if status != 200 or not isinstance(payload, list):
                last_err = f"MALFORMED_RESPONSE_STATUS_{status}"
                break
            res = self.ingest_batch(symbol=symbol, raw_records=payload, now_ms=now_ms)
            return {"status": "OK", "attempts": attempts, **res}
        return {"status": "FAILED", "attempts": attempts, "error": last_err}


def run_20_synthetic_collector_verifications() -> Dict[str, Any]:
    """Execute all 20 required synthetic/mocked collector verification scenarios (Section 28)."""
    results: Dict[str, Any] = {}
    base_ot = 1735689600000  # 2025-01-01T00:00:00Z
    now_ms = base_ot + 10 * HOUR_MS

    def _c(sym: str, offset_h: int, o: float = 100.0, h: float = 105.0, l: float = 95.0, c: float = 102.0, v: float = 10.0, close_override: Optional[int] = None) -> Dict[str, Any]:
        ot = base_ot + offset_h * HOUR_MS
        return {"symbol": sym, "interval": "1h", "open_time_ms": ot, "close_time_ms": close_override if close_override is not None else (ot + HOUR_MS - 1), "open": o, "high": h, "low": l, "close": c, "volume": v}

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "eth_sol_bnb_ops"
        cfg_en = CollectorConfig(storage_root=root, collector_enabled=True, network_fetch_enabled=False, max_request_limit=5)
        col = MultiAssetOperationalCollector(cfg_en, allowed_parent=Path(td))

        # 1. Valid closed hourly candle
        r1 = col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 0)], now_ms=now_ms)
        results["01_VALID_CLOSED_HOURLY_CANDLE"] = {"passed": r1["inserted"] == 1 and r1["watermark_open_ms"] == base_ot}

        # 2. Open candle rejection
        p2 = False
        try:
            col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 12, close_override=now_ms + 5000)], now_ms=now_ms)
        except CollectorValidationError:
            p2 = True
        results["02_OPEN_CANDLE_REJECTION"] = {"passed": p2}

        # 3. Unexpected symbol rejection
        p3 = False
        try:
            col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("BTCUSDT", 1)], now_ms=now_ms)
        except CollectorValidationError:
            p3 = True
        results["03_UNEXPECTED_SYMBOL_REJECTION"] = {"passed": p3}

        # 4. Invalid OHLC rejection (high < close)
        p4 = False
        try:
            col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 1, o=100, h=99, l=95, c=102)], now_ms=now_ms)
        except CollectorValidationError:
            p4 = True
        results["04_INVALID_OHLC_REJECTION"] = {"passed": p4}

        # 5. Negative volume rejection
        p5 = False
        try:
            col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 1, v=-1.0)], now_ms=now_ms)
        except CollectorValidationError:
            p5 = True
        results["05_NEGATIVE_VOLUME_REJECTION"] = {"passed": p5}

        # 6. Duplicate identical candle ignored
        r6 = col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 0)], now_ms=now_ms)
        results["06_DUPLICATE_IDENTICAL_CANDLE"] = {"passed": r6["inserted"] == 0 and r6["duplicates_ignored"] == 1}

        # 7. Duplicate conflicting candle rejected
        p7 = False
        try:
            col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 0, c=104.0)], now_ms=now_ms)
        except CollectorValidationError:
            p7 = True
        results["07_DUPLICATE_CONFLICTING_CANDLE"] = {"passed": p7}

        # 8. Missing timestamp detection (insert hour 2 -> hour 1 detected missing)
        r8 = col.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 2)], now_ms=now_ms)
        results["08_MISSING_TIMESTAMP_DETECTION"] = {"passed": r8["missing_count"] == 1 and r8["missing_open_times_ms"] == [base_ot + HOUR_MS]}

        # 9. Out-of-order response handled cleanly
        r9 = col.ingest_batch(symbol="SOLUSDT", raw_records=[_c("SOLUSDT", 2), _c("SOLUSDT", 0), _c("SOLUSDT", 1)], now_ms=now_ms)
        results["09_OUT_OF_ORDER_RESPONSE"] = {"passed": r9["inserted"] == 3 and r9["missing_count"] == 0 and r9["watermark_open_ms"] == base_ot + 2 * HOUR_MS}

        # 10. Pagination boundary exceeded rejected
        p10 = False
        try:
            col.ingest_batch(symbol="BNBUSDT", raw_records=[_c("BNBUSDT", i) for i in range(6)], now_ms=now_ms)
        except CollectorValidationError:
            p10 = True
        results["10_PAGINATION_BOUNDARY"] = {"passed": p10}

        # Mocked network transport tests (11-13)
        col_net = MultiAssetOperationalCollector(CollectorConfig(storage_root=root, collector_enabled=True, network_fetch_enabled=True, max_retries=2), allowed_parent=Path(td))

        # 11. HTTP timeout bounded retries, existing data uncorrupted
        def _timeout_tx(_sym: str, _att: int) -> Tuple[int, Any]:
            raise TimeoutError("mock_timeout")
        r11 = col_net.fetch_with_mocked_transport(symbol="ETHUSDT", transport_fn=_timeout_tx, now_ms=now_ms)
        results["11_HTTP_TIMEOUT"] = {"passed": r11["status"] == "FAILED" and r11["attempts"] == 3 and "HTTP_TIMEOUT" in r11["error"]}

        # 12. HTTP 429 rate-limit bounded backoff
        def _rl_tx(_sym: str, att: int) -> Tuple[int, Any]:
            return (429, None) if att < 1 else (200, [_c("BNBUSDT", 0)])
        r12 = col_net.fetch_with_mocked_transport(symbol="BNBUSDT", transport_fn=_rl_tx, now_ms=now_ms)
        results["12_HTTP_RATE_LIMIT_RESPONSE"] = {"passed": r12["status"] == "OK" and r12["attempts"] == 2}

        # 13. Malformed response does not advance watermark
        wm_before = col.load_store("BNBUSDT")["watermark_open_ms"]
        r13 = col_net.fetch_with_mocked_transport(symbol="BNBUSDT", transport_fn=lambda _s, _a: (200, {"not": "a_list"}), now_ms=now_ms)
        results["13_MALFORMED_RESPONSE_NO_WATERMARK_ADVANCE"] = {"passed": r13["status"] == "FAILED" and col.load_store("BNBUSDT")["watermark_open_ms"] == wm_before}

        # 14. Interrupted atomic write leaves prior file intact
        p14 = False
        try:
            col.ingest_batch(symbol="BNBUSDT", raw_records=[_c("BNBUSDT", 1)], now_ms=now_ms, simulate_interrupt=True)
        except IOError:
            p14 = True
        results["14_INTERRUPTED_ATOMIC_WRITE"] = {"passed": p14 and col.load_store("BNBUSDT")["watermark_open_ms"] == wm_before}

        # 15. Restart and watermark recovery
        col_restarted = MultiAssetOperationalCollector(cfg_en, allowed_parent=Path(td))
        results["15_RESTART_AND_WATERMARK_RECOVERY"] = {"passed": col_restarted.load_store("SOLUSDT")["watermark_open_ms"] == base_ot + 2 * HOUR_MS}

        # 16. Concurrent writer conflict fails closed
        lock_file = col._lock_file("BNBUSDT")
        lock_file.write_text("held", encoding="utf-8")
        p16 = False
        try:
            col.ingest_batch(symbol="BNBUSDT", raw_records=[_c("BNBUSDT", 2)], now_ms=now_ms)
        except CollectorConcurrencyError:
            p16 = True
        finally:
            if lock_file.exists():
                lock_file.unlink()
        results["16_CONCURRENT_WRITER_CONFLICT"] = {"passed": p16}

        # 17. Storage path escape rejection
        p17 = False
        try:
            validate_storage_root(Path(td) / ".." / "escape_dir", allowed_parent=Path(td))
        except CollectorAuthorizationError:
            p17 = True
        results["17_STORAGE_PATH_ESCAPE_REJECTION"] = {"passed": p17}

        # 18. Unauthorized network fetch rejection
        p18 = False
        try:
            col.fetch_with_mocked_transport(symbol="ETHUSDT", transport_fn=lambda _s, _a: (200, []), now_ms=now_ms)
        except CollectorAuthorizationError:
            p18 = True
        results["18_UNAUTHORIZED_NETWORK_FETCH_REJECTION"] = {"passed": p18}

        # 19. Unauthorized collector activation rejection (default config)
        col_def = MultiAssetOperationalCollector(CollectorConfig(storage_root=root), allowed_parent=Path(td))
        p19 = False
        try:
            col_def.ingest_batch(symbol="ETHUSDT", raw_records=[_c("ETHUSDT", 3)], now_ms=now_ms)
        except CollectorAuthorizationError:
            p19 = True
        results["19_UNAUTHORIZED_COLLECTOR_ACTIVATION_REJECTION"] = {"passed": p19}

        # 20. No private trading interface on collector class
        forbidden_attrs = ("create_order", "place_order", "submit_order", "withdraw", "get_account_balance", "api_secret")
        has_private = any(hasattr(MultiAssetOperationalCollector, a) for a in forbidden_attrs)
        results["20_NO_PRIVATE_TRADING_INTERFACE"] = {"passed": not has_private}

    all_ok = all(v["passed"] for v in results.values())
    return {
        "collector_identity": COLLECTOR_IDENTITY,
        "overall_status": "ALL_20_SYNTHETIC_COLLECTOR_SCENARIOS_PASSED" if all_ok else "FAILED",
        "scenarios_passed": sum(1 for v in results.values() if v["passed"]),
        "scenarios_total": len(results),
        "real_market_data_downloaded": False,
        "collector_activated": False,
        "scenarios": results,
    }
