"""Sprint 49.4 — Unified Historical & Live Market Chart Acceptance Tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http import HTTPStatus
import json
from pathlib import Path

from typing import Tuple

import pandas as pd
import pytest

from coin_behavior_engine.product.dashboard_api import ProductDashboardApiService as DashboardProductAPI
from coin_behavior_engine.product.dashboard_ui import render_product_dashboard_html as render_dashboard_html
from coin_behavior_engine.product.operational_market_adapter import (
    CurrentBtcPriceAdapter,
    INTERVAL_MS,
    OperationalMarketDataAdapter,
    compute_freshness_metrics,
)


def _write_synthetic_month(
    base_dir: Path,
    interval: str,
    ym: str,
    start_dt: datetime,
    count: int,
    base_price: float = 95000.0,
) -> Tuple[int, str]:
    iv_dir = base_dir / interval
    iv_dir.mkdir(parents=True, exist_ok=True)
    step_ms = INTERVAL_MS[interval]
    start_ms = int(start_dt.timestamp() * 1000)
    rows = []
    for i in range(count):
        ot = start_ms + i * step_ms
        p = base_price + (i % 10) * 15.0
        rows.append({
            "open_time": ot,
            "open": p,
            "high": p + 40.0,
            "low": p - 30.0,
            "close": p + 12.0,
            "volume": 120.5 + i,
            "close_time": ot + step_ms - 1,
        })
    df = pd.DataFrame(rows)
    pq = iv_dir / f"BTCUSDT-{interval}-{ym}.parquet"
    df.to_parquet(pq, index=False)
    last_open_ms = rows[-1]["open_time"]
    last_iso = datetime.fromtimestamp(last_open_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return last_open_ms, last_iso


@pytest.fixture()
def synthetic_operational_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    op_dir = tmp_path / "cbe_btcusdt_spot_refreshed_archive"
    op_dir.mkdir(parents=True, exist_ok=True)

    # Full Nov 2026 (overlapping with partial frozen Nov 2026), Dec 2026, and Jan 2027 rollover
    _write_synthetic_month(op_dir, "1h", "2026-11", datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc), 720, 91000.0)
    _write_synthetic_month(op_dir, "1h", "2026-12", datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc), 744, 96000.0)
    _, last_1h_iso = _write_synthetic_month(op_dir, "1h", "2027-01", datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc), 12, 102000.0)

    _, last_5m_iso = _write_synthetic_month(op_dir, "5m", "2027-01", datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc), 24, 102500.0)

    manifest = {
        "archive_id": "cbe_btcusdt_spot_refreshed_archive",
        "archive_classification": "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE",
        "refresh_cadence_minutes": 5,
        "last_successful_refresh_utc": "2027-01-01T12:02:00Z",
        "archive_checksum_sha256": "abc123def456",
        "intervals": {
            "1h": {"latest_closed_open_utc": last_1h_iso},
            "5m": {"latest_closed_open_utc": last_5m_iso},
        },
    }
    (op_dir / "refresh_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (op_dir / "refresh_status.json").write_text(
        json.dumps({"status": "SUCCESS", "last_successful_refresh_utc": "2027-01-01T12:02:00Z", "last_error": None}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(op_dir))
    return op_dir


def test_group_a_ui_consolidation_no_duplicate_upper_chart() -> None:
    html = render_dashboard_html()
    # Unified chart panel, compact strip, and source selector inside existing toolbar
    assert 'id="unified-chart-panel"' in html
    assert 'id="unified-live-status-strip"' in html
    assert 'id="candle-source-select"' in html
    assert 'id="candlestick-canvas"' in html
    # Redundant Sprint 49.2 standalone upper line chart must be completely removed
    assert 'id="operational-market-panel"' not in html
    assert 'id="op-chart-svg"' not in html
    assert 'id="op-data-source-select"' not in html


def test_group_b_logical_history_spans_2022_to_present_with_deterministic_overlap(
    synthetic_operational_archive: Path,
) -> None:
    now_dt = datetime(2027, 1, 1, 12, 3, tzinfo=timezone.utc)
    st = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h", now_utc=now_dt)
    assert st["availability_status"] == "AVAILABLE"
    assert st["coverage"]["earliest_month"] == "2022-01"
    assert st["coverage"]["latest_month"] == "2027-01"
    assert 2027 in st["years"]
    assert 2022 in st["years"]
    assert st["logical_history_lineage"]["resolution_mode"] == "READ_ONLY_LOGICAL_UNIFIED_HISTORY"
    assert "2026-11" in st["logical_history_lineage"]["overlap_months"]

    months_by_ym = {m["month"]: m for m in st["months"]}
    # Deterministic overlap precedence: operational full 720-bar Nov wins over frozen partial Nov
    assert months_by_ym["2026-11"]["segment_source"] == "OPERATIONAL_REFRESHED_ARCHIVE"
    assert months_by_ym["2026-11"]["candle_count"] == 720
    assert months_by_ym["2026-11"]["status_code"] == "COMPLETE_VERIFIED"
    # Historical 2022 served read-only from immutable scientific base
    assert months_by_ym["2022-01"]["segment_source"] == "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE"
    # New operational months present
    assert months_by_ym["2026-12"]["segment_source"] == "OPERATIONAL_REFRESHED_ARCHIVE"
    assert months_by_ym["2027-01"]["segment_source"] == "OPERATIONAL_REFRESHED_ARCHIVE"


def test_group_c_frozen_scientific_archive_remains_strictly_isolated(
    synthetic_operational_archive: Path,
) -> None:
    st = OperationalMarketDataAdapter.get_archive_status(source="frozen", interval="1h")
    assert st["availability_status"] == "AVAILABLE"
    assert st["freshness_status"] == "FROZEN_IMMUTABLE_SNAPSHOT"
    assert st["dataset_identity"] == "cbe-manifest-v2-73a6212acca3"
    months = [m["month"] for m in st["months"]]
    assert "2022-01" in months
    assert "2026-11" in months
    assert "2026-12" not in months
    assert "2027-01" not in months


def test_group_d_freshness_time_semantics_healthy_1h_bar_not_delayed() -> None:
    # Healthy 1h candle opened at 22:00Z (closed at 22:59:59Z), checked at 23:05Z
    open_dt = datetime(2026, 12, 28, 22, 0, 0, tzinfo=timezone.utc)
    refresh_dt = datetime(2026, 12, 28, 23, 5, 0, tzinfo=timezone.utc)
    now_dt = datetime(2026, 12, 28, 23, 5, 30, tzinfo=timezone.utc)
    m = compute_freshness_metrics(open_dt, "1h", cadence_minutes=5, last_refresh_dt=refresh_dt, now_dt=now_dt)
    assert m["freshness_status"] == "CURRENT"
    assert m["missing_candle_delay_seconds"] == 0
    assert m["missing_closed_candles_count"] == 0
    assert m["archive_refresh_age_seconds"] == 30
    assert m["latest_closed_candle_open_utc"] == "2026-12-28T22:00:00Z"
    assert m["latest_closed_candle_close_utc"] == "2026-12-28T22:59:59Z"
    assert m["latest_expected_closed_candle_open_utc"] == "2026-12-28T22:00:00Z"

    # 1 missing 1h candle -> DELAYED
    delayed = compute_freshness_metrics(
        open_dt, "1h", cadence_minutes=5, last_refresh_dt=refresh_dt,
        now_dt=datetime(2026, 12, 29, 0, 5, 0, tzinfo=timezone.utc),
    )
    assert delayed["freshness_status"] == "DELAYED"
    assert delayed["missing_closed_candles_count"] == 1
    assert delayed["missing_candle_delay_seconds"] == 3600

    # 10 missing 1h candles -> STALE
    stale = compute_freshness_metrics(
        open_dt, "1h", cadence_minutes=5, last_refresh_dt=refresh_dt,
        now_dt=datetime(2026, 12, 29, 9, 5, 0, tzinfo=timezone.utc),
    )
    assert stale["freshness_status"] == "STALE"
    assert stale["missing_closed_candles_count"] == 10


def test_group_e_generation_consistency_and_cadence_independent_classification(
    synthetic_operational_archive: Path,
) -> None:
    st = OperationalMarketDataAdapter.get_archive_status(
        source="operational",
        interval="1h",
        now_utc=datetime(2027, 1, 1, 12, 3, tzinfo=timezone.utc),
    )
    assert st["generation_consistent"] is True
    assert st["archive_classification"] == "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE"

    # Verify refresh service source no longer writes obsolete HOURLY_REFRESHED_MARKET_ARCHIVE
    svc_src = Path("src/coin_behavior_engine/research/historical/sprint39_1_refresh_service.py").read_text(encoding="utf-8")
    assert "HOURLY_REFRESHED_MARKET_ARCHIVE" not in svc_src
    assert "INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE" in svc_src


def test_group_f_and_g_unified_api_controls_and_no_fabricated_regimes(
    synthetic_operational_archive: Path,
) -> None:
    # 1. Operational Jan 2027 rollover with day & time_slot filtering
    code, body = DashboardProductAPI.get_historical_candles({
        "source": ["operational"],
        "interval": ["1h"],
        "month": ["2027-01"],
        "day": ["01"],
        "time_slot": ["06-12"],
        "limit": ["100"],
        "offset": ["0"],
    })
    assert code == HTTPStatus.OK
    assert body["available"] is True
    assert body["count"] == 6
    assert body["segment_source"] == "OPERATIONAL_REFRESHED_ARCHIVE"
    for c in body["candles"]:
        assert c["regime"] is None
        assert c["regime_available"] is False
        assert c["regime_label_tr"] == "Rejim bilgisi mevcut değil"

    # 2. Same API serving historical 2022-06 under operational logical view
    code_2022, body_2022 = DashboardProductAPI.get_historical_candles({
        "source": ["operational"],
        "interval": ["1h"],
        "month": ["2022-06"],
        "limit": ["50"],
    })
    assert code_2022 == HTTPStatus.OK
    assert body_2022["available"] is True
    assert body_2022["count"] == 50
    assert body_2022["segment_source"] == "IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE"

    # 3. Available dates endpoint with ?source=operational
    dates_op = DashboardProductAPI.get_available_dates({"source": ["operational"], "interval": ["1h"]})
    assert dates_op["availability_status"] == "AVAILABLE"
    assert dates_op["earliest_month"] == "2022-01"
    assert dates_op["latest_month"] == "2027-01"
    assert "2027" in dates_op["available_years"]


def test_group_h_global_header_truthfulness() -> None:
    html = render_dashboard_html()
    assert 'id="hdr-git-pill">Build: <code class="dyn-git-rev-short">-</code>' in html
    assert 'Güncel Piyasa Son Mumu:' in html
    assert 'Sabit Bilimsel Arşiv Kesim:' in html
    assert 'class="dyn-op-latest-candle"' in html
    assert 'class="dyn-latest-candle"' in html

    build = DashboardProductAPI.get_runtime_build()
    assert build["status"] == "success"
    assert "actual_runtime_source_commit" in build
    assert "build_commit_short" in build
    assert build["build_commit_short"] != "5ae49c66", "Header build commit must not use stale build_metadata.json"


def test_group_i_missing_operational_archive_and_ticker_outage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(tmp_path / "does_not_exist"))
    st = OperationalMarketDataAdapter.get_archive_status(source="operational", interval="1h")
    assert st["availability_status"] == "NOT_AVAILABLE"
    assert st["freshness_status"] == "NOT_AVAILABLE"

    CurrentBtcPriceAdapter.reset_cache()
    res_fail = CurrentBtcPriceAdapter.get_current_price(
        fetcher=lambda: (_ for _ in ()).throw(RuntimeError("upstream timeout")),
        force_refresh=True,
    )
    assert res_fail["freshness_status"] == "NOT_AVAILABLE"
    assert res_fail["price"] is None


def test_group_j_live_trading_permanently_prohibited() -> None:
    prohibited = [
        "/api/v1/product/place-order",
        "/api/v1/product/live-trade",
        "/api/v1/product/order/execute",
        "/api/v1/product/trade/live",
        "/api/v1/product/execution/submit",
    ]
    for path in prohibited:
        code, body = DashboardProductAPI.handle_post_request(path, {}, {})
        assert code == HTTPStatus.FORBIDDEN
        assert body.get("error") == "GOVERNANCE_VIOLATION"
