"""Sprint 39.1 Lightweight Independent Market-Data Refresh Service.

Reuses `sprint39_market_data_recovery.py` primitives to maintain an incrementally
refreshed BTCUSDT Spot market archive (`5m`, `15m`, `1h`, `4h`, `1d`) strictly
isolated from:
  A. Original frozen research dataset (`data/binance_spot_multiyear/`)
  B. Accepted immutable Sprint 39 snapshot (`cbe_btcusdt_spot_v2026_12_s39`)
  C. Frozen ProspectiveWorker, prospective lockbox, and canonical model CBE-0.7.0

Strictly market-data-only:
  - Public Binance Spot klines API only (zero trading credentials).
  - Single active execution lock with safe stale-lock recovery.
  - Per-timeframe closed-candle validation (open, close, provider, ingestion UTC).
  - Atomic manifest publication; preserves last verified manifest on provider failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from coin_behavior_engine.research.historical.sprint39_market_data_recovery import (
    BinanceSpotPublicClient,
    EXCHANGE,
    MARKET_TYPE,
    QUOTE_CURRENCY,
    SUPPORTED_INTERVALS,
    SYMBOL,
    atomic_write_parquet,
    iso_from_ms,
    klines_to_dataframe,
    sha256_file,
    validate_ohlcv_dataframe,
)

DEFAULT_REFRESH_CADENCE_MINUTES = 60
DEFAULT_LOCK_STALE_SECONDS = 1800
DEFAULT_ARCHIVE_ID = "cbe_btcusdt_spot_refreshed_archive"


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class RefreshExecutionLock:
    """Single-execution file lock with safe stale-lock detection and recovery."""

    def __init__(self, lock_path: Path, stale_after_seconds: int = DEFAULT_LOCK_STALE_SECONDS):
        self.lock_path = lock_path
        self.stale_after_seconds = stale_after_seconds
        self.acquired = False
        self.recovered_stale_lock = False

    @staticmethod
    def _is_pid_alive(pid: Any) -> bool:
        if not isinstance(pid, int) or pid <= 0:
            return False
        if pid == os.getpid():
            return True
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        now_epoch = time.time()

        # Check for existing lock and recover ONLY if stale AND owning PID is not alive on this host
        if self.lock_path.exists():
            try:
                meta = json.loads(self.lock_path.read_text(encoding="utf-8"))
                lock_epoch = float(meta.get("acquired_epoch", 0.0))
                lock_pid = meta.get("pid")
                lock_host = meta.get("hostname")
                age = now_epoch - lock_epoch
                if lock_host == socket.gethostname() and self._is_pid_alive(lock_pid):
                    # Active long-running process on same host must never lose its lock merely due to TTL
                    return False
                if age > self.stale_after_seconds:
                    self.lock_path.unlink(missing_ok=True)
                    self.recovered_stale_lock = True
                else:
                    return False
            except Exception:
                # Corrupt lock file older than stale threshold can be safely recovered
                try:
                    mtime_age = now_epoch - self.lock_path.stat().st_mtime
                except FileNotFoundError:
                    mtime_age = self.stale_after_seconds + 1
                if mtime_age > self.stale_after_seconds:
                    self.lock_path.unlink(missing_ok=True)
                    self.recovered_stale_lock = True
                else:
                    return False

        # Atomic O_CREAT | O_EXCL lock creation
        lock_payload = json.dumps(
            {
                "pid": os.getpid(),
                "hostname": socket.gethostname(),
                "acquired_utc": _now_utc_iso(),
                "acquired_epoch": now_epoch,
            },
            indent=2,
        )
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(lock_payload)
            self.acquired = True
            return True
        except FileExistsError:
            return False

    def release(self) -> None:
        if self.acquired:
            self.lock_path.unlink(missing_ok=True)
            self.acquired = False


def bootstrap_archive_from_snapshot(
    snapshot_dir: Path,
    archive_dir: Path,
) -> Dict[str, Any]:
    """Copy only the materialized tail months (2026-11, 2026-12+) from immutable snapshot to refreshed archive."""
    archive_dir.mkdir(parents=True, exist_ok=True)
    copied_files: List[str] = []
    for interval in SUPPORTED_INTERVALS:
        src_iv = snapshot_dir / interval
        dst_iv = archive_dir / interval
        if not src_iv.exists():
            continue
        dst_iv.mkdir(parents=True, exist_ok=True)
        for pq in sorted(src_iv.glob(f"{SYMBOL}-{interval}-*.parquet")):
            dst_pq = dst_iv / pq.name
            if not dst_pq.exists():
                tmp_pq = dst_pq.with_suffix(".parquet.tmp")
                shutil.copy2(pq, tmp_pq)
                os.replace(tmp_pq, dst_pq)
                copied_files.append(f"{interval}/{pq.name}")
    return {"bootstrapped_files_count": len(copied_files), "bootstrapped_files": copied_files}


def run_incremental_refresh(
    archive_dir: Path,
    snapshot_dir: Optional[Path] = None,
    archive_id: str = DEFAULT_ARCHIVE_ID,
    cadence_minutes: int = DEFAULT_REFRESH_CADENCE_MINUTES,
    stale_lock_seconds: int = DEFAULT_LOCK_STALE_SECONDS,
    client: Optional[BinanceSpotPublicClient] = None,
) -> Dict[str, Any]:
    """Execute one single-locked, atomic incremental market-data refresh across all 5 timeframes."""
    archive_dir = Path(archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)
    lock_path = archive_dir / "refresh.lock"
    status_path = archive_dir / "refresh_status.json"
    manifest_path = archive_dir / "refresh_manifest.json"
    checkpoint_path = archive_dir / "refresh_checkpoint.json"

    prev_status: Dict[str, Any] = {}
    if status_path.exists():
        try:
            prev_status = json.loads(status_path.read_text(encoding="utf-8"))
        except Exception:
            prev_status = {}

    lock = RefreshExecutionLock(lock_path, stale_after_seconds=stale_lock_seconds)
    if not lock.acquire():
        skipped_result = {
            "status": "SKIPPED_LOCK_HELD",
            "archive_id": archive_id,
            "attempted_at_utc": _now_utc_iso(),
            "last_successful_refresh_utc": prev_status.get("last_successful_refresh_utc"),
            "lock_file": str(lock_path),
            "message": "Concurrent refresh execution already active; skipping overlapping run.",
        }
        return skipped_result

    attempt_utc = _now_utc_iso()
    try:
        # Bootstrap tail months from immutable accepted snapshot if archive is empty
        if snapshot_dir is not None and Path(snapshot_dir).exists():
            bootstrap_archive_from_snapshot(Path(snapshot_dir), archive_dir)

        client = client or BinanceSpotPublicClient()
        server_time_ms = client.get_server_time_ms()
        provider_response_utc = iso_from_ms(server_time_ms)

        intervals_report: Dict[str, Any] = {}
        file_checksums: Dict[str, str] = {}
        new_candles_by_tf: Dict[str, int] = {}
        total_new_candles = 0
        total_duplicates = 0
        total_incomplete = 0
        total_unresolved_gaps = 0
        all_valid = True

        for interval, interval_ms in SUPPORTED_INTERVALS.items():
            iv_dir = archive_dir / interval
            iv_dir.mkdir(parents=True, exist_ok=True)
            existing_files = sorted(iv_dir.glob(f"{SYMBOL}-{interval}-*.parquet"))
            if not existing_files:
                raise RuntimeError(f"No seed parquet files found in {iv_dir}; bootstrap from accepted snapshot first.")

            latest_file = existing_files[-1]
            latest_df = pd.read_parquet(latest_file)
            prev_last_open_ms = int(latest_df["open_time"].max())
            # Strictly latest fully closed candle open_time
            latest_closed_open_ms = ((server_time_ms // interval_ms) - 1) * interval_ms
            fetch_start_ms = prev_last_open_ms + interval_ms

            fetched_klines: List[List[Any]] = []
            # Automatic internal gap recovery (bounded to detected missing intervals only)
            sorted_ot = sorted(set(int(x) for x in latest_df["open_time"].dropna().tolist()))
            for idx_g in range(1, len(sorted_ot)):
                if sorted_ot[idx_g] - sorted_ot[idx_g - 1] > interval_ms:
                    g_start = sorted_ot[idx_g - 1] + interval_ms
                    g_end = min(sorted_ot[idx_g] - interval_ms, latest_closed_open_ms)
                    if g_start <= g_end:
                        fetched_klines.extend(
                            client.fetch_klines_range(
                                symbol=SYMBOL,
                                interval=interval,
                                start_ms=g_start,
                                end_ms=g_end,
                                server_time_ms=server_time_ms,
                            )
                        )

            if fetch_start_ms <= latest_closed_open_ms:
                fetched_klines.extend(
                    client.fetch_klines_range(
                        symbol=SYMBOL,
                        interval=interval,
                        start_ms=fetch_start_ms,
                        end_ms=latest_closed_open_ms,
                        server_time_ms=server_time_ms,
                    )
                )

            fetched_df = klines_to_dataframe(fetched_klines)
            if not fetched_df.empty:
                combined = pd.concat([latest_df, fetched_df], ignore_index=True)
                combined = combined.sort_values("open_time").drop_duplicates(subset=["open_time"], keep="first").reset_index(drop=True)
                new_count = int(len(combined) - len(latest_df))
            else:
                combined = latest_df.sort_values("open_time").drop_duplicates(subset=["open_time"], keep="first").reset_index(drop=True)
                new_count = 0

            combined["datetime"] = pd.to_datetime(combined["open_time"], unit="ms", utc=True)
            combined["_ym"] = combined["datetime"].dt.strftime("%Y-%m")
            months_written: Dict[str, Any] = {}
            for ym, grp in combined.groupby("_ym", sort=True):
                m_df = grp.drop(columns=["_ym"]).reset_index(drop=True)
                val = validate_ohlcv_dataframe(m_df, interval, server_time_ms)
                if not val["valid"]:
                    all_valid = False
                total_duplicates += int(val["duplicate_count"])
                total_incomplete += int(val["incomplete_count"])
                if interval == "5m":
                    total_unresolved_gaps += int(val["total_missing_bars"])
                target_pq = iv_dir / f"{SYMBOL}-{interval}-{ym}.parquet"
                if new_count > 0 or not target_pq.exists():
                    atomic_write_parquet(m_df, target_pq)
                fsha = sha256_file(target_pq)
                file_checksums[f"{interval}/{target_pq.name}"] = fsha
                months_written[ym] = {
                    "file": f"{interval}/{target_pq.name}",
                    "sha256": fsha,
                    "row_count": val["row_count"],
                    "valid": val["valid"],
                    "gaps": val["total_missing_bars"],
                }

            # Also record checksums of earlier materialized months in archive_dir
            for ef in existing_files:
                rk = f"{interval}/{ef.name}"
                if rk not in file_checksums:
                    file_checksums[rk] = sha256_file(ef)

            actual_last_open_ms = int(combined["open_time"].max())
            actual_last_close_ms = int(combined.loc[combined["open_time"] == actual_last_open_ms, "close_time"].iloc[-1])
            ingestion_utc = _now_utc_iso()

            new_candles_by_tf[interval] = new_count
            total_new_candles += new_count
            intervals_report[interval] = {
                "previous_last_open_utc": iso_from_ms(prev_last_open_ms),
                "latest_closed_open_utc": iso_from_ms(actual_last_open_ms),
                "latest_closed_close_utc": iso_from_ms(actual_last_close_ms),
                "provider_response_utc": provider_response_utc,
                "ingestion_utc": ingestion_utc,
                "new_candles_appended": new_count,
                "months": months_written,
            }

            _atomic_write_json(
                checkpoint_path,
                {
                    "archive_id": archive_id,
                    "updated_at_utc": ingestion_utc,
                    "completed_intervals": list(intervals_report.keys()),
                    "provider_response_utc": provider_response_utc,
                },
            )

        if not all_valid:
            raise RuntimeError("Validation failed on refreshed candles; refusing to publish invalid manifest.")

        completed_utc = _now_utc_iso()
        archive_checksum = hashlib.sha256(
            json.dumps(file_checksums, sort_keys=True).encode("utf-8")
        ).hexdigest()

        manifest = {
            "archive_id": archive_id,
            "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
            "schema_version": "1.1.0",
            "data_provider": client.active_base_url,
            "exchange": EXCHANGE,
            "market_type": MARKET_TYPE,
            "quote_currency": QUOTE_CURRENCY,
            "asset_universe": [SYMBOL],
            "refresh_cadence_minutes": cadence_minutes,
            "last_successful_refresh_utc": completed_utc,
            "provider_response_utc": provider_response_utc,
            "new_candles_this_run_total": total_new_candles,
            "new_candles_by_timeframe": new_candles_by_tf,
            "duplicate_candles": total_duplicates,
            "synthetic_candles": 0,
            "incomplete_candles": total_incomplete,
            "total_unresolved_5m_gaps": total_unresolved_gaps,
            "validation_status": "PASSED",
            "archive_checksum_sha256": archive_checksum,
            "intervals": intervals_report,
            "stale_lock_recovered": lock.recovered_stale_lock,
        }
        _atomic_write_json(manifest_path, manifest)

        status_payload = {
            "status": "SUCCESS",
            "archive_id": archive_id,
            "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
            "refresh_cadence_minutes": cadence_minutes,
            "last_attempted_refresh_utc": attempt_utc,
            "last_successful_refresh_utc": completed_utc,
            "provider_available": True,
            "provider_response_utc": provider_response_utc,
            "last_error": None,
            "new_candles_this_run_total": total_new_candles,
            "new_candles_by_timeframe": new_candles_by_tf,
            "latest_closed_by_timeframe": {
                iv: intervals_report[iv]["latest_closed_open_utc"] for iv in SUPPORTED_INTERVALS
            },
            "archive_checksum_sha256": archive_checksum,
            "stale_lock_recovered": lock.recovered_stale_lock,
        }
        _atomic_write_json(status_path, status_payload)
        return status_payload

    except Exception as exc:
        # Preserve existing refresh_manifest.json untouched; record truthful failure in refresh_status.json
        failure_payload = {
            "status": "FAILED_PROVIDER_OR_VALIDATION",
            "archive_id": archive_id,
            "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
            "refresh_cadence_minutes": cadence_minutes,
            "last_attempted_refresh_utc": attempt_utc,
            "last_successful_refresh_utc": prev_status.get("last_successful_refresh_utc"),
            "provider_available": False,
            "last_error": str(exc),
            "last_verified_manifest_preserved": manifest_path.exists(),
            "latest_closed_by_timeframe": prev_status.get("latest_closed_by_timeframe", {}),
            "archive_checksum_sha256": prev_status.get("archive_checksum_sha256"),
        }
        _atomic_write_json(status_path, failure_payload)
        return failure_payload
    finally:
        lock.release()


def main() -> None:
    parser = argparse.ArgumentParser(description="CBE Sprint 39.1 Independent Market-Data Refresh Service")
    parser.add_argument("--archive-dir", required=True, help="Target refreshed archive directory")
    parser.add_argument("--snapshot-dir", default=None, help="Optional immutable Sprint 39 snapshot dir for initial bootstrap")
    parser.add_argument("--archive-id", default=DEFAULT_ARCHIVE_ID)
    parser.add_argument("--cadence-minutes", type=int, default=DEFAULT_REFRESH_CADENCE_MINUTES)
    parser.add_argument("--stale-lock-seconds", type=int, default=DEFAULT_LOCK_STALE_SECONDS)
    args = parser.parse_args()

    res = run_incremental_refresh(
        archive_dir=Path(args.archive_dir),
        snapshot_dir=Path(args.snapshot_dir) if args.snapshot_dir else None,
        archive_id=args.archive_id,
        cadence_minutes=args.cadence_minutes,
        stale_lock_seconds=args.stale_lock_seconds,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if res.get("status") not in ("SUCCESS", "SKIPPED_LOCK_HELD"):
        sys.exit(1)


if __name__ == "__main__":
    main()
