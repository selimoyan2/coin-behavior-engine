# Coin Behavior Engine — Sprint 46 Next-Generation Research Model Architecture Report

**Sprint:** `46 — NEXT-GENERATION RESEARCH MODEL ARCHITECTURE (CAUSAL INFERENCE, TRAINING AND MODEL PERSISTENCE)`  
**New Research Model Identity:** `CBE-NG-0.1.0-DEV` (`ARCHITECTURE_DEVELOPMENT_ONLY`)  
**Package Path:** `src/coin_behavior_engine/research/nextgen/`  
**Scientific Base Commit:** `dbc75ccb398398a2fd1a73905ca32cbbcce09943` (Sprint 45)  
**Accepted Production Reference:** `ea4daaec7f3dd9bed5d7e0e19111ed7152368a66` (Sprint 44.1)  
**Branch:** `research/sprint46-nextgen-architecture`  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29` hashes verified, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`  

---

## 1. Executive Summary

Sprint 46 delivers an isolated, independently versioned next-generation research architecture (`CBE-NG-0.1.0-DEV`) under `src/coin_behavior_engine/research/nextgen/` that eliminates the two dormant structural defects discovered in Sprints 42–43 **without modifying frozen canonical `CBE-0.7.0`, production APIs, or Dashboard V15**:

1. **Defect A Resolved by Design (`regimes.py`):** Context preparation, threshold calibration, regime classification, and single-bar streaming inference are strictly separated. Population percentiles are **never** computed from a single incoming bar; insufficient warm-up context returns `NOT_AVAILABLE_INSUFFICIENT_CONTEXT` (zero `DELEVERAGING_STRESS` collapse), with **100% exact categorical parity** between `classify_regimes_batch()` and `StreamingRegimeClassifier`.
2. **Defect B Resolved by Design (`training.py` & `persistence.py`):** `fit_volatility_4h_model()` fails closed with `FAILED_MISSING_REQUIRED_TARGET` when targets are absent and `FAILED_EMPTY_MODEL_ARTIFACT` if parameters are missing/non-finite. Models serialize atomically to non-executable JSON (`CBE-NG-ARTIFACT-V1.0`) with full SHA-256 payload checksums, schema version/checksum checks, and strict fail-closed loading (`ModelArtifactError` on corruption or mismatch; zero silent fallbacks).
3. **Independent Subprocess Reload & Parity Verified:** A separate Python subprocess (`subprocess.run([sys.executable, ...])`) loaded the persisted artifact and reproduced batch and streaming predictions to `< 1e-10` numerical tolerance and `100%` exact regime parity.
4. **Bounded 30-Day Real Historical Development Integration (`FUNCTIONAL_INTEGRATION_ONLY`):** Executed end-to-end on `BTCUSDT_1H_2026_09_TO_2026_10_DEV_SLICE` (`864` 1h bars, max open `2026-10-31T23:00:00Z`, strictly `< 2026-11-15T22:00:00Z`; `620` training samples, max training outcome `2026-10-23T00:00:00Z`, artifact checksum `a5477841...e40`). This verifies functional integration only and makes **no** predictive superiority, directional, or trading claims.
5. **Gate A (Sprint 45 Statistical Review):** Completed in `CBE_Sprint_46_Protocol_Review_Addendum.md` without modifying any Sprint 45 artifact. Identified that Sprint 45's data-dependent clipped information fraction `t1 = clip(I1/I_max, 0.15, 0.95)` requires a conservative operator-approved amendment (e.g., fixed per-look Bonferroni $\alpha_1=0.005, \alpha_2=0.020$) before formal lock (`SPRINT45_FORMAL_LOCK_STATUS: OPERATOR_AMENDMENT_APPROVAL_REQUIRED`).
6. **Post-Sprint 44.1 Hourly Archive Refresh Verified:** `2026-12-28T13:05:14Z` (`last_error: null`, `17` new candles, `5m: 13:00Z`, `1h: 12:00Z`, `NO_LOCK`, cron `active`).
