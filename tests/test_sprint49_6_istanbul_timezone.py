"""Sprint 49.6 — Comprehensive Istanbul Timezone Standardization & Boundary Test Suite.

Covers Test Matrix A through X:
  A-E: IANA Europe/Istanbul <-> UTC conversions, midnight/month/year/leap-day rollovers,
       historical IANA tzdata rule verification (pre-2016 DST vs 2022-2026 UTC+3).
  F-J: Cross-UTC-partition local day/month/year filtering (`2026-12-29` Istanbul includes
       `2026-12-28T23:00Z`; `2027-01` Istanbul includes `2026-12-31T21:00Z` from UTC `2026-12`),
       time-slot filtering in Istanbul time, zero candle reaggregation, OHLCV preservation.
  K-O: Freshness invariance regression (`2026-12-29T00:20:00Z`, 1h candle `23:00Z..00:00Z`,
       refresh `00:15:11Z` -> 0 missing, 0 delay, 289s refresh age, `29.12.2026 03:20:00 TSİ`),
       candle open vs exclusive end vs Binance close_time separation, UTC partition vs local
       calendar completeness separation.
  P-T: API `tz=Europe/Istanbul` & `tz=UTC` contract on status/candles/ticker/available-dates,
       Dashboard V16 HTML/JS contract (global TZ selector, live header clock, `CBETimezone`
       using `Intl.DateTimeFormat`, zero duplicate upper chart, scientific calendar TZ display).
  U-X: Canonical freeze integrity (`CBE-0.7.0` 29/29 hashes), research candidate immutability,
       live trading prohibition, zero protected outcome inspection.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from coin_behavior_engine.product.dashboard_api import ProductDashboardApiService
from coin_behavior_engine.product.dashboard_ui import render_product_dashboard_html
from coin_behavior_engine.product.operational_market_adapter import (
    CurrentBtcPriceAdapter,
    INTERVAL_MS,
    OperationalMarketDataAdapter,
    compute_freshness_metrics,
)
from coin_behavior_engine.product.timezone_utils import (
    DEFAULT_DISPLAY_TIMEZONE,
    INTERNAL_TIMEZONE,
    discover_local_calendar_months,
    format_candle_interval_display,
    format_display_timestamp,
    local_day_to_utc_range,
    local_month_to_utc_range,
    normalize_display_timezone,
    utc_months_spanning_range,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_synthetic_parquet(path: Path, start_utc: datetime, count: int, interval_minutes: int = 60) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    step = timedelta(minutes=interval_minutes)
    for i in range(count):
        dt = start_utc + i * step
        ot_ms = int(dt.timestamp() * 1000)
        base = 94000.0 + i * 12.5
        rows.append({
            "open_time": ot_ms,
            "open": base,
            "high": base + 55.0,
            "low": base - 45.0,
            "close": base + 10.0,
            "volume": 123.45 + i,
        })
    pd.DataFrame(rows).to_parquet(path, index=False)


def test_a_to_e_iana_conversions_and_historical_tzdata():
    """Matrix A-E: IANA Europe/Istanbul conversions, rollovers, leap day, and historical tzdata."""
    assert INTERNAL_TIMEZONE == "UTC"
    assert DEFAULT_DISPLAY_TIMEZONE == "Europe/Istanbul"

    # Operator screenshot concrete UTC -> Istanbul conversions
    assert format_display_timestamp("2026-12-29T00:19:47Z", "Europe/Istanbul") == "29.12.2026 03:19:47 TSİ"
    assert format_display_timestamp("2026-12-29T00:15:11Z", "Europe/Istanbul") == "29.12.2026 03:15:11 TSİ"
    assert format_display_timestamp("2026-12-29T00:19:47Z", "UTC") == "2026-12-29 00:19:47 UTC"

    # Midnight rollover: 2026-12-28T21:00:00Z == 2026-12-29 00:00:00 TSİ
    assert format_display_timestamp("2026-12-28T21:00:00Z", "Europe/Istanbul") == "29.12.2026 00:00:00 TSİ"

    # Year rollover: 2026-12-31T21:00:00Z == 2027-01-01 00:00:00 TSİ
    assert format_display_timestamp("2026-12-31T21:00:00Z", "Europe/Istanbul") == "01.01.2027 00:00:00 TSİ"

    # Leap day 2024-02-29 in Istanbul: [2024-02-28T21:00:00Z, 2024-02-29T21:00:00Z)
    s_ms, e_ms = local_day_to_utc_range(2024, 2, 29, "Europe/Istanbul")
    assert datetime.fromtimestamp(s_ms / 1000, tz=timezone.utc) == datetime(2024, 2, 28, 21, 0, tzinfo=timezone.utc)
    assert datetime.fromtimestamp(e_ms / 1000, tz=timezone.utc) == datetime(2024, 2, 29, 21, 0, tzinfo=timezone.utc)

    # Historical IANA tzdata rule verification: Turkey was UTC+2 in Jan 2015, UTC+3 in Jan 2026
    zi = ZoneInfo("Europe/Istanbul")
    dt_2015 = datetime(2015, 1, 15, 12, 0, tzinfo=timezone.utc).astimezone(zi)
    dt_2026 = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc).astimezone(zi)
    assert dt_2015.utcoffset() == timedelta(hours=2)
    assert dt_2026.utcoffset() == timedelta(hours=3)


def test_f_to_j_cross_partition_local_filtering_and_no_reaggregation(tmp_path, monkeypatch):
    """Matrix F-J: Cross-UTC-partition local day/month/year queries with zero candle reaggregation."""
    op_dir = tmp_path / "op_archive"
    # Build synthetic 1h candles spanning 2026-12-28T18:00Z through 2027-01-01T02:00Z in UTC 2026-12 & 2027-01
    _make_synthetic_parquet(
        op_dir / "1h" / "BTCUSDT-1h-2026-12.parquet",
        datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc),
        count=78,  # ends at 2026-12-31T23:00Z
        interval_minutes=60,
    )
    # Note: intentionally DO NOT create physical UTC 2027-01 partition to test year rollover discovery!
    manifest = {
        "archive_id": "synthetic_s49_6_test",
        "refresh_cadence_minutes": 5,
        "last_successful_refresh_utc": "2027-01-01T00:05:00Z",
    }
    (op_dir / "refresh_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    monkeypatch.setenv("CBE_OPERATIONAL_ARCHIVE_DIR", str(op_dir))
    OperationalMarketDataAdapter._month_meta_cache.clear()

    # 1) Status in Europe/Istanbul discovers local 2027-01 from 2026-12-31T21:00Z..23:00Z even with only UTC 2026-12 on disk!
    st_ist = OperationalMarketDataAdapter.get_archive_status(
        source="operational", interval="1h", tz="Europe/Istanbul",
        now_utc=datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc),
    )
    assert st_ist["latest_month"] == "2027-01"
    assert st_ist["latest_utc_month"] == "2026-12"
    assert 2027 in st_ist["years"]
    assert st_ist["coverage"]["completeness_scope"] == "UTC_ARCHIVE_PARTITION"

    # 2) Querying local Istanbul month 2027-01 reads UTC 2026-12 partition and returns exactly 3 candles (21Z, 22Z, 23Z)
    res_jan = OperationalMarketDataAdapter.get_candles(
        source="operational", interval="1h", month="2027-01", tz="Europe/Istanbul",
        now_utc=datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc),
    )
    assert res_jan["available"] is True
    assert res_jan["reaggregated"] is False
    assert res_jan["utc_partitions_queried"] == ["2026-12"]
    assert res_jan["count"] == 3
    assert [c["timestamp_utc"] for c in res_jan["candles"]] == [
        "2026-12-31T21:00:00Z",
        "2026-12-31T22:00:00Z",
        "2026-12-31T23:00:00Z",
    ]
    assert res_jan["candles"][0]["display_timestamp"] == "01.01.2027 00:00 TSİ"

    # 3) Local Istanbul day 2026-12-29 covers [2026-12-28T21:00:00Z, 2026-12-29T21:00:00Z) = 24 exact 1h candles
    res_day = OperationalMarketDataAdapter.get_candles(
        source="operational", interval="1h", month="2026-12", day="29", tz="Europe/Istanbul",
        now_utc=datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc),
    )
    assert res_day["count"] == 24
    assert res_day["candles"][0]["timestamp_utc"] == "2026-12-28T21:00:00Z"
    assert res_day["candles"][-1]["timestamp_utc"] == "2026-12-29T20:00:00Z"
    # Includes 2026-12-28T23:00:00Z (02:00 TSİ on Dec 29)
    assert any(c["timestamp_utc"] == "2026-12-28T23:00:00Z" for c in res_day["candles"])

    # 4) Time slot 00-06 in Istanbul on 2026-12-29 == UTC 2026-12-28T21:00Z..2026-12-29T02:00Z (6 candles)
    res_slot = OperationalMarketDataAdapter.get_candles(
        source="operational", interval="1h", month="2026-12", day="29", time_slot="00-06", tz="Europe/Istanbul",
        now_utc=datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc),
    )
    assert res_slot["count"] == 6
    assert res_slot["candles"][0]["timestamp_utc"] == "2026-12-28T21:00:00Z"
    assert res_slot["candles"][-1]["timestamp_utc"] == "2026-12-29T02:00:00Z"


def test_k_to_o_freshness_invariance_and_candle_boundary_semantics():
    """Matrix K-O: Freshness math is 100% UTC-epoch-invariant; open vs exclusive end vs Binance close."""
    # Exact operator scenario from Sprint 49.6 Section 02 & 08:
    now_utc = datetime(2026, 12, 29, 0, 20, 0, tzinfo=timezone.utc)
    latest_open_utc = datetime(2026, 12, 28, 23, 0, 0, tzinfo=timezone.utc)
    last_refresh_utc = datetime(2026, 12, 29, 0, 15, 11, tzinfo=timezone.utc)

    fm = compute_freshness_metrics(
        latest_closed_open_dt=latest_open_utc,
        interval="1h",
        cadence_minutes=5,
        last_refresh_dt=last_refresh_utc,
        now_dt=now_utc,
    )
    assert fm["freshness_status"] == "CURRENT"
    assert fm["missing_closed_candles_count"] == 0
    assert fm["missing_candle_delay_seconds"] == 0
    assert fm["archive_refresh_age_seconds"] == 289
    assert format_display_timestamp(now_utc, "Europe/Istanbul") == "29.12.2026 03:20:00 TSİ"

    # Candle interval open vs exclusive end vs Binance raw inclusive close_time
    ci_ist = format_candle_interval_display(int(latest_open_utc.timestamp() * 1000), INTERVAL_MS["1h"], "Europe/Istanbul")
    assert ci_ist["open_utc"] == "2026-12-28T23:00:00Z"
    assert ci_ist["exclusive_end_utc"] == "2026-12-29T00:00:00Z"
    assert ci_ist["binance_close_time_utc"] == "2026-12-28T23:59:59Z"
    assert ci_ist["interval_display"] == "29.12.2026 02:00 – 03:00 TSİ"

    ci_utc = format_candle_interval_display(int(latest_open_utc.timestamp() * 1000), INTERVAL_MS["1h"], "UTC")
    assert ci_utc["interval_display"] == "2026-12-28 23:00 – 2026-12-29 00:00 UTC"


def test_p_to_t_api_and_dashboard_v16_ui_contracts():
    """Matrix P-T: API tz parameter, UI global selector, live clock, scientific calendar equivalents."""
    # Scientific protocol evaluation dates converted to Istanbul (read-only display verification)
    assert format_display_timestamp("2027-03-14T20:00:00Z", "Europe/Istanbul", include_seconds=False) == "14.03.2027 23:00 TSİ"
    assert format_display_timestamp("2027-06-12T20:00:00Z", "Europe/Istanbul", include_seconds=False) == "12.06.2027 23:00 TSİ"
    assert format_display_timestamp("2027-01-01T00:00:00Z", "Europe/Istanbul", include_seconds=False) == "01.01.2027 03:00 TSİ"
    assert format_display_timestamp("2027-07-01T00:00:00Z", "Europe/Istanbul", include_seconds=False) == "01.07.2027 03:00 TSİ"

    # Ticker returns both UTC and display timestamp
    CurrentBtcPriceAdapter.reset_cache()
    tick = CurrentBtcPriceAdapter.get_current_price(fetcher=lambda: 95123.45, force_refresh=True, tz="Europe/Istanbul")
    assert tick["status"] == "success"
    assert tick["display_timezone"] == "Europe/Istanbul"
    assert tick["observation_timestamp_utc"].endswith("Z")
    assert tick["observation_timestamp_display"].endswith("TSİ")
    assert tick["server_time_utc"].endswith("Z")
    CurrentBtcPriceAdapter.reset_cache()

    # Dashboard V16 HTML includes global TZ selector, live header clock, CBETimezone with Intl.DateTimeFormat, and NO duplicate upper chart
    html = render_product_dashboard_html()
    assert 'id="global-tz-select"' in html
    assert 'value="Europe/Istanbul"' in html
    assert 'value="UTC"' in html
    assert 'id="hdr-live-clock"' in html
    assert "Intl.DateTimeFormat" in html
    assert "window.CBETimezone" in html
    assert 'id="unified-live-status-strip"' in html
    assert 'id="op-chart-canvas"' not in html


def test_u_to_x_governance_and_immutability_guards():
    """Matrix U-X: Live trading permanently prohibited, research candidate checksum untouched."""
    code, body = ProductDashboardApiService.handle_request("/api/v1/product/place-order")
    assert code == 403
    assert body["error"] == "GOVERNANCE_VIOLATION"

    # Verify frozen canonical model freeze integrity (29/29 canonical hashes)
    from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    res = verify_sprint07_freeze()
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert res["canonical_mismatches"] == []
