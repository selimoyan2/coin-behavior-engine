# Coin Behavior Engine — Sprint 52 Final Research Report
## Multi-Scale Volatility Model Research, Feature Ablation & HAR-RV Competition

- **Branch:** `research/sprint52-multiscale-model-research`
- **Validation Type:** `RETROSPECTIVE_RESEARCH_ASSESSMENT` (assessment window `2026-07-01..2026-11-15T22:00Z` was previously examined in Sprints 47, 48, and 50; NOT an independent prospective holdout).
- **Feature Schema:** `NG-FEAT-2.0.0` (checksum `af15b7fed5d4030d93e1dcf256576a3f3d7471a25264db7c76da6bf93fc5247d`)
- **Protocol SHA256:** `3ebefa228629b20a7aa92901cfb04a986e07440b25002efdbf2eeddd98372a36` | **Pre-Assessment Selection SHA256:** `9586b81bb211ab4a2eadffad4e9db46f7f81371446a09983929b17c1b23e2afb`
- **Total Assessment Execution Time:** `23.82s`

## 1. Horizon Comparison Summary (Retrospective Assessment)

| Horizon | Selected Model | Group (k) | Alpha | Train N | Eval N | Cand RMSE | F0 RMSE | EWMA RMSE | HAR-RV RMSE | vs EWMA | vs HAR-RV | Holm p (HAR) | Holm p (EWMA) | Class |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| H4 | `CBE-NG-MS-H4-0.1.0-RESEARCH` | F2 (9) | 100.0 | 37913 | 3307 | 18.3919 | 18.5065 | 22.3033 | 18.8878 | +17.54% | +2.63% | 0.0098 | 0.0000 | `CLASS_B` |
| H12 | `CBE-NG-MS-H12-0.1.0-RESEARCH` | F2 (9) | 100.0 | 37897 | 3299 | 16.7894 | 17.0831 | 19.1136 | 17.0656 | +12.16% | +1.62% | 0.2328 | 0.0000 | `CLASS_C` |
| H24 | `CBE-NG-MS-H24-0.1.0-RESEARCH` | F2 (9) | 100.0 | 37873 | 3287 | 15.2421 | 15.7609 | 17.5607 | 15.4495 | +13.20% | +1.34% | 0.2328 | 0.0009 | `CLASS_C` |

## 2. Feature Ablation Summary (alpha=100.0, Common Retrospective Assessment Mask)

| Horizon | F0 (7) | F1 (3) | F2 (9) | F3 (22) | F4 (26) | HAR-RV OLS | EWMA |
|---|---|---|---|---|---|---|---|
| H4 | 18.5065 | 18.8869 | 18.3919 | 18.3538 | 18.3528 | 18.8878 | 22.3033 |
| H12 | 17.0831 | 17.0648 | 16.7894 | 16.7143 | 16.6894 | 17.0656 | 19.1136 |
| H24 | 15.7609 | 15.4493 | 15.2421 | 15.1203 | 15.0424 | 15.4495 | 17.5607 |
