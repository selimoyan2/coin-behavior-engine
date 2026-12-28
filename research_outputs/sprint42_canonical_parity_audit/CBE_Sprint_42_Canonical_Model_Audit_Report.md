# Coin Behavior Engine — Sprint 42 Canonical Model Parity & Predictive Value Audit Report

**Sprint:** `42 — CANONICAL MODEL PARITY AND PREDICTIVE VALUE AUDIT`  
**Audit Classification:** `RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT` (`NOT_CONFIRMATORY_OUT_OF_SAMPLE`)  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Branch:** `research/sprint42-canonical-parity-audit`  
**Base Commit:** `69bf3d6a61eb467f99d2123263e3506df3d025bf`  
**Pre-Registered Protocol Commit:** `016f6da7a1999bfe748f3b1713bd2df2f9199ad8`  
**Pre-Registered Protocol SHA-256:** `1e0b51242853e66170ba8632b5f1359a7520b6009f2d0d3abbb0c807211b5cf6`  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`FREEZE_VERIFIED`, `29/29` hashes, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED`  
**Live Trading Policy:** `PERMANENTLY_PROHIBITED`  

---

## 1. Executive Summary & Headline Verdict

- **Canonical Parity Verdict:** **`CANONICAL_PARITY_NOT_ESTABLISHED`**
- **Canonical Offline Replay Status:** **`EXECUTABLE_VIA_VALIDATED_CANONICAL_BRIDGE`** (`CanonicalModelResearchBridge.evaluate_historical_dataset` with `PREDECLARED_FROZEN` thresholds under `SPOT_ONLY_U0`; 100% deterministic, 100% prefix-invariant). Direct single-bar `UnifiedMarketStateEngine.predict_bar()` exhibits a pre-existing single-row percentile collapse (`20/20` sample bars return `DELEVERAGING_STRESS`) and empty fitted regression weights (`vol_models['U0'] == {}`) in `data/models/cbe_070_canonical_frozen_lockbox.pkl`.
- **Headline Empirical Findings:**
  1. **Literal `HIGH_VOLATILITY` labels are anti-correlated (`kappa = -0.1180` full BTC history; `kappa = -0.4491`, `0/274` overlap in Sprint 40/41 BTC eval window).** Under `SPOT_ONLY_U0`, canonical `CBE-0.7.0` defines `HIGH_VOLATILITY` as a *bounded* band `[45.40%, 56.76%)` annualized and escalates all bars `>= 56.76%` to `TAIL_RISK_ELEVATED`, whereas `DERIVED_RESEARCH_CLASSIFIER` defines `HIGH_VOLATILITY` as an *unbounded* upper tail (`expanding_p75 * 1.3`, averaging `69.44%` in the eval window).
  2. **Semantic Elevated-Volatility Union (`HIGH_VOLATILITY | TAIL_RISK_ELEVATED`) is a strict superset of derived `HIGH_VOLATILITY` (`100%` recall, `0` `RESEARCH_ONLY` bars) with low precision (`20.78%` full BTC; `50.55%` eval window; `kappa = 0.2460 / 0.3093`).** Canonical flags `37.80%` of full BTC history (`78.10%` of the eval window) as elevated volatility vs derived `7.86%` (`39.48%` of the eval window).
  3. **Cross-Asset Fixed-Threshold Saturation (`BTC_CALIBRATED_FIXED_THRESHOLDS_CROSS_ASSET_LIMITATION`):** Applying BTC-2023 fixed thresholds (`45.40%`) to higher-volatility assets flags `60.28%` of `ETHUSDT`, `84.21%` of `SOLUSDT`, and `46.02%` of `BNBUSDT` full history as elevated volatility (`union kappa = 0.1194, 0.0250, 0.1897`).
  4. **Exploratory Forecast Comparison (`EXPLORATORY_ONLY`, `4h` & `12h`):**
     - `NATIVE_CANONICAL_VOL_PASSTHROUGH` (`predict_bar()` output = trailing 24h log-vol) **underperforms Causal EWMA (`lambda=0.94`) across all 4 assets at both 4h and 12h** (BTC 4h RMSE `48.24` vs EWMA `46.30`, `-4.18%`).
     - `CANONICAL_LABEL_CONDITIONED_RESEARCH_FORECAST` (BTC 4h RMSE `44.11`) is outperformed by `DERIVED_RESEARCH_CLASSIFIER` (`42.03`; paired squared-error difference `C - D = +179.04`, 95% block-bootstrap CI `[+17.94, +364.29]`). At 12h on BTC, `Causal EWMA` (`37.64`) beats every regime classifier.
  5. **Directional Predictability & Trading Validity:** `NOT_ESTABLISHED`. Canonical `CBE-0.7.0` explicitly quarantines directional signals (`p_up = 0.50`, `trading_execution_permitted = False`).

---

## 2. Task A — Model Identity & Offline Replay Audit

| Property | Canonical `CBE-0.7.0` (`UnifiedMarketStateEngine` + `CanonicalModelResearchBridge`) | `DERIVED_RESEARCH_CLASSIFIER` (`assign_causal_regimes`) | `Causal EWMA Baseline` |
|---|---|---|---|
| **Source File** | `src/coin_behavior_engine/market_state/engine.py` (`849e76ed`) & `canonical_model_research_bridge.py` (`d92b1b5a`) | `src/coin_behavior_engine/research/sprint40_temporal_replication.py` (`05660c5c`) | `sprint40_temporal_replication.py` (`05660c5c`) |
| **Frozen Artifact** | `data/models/cbe_070_canonical_frozen_lockbox.pkl` (`3e089ffe...fabd`) | None (stateless causal formula) | None (recursive variance) |
| **Inputs (`SPOT_ONLY_U0`)** | `close`, `volume` -> `volatility_realized_24h` (log-ret), `volatility_compression_ratio` (`vol_6h/vol_24h`), `volume_zscore` | `close` -> `return` (simple), `ret_roll_vol` (24h), `ret_roll_mom` (24h) | `close` -> `return` (simple) |
| **Threshold Regime** | **Fixed 2023 BTC discovery constants** (`vol_p25=0.254757`, `vol_p75=0.454040`, `comp_p25=0.623250`, `comp_p75=1.203961`, `tail=0.567550`) | **Asset-adaptive expanding quantiles** (`expanding(min_periods=100).quantile(0.25/0.75)`, HV `>= p75 * 1.3`) + fixed momentum (`±3.5%`, `±2.0%`) | Decay `lambda = 0.94` |
| **State Space** | 9 `MarketStateId` states (6 reachable under `SPOT_ONLY_U0`; 3 derivatives/event states unreachable) | 6 regimes (`HIGH_VOLATILITY`, `TRENDING_BULL`, `TRENDING_BEAR`, `UNCERTAIN`, `POSSIBLE_REVERSAL`, `SIDEWAYS`) | Continuous volatility (%) |
| **Uncertainty Output** | Continuous epistemic confidence `[0.50, 0.95]` (bridge) / Aleatoric+Epistemic (engine) | None (hard label only) | None |

### Critical Forensic Findings on Frozen Lockbox & `predict_bar()`
1. **Empty Fitted Submodels in Lockbox Pickle:** `vol_models` (`U0..U5`), `tail_models` (`U2`, `U5`), and `jump_models` (`U2`, `U5`) inside `data/models/cbe_070_canonical_frozen_lockbox.pkl` are all empty dictionaries (`{}`) because `scripts/export_frozen_canonical_lockbox.py` ran `engine.fit_discovery(feats)` on a feature-only DataFrame without forward target columns (`fwd_vol_*`, `fwd_abs_ret_*`). Consequently, `predict_bar()` falls back to `bar["volatility_realized_24h"]` pass-through (`20/20` sample bars verified), `p_tail = 0.05`, and `p_jump = 0.01`.
2. **Single-Row Percentile Collapse in `predict_bar()`:** `engine.py:521-522` passes `pd.DataFrame([bar])` to `_classify_market_states_series()`, which computes 25th/75th percentiles on a 1-row DataFrame, deterministically collapsing `20/20` sampled bars to `DELEVERAGING_STRESS`.
3. **Validated Offline Replay Verification:** `CanonicalModelResearchBridge.evaluate_historical_dataset(..., causal_mode=PREDECLARED_FROZEN)` (tier `CANONICAL_COMPATIBLE_DERIVED_OUTPUT`, fallback `SPOT_ONLY_U0`) passed **100% replay determinism** (`1,000` bars bitwise identical across duplicate runs) and **100% prefix invariance** across `k ∈ {24, 72, 168, 720}` hours.

---

## 3. Task B — Frozen Regime Taxonomy Compatibility

Frozen prior to any empirical comparison in `CBE_Sprint_42_Regime_Mapping.json`:
- `HIGH_VOLATILITY` (canonical) ↔ `HIGH_VOLATILITY` (derived): **`PARTIAL_SEMANTIC_MATCH`** (canonical is bounded `[45.40%, 56.76%)`; derived is unbounded `>= expanding_p75 * 1.3`).
- `TAIL_RISK_ELEVATED` (canonical) ↔ `HIGH_VOLATILITY` (derived): **`PARTIAL_SEMANTIC_MATCH`** (under `SPOT_ONLY_U0`, `TAIL_RISK_ELEVATED` is `vol_24h >= 56.76%` with `high_vol_flag = True`).
- `QUIET` (canonical) ↔ `UNCERTAIN` (derived): **`PARTIAL_SEMANTIC_MATCH`**.
- `NORMAL` (canonical) ↔ `SIDEWAYS` (derived): **`PARTIAL_SEMANTIC_MATCH`**.
- `COMPRESSION`, `EXPANSION_WATCH`, `DELEVERAGING_STRESS`, `EVENT_SHOCK_ACTIVE`, `JUMP_RISK_ELEVATED` (canonical): **`NOT_COMPARABLE`** (no derived equivalent).
- `TRENDING_BULL`, `TRENDING_BEAR`, `POSSIBLE_REVERSAL` (derived): **`NOT_COMPARABLE`** (canonical `CBE-0.7.0` is strictly non-directional).

---

## 4. Task F — Regime Parity & Agreement Results

All 4 assets were aligned 1-to-1 on exact `open_time` UTC timestamps (`43,411` bars full history `2022-01-01T00:00:00Z..2026-12-14T19:00:00Z`; `694` bars Sprint 40/41 eval window `2026-11-15T22:00:00Z..2026-12-14T19:00:00Z`; strict exclusion of `>= 2026-12-14T20:00:00Z`).

### 4.1 High-Volatility Parity Across Assets

| Asset | Window (N) | Strict Nominal HV (`BOTH / C_ONLY / R_ONLY / NEITHER`) | Strict HV Kappa | Semantic Union HV (`BOTH / C_ONLY / R_ONLY / NEITHER`) | Union HV Kappa | Canonical Elev. Vol % | Derived HV % | 4-Group Kappa |
|---|---|---|---:|---|---:|---:|---:|---:|
| **BTCUSDT (Primary)** | Full (43,411) | `2 / 7,055 / 3,408 / 32,946` | **-0.1180** | `3,410 / 12,999 / 0 / 27,002` | **+0.2460** | 37.80% | 7.86% | +0.1266 |
| **BTCUSDT (Primary)** | Eval (694) | `0 / 177 / 274 / 243` | **-0.4491** | `274 / 268 / 0 / 152` | **+0.3093** | 78.10% | 39.48% | — |
| ETHUSDT (Secondary*) | Full (43,411) | — | -0.1337 | — | +0.1194 | 60.28% | 8.79% | +0.0235 |
| SOLUSDT (Secondary*) | Full (43,411) | — | -0.0968 | — | +0.0250 | 84.21% | 6.33% | -0.0290 |
| BNBUSDT (Secondary*) | Full (43,411) | — | -0.1241 | — | +0.1897 | 46.02% | 8.20% | +0.0525 |

*\*Secondary cross-asset results carry `BTC_CALIBRATED_FIXED_THRESHOLDS_CROSS_ASSET_LIMITATION`.*

### 4.2 BTCUSDT Full-History 9×6 Confusion Matrix (43,411 bars)

| Canonical \ Derived | SIDEWAYS | UNCERTAIN | TRENDING_BULL | TRENDING_BEAR | POSSIBLE_REVERSAL | HIGH_VOLATILITY |
|---|---:|---:|---:|---:|---:|---:|
| **QUIET** | 0 | 2,445 | 0 | 0 | 0 | 0 |
| **COMPRESSION** | 0 | 1,764 | 0 | 0 | 0 | 0 |
| **NORMAL** | 9,177 | 8,622 | 398 | 294 | 0 | 0 |
| **EXPANSION_WATCH** | 3,189 | 975 | 80 | 58 | 0 | 0 |
| **HIGH_VOLATILITY** | 5,590 | 27 | 847 | 518 | 73 | **2** |
| **TAIL_RISK_ELEVATED** | 2,822 | 0 | 1,116 | 1,059 | 947 | **3,408** |
| **JUMP / EVENT / DELEV** | 0 | 0 | 0 | 0 | 0 | 0 |

### 4.3 Transition Frequency Comparison (BTCUSDT Full History)
- **Canonical `CBE-0.7.0` Bridge:** `6,331` transitions (`14.58%` transition rate per bar, `85.42%` self-transition rate).
- **`DERIVED_RESEARCH_CLASSIFIER`:** `3,525` transitions (`8.12%` transition rate per bar, `91.88%` self-transition rate).
- Canonical transitions ~1.8× more frequently due to the `vol_6h / vol_24h` compression ratio switching between `NORMAL`, `COMPRESSION`, and `EXPANSION_WATCH`.

---

## 5. Task G — Disagreement Root-Cause Audit (BTCUSDT Eval Window, N=694)

1. **`TAIL_RISK_ESCALATION_SPLIT` (`274 / 274` derived `HIGH_VOLATILITY` bars):** Every single derived `HIGH_VOLATILITY` bar in the evaluation window (`mean derived threshold = 69.44%`, range `69.11%–69.87%`) exceeded canonical's `TAIL_RISK_ELEVATED` threshold (`56.76%`), producing `0` strict-nominal `HIGH_VOLATILITY` matches (`BOTH = 0`, `kappa = -0.4491`). The longest split episode ran `123` hours (`2026-12-03T05:00:00Z..2026-12-08T07:00:00Z`, mean vol `128.3%`, mean 4h fwd vol `94.4%`).
2. **`FIXED_VS_EXPANDING_QUANTILE_THRESHOLD_DRIFT` (`268` `CANONICAL_ONLY` bars, `0` `RESEARCH_ONLY` bars):** Because canonical's fixed 2023 threshold (`45.40%`) sits `24.04` percentage points below derived's 5-year expanding threshold (`69.44%`), canonical flagged `268` additional bars as elevated volatility that derived classified as `SIDEWAYS` (`188`), `POSSIBLE_REVERSAL` (`49`), `TRENDING_BEAR` (`21`), and `TRENDING_BULL` (`10`).
3. **Top `CANONICAL_ONLY` Episodes:**
   - `2026-11-24T13:00:00Z..2026-11-26T12:00:00Z` (`48h`, mean vol `55.44%`, mean 4h fwd vol `39.77%`)
   - `2026-11-29T21:00:00Z..2026-12-01T20:00:00Z` (`48h`, mean vol `53.43%`, mean 4h fwd vol `38.56%`)
   - `2026-11-16T14:00:00Z..2026-11-18T10:00:00Z` (`45h`, mean vol `52.35%`, mean 4h fwd vol `33.42%`)

---

## 6. Task H — Exploratory Predictive Value Comparison (`EXPLORATORY_ONLY`)

All conditional means were fit strictly on `<= 2026-11-15T21:00:00Z` and evaluated on `2026-11-15T22:00:00Z..2026-12-14T19:00:00Z`. **These results are strictly `EXPLORATORY_ONLY` and NOT confirmatory out-of-sample evidence.**

| Asset & Horizon | `CANONICAL_LABEL_CONDITIONED` RMSE (vs EWMA) | `CANONICAL_ELEV_BIN` RMSE | `NATIVE_CANONICAL_PASSTHROUGH` RMSE (vs EWMA) | `DERIVED_RESEARCH_CLASSIFIER` RMSE (vs EWMA) | `CAUSAL_EWMA_0.94` RMSE | Paired `C_LABEL - DERIVED` SqErr Diff [95% CI] |
|---|---:|---:|---:|---:|---:|---|
| **BTCUSDT 4h** | 44.1102 (+4.73%) | 45.2098 | 48.2355 (-4.18%) | **42.0319 (+9.22%)** | 46.3004 | **+179.04 [+17.94, +364.29]** *(Derived better)* |
| **BTCUSDT 12h** | 41.5308 (-10.33%) | 43.4762 | 40.6952 (-8.11%) | 38.9946 (-3.60%) | **37.6410** | +204.23 [-8.57, +440.86] |
| ETHUSDT 4h | 47.3690 (+11.96%) | 47.1663 | 55.4236 (-3.01%) | **45.3947 (+15.63%)** | 53.8018 | +183.14 [-48.72, +455.67] |
| ETHUSDT 12h | 43.0272 (+2.98%) | 43.2508 | 47.6383 (-7.42%) | **39.7940 (+10.27%)** | 44.3469 | +267.79 [-33.40, +649.35] |
| SOLUSDT 4h | 46.1924 (+8.43%) | **45.7546** | 51.8640 (-2.81%) | 48.8976 (+3.07%) | 50.4464 | -257.23 [-833.87, +233.24] |
| SOLUSDT 12h | 42.7417 (-2.76%) | **41.0411** | 44.6105 (-7.25%) | 46.1377 (-10.92%) | 41.5943 | -301.83 [-1066.51, +319.26] |
| BNBUSDT 4h | 39.7410 (+13.07%) | 40.6695 | 46.5179 (-1.75%) | **37.9135 (+17.07%)** | 45.7182 | +141.92 [-28.45, +336.05] |
| BNBUSDT 12h | 37.5180 (+1.41%) | 38.7490 | 39.8810 (-4.80%) | **33.9434 (+10.81%)** | 38.0553 | +255.45 [-10.79, +595.20] |

---

## 7. Task I — Future Evaluation Protection & Sequential Multiplicity Policy

- **Zero Peeking Confirmed:** Maximum timestamp loaded across all Sprint 42 scripts is `2026-12-14T19:00:00Z` (`< 2026-12-14T20:00:00Z`). Neither the prospective lockbox, shadow capture (`cbe-080-live-capture`), nor post-cutoff market data were inspected.
- **Half-Open Interval Reconciliation (`[start, end)` UTC):**
  - **BTC 90-Day Window:** `[2026-12-14T20:00:00Z, 2027-03-14T20:00:00Z)` -> last included 1h bar `2027-03-14T19:00:00Z`, exact count **`2,160` 1h bars**.
  - **BTC 180-Day Window:** `[2026-12-14T20:00:00Z, 2027-06-12T20:00:00Z)` -> last included 1h bar `2027-06-12T19:00:00Z`, exact count **`4,320` 1h bars**.
- **Sequential Multiplicity Control:** Because the 180-day window strictly contains the 90-day window (`2,160` overlapping bars + `2,160` incremental bars), prospective confirmatory testing MUST apply O'Brien-Fleming / Lan-DeMets alpha-spending (`alpha_1 = 0.0054` at 90d interim look, `alpha_2 = 0.0492` at 180d final look for two-look FWER `<= 0.05`) OR evaluate the two non-overlapping 90-day blocks with Holm-Bonferroni correction. No early stopping or parameter updates are permitted at 90 days.

---

## 8. Recommended Next Research Step

**Recommended Option: D — Wait for the untouched BTCUSDT 90-day / 180-day prospective evaluation window (`2026-12-14T20:00:00Z..2027-03-14T20:00:00Z` / `..2027-06-12T20:00:00Z`) before any model redesign or promotion decision.**

*Justification:* Sprint 42 establishes that frozen canonical `CBE-0.7.0` and `DERIVED_RESEARCH_CLASSIFIER` are structurally and empirically distinct (`CANONICAL_PARITY_NOT_ESTABLISHED`), that canonical `predict_bar()` relies on unpopulated lockbox `vol_models` and single-row percentile collapse, and that the `2026-11-15..2026-12-14` window is now exhausted for confirmatory inference. Maintaining `CBE-0.7.0` strictly frozen and waiting for the untouched 90d/180d prospective BTCUSDT window—with pre-registered sequential multiplicity control—is the only methodologically clean path to confirmatory validation without data snooping.
