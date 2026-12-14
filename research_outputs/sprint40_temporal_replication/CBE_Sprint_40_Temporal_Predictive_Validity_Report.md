# COIN BEHAVIOR ENGINE — SPRINT 40
## TEMPORAL PREDICTIVE VALIDITY INDEPENDENT REPLICATION AND OUT-OF-SAMPLE SCIENTIFIC EVALUATION REPORT

**Execution Timestamp (UTC):** `2026-12-14T21:06:40Z`  
**Repository:** `selimoyan2/coin-behavior-engine`  
**Research Branch:** `research/sprint40-temporal-predictive-validity` (strictly isolated; zero production changes)  
**Pre-Registered Protocol Commit:** `e0a1d6c6307450261ad2d0e1a304a1261c224dfd`  
**Pre-Registered Protocol SHA-256:** `86dae7d9e09b2af5f826cbd150352c4f45235b68a49456080552721a2458f14c`  
**Canonical Model:** `CBE-0.7.0 (STRICTLY_FROZEN)`  
**Live Trading Policy:** `PERMANENTLY_PROHIBITED`  
**Final Acceptance Decision:** `SPRINT40_TEMPORAL_REPLICATION_RESEARCH_COMPLETE`

---

## 1. Executive Summary

Sprint 40 executed a pre-registered, strictly causal, out-of-sample temporal replication of the **4 previously supported hypotheses** from Sprint 37 (`H_HIGH_VOLATILITY_4h`, `H_HIGH_VOLATILITY_12h`, `H_HIGH_VOLATILITY_24h`, `H_HIGH_VOLATILITY_72h`) on the untouched 29-day post-snapshot holdout (`2026-11-15T22:00:00Z`–`2026-12-14T19:00:00Z`, `694` hourly bars / `8,340` 5m bars) from the immutable accepted Sprint 39 dataset (`cbe_btcusdt_spot_v2026_12_s39`).

**Confirmatory Replication Outcome:**
- **2 of 4 REPLICATED (`4h`, `12h`):** `HIGH_VOLATILITY` exhibits statistically significant elevated annualized forward realized volatility after circular block-bootstrap dependence control (`block_length = max(h, 24)h`, `n_boot = 2000`, `seed = 42`) and Holm-Bonferroni FWER correction ($\alpha = 0.05$):
  - `H_HIGH_VOLATILITY_4h`: `+27.02%` annualized vol (`95% CI [+6.76%, +47.12%]`, `p_holm = 0.0220`, HAC `t = 4.13`) — **REPLICATED**
  - `H_HIGH_VOLATILITY_12h`: `+28.83%` annualized vol (`95% CI [+6.83%, +51.75%]`, `p_holm = 0.0270`, HAC `t = 3.11`) — **REPLICATED**
- **2 of 4 NOT_REPLICATED (`24h`, `72h`):**
  - `H_HIGH_VOLATILITY_24h`: `+20.46%` (`95% CI [-0.31%, +43.23%]`, `p_raw = 0.0420`, `p_holm = 0.0840`, HAC `t = 1.84`) — **NOT_REPLICATED** (positive direction, fails Holm FWER `< 0.05` and 95% CI crosses zero)
  - `H_HIGH_VOLATILITY_72h`: `+6.10%` (`95% CI [-13.63%, +24.02%]`, `p_raw = 0.2794`, `p_holm = 0.2794`, HAC `t = 0.63`) — **NOT_REPLICATED** (strong horizon decay / volatility mean reversion over 3 days)

**Critical Epistemic Distinction:**
- **Statistical Association:** Replicated at short horizons (`4h`, `12h`); not replicated at `24h`, `72h`.
- **Incremental Predictive Value:** Regime-conditioned historical mean volatility outperforms unconditional mean and trailing 24h persistence RMSE at all 4 horizons, outperforms causal EWMA ($\lambda = 0.94$) at `4h` (`42.59` vs `46.30` RMSE), and **underperforms causal EWMA RMSE at `12h`, `24h`, and `72h`**.
- **Directional Predictive Validity & Economic Trading Value:** **NOT_ESTABLISHED (ZERO DIRECTIONAL ALPHA)** — elevated forward volatility is a risk/dispersion property, not a directional price forecast or profitable trading strategy.

