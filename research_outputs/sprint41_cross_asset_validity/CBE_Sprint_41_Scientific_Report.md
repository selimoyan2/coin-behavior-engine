# COIN BEHAVIOR ENGINE — SPRINT 41
## CROSS-ASSET PREDICTIVE VALIDITY AND VOLATILITY SIGNAL TRANSFERABILITY SCIENTIFIC REPORT

**Execution Timestamp (UTC):** `2026-12-14T21:21:00Z`  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Research Branch:** `research/sprint41-cross-asset-validity` (isolated; zero production changes)  
**Pre-Registered Protocol Commit:** `29d9c6d58033a204af5007a79a2776c7c4c41f30`  
**Pre-Registered Protocol SHA-256:** `c101cf6f2c4798823fa3763532d7b90c1d2d87fb00fbc2cce83f6c8512f67a51`  
**Canonical Model:** `CBE-0.7.0 (STRICTLY_FROZEN)`  
**Live Trading Policy:** `PERMANENTLY_PROHIBITED`  
**Final Acceptance Decision:** `SPRINT41_CROSS_ASSET_RESEARCH_COMPLETE`

---

## 1. Executive Summary

Sprint 41 evaluated whether the BTC-derived `DERIVED_RESEARCH_CLASSIFIER` short-horizon volatility association (`4h` primary, `12h` secondary) and `4h` regime-conditioned volatility forecast transfer to `ETHUSDT`, `SOLUSDT`, and `BNBUSDT` (Binance Spot, `1h`) **without any asset-specific classifier parameter changes**, over the fixed Sprint 40 evaluation interval (`2026-11-15T22:00:00Z`–`2026-12-14T19:00:00Z`, `694` hourly bars).

All 9 confirmatory tests (6 cross-asset association tests + 3 paired 4h forecast-loss superiority tests vs causal EWMA $\lambda = 0.94$) were evaluated using **synchronized calendar-time moving-block bootstrap** (`block_length = max(h, 24)h`, `n_boot = 2000`, `seed = 42`) and controlled jointly via **Holm-Bonferroni FWER across $m = 9$ tests ($\alpha = 0.05$)**.

**Key Scientific Outcomes:**
- **Classifier Transferability (Association — 6 tests):** All 6 point estimates were positive (`+24.45%` to `+44.59%` annualized volatility), with **2 of 6 `REPLICATED`** under strict 9-test Holm FWER (`BNBUSDT_4h` `p_holm=0.0315`, `BNBUSDT_12h` `p_holm=0.0400`) and **4 of 6 `NOT_REPLICATED`** (`ETHUSDT_4h`/`12h` passed raw $p < 0.05$ and CI > 0 but missed Holm FWER at `p_holm=0.0725`; `SOLUSDT_4h`/`12h` had wider CIs crossing zero).
- **Forecast Transferability (4h vs Causal EWMA — 3 tests, `FIXED_CLASSIFIER_WITH_ASSET_LOCAL_CALIBRATION`):** All 3 assets achieved lower 4h point-estimate RMSE than causal EWMA (`-2.33%` to `-15.87%`). Under synchronized paired squared-error loss testing with 9-test Holm FWER:
  - `BNBUSDT`: **`SUPPORTED_INCREMENTAL_PREDICTIVE_VALUE`** (`38.46` vs `45.72` RMSE, `-15.87%`, `p_holm=0.0400`)
  - `ETHUSDT`: **`LOWER_RMSE_BUT_SUPERIORITY_UNPROVEN`** (`45.97` vs `53.80` RMSE, `-14.56%`, `p_raw=0.0100`, `p_holm=0.0600`)
  - `SOLUSDT`: **`LOWER_RMSE_BUT_SUPERIORITY_UNPROVEN`** (`49.27` vs `50.45` RMSE, `-2.33%`, `p_holm=0.3103`)
- **Cross-Asset Dependence Warning:** Hourly returns (`r = 0.86–0.90`) and 4h forward volatility (`r = 0.84–0.91`) are strongly correlated across BTC, ETH, SOL, and BNB during this 29-day window. Positive results represent **`CROSS_ASSET_GENERALIZATION` under shared market shocks**, NOT independent temporal confirmations.
- **Canonical Model Distinction:** These findings apply strictly to `DERIVED_RESEARCH_CLASSIFIER`, **NOT** to frozen canonical `CBE-0.7.0` weights. Directional predictive validity and economic trading validity remain **`NOT_ESTABLISHED`**.

---

## 2. Dataset Integrity & Provenance

- **Provider:** `https://data-api.binance.vision` (Binance Spot public `1h` klines only; zero credentials; zero futures/derivatives).
- **Coverage (`ETHUSDT`, `SOLUSDT`, `BNBUSDT`):** `2022-01-01T00:00:00Z` through `2026-12-14T19:00:00Z` (`43,411` closed 1h bars each; `0` duplicates, `0` misaligned, `0` incomplete, `0` synthetic candles; `1` shared historical Binance Spot maintenance gap at `2023-03-24T13:00:00Z` inside warm-up, `0` gaps inside the evaluation window).
- **Checksums (SHA-256):**
  - `ETHUSDT`: `bba7fa03c7f402d970945296095ada561b86215779fde4fe70d05025a29c85d5`
  - `SOLUSDT`: `fc8d77852bcf770d93c507b6c898e64e45c562c960379369b33e42277172a1e1`
  - `BNBUSDT`: `72813102550dda2a601092acaaec8e3f33b818256db0ec2bdc48c8cc8ddd480a`
  - `BTCUSDT` (reference, reused untouched): `a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778`
