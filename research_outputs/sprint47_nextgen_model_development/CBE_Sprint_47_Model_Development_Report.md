# Coin Behavior Engine — Sprint 47 Historical Volatility Model Development Report

**Sprint:** `47 — NEXT-GENERATION VOLATILITY MODEL TRAINING AND CONTROLLED HISTORICAL MODEL COMPARISON`  
**Evidence Classification:** `RETROSPECTIVE_DEVELOPMENT_EVIDENCE` (`EXPLORATORY_HISTORICAL_ONLY` — NOT independent prospective validation)  
**Branch:** `research/sprint47-nextgen-model-development`  
**Scientific Base Commit:** `4936c6699a96232d154a2b66d2df703c93bbf1ce` (Sprint 46)  
**Accepted Production Reference:** `ea4daaec7f3dd9bed5d7e0e19111ed7152368a66` (Sprint 44.1)  
**Development Protocol Commit / SHA-256:** `f3905835ae7b886e93d0319137649d0c29631e8c` / `3b761eb2eff22c73f08c745ba44efdf9d4a06b7fa1b7fe9ecd4124ad8507f420`  
**Candidate Selection Commit:** `d4c1bce36fd373a8c89932c36fcd0ff19de3eedf`  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29`, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`  

---

## 1. Executive Summary

- **Candidate Advancement Decision:** **`SPRINT47_HISTORICAL_CANDIDATE_READY_FOR_AUDIT`**
- **Selected Model Identity:** **`CBE-NG-0.2.0-RESEARCH-CANDIDATE`** (`M1_RIDGE_A100`, `RIDGE_STANDARDIZED`, `ridge_alpha = 100.0`, `NG-FEAT-1.0.0`, artifact SHA-256 `242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa`).
- **Key Historical Development Results (`RETROSPECTIVE_DEVELOPMENT_EVIDENCE`):**
  - Across 3 expanding chronological folds (`2024`, `2025`, `H1 2026`), `M1_RIDGE_A100` achieved pooled RMSE **`23.0091`** (`+17.26%` vs EWMA `27.8085`, `3/3` folds beating EWMA, `0.0%` invalid raw predictions) and won via the pre-registered 1.0% complexity tie-breaking rule (`23.0091 <= 23.0392` ceiling vs GBDT `22.8111`).
  - On the locked Final Historical Assessment (`2026-07-01..2026-11-15T21:00Z`, `N = 3,306`), `M1_RIDGE_A100` achieved RMSE **`18.5090`** (`+17.02%` vs EWMA `22.3054`, also beating HAR-RV `18.8894`), paired squared-error diff `d_bar = +154.9478` (Newey-West HAC 95% CI `[+113.34, +196.56]`, `N_eff = 842.01`; circular block-bootstrap 95% CI `[+113.28, +202.43]`; non-overlapping 4h stride `+153.83`).
  - **All 11 Advancement Gates (A–K) PASSED**, including independent subprocess reload (`max_diff = 7.11e-15`) and batch/streaming parity (`2.13e-14`).
- **Sprint 45 Gate A Amendment v1:** Prepared in `CBE_Sprint_45_Amendment_v1.json` (`FIXED_PER_LOOK_BONFERRONI`: Look 1 $\alpha=0.005$, Look 2 $\alpha=0.020$, total $\le 0.025$ per primary hypothesis / $\le 0.05$ FWER). Verified **`0` hours** of Sprint 40 calibration boundary overlap (`max_open_origin = 2026-11-15T17:00Z`, `last_target_completion = 2026-11-15T21:59:59.999Z < 22:00Z`). Status: **`AMENDMENT_PREPARED_PENDING_OPERATOR_APPROVAL`**.

---

## 2. TABLE A — DEVELOPMENT FOLDS (2024 / 2025 / H1 2026)

| Model Identity | Configuration | Fold 1 RMSE | Fold 2 RMSE | Fold 3 RMSE | Pooled RMSE | Rel. Imp. vs EWMA | Folds Beating EWMA | Invalid Pred Rate | Selection Status |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `B0_UNCOND_MEAN` | BASELINE | 27.8664 | 24.9564 | 24.9579 | 26.1635 | +5.92% | 3/3 | 0.0% | BASELINE |
| `B1_TRAILING_24H` | BASELINE | 30.8903 | 26.4130 | 26.8039 | 28.3680 | -2.01% | 0/3 | 0.0% | BASELINE |
| `B2_CAUSAL_EWMA` | BASELINE (`lambda=0.94`) | 30.2388 | 25.9226 | 26.3128 | 27.8085 | 0.00% | 0/3 | 0.0% | BASELINE |
| `B3_S40_BINARY_REGIME` | BASELINE (fold-cal) | 27.3774 | 23.7078 | 24.1259 | 25.3232 | +8.94% | 3/3 | 0.0% | BASELINE |
| `B4_HAR_RV` | BASELINE (`24h/168h/720h`) | 25.9385 | 22.0599 | 22.5756 | 23.7891 | +14.45% | 3/3 | 0.0% | BASELINE |
| `M1_RIDGE_A1` | `ridge_alpha=1.0` | 24.9918 | 21.4365 | 21.8871 | 23.0141 | +17.24% | 3/3 | 0.0% | NOT_SELECTED |
| `M1_RIDGE_A10` | `ridge_alpha=10.0` | 24.9914 | 21.4353 | 21.8871 | 23.0134 | +17.24% | 3/3 | 0.0% | NOT_SELECTED |
| **`M1_RIDGE_A100`** | **`ridge_alpha=100.0`** | **24.9901** | **21.4251** | **21.8873** | **23.0091** | **+17.26%** | **3/3** | **0.0%** | **SELECTED_FOR_LOCKED_FINAL_ASSESSMENT** |
| `M2_ENET_A001_L02` | `alpha=0.01, l1=0.2` | 24.9907 | 21.4169 | 21.8892 | 23.0067 | +17.27% | 3/3 | 0.0% | NOT_SELECTED |
| `M2_ENET_A001_L05` | `alpha=0.01, l1=0.5` | 24.9905 | 21.4211 | 21.8880 | 23.0080 | +17.26% | 3/3 | 0.0% | NOT_SELECTED |
| `M2_ENET_A010_L02` | `alpha=0.10, l1=0.2` | 25.0260 | 21.4149 | 21.9337 | 23.0297 | +17.18% | 3/3 | 0.0% | NOT_SELECTED |
| `M2_ENET_A010_L05` | `alpha=0.10, l1=0.5` | 25.0146 | 21.4057 | 21.9182 | 23.0184 | +17.23% | 3/3 | 0.0% | NOT_SELECTED |
| `M3_GBDT_N50_D2` | `n=50, d=2, lr=0.05` | 25.1305 | 21.5408 | 22.0074 | 23.1361 | +16.80% | 3/3 | 0.0% | NOT_SELECTED |
| `M3_GBDT_N100_D2` | `n=100, d=2, lr=0.05` | 24.8734 | 21.2304 | 21.7772 | 22.8649 | +17.78% | 3/3 | 0.0% | NOT_SELECTED |
| `M3_GBDT_N100_D3` | `n=100, d=3, lr=0.05` | 24.8439 | 21.1587 | 21.7016 | 22.8111 | +17.97% | 3/3 | 0.0% | NOT_SELECTED |

