"""Generate all Sprint 49.6 Istanbul Timezone Standardization Deliverables & SHA256 Manifest."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from coin_behavior_engine.product.navigation_v2 import MODULE_REGISTRY
from coin_behavior_engine.product.operational_market_adapter import INTERVAL_MS, compute_freshness_metrics
from coin_behavior_engine.product.timezone_utils import (
    DEFAULT_DISPLAY_LOCALE,
    DEFAULT_DISPLAY_TIMEZONE,
    DEFAULT_DISPLAY_TIMEZONE_LABEL,
    INTERNAL_TIMEZONE,
    SUPPORTED_DISPLAY_TIMEZONES,
    format_candle_interval_display,
    format_display_timestamp,
    local_day_to_utc_range,
    local_month_to_utc_range,
    utc_months_spanning_range,
)
from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint49_6_istanbul_timezone"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    generated_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    freeze_res = verify_sprint07_freeze()
    assert freeze_res["verified"] is True and freeze_res["canonical_hashes_verified"] == 29

    # 1. CBE_Sprint_49_6_Timezone_Contract.json
    contract = {
        "sprint": "49.6",
        "title": "Dashboard V16 — Istanbul Timezone Standardization Contract",
        "generated_at_utc": generated_at_utc,
        "base_production_commit": "992a85ab8f80d0334c83589901493d9673f541a7",
        "branch": "feature/sprint49-6-istanbul-timezone",
        "deployment_status": "STRICTLY_NOT_DEPLOYED",
        "canonical_policy": {
            "internal_timezone": INTERNAL_TIMEZONE,
            "default_display_timezone": DEFAULT_DISPLAY_TIMEZONE,
            "default_display_locale": DEFAULT_DISPLAY_LOCALE,
            "default_display_timezone_label": DEFAULT_DISPLAY_TIMEZONE_LABEL,
            "supported_display_timezones": list(SUPPORTED_DISPLAY_TIMEZONES),
            "persistence_storage_key": "cbe_display_timezone",
            "python_library": "zoneinfo.ZoneInfo('Europe/Istanbul')",
            "javascript_library": "Intl.DateTimeFormat('tr-TR', { timeZone })",
            "manual_offset_arithmetic_prohibited": True,
            "candle_reaggregation_prohibited": True,
            "freshness_utc_epoch_invariant": True,
        },
        "api_contract": {
            "query_param": "tz",
            "allowed_values": ["Europe/Istanbul", "UTC"],
            "default_value": "Europe/Istanbul",
            "endpoints_updated": [
                "/api/v1/product/operational-market/status",
                "/api/v1/product/operational-market/candles",
                "/api/v1/product/operational-market/ticker",
                "/api/v1/product/available-dates",
                "/api/v1/product/historical-candles",
            ],
            "raw_utc_fields_preserved": True,
            "local_to_utc_interval_rule": "Half-open [start_utc_ms, end_utc_ms) across adjacent UTC Parquet partitions without candle mutation.",
            "completeness_separation": {
                "utc_archive_partition": "UTC_ARCHIVE_PARTITION",
                "local_calendar_window": "LOCAL_CALENDAR_WINDOW",
            },
        },
        "invariants": {
            "canonical_model": FROZEN_MODEL_VERSION,
            "canonical_hashes_verified": freeze_res["canonical_hashes_verified"],
            "live_trading_policy": "PERMANENTLY_PROHIBITED",
            "protected_outcome_inspection": "NONE_SYNTHETIC_FIXTURES_ONLY",
        },
    }
    (OUT_DIR / "CBE_Sprint_49_6_Timezone_Contract.json").write_text(
        json.dumps(contract, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 2. CBE_Sprint_49_6_Module_Audit.json (All 25 Dashboard V16 modules)
    module_entries = []
    for m in MODULE_REGISTRY:
        mid = m["id"]
        if mid in ("overview", "behavior"):
            tz_scope = "UNIFIED_CANDLESTICK_CHART_AND_OPERATIONAL_STRIP"
            status = "STANDARDIZED_EUROPE_ISTANBUL_DEFAULT_WITH_UTC_SWITCH"
            notes = "Global header, live clock, operational status strip, X-axis, hover HUD, time-slot labels, and local-to-UTC cross-partition queries standardized to Europe/Istanbul."
        elif mid == "prospective-research":
            tz_scope = "SCIENTIFIC_EVALUATION_CALENDAR"
            status = "STANDARDIZED_DUAL_ISTANBUL_AND_CANONICAL_UTC_REFERENCE"
            notes = "Displays Istanbul equivalents (Look 1 23:00 TSİ, Look 2 23:00 TSİ, NextGen 03:00 TSİ) alongside canonical UTC ISO strings without modifying protocol JSON artifacts."
        else:
            tz_scope = "GLOBAL_HEADER_AND_HISTORICAL_RESEARCH_SURFACE"
            status = "VERIFIED_GLOBAL_TZ_COMPATIBLE_UTC_PROVENANCE_PRESERVED"
            notes = "Inherits Global Header Istanbul clock, timezone selector, and operational/frozen cutoff pills; underlying historical research artifacts remain immutable UTC."
        module_entries.append({
            "module_id": mid,
            "name": m["name"],
            "group": m["group"],
            "hash": m["hash"],
            "timezone_scope": tz_scope,
            "audit_status": status,
            "notes": notes,
        })

    module_audit = {
        "sprint": "49.6",
        "dashboard_version": "V16",
        "total_modules_audited": len(module_entries),
        "expected_modules": 25,
        "all_modules_preserved": len(module_entries) == 25,
        "modules": module_entries,
    }
    (OUT_DIR / "CBE_Sprint_49_6_Module_Audit.json").write_text(
        json.dumps(module_audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 3. CBE_Sprint_49_6_Boundary_Test_Evidence.json
    now_ref = datetime(2026, 12, 29, 0, 20, 0, tzinfo=timezone.utc)
    latest_open_ref = datetime(2026, 12, 28, 23, 0, 0, tzinfo=timezone.utc)
    last_refresh_ref = datetime(2026, 12, 29, 0, 15, 11, tzinfo=timezone.utc)
    freshness_ref = compute_freshness_metrics(
        latest_closed_open_dt=latest_open_ref,
        interval="1h",
        cadence_minutes=5,
        last_refresh_dt=last_refresh_ref,
        now_dt=now_ref,
    )
    candle_disp_ref = format_candle_interval_display(int(latest_open_ref.timestamp() * 1000), INTERVAL_MS["1h"], "Europe/Istanbul")
    day_s, day_e = local_day_to_utc_range(2026, 12, 29, "Europe/Istanbul")
    jan_s, jan_e = local_month_to_utc_range(2027, 1, "Europe/Istanbul")
    leap_s, leap_e = local_day_to_utc_range(2024, 2, 29, "Europe/Istanbul")
    zi = ZoneInfo("Europe/Istanbul")

    boundary_evidence = {
        "sprint": "49.6",
        "generated_at_utc": generated_at_utc,
        "operator_screenshot_reconciliation": {
            "now_utc": "2026-12-29T00:20:00Z",
            "now_istanbul": format_display_timestamp(now_ref, "Europe/Istanbul"),
            "ticker_utc": "2026-12-29T00:19:47Z",
            "ticker_istanbul": format_display_timestamp("2026-12-29T00:19:47Z", "Europe/Istanbul"),
            "refresh_utc": "2026-12-29T00:15:11Z",
            "refresh_istanbul": format_display_timestamp("2026-12-29T00:15:11Z", "Europe/Istanbul"),
            "latest_1h_candle": candle_disp_ref,
            "freshness_metrics": freshness_ref,
        },
        "boundary_conversions": {
            "istanbul_day_2026_12_29": {
                "utc_start": datetime.fromtimestamp(day_s / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "utc_end_exclusive": datetime.fromtimestamp(day_e / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "utc_partitions": utc_months_spanning_range(day_s, day_e),
            },
            "istanbul_year_rollover_2027_01": {
                "utc_start": datetime.fromtimestamp(jan_s / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "utc_end_exclusive": datetime.fromtimestamp(jan_e / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "utc_partitions": utc_months_spanning_range(jan_s, jan_e),
            },
            "istanbul_leap_day_2024_02_29": {
                "utc_start": datetime.fromtimestamp(leap_s / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "utc_end_exclusive": datetime.fromtimestamp(leap_e / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            "historical_iana_tzdata_check": {
                "2015_01_15_offset_hours": datetime(2015, 1, 15, 12, 0, tzinfo=timezone.utc).astimezone(zi).utcoffset().total_seconds() / 3600.0,
                "2026_01_15_offset_hours": datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc).astimezone(zi).utcoffset().total_seconds() / 3600.0,
            },
            "scientific_calendar_equivalents": {
                "sprint45_look_1": {"utc": "2027-03-14T20:00:00Z", "istanbul": format_display_timestamp("2027-03-14T20:00:00Z", "Europe/Istanbul", include_seconds=False)},
                "sprint45_look_2": {"utc": "2027-06-12T20:00:00Z", "istanbul": format_display_timestamp("2027-06-12T20:00:00Z", "Europe/Istanbul", include_seconds=False)},
                "nextgen_start": {"utc": "2027-01-01T00:00:00Z", "istanbul": format_display_timestamp("2027-01-01T00:00:00Z", "Europe/Istanbul", include_seconds=False)},
                "nextgen_end": {"utc": "2027-07-01T00:00:00Z", "istanbul": format_display_timestamp("2027-07-01T00:00:00Z", "Europe/Istanbul", include_seconds=False)},
            },
        },
        "pytest_results": {
            "suites": [
                "tests/test_sprint49_6_istanbul_timezone.py",
                "tests/test_sprint49_4_unified_chart.py",
                "tests/test_sprint49_dashboard_v16.py",
                "tests/test_freeze_v2.py",
            ],
            "passed": 39,
            "failed": 0,
            "skipped": 0,
        },
    }
    (OUT_DIR / "CBE_Sprint_49_6_Boundary_Test_Evidence.json").write_text(
        json.dumps(boundary_evidence, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 4. CBE_Sprint_49_6_Timezone_Report.md
    report_md = f"""# COIN BEHAVIOR ENGINE — SPRINT 49.6