- **Prefix Invariance (Zero Look-Ahead):** `PASSED` for all 3 assets (`ETHUSDT`, `SOLUSDT`, `BNBUSDT`: `0` historical regime label mismatches when truncated at `2026-11-15T21:00:00Z`).

---

## 3. Cross-Asset Volatility Association Results (6 Tests, Joint Holm $m = 9$)

| Test ID | Tier | $n_{\text{HV}}$ / Total | HV Episodes | Hist $\Delta$ | Holdout $\Delta$ | 95% Sync Block CI | Raw $p$ | Holm-9 $p$ | Classification |
|---|---|---:|---:|---:|---:|---|---:|---:|---|
| `ETHUSDT_4h` | Primary | 165 / 690 | 7 | `+44.62%` | `+25.17%` | `[+4.72%, +48.48%]` | `0.0175` | `0.0725` | `NOT_REPLICATED` |
| `ETHUSDT_12h` | Secondary | 165 / 682 | 7 | `+47.61%` | `+32.91%` | `[+6.10%, +61.90%]` | `0.0145` | `0.0725` | `NOT_REPLICATED` |
| `SOLUSDT_4h` | Primary | 96 / 690 | 5 | `+56.11%` | `+24.45%` | `[-5.11%, +51.02%]` | `0.0430` | `0.1289` | `NOT_REPLICATED` |
| `SOLUSDT_12h` | Secondary | 96 / 682 | 5 | `+59.35%` | `+25.16%` | `[-9.56%, +56.28%]` | `0.0625` | `0.1289` | `NOT_REPLICATED` |
| `BNBUSDT_4h` | Primary | 165 / 690 | 5 | `+35.14%` | **`+33.76%`** | `[+13.91%, +52.82%]` | `0.0035` | **`0.0315`** | **`REPLICATED`** |
| `BNBUSDT_12h` | Secondary | 165 / 682 | 5 | `+37.65%` | **`+44.59%`** | `[+18.14%, +73.65%]` | `0.0055` | **`0.0400`** | **`REPLICATED`** |

---

## 4. Four-Hour Paired Forecast-Loss Comparison vs Causal EWMA ($\lambda = 0.94$, Joint Holm $m = 9$)

Calibration Policy: `FIXED_CLASSIFIER_WITH_ASSET_LOCAL_CALIBRATION` (asset-local historical conditional means fitted strictly on `2022-01..2026-11-15T21:00:00Z`).

| Asset | Regime RMSE | EWMA RMSE | Rel RMSE Adv | Paired SE Loss Diff | 95% Sync Block CI | Raw $p$ | Holm-9 $p$ | Verdict |
|---|---:|---:|---:|---:|---|---:|---:|---|
| `ETHUSDT` | `45.97` | `53.80` | `+14.56%` | `+781.35` | `[+230.37, +1385.71]` | `0.0100` | `0.0600` | `LOWER_RMSE_BUT_SUPERIORITY_UNPROVEN` |
| `SOLUSDT` | `49.27` | `50.45` | `+2.33%` | `+117.28` | `[-362.24, +531.50]` | `0.3103` | `0.3103` | `LOWER_RMSE_BUT_SUPERIORITY_UNPROVEN` |
| `BNBUSDT` | **`38.46`** | `45.72` | **`+15.87%`** | **`+610.94`** | `[+273.03, +1030.08]` | `0.0050` | **`0.0400`** | **`SUPPORTED_INCREMENTAL_PREDICTIVE_VALUE`** |

*(Reference BTCUSDT Sprint 40 4h RMSE: Regime `42.59` vs EWMA `46.30`, `+8.01%` relative advantage — used solely as reference, not included in Sprint 41 confirmatory tests.)*

---

## 5. Longer BTC 90-Day & 180-Day Prospective Research Plan

Documented in `CBE_Sprint_41_Prospective_Research_Plan.json` (not executed in Sprint 41; existing hourly cron untouched):
- **Next Evaluation Start (strictly after Sprint 40 cutoff):** `2026-12-14T20:00:00Z` (`1h`) / `2026-12-14T20:20:00Z` (`5m`).
- **90-Day Fixed Cutoff:** `2027-03-14T20:00:00Z` (`2,160` 1h bars) — zero peeking or early stopping.
- **180-Day Fixed Cutoff:** `2027-06-12T20:00:00Z` (`4,320` 1h bars) — zero peeking or early stopping.

---

## 6. Governance, Reproducibility & Integrity Confirmation

- **Canonical Model `CBE-0.7.0`:** `STRICTLY_FROZEN`, checksum `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`, `29/29` hashes verified.
- **Prior Artifacts & Immutable Datasets:** Sprint 37 (30 hypotheses), Sprint 40 artifacts, original BTC dataset (`1ff50222...55f14`), accepted Sprint 39 BTC snapshot (`a3e6cc88...c778`), prospective lockbox, and `cbe-080-live-capture` all preserved untouched.
- **Dashboard / Production / Live Trading:** Zero dashboard changes, zero production changes, zero production deployment, live trading permanently prohibited.
