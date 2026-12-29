# Coin Behavior Engine — Sprint 44 Production Truthfulness & API Provenance Hotfix Report (Track A)

**Sprint:** `44 — PRODUCTION TRUTHFULNESS AND API PROVENANCE HOTFIX (TRACK A)`  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Hotfix Base Commit:** `2109d9e167da9df5d705b7005db0dc986fa52173` (`origin/main`)  
**Sprint 43 Reference HEAD:** `50a154a7c84b133ed80aa046ed61b8e2992d0c8f` (`research/sprint43-functional-integrity-audit`)  
**Hotfix Branch:** `hotfix/sprint44-api-provenance`  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29` hashes verified, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`  

---

## 1. Summary of Authorized Track A Fixes (P1 / P2 / P3)

1. **P1 — Probability Provenance (`/api/v1/intelligence/probability-provenance`):**
   - Removed hardcoded `directional_probability_up = 0.54` (`MODEL_DERIVED`, `is_live_prediction = true`) and `expansion_probability_4h = 0.42` (`EMPIRICALLY_CALIBRATED`, `is_live_prediction = true`) from `src/coin_behavior_engine/product/intelligence_api.py`.
   - Replaced with fail-closed unavailable semantics: `value: null`, `available: false`, `is_live_prediction: false`, `provenance_type: "NOT_AVAILABLE"`, `reason_code: "NO_VALIDATED_LIVE_MODEL"`, `consumer_label: "Doğrulanmış canlı tahmin yok — Tahmin mevcut değil"`.
   - Preserved `tail_risk_probability` (`0.05`) and `jump_risk_probability` (`0.01`) as explicit `STATIC_FALLBACK_CONSTANT` (`is_live_prediction: false`).
2. **P2 — Static Market Fixture Removal (`/api/v1/intelligence/market-overview` & `/api/v1/intelligence/volatility`):**
   - Removed silent fallback to hardcoded `2026-09-23` price `63842.15` in `src/coin_behavior_engine/product/market_data_adapter.py` and `intelligence_api.py`.
   - When no verified atomic market snapshot is present, `/market-overview` returns `spot_price_usdt: null`, `available: false`, `provenance_type: "NOT_AVAILABLE"`, `reason_code: "NO_VERIFIED_CURRENT_MARKET_SNAPSHOT"`, `consumer_label: "Veri mevcut değil"`.
   - `/volatility` removes static `2026-09-23` values (`0.0042..0.0285`), sets all realized horizons to `null`, `provenance_type: "NOT_AVAILABLE"`, `volatility_kind: "REALIZED_HISTORICAL_VOLATILITY"`, `is_live_prediction: false`, strictly separating realized historical volatility from predicted future volatility.
3. **P3 — Worker Status Correction (`/health` & `get_engine_state()`):**
   - Updated `src/coin_behavior_engine/web/server.py` so `/health` derives `worker_status` from actual process state (`ACTIVE_WORKER`) and runtime env flags (`START_WORKER`, `CBE_PROSPECTIVE_OBSERVATION_ENABLED`), never trusting stale `"worker_status": "RUNNING"` in `current_state.json`.
   - When `START_WORKER=false` and `CBE_PROSPECTIVE_OBSERVATION_ENABLED=false`, `/health` returns `worker_status: "DISABLED"`, `worker_running: false`, `worker_configured_enabled: false`, `worker_state_source: "PRESERVED_HISTORICAL_STATE"`, `worker_last_processed_bar: "2026-10-23T21:15:00Z"`, `worker_status_label_tr: "Prospective Worker devre dışı"`, while preserving `current_state.json` unmodified.
4. **Task E — Targeted UI Consumer Hardening (`src/coin_behavior_engine/web/static/intelligence/client.js`):**
   - Added null-safe formatting so `null` probabilities render `"Tahmin mevcut değil"` (`"Doğrulanmış canlı tahmin yok"`) and `null` prices/volatility render `"Veri mevcut değil"` (never `0%`, `50%`, `54%`, `42%`, or `$0`), staying strictly under the 25 KB payload budget (`25,112` bytes).