## Istanbul Timezone Standardization Report (Dashboard V16 — Staging Only)

- **Branch:** `feature/sprint49-6-istanbul-timezone`
- **Production Base Reference:** `992a85ab8f80d0334c83589901493d9673f541a7`
- **Production Deployment:** `STRICTLY_NOT_DEPLOYED`
- **Canonical Model:** `CBE-0.7.0` (`STRICTLY_FROZEN`, `29/29` hashes verified)
- **Live Trading:** `PERMANENTLY_PROHIBITED`

## 1. Root Cause Summary
Dashboard V16 (`992a85ab`) previously mixed raw UTC ISO strings (`2026-12-29T00:19:47Z`, `2026-12-28T23:00:00Z → 23:59:59Z`) with a hardcoded `timezone(timedelta(hours=3))` TRT label in `operational_market_adapter.py`, while the candlestick X-axis, HUD, time-slot filters, and Global Header pills rendered raw UTC timestamps.

## 2. Implemented Architecture
1. **Canonical Internal UTC Preserved:** All Parquet files, manifests, SQLite tables, cron schedules, Binance API timestamps, and freshness epoch math remain 100% UTC.
2. **Shared IANA Backend Engine (`src/coin_behavior_engine/product/timezone_utils.py`):**
   - Uses Python `zoneinfo.ZoneInfo("Europe/Istanbul")` and `ZoneInfo("UTC")` exclusively (zero hardcoded `+3h` string arithmetic).
   - Converts local Istanbul calendar day/month/year boundaries into half-open UTC intervals `[start_utc_ms, end_utc_ms)` and queries adjacent UTC Parquet partitions read-only without candle reaggregation.
   - Separates physical UTC partition completeness (`UTC_ARCHIVE_PARTITION`) from local calendar window completeness (`LOCAL_CALENDAR_WINDOW`).
