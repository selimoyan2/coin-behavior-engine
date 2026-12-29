"""Focused acceptance tests for Sprint 49.2 — Automatic Live Market Data Integration (Groups A-R)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import pandas as pd
import pytest

from coin_behavior_engine.product.dashboard_ui import render_product_dashboard_html
from coin_behavior_engine.product.operational_market_adapter import (
    CurrentBtcPriceAdapter,
    OperationalMarketDataAdapter,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

EXPECTED_CANONICAL_SHA = "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"


def _write_synthetic_month(base_dir: Path, interval: str, ym: str, count: int, start_iso: str, *, gap_at: int | None = None, duplicate_first: bool = False) -> Path:
    step_ms = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}[interval]
    t0 = int(pd.Timestamp(start_iso).timestamp() * 1000)
    rows = []
    for i in range(count):
        if gap_at is not None and i == gap_at:
            continue
        p = 90000.0 + float(i) * 10.0
        rows.append({
            "open_time": t0 + i * step_ms,
            "open": p,
            "high": p + 25.0,
            "low": p - 25.0,
            "close": p + 5.0,
            "volume": 120.0 + float(i),
        })
    if duplicate_first and rows:
        rows.insert(0, dict(rows[0]))
    out_dir = base_dir / interval
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"BTCUSDT-{interval}-{ym}.parquet"
    pd.DataFrame(rows).to_parquet(p, index=False)
    return p


def _build_rollover_archive(tmp_path: Path) -> Path:
    arch = tmp_path / "cbe_btcusdt_spot_refreshed_archive"
    # Nov 2026 complete (720 1h bars), Dec 2026 complete (744 1h bars), Jan 2027 partial (24 1h bars)
    _write_synthetic_month(arch, "1h", "2026-11", 720, "2026-11-01T00:00:00Z")
    _write_synthetic_month(arch, "1h", "2026-12", 744, "2026-12-01T00:00:00Z")
    _write_synthetic_month(arch, "1h", "2027-01", 24, "2027-01-01T00:00:00Z")
    # 5m partition with distinct candle count (e.g., 12 bars = 1 hour)
    _write_synthetic_month(arch, "5m", "2027-01", 12, "2027-01-01T00:00:00Z")
    (arch / "archive_manifest.json").write_text(
        json.dumps({
            "archive_id": "cbe_btcusdt_spot_refreshed_archive",
            "cadence_minutes": 5,
            "last_successful_refresh_utc": "2027-01-01T23:05:00Z",
            "last_error": None,
            "archive_checksum_sha256": "synthetic-rollover-checksum-v1",
        }),
        encoding="utf-8",
    )
    return arch


# Group A, C, D, E — Operational archive integration, Dec 2026 entry, Jan 2027 year rollover, latest candle
def test_groups_acde_operational_rollover_and_latest_candle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = _build_rollover_archive(tmp_path)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))

    st = OperationalMarketDataAdapter.get_archive_status(
        source="operational",
        interval="1h",
        now_utc=datetime(2027, 1, 1, 23, 30, tzinfo=timezone.utc),
    )
    assert st["availability_status"] == "AVAILABLE"
    assert st["dataset_identity"] == "cbe_btcusdt_spot_refreshed_archive"
    assert st["freshness_status"] == "CURRENT"
    assert 2027 in st["years"] and 2026 in st["years"] and 2022 in st["years"]
    months = {m["month"]: m for m in st["months"]}
    assert "2026-12" in months and months["2026-12"]["status_label_tr"] == "TAM DOĞRULANMIŞ"
    assert "2027-01" in months and months["2027-01"]["status_label_tr"] == "KISMİ DOĞRULANMIŞ"
    assert st["latest_month"] == "2027-01"
    assert st["latest_closed_candle_utc"] == "2027-01-01T23:00:00Z"


# Group B & O — Frozen scientific archive remains selectable & isolated
def test_groups_bo_frozen_archive_selectable_and_isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = _build_rollover_archive(tmp_path)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))
    st_frozen = OperationalMarketDataAdapter.get_archive_status(source="frozen", interval="1h")
    assert st_frozen["availability_status"] == "AVAILABLE"
    assert st_frozen["source"] == "frozen"
    assert st_frozen["dataset_identity"] == "cbe-manifest-v2-73a6212acca3"
    assert st_frozen["freshness_status"] == "FROZEN_IMMUTABLE_SNAPSHOT"
    assert "2027-01" not in [m["month"] for m in st_frozen["months"]]


# Group F — Automatic incremental update picked up immediately without stale cache
def test_group_f_atomic_update_picked_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = _build_rollover_archive(tmp_path)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))
    st1 = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    assert st1["latest_closed_candle_utc"] == "2027-01-01T23:00:00Z"

    # Simulate atomic append of 2 more closed hours
    _write_synthetic_month(arch, "1h", "2027-01", 26, "2027-01-01T00:00:00Z")
    st2 = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    assert st2["latest_closed_candle_utc"] == "2027-01-02T01:00:00Z"


# Group G — Correct timeframe candle counts (5m != 1h)
def test_group_g_timeframe_candle_counts_separate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = _build_rollover_archive(tmp_path)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))
    st_5m = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="5m")
    st_1h = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    m5 = [m for m in st_5m["months"] if m["month"] == "2027-01"][0]
    m1 = [m for m in st_1h["months"] if m["month"] == "2027-01"][0]
    assert m5["expected_candles"] == 31 * 24 * 12
    assert m1["expected_candles"] == 31 * 24
    assert m5["candle_count"] == 12
    assert m1["candle_count"] == 24


# Group H, I, J — Missing candle detection, duplicate prevention, idempotency
def test_groups_hij_missing_detection_and_duplicate_dedup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = tmp_path / "gap_archive"
    _write_synthetic_month(arch, "1h", "2026-12", 20, "2026-12-01T00:00:00Z", gap_at=5, duplicate_first=True)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))

    st = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    m = [x for x in st["months"] if x["month"] == "2026-12"][0]
    assert m["missing_internal_candles"] == 1
    assert m["duplicate_count"] == 1
    assert m["status_label_tr"] == "VERİ EKSİĞİ VAR"

    c = OperationalMarketDataAdapter.get_candles(source="operational", interval="1h", month="2026-12", limit=100)
    assert c["candle_count"] == 19  # deduplicated


# Group K & L — Provider failure recovery & accurate stale-data presentation (never hardcoded)
def test_groups_kl_ticker_provider_failure_and_stale_presentation() -> None:
    CurrentBtcPriceAdapter.reset_cache()
    # First failure with no prior price -> NOT_AVAILABLE
    def _fail() -> float:
        raise RuntimeError("upstream timeout")

    r0 = CurrentBtcPriceAdapter.get_current_price(fetcher=_fail, force_refresh=True)
    assert r0["price"] is None
    assert r0["freshness_status"] == "NOT_AVAILABLE"

    # Verified live fetch -> LIVE
    r1 = CurrentBtcPriceAdapter.get_current_price(fetcher=lambda: 94123.45, force_refresh=True)
    assert r1["price"] == pytest.approx(94123.45)
    assert r1["freshness_status"] == "LIVE"

    # Subsequent failure -> last verified price marked STALE (never LIVE)
    r2 = CurrentBtcPriceAdapter.get_current_price(fetcher=_fail, force_refresh=True)
    assert r2["price"] == pytest.approx(94123.45)
    assert r2["freshness_status"] == "STALE"
    assert r2["connection_status"] == "PROVIDER_UNREACHABLE"


# Group M, N, Q, R — UI controls, no uncontrolled polling, no fake regimes, no live inference
def test_groups_mnqr_ui_controls_and_regime_safety(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arch = _build_rollover_archive(tmp_path)
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(arch))
    c = OperationalMarketDataAdapter.get_candles(source="operational", interval="1h", month="2027-01")
    assert c["is_live_prediction"] is False
    assert all(x["regime"] is None and x["regime_label_tr"] == "Rejim bilgisi mevcut değil" for x in c["candles"])

    html = render_product_dashboard_html()
    for term in (
        "Güncel Piyasa Arşivi (Otomatik Güncellenir)",
        "Sabit Bilimsel Araştırma Arşivi",
        "Son Mevcut Veriye Git",
        "Rejim bilgisi mevcut değil",
        "inFlightStatus",
        "inFlightTicker",
    ):
        assert term in html


# Group P — Canonical freeze integrity (29/29)
def test_group_p_canonical_freeze_integrity() -> None:
    res = verify_sprint07_freeze()
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert res["reproducibility_manifest_hash"] == EXPECTED_CANONICAL_SHA
