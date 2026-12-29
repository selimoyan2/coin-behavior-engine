# Coin Behavior Engine — Sprint 53 Final Research Report
## Volatility Distribution Research: Log-Target, Smearing, Gamma GLM & Conditional Quantiles

- **Branch:** `research/sprint53-volatility-distribution-modeling`
- **Validation Type:** `RETROSPECTIVE_RESEARCH_ASSESSMENT` (assessment window `2026-07-01..2026-11-15T22:00Z` previously examined in Sprints 47, 48, 50, and 52).
- **Protocol SHA256:** `9e0341a75f87bb65c9dc4c4449dafbe3c184012b7e70f91e22788f5e6a994b77` | **Pre-Assessment Selection SHA256:** `c3d717470d3dbd286666c25529a80be3fbd04fef573b5062e4d485a209a730f0`
- **Stage 2 Runtime:** `1341.93s`

## 1. Point Forecast Comparison (Retrospective Assessment)

| Horizon | Selected | Model ID | Cand RMSE | F2 RMSE | HAR-RV RMSE | HAR-LOG RMSE | vs F2 | vs HAR-RV | vs HAR-LOG | Holm p (F2) | Holm p (HAR) | Bias | Disp | Ext-95 MAE Imp | Class |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| H4 | M3_F2_GAMMA_LOG_LINK | `CBE-NG-DIST-H4-0.1.0-RESEARCH` | 18.7657 | 18.3919 | 18.8878 | 18.8794 | -2.03% | +0.65% | +0.60% | 1.0000 | 1.0000 | +2.16 | 0.247 | -2.70% | `CLASS_D` |
| H12 | M2_F2_LOG_RIDGE_SMEARING | `CBE-NG-DIST-H12-0.1.0-RESEARCH` | 17.0259 | 16.7894 | 17.0656 | 17.0514 | -1.41% | +0.23% | +0.15% | 1.0000 | 1.0000 | +2.84 | 0.392 | -0.00% | `CLASS_D` |
| H24 | M2_F2_LOG_RIDGE_SMEARING | `CBE-NG-DIST-H24-0.1.0-RESEARCH` | 15.3840 | 15.2421 | 15.4495 | 15.4630 | -0.93% | +0.42% | +0.51% | 1.0000 | 1.0000 | +3.28 | 0.388 | -1.80% | `CLASS_D` |

## 2. Conditional Quantile Track (`q10 / q50 / q90`, Nominal 80% Interval)

| Horizon | Quantile Model | Mean Pinball | Coverage | Low Ex | High Ex | Mean Width | Interval Score | Raw Cross % | Class |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| H4 | `CBE-NG-Q-H4-0.1.0-RESEARCH` | 3.8634 | 0.7983 | 0.1098 | 0.0919 | 37.37 | 58.44 | 0.00% | `Q_RETROSPECTIVELY_PROMISING` |
| H12 | `CBE-NG-Q-H12-0.1.0-RESEARCH` | 3.7540 | 0.8227 | 0.0979 | 0.0794 | 38.11 | 56.12 | 0.00% | `Q_RETROSPECTIVELY_PROMISING` |
| H24 | `CBE-NG-Q-H24-0.1.0-RESEARCH` | 3.4934 | 0.8056 | 0.1120 | 0.0824 | 36.71 | 52.23 | 0.00% | `Q_RETROSPECTIVELY_PROMISING` |
