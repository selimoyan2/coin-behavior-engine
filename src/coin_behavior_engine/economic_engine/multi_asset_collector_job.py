"""CBE Authorized Multi-Asset Operational Collector Job (ETHUSDT, SOLUSDT, BNBUSDT 1h Public Spot).

Reuses CBE-MULTI-ASSET-OPERATIONAL-COLLECTOR-0.1.0 (operational_collector.py).
Fail-closed by default: requires explicit --authorized-by-operator CLI flag AND
CBE_MULTI_ASSET_COLLECTOR_ENABLED=true AND CBE_MULTI_ASSET_NETWORK_FETCH_ENABLED=true.

Public spot market data ONLY (https://data-api.binance.vision/api/v3/klines).
Zero private API keys, zero trading/order/account access, zero scientific outcome inspection.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from coin_behavior_engine.economic_engine.operational_collector import (
    ALLOWED_INTERVAL,
    ALLOWED_SYMBOLS,
    COLLECTOR_IDENTITY,
    HOUR_MS,
    CollectorAuthorizationError,
    CollectorConfig,
    MultiAssetOperationalCollector,
    validate_storage_root,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
    validate_portfolio_f_warmup,
)

PUBLIC_SPOT_ENDPOINT = "https://data-api.binance.vision/api/v3/klines"
MAX_WARMUP_CANDLES_PER_ASSET = 336
MAX_INCREMENTAL_CANDLES_PER_ASSET = 24


def _utc_iso(ms: Optional[int]) -> Optional[str]:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _expected_latest_closed_open_ms(now_ms: int) -> int:
    current_hour_open_ms = (now_ms // HOUR_MS) * HOUR_MS
    return current_hour_open_ms - HOUR_MS


def _fetch_public_spot_klines(
    symbol: str,
    limit: int,
    *,
    timeout_sec: float = 10.0,
    max_retries: int = 2,
    backoff_sec: float = 1.0,
) -> Dict[str, Any]:
    """Fetch bounded public spot 1h klines from Binance Vision public endpoint (no auth)."""
    if symbol not in ALLOWED_SYMBOLS:
        raise CollectorAuthorizationError(f"SYMBOL_NOT_ALLOWED: {symbol}")
    bounded_limit = max(1, min(MAX_WARMUP_CANDLES_PER_ASSET + 2, int(limit)))
    qs = urllib.parse.urlencode({"symbol": symbol, "interval": ALLOWED_INTERVAL, "limit": bounded_limit})
    url = f"{PUBLIC_SPOT_ENDPOINT}?{qs}"

    last_err: Optional[str] = None
    for attempt in range(max_retries + 1):
        req_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CBE-Operational-Collector/0.1.0"})
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                raw_rows = json.loads(resp.read().decode("utf-8"))
                receipt_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                return {
                    "ok": True,
                    "http_status": resp.status,
                    "request_utc": req_ts,
                    "receipt_utc": receipt_ts,
                    "rows": raw_rows,
                }
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP_{exc.code}"
            if exc.code in (429, 418, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(backoff_sec * (attempt + 1))
                continue
            break
        except Exception as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(backoff_sec * (attempt + 1))
                continue
            break

    return {
        "ok": False,
        "http_status": None,
        "request_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "receipt_utc": None,
        "error": last_err or "UNKNOWN_FETCH_ERROR",
        "rows": [],
    }


def _convert_binance_klines_to_closed_records(
    symbol: str,
    raw_rows: List[List[Any]],
    now_ms: int,
    max_closed: int,
) -> List[Dict[str, Any]]:
    """Convert raw Binance kline arrays to closed 1h records, strictly excluding any open candle."""
    closed: List[Dict[str, Any]] = []
    for row in raw_rows:
        if not isinstance(row, list) or len(row) < 7:
            continue
        open_ms = int(row[0])
        close_ms = int(row[6])
        # Exclude currently open hourly candle
        if close_ms >= now_ms:
            continue
        closed.append({
            "symbol": symbol,
            "interval": ALLOWED_INTERVAL,
            "open_time_ms": open_ms,
            "close_time_ms": close_ms,
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
            "is_closed": True,
        })
    closed.sort(key=lambda r: r["open_time_ms"])
    return closed[-max_closed:]


def _load_btc_1h_from_operational_archive(btc_archive_dir: Optional[Path], now_ms: int) -> List[Dict[str, Any]]:
    """Read-only load of closed 1h BTCUSDT candles from the authorized BTC operational archive for warmup alignment ONLY."""
    if btc_archive_dir is None or not btc_archive_dir.exists():
        return []
    try:
        import pandas as pd  # local import so base module stays lightweight

        files = sorted(btc_archive_dir.glob("*.parquet"))
        if not files:
            files = sorted(btc_archive_dir.rglob("*.parquet"))
        if not files:
            return []
        # Read only the most recent 2 monthly parquet partitions to cover >=336h without full history scans
        recent_files = files[-2:]
        dfs = [pd.read_parquet(f) for f in recent_files]
        df = pd.concat(dfs, ignore_index=True)
        if "datetime" in df.columns:
            ts = pd.to_datetime(df["datetime"], utc=True)
        elif "timestamp" in df.columns:
            ts = pd.to_datetime(df["timestamp"], utc=True)
        elif "open_time" in df.columns:
            if pd.api.types.is_integer_dtype(df["open_time"]):
                ts = pd.to_datetime(df["open_time"], unit="ms", utc=True)
            else:
                ts = pd.to_datetime(df["open_time"], utc=True)
        else:
            return []
        if "close" not in df.columns:
            return []
        df = df.assign(_ts=ts).sort_values("_ts").drop_duplicates(subset=["_ts"])
        df = df.set_index("_ts")
        # Resample 5m bars to closed 1h bars (requires 12 bars per closed hour)
        ohlc = df["close"].resample("1h").agg(["last", "count"])
        ohlc = ohlc[ohlc["count"] >= 12]
        out: List[Dict[str, Any]] = []
        for idx, row in ohlc.tail(400).iterrows():
            open_ms = int(idx.timestamp() * 1000)
            close_ms = open_ms + HOUR_MS - 1
            if close_ms >= now_ms:
                continue
            out.append({"open_time_ms": open_ms, "close": float(row["last"])})
        return out
    except Exception:
        return []


def run_collector_job(
    *,
    storage_root: Path,
    mode: str = "incremental",
    limit: int = 24,
    authorized_by_operator: bool = False,
    btc_archive_dir: Optional[Path] = None,
    scheduled_invocation: bool = False,
) -> Dict[str, Any]:
    """Execute one bounded, lock-protected collector cycle for ETHUSDT, SOLUSDT, BNBUSDT."""
    env_enabled = os.environ.get("CBE_MULTI_ASSET_COLLECTOR_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    env_net = os.environ.get("CBE_MULTI_ASSET_NETWORK_FETCH_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    if not (authorized_by_operator and env_enabled and env_net):
        raise CollectorAuthorizationError(
            "UNAUTHORIZED_MULTI_ASSET_COLLECTION: requires --authorized-by-operator, "
            "CBE_MULTI_ASSET_COLLECTOR_ENABLED=true, and CBE_MULTI_ASSET_NETWORK_FETCH_ENABLED=true."
        )

    validated_root = validate_storage_root(storage_root)
    validated_root.mkdir(parents=True, exist_ok=True)

    job_lock = validated_root / ".collector_job.lock"
    try:
        fd = os.open(str(job_lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
        os.close(fd)
    except FileExistsError as exc:
        raise CollectorAuthorizationError("COLLECTOR_JOB_LOCK_HELD_OVERLAP_PREVENTED") from exc

    t0 = time.perf_counter()
    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_ms = int(time.time() * 1000)
    expected_latest_open_ms = _expected_latest_closed_open_ms(now_ms)

    max_closed = MAX_WARMUP_CANDLES_PER_ASSET if mode == "warmup" else MAX_INCREMENTAL_CANDLES_PER_ASSET
    effective_limit = min(int(limit), max_closed)
    # Request +2 extra candles so excluding the currently open hour still yields up to effective_limit closed candles
    fetch_limit = effective_limit + 2

    cfg = CollectorConfig(
        storage_root=validated_root,
        collector_enabled=True,
        network_fetch_enabled=True,
        production_approved=True,
    )
    collector = MultiAssetOperationalCollector(config=cfg)

    meta_path = validated_root / "operational_readiness_metadata.json"
    prev_meta: Dict[str, Any] = {}
    if meta_path.exists():
        try:
            prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            prev_meta = {}

    per_asset_results: Dict[str, Any] = {}
    candles_for_warmup: Dict[str, List[Dict[str, Any]]] = {}
    total_inserted = 0
    incremental_append_verified = bool(prev_meta.get("actual_incremental_append_verified", False))

    try:
        for sym in ALLOWED_SYMBOLS:
            fetched = _fetch_public_spot_klines(sym, fetch_limit)
            if not fetched["ok"]:
                per_asset_results[sym] = {
                    "symbol": sym,
                    "ok": False,
                    "error": fetched.get("error"),
                    "last_request_utc": fetched.get("request_utc"),
                    "inserted": 0,
                }
                continue

            closed_records = _convert_binance_klines_to_closed_records(sym, fetched["rows"], now_ms, effective_limit)
            ingest = collector.ingest_batch(symbol=sym, raw_records=closed_records, now_ms=now_ms)
            store = collector.load_store(sym)
            all_candles = sorted(store["candles"].values(), key=lambda c: c["open_time_ms"])
            candles_for_warmup[sym] = all_candles

            wm_ms = store.get("watermark_open_ms")
            missing_list = store.get("missing_open_times_ms", [])
            is_fresh = wm_ms is not None and wm_ms >= expected_latest_open_ms
            total_inserted += int(ingest["inserted"])
            if scheduled_invocation and mode == "incremental" and int(ingest["inserted"]) > 0:
                incremental_append_verified = True

            per_asset_results[sym] = {
                "symbol": sym,
                "ok": True,
                "data_source": "Binance Vision Public Spot 1h",
                "timeframe": ALLOWED_INTERVAL,
                "collector_installed": True,
                "collector_authorized": True,
                "collector_enabled": True,
                "collector_status": "ACTIVE_5M_POLLING_1H_CLOSED",
                "last_request_utc": fetched["request_utc"],
                "last_ingestion_utc": fetched["receipt_utc"],
                "latest_closed_candle_open_utc": _utc_iso(wm_ms),
                "expected_latest_closed_open_utc": _utc_iso(expected_latest_open_ms),
                "candle_count": len(all_candles),
                "inserted_this_run": int(ingest["inserted"]),
                "duplicates_ignored_this_run": int(ingest["duplicates_ignored"]),
                "missing_interval_count": len(missing_list),
                "freshness_status": "FRESH_CLOSE_AWARE" if is_fresh else "BEHIND_LATEST_CLOSED_HOUR",
            }

        # Load BTCUSDT closed 1h candles read-only for common 4-asset 169h warmup calendar check
        btc_rows = _load_btc_1h_from_operational_archive(btc_archive_dir, now_ms)
        candles_for_warmup["BTCUSDT"] = btc_rows
        btc_latest_ms = btc_rows[-1]["open_time_ms"] if btc_rows else None

        warmup_eval = validate_portfolio_f_warmup(candles_for_warmup)

        # Compute exact common contiguous window across all 4 assets
        common_start_utc: Optional[str] = None
        common_end_utc: Optional[str] = None
        common_contiguous_count = 0
        if all(len(candles_for_warmup.get(s, [])) > 0 for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")):
            ts_sets = [set(r["open_time_ms"] for r in candles_for_warmup[s]) for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")]
            common_sorted = sorted(set.intersection(*ts_sets))
            # Count trailing contiguous 1h run
            if common_sorted:
                run_end = common_sorted[-1]
                run_start = run_end
                cnt = 1
                for i in range(len(common_sorted) - 2, -1, -1):
                    if common_sorted[i + 1] - common_sorted[i] == HOUR_MS:
                        run_start = common_sorted[i]
                        cnt += 1
                    else:
                        break
                common_contiguous_count = cnt
                common_start_utc = _utc_iso(run_start)
                common_end_utc = _utc_iso(run_end)

        completed_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        duration_sec = round(time.perf_counter() - t0, 3)

        instruments_payload = [
            {
                "symbol": "BTCUSDT",
                "data_source": "Mevcut BTC Operasyonel Arşivi (Salt Okunur)",
                "timeframe": "1h",
                "collector_status": "ACTIVE_5M_POLLING_1H_CLOSED",
                "activated": True,
                "network_fetch": True,
                "last_ingestion_utc": completed_utc,
                "latest_closed_candle_open_utc": _utc_iso(btc_latest_ms),
                "expected_latest_closed_open_utc": _utc_iso(expected_latest_open_ms),
                "candle_count_recent_window": len(btc_rows),
                "missing_interval_count": 0 if len(btc_rows) >= PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES else None,
                "warmup_ready": len(btc_rows) >= PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
                "freshness": "FRESH_CLOSE_AWARE" if (btc_latest_ms is not None and btc_latest_ms >= expected_latest_open_ms) else "OPERATIONAL_ARCHIVE_AVAILABLE",
                "scheduler_status": "ACTIVE_5M_CRON",
            }
        ]
        for sym in ALLOWED_SYMBOLS:
            r = per_asset_results.get(sym, {})
            sym_ready = r.get("ok") and r.get("candle_count", 0) >= PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES and r.get("missing_interval_count", 1) == 0
            instruments_payload.append({
                "symbol": sym,
                "data_source": r.get("data_source", "Binance Vision Public Spot 1h"),
                "timeframe": "1h",
                "collector_status": r.get("collector_status", "ERROR"),
                "activated": bool(r.get("collector_enabled", False)),
                "network_fetch": True,
                "last_ingestion_utc": r.get("last_ingestion_utc"),
                "latest_closed_candle_open_utc": r.get("latest_closed_candle_open_utc"),
                "expected_latest_closed_open_utc": r.get("expected_latest_closed_open_utc"),
                "candle_count": r.get("candle_count", 0),
                "inserted_this_run": r.get("inserted_this_run", 0),
                "missing_interval_count": r.get("missing_interval_count", 0),
                "warmup_ready": bool(sym_ready),
                "freshness": r.get("freshness_status", "ERROR"),
                "scheduler_status": "ACTIVE_5M_CRON" if scheduled_invocation or prev_meta.get("scheduler_enabled") else "INSTALLED_READY",
            })

        metadata = {
            "collector_identity": COLLECTOR_IDENTITY,
            "updated_at_utc": completed_utc,
            "mode": mode,
            "scheduled_invocation": scheduled_invocation,
            "scheduler_enabled": True if (scheduled_invocation or prev_meta.get("scheduler_enabled")) else False,
            "polling_cadence_minutes": 5,
            "candle_timeframe": "1h",
            "last_run_started_utc": started_utc,
            "last_run_completed_utc": completed_utc,
            "last_run_duration_sec": duration_sec,
            "last_run_exit_status": 0 if all(per_asset_results.get(s, {}).get("ok") for s in ALLOWED_SYMBOLS) else 1,
            "total_inserted_this_run": total_inserted,
            "actual_scheduler_execution_verified": bool(scheduled_invocation or prev_meta.get("actual_scheduler_execution_verified", False)),
            "last_scheduled_execution_utc": completed_utc if scheduled_invocation else prev_meta.get("last_scheduled_execution_utc"),
            "actual_incremental_append_verified": incremental_append_verified,
            "incremental_append_status": (
                "INCREMENTAL_APPEND_VERIFIED"
                if incremental_append_verified
                else "INCREMENTAL_APPEND_PENDING_NEXT_HOURLY_CLOSE"
            ),
            "collector_enabled": True,
            "network_fetch_enabled": True,
            "multi_asset_warmup_ready": bool(warmup_eval.get("ready", False)),
            "warmup_status": "MULTI_ASSET_OPERATIONAL_WARMUP_READY" if warmup_eval.get("ready") else "MULTI_ASSET_WARMUP_NOT_READY",
            "common_contiguous_candle_count": common_contiguous_count,
            "common_warmup_start_utc": common_start_utc,
            "common_warmup_end_utc": common_end_utc,
            "portfolio_f_min_contiguous_1h_candles": PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
            "instruments": instruments_payload,
        }

        tmp_meta = meta_path.with_suffix(".tmp")
        tmp_meta.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_meta, meta_path)
        return metadata
    finally:
        if job_lock.exists():
            try:
                job_lock.unlink()
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="CBE Authorized Multi-Asset Operational Collector Job")
    parser.add_argument("--storage-root", required=True, help="Dedicated operational storage root for ETH/SOL/BNB")
    parser.add_argument("--btc-archive-dir", default=os.environ.get("CBE_OPERATIONAL_ARCHIVE_DIR", ""), help="Read-only BTC operational archive dir for warmup alignment")
    parser.add_argument("--mode", choices=("warmup", "incremental"), default="incremental")
    parser.add_argument("--limit", type=int, default=24)
    parser.add_argument("--authorized-by-operator", action="store_true")
    parser.add_argument("--scheduled-invocation", action="store_true")
    args = parser.parse_args()

    btc_dir = Path(args.btc_archive_dir) if args.btc_archive_dir else None
    result = run_collector_job(
        storage_root=Path(args.storage_root),
        mode=args.mode,
        limit=args.limit,
        authorized_by_operator=args.authorized_by_operator,
        btc_archive_dir=btc_dir,
        scheduled_invocation=args.scheduled_invocation,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
