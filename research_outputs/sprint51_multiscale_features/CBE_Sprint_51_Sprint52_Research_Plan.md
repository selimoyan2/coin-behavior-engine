# Sprint 52 Research Plan — Multi-Scale Feature Ablation for 4h, 12h & 24h Volatility

> **Governance Note:** This is a pre-registered research plan only. Sprint 52 is NOT executed in Sprint 51. No protected prospective data (`>= 2026-11-15T22:00:00Z`) may be accessed.

## 1. Objective
Evaluate whether adding multi-scale causal volatility features (`NG-FEAT-2.0.0`, checksum `af15b7fed5d4030d93e1dcf256576a3f3d7471a25264db7c76da6bf93fc5247d`) provides statistically reliable historical predictive value over both **Causal EWMA** and **HAR-RV** across three separate horizons: `4h`, `12h`, and `24h` forward realized volatility (annualized %).

## 2. Fixed Ablation Design (Pre-Declared, Zero Target-Based Selection)
Evaluate the exact 5 deduplicated feature sets from `CBE_Sprint_51_Ablation_Contract.json`:
- `F0 = G0` (7 features — `NG-FEAT-1.0.0` baseline)
- `F1 = G1` (3 features — HAR-RV daily/weekly/monthly)
- `F2 = G0 + G1` (9 deduplicated features — isolates improvement from adding HAR-compatible scales)
- `F3 = G0 + G1 + G2 + G3` (22 deduplicated features — tests improvement beyond HAR-RV from multi-scale RV, term structure, and expansion/compression)
- `F4 = G0 + G1 + G2 + G3 + G4` (26 deduplicated features — tests incremental contribution of multi-scale log-return momentum)

## 3. Validation Protocol & Leakage Controls
- **Dataset:** Immutable `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`<= 2026-11-15T21:00:00Z`).
- **Chronological Development Folds:** Expanding/rolling pre-assessment folds (`2024`, `2025`, `H1 2026`) with strictly purged target boundaries (`>= horizon_hours` purge gap between train end and validation start so no target window overlaps).
- **Identical Assessment Masks:** All models (`F0..F4`), Causal EWMA, and HAR-RV must be evaluated on the exact same `feature_available & target_available` observation mask (`MINIMUM_WARMUP_BARS = 744`).
- **Matched Benchmarks:** Causal EWMA (`lambda=0.94`) and OLS HAR-RV (`har_rv_daily_24h`, `har_rv_weekly_168h`, `har_rv_monthly_720h`) refit per fold strictly on training rows.
- **Statistical Inference:** Dependence-aware paired loss differentials (`SE_HAR_RV - SE_CANDIDATE`) using Newey-West HAC variance estimation (bandwidth >= horizon) + stationary block bootstrap, with Holm-Bonferroni multiple-testing control across `(horizon x ablation_set)` families.
- **Calibration Diagnostics:** Slope/intercept Mincer-Zarnowitz calibration, QLIKE loss alongside RMSE/MAE, and volatility-decile reliability curves separately for `4h`, `12h`, and `24h`.
- **Historical Assessment Reuse Disclosure:** Any reuse of the `2026-07-01..2026-11-15` historical assessment window must be explicitly disclosed as `REUSED_HISTORICAL_ASSESSMENT_NOT_INDEPENDENT_PROSPECTIVE_VALIDATION`.