---

## 3. TABLE B — LOCKED FINAL HISTORICAL ASSESSMENT (`2026-07-01..2026-11-15T21:00Z`)

| Model Identity | Eligible N | RMSE | MAE | Mean Signed Error | Rel. RMSE Imp. vs EWMA |
|---|---:|---:|---:|---:|---:|
| `B0_UNCOND_MEAN` | 3,306 | 21.8688 | 17.4607 | +9.1711 | +1.96% |
| `B1_TRAILING_24H` | 3,306 | 22.6566 | 16.4629 | +7.6353 | -1.57% |
| `B2_CAUSAL_EWMA` | 3,306 | 22.3054 | 16.7816 | +8.4828 | 0.00% |
| `B3_S40_BINARY_REGIME` | 3,306 | 21.2591 | 16.4558 | +7.6064 | +4.69% |
| `B4_HAR_RV` | 3,306 | 18.8894 | 12.7761 | +1.1495 | +15.31% |
| **`LOCKED_CANDIDATE_M1_RIDGE_A100` (`CBE-NG-0.2.0-RESEARCH-CANDIDATE`)** | **3,306** | **18.5090** | **12.7811** | **+1.9795** | **+17.02%** |

---

## 4. TABLE C — REGIME ROBUSTNESS (DESCRIPTIVE, LOCKED CANDIDATE ONLY)

| Regime | Eligible N | Candidate RMSE | EWMA RMSE | Rel. Improvement | Sample Adequacy |
|---|---:|---:|---:|---:|---|
| `HIGH_VOLATILITY` | 89 | 25.7813 | 49.5619 | +47.98% | SMALL_SAMPLE_DESCRIPTIVE_ONLY |
| `SIDEWAYS` | 1,509 | 18.5443 | 22.7017 | +18.31% | ADEQUATE |
| `TRENDING_BULL` | 126 | 32.9484 | 36.7187 | +10.27% | ADEQUATE |
| `TRENDING_BEAR` | 81 | 32.9544 | 33.7563 | +2.38% | SMALL_SAMPLE_DESCRIPTIVE_ONLY |
| `UNCERTAIN` | 1,475 | 14.7970 | 15.8963 | +6.92% | ADEQUATE |
| `POSSIBLE_REVERSAL` | 26 | 16.1562 | 22.8911 | +29.42% | SMALL_SAMPLE_DESCRIPTIVE_ONLY |

---

## 5. TABLE D — ADVANCEMENT GATES (A–K)

| Gate | Required Condition | Observed Result | Status |
|---|---|---|---|
| **A** | Functional integrity valid | Sprint 46/47 invariants verified | **PASS** |
| **B** | Pooled dev RMSE < EWMA | `+17.26%` (`23.0091` vs `27.8085`) | **PASS** |
| **C** | `>= 2/3` dev folds beat EWMA | `3/3` folds beat EWMA | **PASS** |
| **D** | Final assessment RMSE imp. `>= 5.0%` | `+17.02%` (`18.5090` vs `22.3054`) | **PASS** |
| **E** | Positive mean paired loss diff | `d_bar = +154.9478` (HAC 95% CI `[113.34, 196.56]`) | **PASS** |
| **F** | No material degradation vs HAR-RV (`<= 5%`) | `-2.01%` (candidate outperforms HAR-RV) | **PASS** |
| **G** | No silent fallback | `0` silent fallbacks | **PASS** |
| **H** | Complete non-executable JSON persistence | Saved `cbe_ng_model_artifact.json`, SHA-256 `242432c2...44fa` | **PASS** |
| **I** | Independent subprocess reload | `max_diff = 7.11e-15`, `stream_diff = 2.13e-14` | **PASS** |
| **J** | No protected data access | Max open `2026-11-15T21:00:00Z <= 2026-11-15T21:00:00Z` | **PASS** |
| **K** | No leakage or alignment issue | Strict 4h purge & common mask verified | **PASS** |