---

## 2. Phase A — Sprint 39.2 Automatic Cron Closure (Read-Only Production Check)

- **Observed Scheduler Execution:** `Dec 14 21:05:01 srv1114257 CRON[1932053]: (root) CMD (/usr/local/bin/cbe_market_data_refresh.sh >> /var/log/cbe_market_data_refresh.log 2>&1)`
- **Start / Completion (UTC):** `2026-12-14T21:05:05Z` – `2026-12-14T21:05:11Z` (`6s` duration, `status = SUCCESS`, exit code `0`)
- **Automatically Imported Candles:** `+8` (`5m: 5`, `15m: 2`, `1h: 1`, `4h: 0`, `1d: 0`)
- **Latest Closed Candles (Refreshed Archive):** `5m=2026-12-14T21:00:00Z`, `15m=2026-12-14T20:45:00Z`, `1h=2026-12-14T20:00:00Z`, `4h=2026-12-14T16:00:00Z`, `1d=2026-12-13T00:00:00Z`
- **Duplicates / Synthetic / Incomplete:** `0 / 0 / 0` | **Archive Checksum:** `43e7bface2b80e2adaa61523385e4eaa8692f9c6d2dadda7fb8bc02e41275d76`
- **Sprint 39.2 Operational Observation Status:** **CLOSED & VERIFIED** (mutable refreshed archive was NOT used for Sprint 40 primary evaluation).

---

## 3. Dataset Identity, Holdout Provenance & Causal Ordering

- **Original Research Dataset (Immutable):** `cbe-manifest-v2-73a6212acca3` (`1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14`, cutoff `2026-11-15T21:15:00Z`) — **PRESERVED UNCHANGED**.
- **Evaluation Dataset (Immutable):** `cbe_btcusdt_spot_v2026_12_s39` (`a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778`, `BTCUSDT`, `BINANCE`, `SPOT`).
- **Holdout Provenance Classification:** `VERIFIED_UNTOUCHED_HOLDOUT` — Sprint 39 performed only OHLCV ingestion and schema validation on `2026-11-15T21:20:00Z..2026-12-14T20:15:00Z`; zero prior training, feature/threshold tuning, or predictive outcome inspection occurred.
- **Prefix Invariance / Zero Look-Ahead Verification:** Truncating at `2026-11-15T21:00:00Z` vs full series through `2026-12-14T19:00:00Z` produced **`0` regime label mismatches across `42,717` historical hourly bars** (`prefix_invariance_passed = true`). Warm-up bars were strictly excluded from evaluation; right-censoring enforced $t + h \le \text{2026-12-14T19:00:00Z}$.

---

## 4. Hypothesis-Level Replication Results (Confirmatory Family, $m = 4$)

| Hypothesis ID | Horizon | Eligible Obs ($n_{\text{HV}}$ / Total) | HV Episodes | Orig Hist $\Delta$ | New Holdout $\Delta$ | 95% Block-Bootstrap CI | Raw $p$ (1-sided) | Holm $p$ | HAC $t$ | Classification |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---|
| `H_HIGH_VOLATILITY_4h` | `4h` | 274 / 690 | 8 | `+31.62%` | **`+27.02%`** | `[+6.76%, +47.12%]` | `0.0055` | **`0.0220`** | `4.13` | **REPLICATED** |
| `H_HIGH_VOLATILITY_12h` | `12h` | 274 / 682 | 8 | `+34.18%` | **`+28.83%`** | `[+6.83%, +51.75%]` | `0.0090` | **`0.0270`** | `3.11` | **REPLICATED** |
| `H_HIGH_VOLATILITY_24h` | `24h` | 274 / 670 | 8 | `+31.49%` | `+20.46%` | `[-0.31%, +43.23%]` | `0.0420` | `0.0840` | `1.84` | **NOT_REPLICATED** |
| `H_HIGH_VOLATILITY_72h` | `72h` | 268 / 622 | 8 | `+24.28%` | `+6.10%` | `[-13.63%, +24.02%]` | `0.2794` | `0.2794` | `0.63` | **NOT_REPLICATED** |

