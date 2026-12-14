"""Sprint 39.1 Targeted Staging Acceptance Tests: Independent Market-Data Refresh & Freshness."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest

from coin_behavior_engine.product.dataset_manager import DatasetManager
from coin_behavior_engine.research.historical.sprint39_1_refresh_service import (
    RefreshExecutionLock,
    run_incremental_refresh,
)
from coin_behavior_engine.research.historical.sprint39_market_data_recovery import (
    SUPPORTED_INTERVALS,
    SYMBOL,
    atomic_write_parquet,
    klines_to_dataframe,
)


def _make_kline(open_ms: int, interval_ms: int, close_price: float = 50000.0) -> List[Any]:
    return [
        open_ms,
        f"{close_price - 10:.2f}",
        f"{close_price + 20:.2f}",
        f"{close_price - 20:.2f}",
        f"{close_price:.2f}",
        "12.50",
        open_ms + interval_ms - 1,
        "625000.00",
        120,
        "6.25",
        "312500.00",
        "0",
    ]


class FakeBinanceClient:
    """Deterministic in-memory Binance Spot client for isolated failure & recovery tests."""

    def __init__(self, server_time_ms: int, fail_mode: bool = False):
        self.active_base_url = "https://data-api.binance.vision"
        self.server_time_ms = server_time_ms
        self.fail_mode = fail_mode

    def get_server_time_ms(self) -> int:
        if self.fail_mode:
            raise RuntimeError("Simulated provider HTTP 503 outage")
        return self.server_time_ms

    def fetch_klines_range(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
        server_time_ms: int,
    ) -> List[List[Any]]:
        if self.fail_mode:
            raise RuntimeError("Simulated provider HTTP 503 outage")
        step = SUPPORTED_INTERVALS[interval]
        out: List[List[Any]] = []
        cur = start_ms
        while cur <= end_ms:
            if cur + step - 1 < server_time_ms:
                out.append(_make_kline(cur, step, 50100.0))
            cur += step
        return out


def _seed_snapshot(snapshot_dir: Path, base_ms: int) -> None:
    """Create minimal valid 1-bar CLOSED seed parquet files strictly before base_ms for all 5 timeframes."""
    for interval, step in SUPPORTED_INTERVALS.items():
        aligned_prev = ((base_ms // step) - 1) * step
        df = klines_to_dataframe([_make_kline(aligned_prev, step, 50000.0)])
        ym = df["datetime"].dt.strftime("%Y-%m").iloc[0]
        atomic_write_parquet(df, snapshot_dir / interval / f"{SYMBOL}-{interval}-{ym}.parquet")


class TestSprint391RefreshService:
    def test_01_successful_refresh_and_idempotent_repeat(self, tmp_path: Path):
        # Seed at 2026-12-14T00:00:00Z (aligned to all 5 timeframes including 1d!)
        base_ms = 1797206400000
        snap_dir = tmp_path / "snapshot"
        arch_dir = tmp_path / "archive"
        _seed_snapshot(snap_dir, base_ms)

        # Advance server time by 2 hours + 2 minutes (so 5m/15m/1h have new closed bars, 4h/1d have 0 new closed bars)
        server_t1 = base_ms + (2 * 3600 + 120) * 1000
        client = FakeBinanceClient(server_time_ms=server_t1)

        res1 = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, client=client)
        assert res1["status"] == "SUCCESS", res1
        assert res1["archive_classification"] == "HOURLY_REFRESHED_MARKET_ARCHIVE"
        assert res1["new_candles_by_timeframe"]["5m"] == 24  # 00:00..01:55
        assert res1["new_candles_by_timeframe"]["15m"] == 8  # 00:00..01:45
        assert res1["new_candles_by_timeframe"]["1h"] == 2   # 00:00, 01:00
        assert res1["new_candles_by_timeframe"]["4h"] == 0
        assert res1["new_candles_by_timeframe"]["1d"] == 0
        assert (arch_dir / "refresh_manifest.json").exists()

        # Verify manifest integrity
        manifest = json.loads((arch_dir / "refresh_manifest.json").read_text(encoding="utf-8"))
        assert manifest["duplicate_candles"] == 0
        assert manifest["synthetic_candles"] == 0
        assert manifest["incomplete_candles"] == 0
        assert manifest["validation_status"] == "PASSED"

        # Repeated refresh at same server_time must be 100% idempotent (0 new candles, 0 duplicates)
        res2 = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, client=client)
        assert res2["status"] == "SUCCESS"
        assert res2["new_candles_this_run_total"] == 0
        assert res2["archive_checksum_sha256"] == res1["archive_checksum_sha256"]

    def test_02_provider_failure_preserves_manifest_and_recovers(self, tmp_path: Path):
        base_ms = 1797206400000
        snap_dir = tmp_path / "snapshot"
        arch_dir = tmp_path / "archive"
        _seed_snapshot(snap_dir, base_ms)

        server_t1 = base_ms + (3600 + 60) * 1000
        ok_res = run_incremental_refresh(archive_dir=arch_dir, snapshot_dir=snap_dir, client=FakeBinanceClient(server_t1))
        assert ok_res["status"] == "SUCCESS"
        manifest_before = (arch_dir / "refresh_manifest.json").read_text(encoding="utf-8")

        # Simulated provider failure
        fail_res = run_incremental_refresh(
            archive_dir=arch_dir,
            snapshot_dir=snap_dir,
            client=FakeBinanceClient(server_t1 + 3600 * 1000, fail_mode=True),
        )
        assert fail_res["status"] == "FAILED_PROVIDER_OR_VALIDATION"
        assert fail_res["provider_available"] is False
        assert fail_res["last_verified_manifest_preserved"] is True
        assert fail_res["last_successful_refresh_utc"] == ok_res["last_successful_refresh_utc"]
        assert (arch_dir / "refresh_manifest.json").read_text(encoding="utf-8") == manifest_before

        # Recovery after failure
        rec_res = run_incremental_refresh(
            archive_dir=arch_dir,
            snapshot_dir=snap_dir,
            client=FakeBinanceClient(server_t1 + 3600 * 1000, fail_mode=False),
        )
        assert rec_res["status"] == "SUCCESS"
        assert rec_res["provider_available"] is True
        assert rec_res["new_candles_by_timeframe"]["5m"] == 12
        assert rec_res["new_candles_by_timeframe"]["1h"] == 1

    def test_03_overlapping_execution_rejected_and_stale_lock_recovered(self, tmp_path: Path):
        base_ms = 1797206400000
        snap_dir = tmp_path / "snapshot"
        arch_dir = tmp_path / "archive"
        _seed_snapshot(snap_dir, base_ms)

        # Hold active lock
        lock_path = arch_dir / "refresh.lock"
        active_lock = RefreshExecutionLock(lock_path, stale_after_seconds=1800)
        assert active_lock.acquire() is True

        # Overlapping run must be rejected cleanly
        skip_res = run_incremental_refresh(
            archive_dir=arch_dir,
            snapshot_dir=snap_dir,
            client=FakeBinanceClient(base_ms + 3600 * 1000),
        )
        assert skip_res["status"] == "SKIPPED_LOCK_HELD"
        active_lock.release()

        # Simulate stale lock (acquired_epoch 1 hour ago with stale threshold 60s)
        lock_path.write_text(
            json.dumps({"pid": 999999, "acquired_epoch": time.time() - 3600, "acquired_utc": "2026-01-01T00:00:00Z"}),
            encoding="utf-8",
        )
        rec_res = run_incremental_refresh(
            archive_dir=arch_dir,
            snapshot_dir=snap_dir,
            stale_lock_seconds=60,
            client=FakeBinanceClient(base_ms + 3600 * 1000),
        )
        assert rec_res["status"] == "SUCCESS"
        assert rec_res["stale_lock_recovered"] is True

    def test_04_dataset_manager_surfaces_refreshed_archive_and_frozen_worker(self, tmp_path: Path, monkeypatch):
        arch_dir = tmp_path / "refreshed"
        arch_dir.mkdir()
        (arch_dir / "refresh_status.json").write_text(
            json.dumps(
                {
                    "status": "SUCCESS",
                    "archive_id": "cbe_btcusdt_spot_refreshed_archive",
                    "archive_classification": "HOURLY_REFRESHED_MARKET_ARCHIVE",
                    "refresh_cadence_minutes": 60,
                    "last_attempted_refresh_utc": "2026-12-14T20:05:00Z",
                    "last_successful_refresh_utc": "2026-12-14T20:05:10Z",
                    "provider_available": True,
                    "latest_closed_by_timeframe": {"5m": "2026-12-14T20:00:00Z"},
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("CBE_REFRESHED_ARCHIVE_DIR", str(arch_dir))
        dm = DatasetManager.get_instance()
        fm = dm.get_freshness_metrics()
        assert fm["prospective_worker_status"] == "INTENTIONALLY_FROZEN"
        assert fm["archive_freshness_status"] == "FROZEN_RESEARCH_SNAPSHOT"
        assert fm["refreshed_archive"]["archive_classification"] == "HOURLY_REFRESHED_MARKET_ARCHIVE"
        assert fm["refreshed_archive"]["status"] == "SUCCESS"
        assert fm["refreshed_archive"]["provider_available"] is True

    def test_05_active_long_running_pid_cannot_lose_lock_on_ttl_expiry(self, tmp_path: Path):
        import os, socket
        lock_path = tmp_path / "refresh.lock"
        # Lock held by CURRENT live PID on same host with expired epoch (2 hours old, TTL 60s)
        lock_path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "hostname": socket.gethostname(),
                    "acquired_epoch": time.time() - 7200,
                    "acquired_utc": "2026-12-14T18:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        lock = RefreshExecutionLock(lock_path, stale_after_seconds=60)
        assert lock.acquire() is False
        assert lock.recovered_stale_lock is False

    def test_06_regime_durations_fix_and_report_auth_gate(self):
        from coin_behavior_engine.product.dashboard_ui import render_product_dashboard_html
        html = render_product_dashboard_html()
        # Task B: renderRegimeDurations uses exact API fields + N/A fallback + empty state
        assert "completed_episodes_count" in html
        assert "duration_quantiles_hours" in html
        assert "censored_episodes_count" in html
        assert "Rejim süre analizi verisi şu anda mevcut değil." in html
        # Task B: renderRegimeTransitionMatrix still intact
        assert "credible_interval_95" in html
        # Task C: loadReportsTab does not auto-fire generateResearchReport on tab open
        assert "function loadReportsTab() {\n      updateReportFormFields();\n      if (!lastReportData) {\n        generateResearchReport('json');" not in html
        assert "hasOperatorAuth" in html
        assert "Yetkilendirme gerekli: Rapor oluşturmak için operatör oturumu açın." in html
