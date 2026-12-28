# Coin Behavior Engine — Sprint 43 Canonical Functional Integrity, Production Impact & Forensic Audit Report

**Sprint:** `43 — CANONICAL FUNCTIONAL INTEGRITY, PRODUCTION IMPACT AND FORENSIC AUDIT`  
**Audit Type:** `TARGETED_FORENSIC_AND_FUNCTIONAL_AUDIT` (`AUDIT ONLY — ZERO FIXES, ZERO DEPLOYMENTS`)  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Branch:** `research/sprint43-functional-integrity-audit`  
**Base Commit:** `1e2104d4d69e39e25d08952cc82797b033a61cbf`  
**Actual Production Commit:** `2109d9e167da9df5d705b7005db0dc986fa52173` (source `5ae49c66afb8558e03b2d60fc3ea9178a9137034`, container `bb2d91f51a4a`, `Up 13 days (healthy)`)  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`FREEZE_VERIFIED`, `29/29`, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`  

---

## 1. Executive Summary

1. **Defect A (`UnifiedMarketStateEngine.predict_bar()` single-row percentile collapse):** **REPRODUCED & DORMANT IN ACTIVE PRODUCTION (`P2`).** Zero active production API endpoints or Dashboard V15 modules invoke `predict_bar()`. `ProspectiveWorker` is stopped (`START_WORKER=false`; last bar `2026-10-23T21:15:00Z`). Where historical worker states are surfaced (`/api/v1/intelligence/market-regime`, `dashboard_api.py:2482-2513`, `dashboard_ui.py:1124`, `predictive_validity_ui.py:278`), raw `DELEVERAGING_STRESS` is already fail-closed suppressed to `UNKNOWN`.
2. **Defect B (Empty fitted submodels in `cbe_070_canonical_frozen_lockbox.pkl`):** **REPRODUCED & DORMANT IN ACTIVE PRODUCTION (`P2`).** Sprint 07 (`research.py`) fit `UnifiedMarketStateEngine` in memory without serializing weights; `ProspectiveWorker` set `is_fitted = True` without loading weights; Sprint 34.1 (`export_frozen_canonical_lockbox.py`) ran `fit_discovery()` on feature-only 1h data lacking `fwd_vol_*`/`fwd_abs_ret_*` target columns, silently serializing empty dicts (`vol_models['U0'] == {}`, `tail_models == {}`, `jump_models == {}`). Zero active production routes invoke `predict_bar()` or `predict_batch_volatility()`.
3. **CRITICAL ACTIVE PRODUCTION FINDING (`P1` — Misleading Predictive Label in Public API):** Live endpoint `https://coin.ozelweb.com.tr/api/v1/intelligence/probability-provenance` (`intelligence_api.py:697-710`) returns hardcoded static values `directional_probability_up = 0.54` (`provenance_type = "MODEL_DERIVED"`, `is_live_prediction = true`) and `expansion_probability_4h = 0.42` (`provenance_type = "EMPIRICALLY_CALIBRATED"`, `is_live_prediction = true`), even though `ProspectiveWorker` is stopped, `CBE-0.7.0` hardcodes `p_up = 0.50` (`UNVERIFIED_DIRECTIONAL_EDGE_QUARANTINED`), and directional predictability is `NOT_ESTABLISHED`. Additionally, `/api/v1/intelligence/market-overview` and `/volatility` serve static `2026-09-23` fixture values (`spot_price_usdt = 63842.15`) labeled `FACTUAL_MARKET_DATA` (`P2`), and `/health` reports stale `worker_status: "RUNNING"` from `current_state.json` despite `START_WORKER=false` (`P3`).
4. **RMSE Reconciliation (Task F):** **`EXPLAINED_OTHER_METHODOLOGICAL_DIFFERENCE`** — Sprint 40 (`42.5917`) used a 2-state binary conditional mean (`HIGH_VOLATILITY` vs `non-HIGH_VOLATILITY`), whereas Sprint 42 (`42.0319`) used a 6-state full-regime conditional mean on the exact same `N = 690` evaluation observations and identical EWMA RMSE (`46.3004`).
5. **Protected Archive Refresh Health (Task G):** **HEALTHY.** Cron `5 * * * *` on `srv1114257` succeeded `30/30` recent hourly runs; latest run `2026-12-28T11:05:07Z..11:05:14Z` (`7s`, `last_error: null`, `17` new candles, lock cleanly released, `57G` free disk). Zero future price values or outcomes were inspected.