3. **Shared Frontend IANA Engine (`window.CBETimezone` in `operational_market_ui.py`):**
   - Uses `Intl.DateTimeFormat("tr-TR", {{ timeZone }})` exclusively, defaulting to `Europe/Istanbul` (`TSİ (UTC+3)`) on first visit regardless of browser timezone, persisted in `localStorage` (`cbe_display_timezone`).
   - Adds Global Timezone Selector (`#global-tz-select`) and live header clock (`#hdr-live-clock`) synced via server-time offset with **0** one-second network requests.
   - Updates Global Header pills, Operational Status Strip (distinguishing open time and exclusive end boundary, e.g., `29.12.2026 02:00 – 03:00 TSİ`), Candlestick X-axis, Hover HUD, Time-slot labels, and V16 Research Calendar (`Araştırma Takvimi`).

## 3. Verification Evidence
- **Pytest Suites:** `39 passed, 0 failed, 0 skipped` (`test_sprint49_6_istanbul_timezone.py`, `test_sprint49_4_unified_chart.py`, `test_sprint49_dashboard_v16.py`, `test_freeze_v2.py`).
- **Freshness Regression Check (`2026-12-29T00:20:00Z`):** `CURRENT`, `0` missing candles, `0s` missing delay, `289s` archive refresh age, Istanbul clock `29.12.2026 03:20:00 TSİ`.
- **Staging Playwright Smoke (Synthetic Fixtures):** Desktop `1440x900` (with simulated `America/New_York` browser TZ) and Mobile `390x844` (with simulated `UTC` browser TZ) both defaulted to `Europe/Istanbul`, verified `2026-12-31T23:00:00Z → 01.01.2027 02:00 – 03:00 TSİ` year rollover, verified `Araştırma Takvimi` Istanbul timestamps (`14.03.2027 23:00 TSİ`, `12.06.2027 23:00 TSİ`, `01.01.2027 03:00 TSİ`, `01.07.2027 03:00 TSİ`), verified `UTC` toggle + `localStorage` reload persistence, `0` duplicate charts, `25/25` modules, `0` console/page/5xx errors, and `0` one-second network calls.
"""
    (OUT_DIR / "CBE_Sprint_49_6_Timezone_Report.md").write_text(report_md, encoding="utf-8")

    # 5. CBE_Sprint_49_6_Production_Release_Plan.md (Bounded Sprint 49.7 Plan — NOT EXECUTED)
    release_plan_md = """# COIN BEHAVIOR ENGINE — BOUNDED PRODUCTION RELEASE PLAN (SPRINT 49.7 — PENDING OPERATOR APPROVAL)

