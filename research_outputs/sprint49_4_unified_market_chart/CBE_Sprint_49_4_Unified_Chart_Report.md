# Coin Behavior Engine — Sprint 49.4 Final Report
## Unified Historical & Live Market Chart (Dashboard V16 UI Consolidation & Data Consistency)

- **Branch:** `feature/sprint49-4-unified-market-chart`
- **Production Base Commit:** `720ce63523b0e0fed2728560445a3de82ffbe8b2`
- **Dashboard Version:** `V16` (`25/25` modules preserved)
- **Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29` hashes verified)
- **Production Deployment:** `STRICTLY_NOT_DEPLOYED` (staging only)
- **Live Trading Policy:** `PERMANENTLY_PROHIBITED` (`5/5` HTTP `403` verified)
- **Acceptance Decision:** `SPRINT49_4_UNIFIED_MARKET_CHART_STAGING_ACCEPTED`

---

## 1. Summary of Changes

1. **Mandatory UI Consolidation (Zero Duplicate Chart):**
   - Removed the redundant Sprint 49.2 standalone upper line chart (`#operational-market-panel`, `#op-chart-svg`, `#op-data-source-select`) completely.
   - Integrated a compact live operational status strip (`#unified-live-status-strip`) directly inside the existing advanced candlestick chart panel (`#unified-chart-panel`), displaying current BTCUSDT spot price, latest closed candle open/close UTC + TRT, last archive refresh + age, missing-candle delay, auto-update status, and freshness badge.
   - Placed the Data Source Selector (`#candle-source-select` / `#candle-source-select-2`: `Güncel Piyasa Arşivi (Otomatik Güncellenir)` default vs `Sabit Bilimsel Araştırma Arşivi`) directly inside the existing candlestick chart toolbar so switching sources updates the **same** candlestick chart instance.
   - Preserved all advanced candlestick features: OHLC + volume bars, `5m / 15m / 1h / 4h / 1d`, year/month/day/hour/bar-count controls, step month/day, zoom/pan/reset, latest navigation, hover HUD, and macro event pins.

2. **Read-Only Logical Market History Resolver (`2022-01` through Latest Operational Candle):**
   - Solved the 2-month coverage limitation (`2026-11..2026-12` only) without modifying or physically merging immutable scientific datasets.
   - `OperationalMarketDataAdapter` now serves `source="operational"` by combining read-only immutable historical base segments (`2022-01..2026-10`, `segment_source=IMMUTABLE_SCIENTIFIC_HISTORICAL_BASE`) with operational refreshed partitions (`2026-11+`, `segment_source=OPERATIONAL_REFRESHED_ARCHIVE`), applying deterministic overlap precedence on `2026-11` (operational full month wins over partial frozen Nov 15 snapshot).
   - `source="frozen"` remains strictly isolated to immutable `cbe-manifest-v2-73a6212acca3` (`2022-01..2026-11-15`).
   - Wired `?source=operational|frozen` into `/api/v1/product/available-dates` and `/api/v1/product/historical-candles` while keeping full backward compatibility when `source` is omitted.

3. **Freshness, Time Semantics & Archive Classification Hardening:**
   - Implemented `compute_freshness_metrics()` separating candle open time, candle close time, latest expected closed candle open time, missing-candle delay (`missing_candle_delay_seconds`, `missing_closed_candles_count`), and archive refresh age (`archive_refresh_age_seconds`). A healthy `1h` bar opened at `22:00Z` (closed `22:59:59Z`) checked at `23:05Z` reports `0` missing-candle delay and `CURRENT`.
   - Added `generation_consistent` check comparing `refresh_manifest.json` latest closed candle against actual parquet partitions.
   - Replaced obsolete `HOURLY_REFRESHED_MARKET_ARCHIVE` classification in `sprint39_1_refresh_service.py` with cadence-independent `INCREMENTAL_OPERATIONAL_MARKET_ARCHIVE`.

4. **Global Header Truthfulness Fix:**
   - Fixed root cause in `get_runtime_git_revision()` where stale `build_metadata.json` (`5ae49c66`) took precedence over runtime env (`SOURCE_COMMIT` / `CBE_SOURCE_COMMIT`) and live `.git/HEAD`.
   - Global Header now displays verified `actual_runtime_source_commit` (`Build: 720ce635` in staging) and cleanly separates `Güncel Piyasa Son Mumu` from `Sabit Bilimsel Arşiv Kesim` (`2026-11-15 21:15 UTC`).

5. **Regime Safety:**
   - Operational candles without validated historical regime labels display `Rejim bilgisi mevcut değil` (`regime=null`, `regime_available=false`); zero fabricated regimes, zero model inference.

---

## 2. Verification Evidence

- **Focused Pytest Suite:** `26 passed, 0 skipped, 0 failed` (`tests/test_sprint49_4_unified_chart.py`, `tests/test_sprint49_2_live_market_data.py`, `tests/test_freeze_v2.py` — `29/29` canonical hashes verified, `5/5` live-trading HTTP `403` verified).
- **Staging Browser Smoke (Playwright Chromium):**
  - `duplicate_upper_chart_count: 0` (desktop & mobile)
  - `dashboard_modules_count: 25/25`
  - `console_errors: 0`, `page_errors: 0`, `http_5xx: 0`
  - Default load displays `2026-12` operational candles on the unified advanced candlestick chart (`Rejim bilgisi mevcut değil`).
  - Switching year to `2022` renders `2022-12` on the same chart.
  - Switching source to `frozen` renders `2026-11` (`SABİT BİLİMSEL ARAŞTIRMA ARŞİVİ`) on the same chart.
  - Synthetic `2027-01` rollover detected and rendered automatically without page reload (`rollover_auto_month_without_reload: 2027-01`).
  - Historical `2022-12` selection preserved across background auto-refresh (`historical_selection_preserved: true`).
- **5 Staging Screenshots Captured:**
  1. `screenshots/s49_4_unified_december.png`
  2. `screenshots/s49_4_unified_2022.png`
  3. `screenshots/s49_4_unified_frozen.png`
  4. `screenshots/s49_4_unified_jan2027_rollover.png`
  5. `screenshots/s49_4_unified_mobile.png`

---

## 3. Concise Sprint 49.5 Controlled Production Release Plan

1. **Preflight & Rollback Tagging:** Verify `origin/main == 720ce63523b0e0fed2728560445a3de82ffbe8b2`, fast-forward ancestry of `feature/sprint49-4-unified-market-chart`, `29/29` canonical hashes, and tag current production Docker image for instant rollback.
2. **Controlled Integration & Single Coolify Deployment:** Fast-forward merge `feature/sprint49-4-unified-market-chart` to `main`, push to `origin/main`, trigger one Coolify deployment (`6t63aehpaw0cw1bbt4zcm09g`) preserving existing `:ro` operational archive mount, `CBE_OPERATIONAL_ARCHIVE_DIR`, and `*/5 * * * *` cron.
3. **Production Runtime Acceptance:** Verify `https://coin.ozelweb.com.tr` displays ONE unified advanced candlestick chart (zero duplicate upper chart), updated header `Build:` matching deployed commit, `2022-01`..present coverage with December 2026 operational candles by default, `25/25` modules, `0` console/5xx errors, and `5/5` live-trading HTTP `403`.