---

## 2. Before / After API Contract Summary

- **`GET /api/v1/intelligence/probability-provenance`**
  - *Before:* `directional_probability_up = {value: 0.54, provenance_type: "MODEL_DERIVED", is_live_prediction: true}`, `expansion_probability_4h = {value: 0.42, provenance_type: "EMPIRICALLY_CALIBRATED", is_live_prediction: true}`.
  - *After:* Both return `{value: null, available: false, provenance_type: "NOT_AVAILABLE", is_live_prediction: false, reason_code: "NO_VALIDATED_LIVE_MODEL"}`.
- **`GET /api/v1/intelligence/market-overview`**
  - *Before:* `{spot_price_usdt: 63842.15, bar_timestamp_utc: "2026-09-23T20:20:00Z", evidence_classification: "FACTUAL_MARKET_DATA"}`.
  - *After (no live atomic snapshot):* `{spot_price_usdt: null, bar_timestamp_utc: null, available: false, provenance_type: "NOT_AVAILABLE", reason_code: "NO_VERIFIED_CURRENT_MARKET_SNAPSHOT", evidence_classification: "NOT_AVAILABLE"}`.
- **`GET /api/v1/intelligence/volatility`**
  - *Before:* `{realized_volatility: {15m: 0.0042, 1h: 0.0085, 4h: 0.0152, 24h: 0.0285}, evidence_classification: "FACTUAL_MARKET_DATA"}`.
  - *After:* `{realized_volatility: {15m: null, 1h: null, 4h: null, 24h: null}, volatility_kind: "REALIZED_HISTORICAL_VOLATILITY", available: false, provenance_type: "NOT_AVAILABLE", is_live_prediction: false}`.
- **`GET /health`**
  - *Before:* `{worker_status: "RUNNING", last_processed_bar: "2026-10-23T21:15:00Z"}` (from stale `current_state.json`).
  - *After (`START_WORKER=false`):* `{worker_status: "DISABLED", worker_running: false, worker_configured_enabled: false, worker_state_source: "PRESERVED_HISTORICAL_STATE", worker_last_processed_bar: "2026-10-23T21:15:00Z", worker_status_label_tr: "Prospective Worker devre dışı", historical_worker_state_preserved: true}`.

---

## 3. Verification & Staging Acceptance

- **Focused Pytest Suites:** **`46 passed, 0 skipped, 0 failed`** (`test_sprint44_api_provenance_hotfix.py` 7/7, `test_sprint10_03_market_intelligence_api.py` 17/17, `test_sprint10_04_frontend_and_provenance.py` 13/13 including Node.js `verify_frontend_client.js` & 25 KB budget, `test_freeze_v2.py` 9/9).
- **Isolated Local Staging Acceptance (`127.0.0.1:18444`, `START_WORKER=false`, `CBE_ENV=staging`):**
  - `/health`: `worker_status = "DISABLED"`, `worker_running = false`.
  - `/api/v1/intelligence/*`: zero fake live probabilities, zero static `63842.15` prices, `REALIZED_HISTORICAL_VOLATILITY` labeled cleanly.
  - Playwright smoke across `/intelligence` + all **23/23** Dashboard V15 modules: **`0` unexpected browser console errors**, **`0` page errors**, **`0` critical network errors (5xx)**.
- **Unresolved Limitations (Outside Track A Scope):**
  - Dormant canonical Defects A and B remain intentionally untouched (Tracks B & C).
  - `/api/v1/intelligence/freshness` still reports historical `2026-09-23` pipeline timestamps as `STALE_DATA` (truthfully labeled stale); wiring live hourly archive metadata into `/intelligence` requires separate authorization without touching future holdout windows.