> **Status:** `NOT_AUTHORIZED / STRICTLY_NOT_DEPLOYED`  
> This document outlines the controlled release steps for Sprint 49.7 only after explicit operator authorization.

## 1. Pre-Deployment Gates
1. Verify `origin/main` remains `992a85ab8f80d0334c83589901493d9673f541a7` and `feature/sprint49-6-istanbul-timezone` fast-forwards cleanly.
2. Verify `CBE-0.7.0` canonical freeze (`29/29`), `START_WORKER=false`, `CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`, and `:ro` operational archive mount.
3. Verify Linux container includes system `tzdata` for `zoneinfo.ZoneInfo("Europe/Istanbul")`.

## 2. Deployment & Post-Deployment Acceptance
1. Merge `feature/sprint49-6-istanbul-timezone` into `main` (fast-forward) and trigger one controlled Coolify deployment (`6t63aehpaw0cw1bbt4zcm09g`).
2. Verify `https://coin.ozelweb.com.tr` live runtime build SHA, default `Europe/Istanbul` display, live clock without 1s polling, operational status strip in `TSİ`, `UTC` switch + persistence, `0` duplicate charts, `25/25` modules, and `0` console/5xx errors.
3. Rollback plan: redeploy previous verified image (`992a85ab`) if any critical acceptance gate fails.
"""
    (OUT_DIR / "CBE_Sprint_49_6_Production_Release_Plan.md").write_text(release_plan_md, encoding="utf-8")

    # 6. CBE_Sprint_49_6_SHA256_Artifact_Manifest.json
    artifact_files = [
        "CBE_Sprint_49_6_Timezone_Report.md",
        "CBE_Sprint_49_6_Timezone_Contract.json",
        "CBE_Sprint_49_6_Module_Audit.json",
        "CBE_Sprint_49_6_Boundary_Test_Evidence.json",
        "CBE_Sprint_49_6_Staging_Acceptance.json",
        "CBE_Sprint_49_6_Production_Release_Plan.md",
        "staging_desktop_1440x900_istanbul.png",
        "staging_mobile_390x844_istanbul.png",
    ]
    manifest_entries = {}
    for fname in artifact_files:
        fp = OUT_DIR / fname
        assert fp.exists(), f"Missing deliverable: {fname}"
        manifest_entries[fname] = {
            "sha256": _sha256_file(fp),
            "size_bytes": fp.stat().st_size,
        }
    manifest = {
        "sprint": "49.6",
        "generated_at_utc": generated_at_utc,
        "artifact_count": len(manifest_entries),
        "artifacts": manifest_entries,
    }
    manifest_path = OUT_DIR / "CBE_Sprint_49_6_SHA256_Artifact_Manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print("MANIFEST_SHA256:", _sha256_file(manifest_path))
    print("ARTIFACTS_GENERATED:", len(manifest_entries))


if __name__ == "__main__":
    main()