---

## 2. Defect A & Defect B Forensic Summary

- **Defect A (`engine.py:521-522 -> 362-415`):** `dummy_df = pd.DataFrame([bar])` passed to `_classify_market_states_series()` produces `np.nanpercentile([x], q) == x`, making `cond_delev = (oi_chg <= oi_drop_p05) & (basis <= basis_p05)` identically `True` (`0.0 <= 0.0`). Deterministic 100% collapse to `DELEVERAGING_STRESS` verified on small isolated fixtures.
- **Defect B (`export_frozen_canonical_lockbox.py:24-27` + `engine.py:246-315`):** `CanonicalModelResearchBridge.extract_features()` computes features only (no `fwd_vol_*` or `fwd_abs_ret_*`). Every `if target_col in df.columns:` branch in `fit_discovery()` evaluated `False`, producing empty `vol_models`, `tail_models`, and `jump_models` in `cbe_070_canonical_frozen_lockbox.pkl` (`3e089ffe...fabd`). In `predict_bar()`, missing models silently fall back to `bar['volatility_realized_24h']` (`HISTORICAL_VALUE_PASSTHROUGH`), `p_tail = 0.05`, and `p_jump = 0.01` (`FALLBACK_ESTIMATE`).

---

## 3. Production Impact & Scientific Claim Provenance

- **23 Dashboard V15 Modules Audited:** `22/23` have `NONE` impact from Defects A/B (`operations` has `P3` stale `worker_status` telemetry in `/health`). Every Dashboard V15 predictive validity view explicitly displays `CANONICAL_PARITY_NOT_ESTABLISHED` and suppresses `DELEVERAGING_STRESS` to `UNKNOWN`.
- **Mounted `/api/v1/intelligence/*` Endpoints Audited:**
  - `/api/v1/intelligence/market-regime`: `NONE` (fail-closed suppressed to `UNKNOWN`).
  - `/api/v1/intelligence/probability-provenance`: **`P1` (`MISATTRIBUTED_MODEL_IDENTITY`)** — static `0.54` / `0.42` labeled `MODEL_DERIVED` and `is_live_prediction: true`.
  - `/api/v1/intelligence/market-overview` & `/volatility`: **`P2` (`REQUIRES_QUALIFICATION`)** — static `2026-09-23` fixture labeled `FACTUAL_MARKET_DATA`.
- **Prior Scientific Reports (Sprints 37, 38, 40, 41, 42):** All `SUPPORTED_AS_REPORTED` — none misattribute `DERIVED_RESEARCH_CLASSIFIER` results to `CBE-0.7.0`.

---

## 4. Future Holdout & Remediation Plan Summary

- **Protected Windows Preserved:** `[2026-12-14T20:00:00Z, 2027-03-14T20:00:00Z)` (`2,160` 1h bars) and `[2026-12-14T20:00:00Z, 2027-06-12T20:00:00Z)` (`4,320` 1h bars). Zero future outcome inspection.
- **Sequential Policy Completeness:** Partially specified; before `2027-03-14T20:00:00Z`, lock primary hypothesis subset, `N_eff` information fraction rule, boundary censoring policy, and quantitative promotion criteria (Track D).
- **Recommended Next Step:** **Execute Track A (Operator-Approved Minimal Production API Transparency Hotfix)** to remove the `P1` misleading `is_live_prediction: true` / `MODEL_DERIVED` labels from `/api/v1/intelligence/probability-provenance` and reconcile `/health` `worker_status`, while keeping `CBE-0.7.0` strictly frozen and continuing to protect the untouched 90d/180d BTCUSDT window.
