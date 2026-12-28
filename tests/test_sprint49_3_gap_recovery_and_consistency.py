"""Sprint 49.3 Preflight Gate: Automatic Gap Recovery & Archive Consistency (Sections 7 & 8)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List

import pandas as pd
import pytest

from coin_behavior_engine.product.operational_market_adapter import OperationalMarketDataAdapter
from coin_behavior_engine.research.historical.sprint39_1_refresh_service import (
    RefreshExecutionLock,
    run_incremental_refresh,
)


def _make_klines(
    start_iso: str,
    count: int,
    step_min: int,
    *,
    base_price: float = 91000.0,
    include_incomplete: bool = False,
    dup_idx: int | None = None,
) -> List[List[Any]]:
    step_ms = step_min * 60 * 1000
    t0 = int(pd.Timestamp(start_iso).timestamp() * 1000)
    rows = []
    for i in range(count):
        ot = t0 + i * step_ms
        ct = ot + step_ms - 1
        p = base_price + i * 5.0
        rows.append([ot, f"{p:.2f}", f"{p+20:.2f}", f"{p-20:.2f}", f"{p+3:.2f}", "10.0", ct, "910000.0", 50, "5.0", "455000.0", "0"])
        if dup_idx is not None and i == dup_idx:
            rows.append(list(rows[-1]))
    if include_incomplete:
        ot = t0 + count * step_ms
        ct = ot + step_ms * 100  # still open
        rows.append([ot, "92000.00", "92010.00", "91990.00", "92005.00", "1.0", ct, "92000.0", 5, "0.5", "46000.0", "0"])
    return rows


class _MockBinanceClient:
    active_base_url = "https://data-api.binance.vision"

    def __init__(self, klines_by_iv: dict[str, List[List[Any]]], server_time_ms: int, *, fail_mode: bool = False) -> None:
        self.klines_by_iv = klines_by_iv
        self.server_time_ms = server_time_ms
        self.fail_mode = fail_mode
        self.calls: list[tuple[str, int, int]] = []

    def get_server_time_ms(self) -> int:
        if self.fail_mode:
            raise RuntimeError("Simulated temporary Binance provider outage")
        return self.server_time_ms

    def fetch_klines_range(
        self,
        *,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
        server_time_ms: int,
    ) -> List[List[Any]]:
        self.calls.append((interval, start_ms, end_ms))
        if self.fail_mode:
            raise RuntimeError("Simulated temporary Binance provider outage")
        return [
            k for k in self.klines_by_iv.get(interval, [])
            if start_ms <= int(k[0]) <= end_ms and int(k[6]) < server_time_ms
        ]


def _seed_snapshot(snap_dir: Path, start_iso: str, count_1h: int, *, missing_idx: int | None = None) -> None:
    for iv, step_min, cnt in [("5m", 5, 12), ("15m", 15, 8), ("1h", 60, count_1h), ("4h", 240, 3), ("1d", 1440, 1)]:
        step_ms = step_min * 60 * 1000
        t0 = int(pd.Timestamp("2026-11-30T00:00:00Z" if iv == "1d" else start_iso).timestamp() * 1000)
        rows = []
        for i in range(cnt):
            if iv == "1h" and missing_idx is not None and i == missing_idx:
                continue
            ot = t0 + i * step_ms
            p = 90000.0 + i * 5.0
            rows.append({
                "open_time": ot,
                "open": p,
                "high": p + 15.0,
                "low": p - 15.0,
                "close": p + 2.0,
                "volume": 20.0,
                "close_time": ot + step_ms - 1,
                "datetime": pd.Timestamp(ot, unit="ms", tz="UTC"),
            })
        d = snap_dir / iv
        d.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows).to_parquet(d / f"BTCUSDT-{iv}-2026-12.parquet", index=False)


def test_gap_recovery_outage_duplicates_and_incomplete_candle_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap_dir = tmp_path / "snapshot"
    arch_dir = tmp_path / "refreshed_archive"
    _seed_snapshot(snap_dir, "2026-12-01T00:00:00Z", count_1h=10, missing_idx=3)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch_dir))

    # Server time is 2026-12-01T14:05:00Z -> latest fully closed 1h bar open is 13:00 (14 bars: 00..13)
    srv_ms = int(pd.Timestamp("2026-12-01T14:05:00Z").timestamp() * 1000)
    klines = {
        "5m": _make_klines("2026-12-01T00:00:00Z", 16, 5, include_incomplete=True),
        "15m": _make_klines("2026-12-01T00:00:00Z", 10, 15, include_incomplete=True),
        "1h": _make_klines("2026-12-01T00:00:00Z", 14, 60, include_incomplete=True, dup_idx=3),
        "4h": _make_klines("2026-12-01T00:00:00Z", 3, 240, include_incomplete=True),
        "1d": _make_klines("2026-11-30T00:00:00Z", 1, 1440, include_incomplete=True),
    }

    # 1. Temporary provider outage -> preserves bootstrapped state cleanly
    outage_client = _MockBinanceClient(klines, srv_ms, fail_mode=True)
    res_outage = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, cadence_minutes=5, client=outage_client)
    assert res_outage["provider_available"] is False
    st_before = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    assert st_before["months"][0]["missing_internal_candles"] == 1

    # 2. Provider recovery -> backfills internal gap + missed cycles, deduplicates, rejects incomplete
    ok_client = _MockBinanceClient(klines, srv_ms, fail_mode=False)
    res_rec = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, cadence_minutes=5, client=ok_client)
    assert res_rec["provider_available"] is True
    assert res_rec["last_error"] is None

    st_after = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    m1h = st_after["months"][0]
    assert m1h["missing_internal_candles"] == 0
    assert m1h["duplicate_count"] == 0
    assert m1h["candle_count"] == 14  # gap recovered + 4 new bars, incomplete rejected

    # 3. Idempotent repeated execution -> 0 new candles
    res_idem = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, cadence_minutes=5, client=ok_client)
    assert res_idem["new_candles_this_run_total"] == 0
    assert OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")["months"][0]["candle_count"] == 14


def test_concurrency_lock_blocks_overlapping_run(tmp_path: Path) -> None:
    lock_path = tmp_path / ".refresh.lock"
    l1 = RefreshExecutionLock(lock_path, stale_after_seconds=240)
    l2 = RefreshExecutionLock(lock_path, stale_after_seconds=240)
    assert l1.acquire() is True
    assert l2.acquire() is False
    l1.release()
    assert l2.acquire() is True
    l2.release()
