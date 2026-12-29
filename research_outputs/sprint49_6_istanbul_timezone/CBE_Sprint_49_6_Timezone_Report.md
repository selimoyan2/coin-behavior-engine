# COIN BEHAVIOR ENGINE — SPRINT 49.6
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
   - Uses `Intl.DateTimeFormat("tr-TR", { timeZone })` exclusively, defaulting to `Europe/Istanbul` (`TSİ (UTC+3)`) on first visit regardless of browser timezone, persisted in `localStorage` (`cbe_display_timezone`).
   - Adds Global Timezone Selector (`#global-tz-select`) and live header clock (`#hdr-live-clock`) synced via server-time offset with **0** one-second network requests.
   - Updates Global Header pills, Operational Status Strip (distinguishing open time and exclusive end boundary, e.g., `29.12.2026 02:00 – 03:00 TSİ`), Candlestick X-axis, Hover HUD, Time-slot labels, and V16 Research Calendar (`Araştırma Takvimi`).

## 3. Verification Evidence
- **Pytest Suites:** `39 passed, 0 failed, 0 skipped` (`test_sprint49_6_istanbul_timezone.py`, `test_sprint49_4_unified_chart.py`, `test_sprint49_dashboard_v16.py`, `test_freeze_v2.py`).
- **Freshness Regression Check (`2026-12-29T00:20:00Z`):** `CURRENT`, `0` missing candles, `0s` missing delay, `289s` archive refresh age, Istanbul clock `29.12.2026 03:20:00 TSİ`.
- **Staging Playwright Smoke (Synthetic Fixtures):** Desktop `1440x900` (with simulated `America/New_York` browser TZ) and Mobile `390x844` (with simulated `UTC` browser TZ) both defaulted to `Europe/Istanbul`, verified `2026-12-31T23:00:00Z → 01.01.2027 02:00 – 03:00 TSİ` year rollover, verified `Araştırma Takvimi` Istanbul timestamps (`14.03.2027 23:00 TSİ`, `12.06.2027 23:00 TSİ`, `01.01.2027 03:00 TSİ`, `01.07.2027 03:00 TSİ`), verified `UTC` toggle + `localStorage` reload persistence, `0` duplicate charts, `25/25` modules, `0` console/page/5xx errors, and `0` one-second network calls.