*(Original Sprint 37 historical classifications of all 30 hypotheses — 4 SUPPORTED, 25 NOT_SUPPORTED, 1 INCONCLUSIVE — remain strictly preserved and untouched.)*

---

## 5. Reference Baseline Comparison (Fitted Strictly on `2022-01..2026-11-15T21:00:00Z`)

| Horizon | Unconditional Mean RMSE / MAE | Trailing 24h Persistence RMSE / MAE | Causal EWMA ($\lambda=0.94$) RMSE / MAE | Regime-Conditioned Mean RMSE / MAE | Regime Beats EWMA RMSE? |
|---|---:|---:|---:|---:|---|
| `4h` | `48.06` / `30.26` | `48.25` / `35.86` | `46.30` / `34.88` | **`42.59` / `28.85`** | **Yes** |
| `12h` | `47.52` / `31.63` | `40.71` / `30.21` | **`37.64`** / `28.22` | `39.99` / **`27.19`** | No |
| `24h` | `45.69` / `31.65` | `39.60` / `29.49` | **`36.33` / `26.28`** | `39.16` / `27.39` | No |
| `72h` | `43.72` / `32.23` | `40.65` / `30.59` | **`38.65`** / `28.70` | `38.75` / **`28.30`** | No |

---

## 6. Regime Coverage Summary (`2026-11-15T22:00:00Z..2026-12-14T19:00:00Z`, `694` 1h bars)

All 6 regimes were observed (`0` missing regimes, `62` total episodes):
- `SIDEWAYS`: `308` bars (`44.38%`), `21` episodes (`20` completed, `1` censored)
- `HIGH_VOLATILITY`: `274` bars (`39.48%`), `8` episodes (`7` completed, `1` censored, mean `34.25h`)
- `POSSIBLE_REVERSAL`: `49` bars (`7.06%`), `17` episodes
- `UNCERTAIN`: `28` bars (`4.03%`), `3` episodes
- `TRENDING_BEAR`: `22` bars (`3.17%`), `8` episodes
- `TRENDING_BULL`: `13` bars (`1.87%`), `5` episodes

---

## 7. Scientific & Operational Limitations

1. **Short Holdout Duration (~29 days):** While `HIGH_VOLATILITY` had `268–274` hourly observations across `8` distinct episodes (adequate under pre-registered thresholds), only `8` non-overlapping `72h` windows exist in 29 days, limiting statistical power at `72h`.
2. **High `HIGH_VOLATILITY` Share (`39.48%`):** The Nov–Dec 2026 holdout was an unusually volatile drawdown regime for BTCUSDT compared to the 2022–2026 historical baseline (~7.3%).
3. **Derived Research Classifier:** The regime tags evaluated here come from `DERIVED_RESEARCH_CLASSIFIER` (`market_behavior_analytics.py`), not frozen `CBE-0.7.0` weights (`CANONICAL_PARITY_NOT_ESTABLISHED`).
4. **No Incremental Advantage Over Simple EWMA Beyond 4h:** Regime-conditioned volatility forecasting does not beat a simple parameter-free causal EWMA ($\lambda = 0.94$) on RMSE at `12h`, `24h`, or `72h`.
5. **Zero Directional or Trading Implications:** No directional alpha or tradable profitability is established.

---

## 8. Integrity, Reproducibility & Governance Confirmation

- **Canonical Model `CBE-0.7.0`:** `STRICTLY_FROZEN`, checksum `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`, `29/29` hashes verified (`tests/test_freeze_v2.py` 9/9 passed).
- **Focused Sprint 40 Tests:** `16 passed, 0 skipped, 0 failed` in `21.75s` (`tests/test_sprint40_temporal_replication.py` 7/7 + `tests/test_freeze_v2.py` 9/9).
- **Dashboard / Production / Lockbox / Live Trading:** Zero dashboard changes, zero production changes, zero production deployment, prospective lockbox & `cbe-080-live-capture` untouched, live trading permanently prohibited (5/5 HTTP 403).
- **Recommended Next Research Step (Sprint 41 Candidate):** Accumulate a longer multi-quarter out-of-sample window (90–180 days) via the now-verified hourly refresh archive before attempting further multi-horizon volatility replication or evaluating whether hybrid regime + EWMA risk models improve tail-risk calibration.
