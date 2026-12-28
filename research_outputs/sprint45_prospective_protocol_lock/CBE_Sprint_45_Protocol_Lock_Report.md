# Coin Behavior Engine — Sprint 45 Prospective Protocol Completion & Lock Report

**Sprint:** `45 — PROSPECTIVE SCIENTIFIC VALIDATION PROTOCOL COMPLETION AND LOCK (TRACK D)`  
**Protocol Status:** `PROTOCOL_COMPLETED_AFTER_COLLECTION_START_BEFORE_PROTECTED_OUTCOME_INSPECTION`  
**Review Status:** `PREREGISTRATION_COMPLETED_PENDING_REVIEW`  
**Scientific Base Commit:** `50a154a7c84b133ed80aa046ed61b8e2992d0c8f` (Sprint 43)  
**Accepted Production Reference:** `ea4daaec7f3dd9bed5d7e0e19111ed7152368a66` (Sprint 44.1, `q2gu4bpqforsx3iy4jb4fxbt`)  
**Branch:** `research/sprint45-prospective-protocol-lock`  
**Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29` hashes verified, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`  

---

## 1. Protocol Provenance & Zero-Peeking Attestation

- All 6 prior protocol/audit artifacts (`Sprint 40`, `Sprint 41`, `Sprint 41 Prospective Plan`, `Sprint 42`, `Sprint 43`) were verified by SHA-256 and left strictly unmodified with **zero conflicts** against original commitments.
- Because prospective market-data collection began on `2026-12-14T20:00:00Z`, this completion is truthfully recorded as **`PROTOCOL_COMPLETED_AFTER_COLLECTION_START_BEFORE_PROTECTED_OUTCOME_INSPECTION`**.
- **Zero Peeking:** Maximum real research bar open timestamp ever accessed remains `2026-12-14T19:00:00Z` (close `19:59:59.999Z`). Zero protected OHLCV values, regime labels, predictions, forecast errors, shadow capture records, or prospective lockbox records were inspected.

---

## 2. Locked Protocol Specifications

1. **Nested Protected Windows (`BTCUSDT` Binance Spot `1h`, half-open UTC):**
   - **90-Day Interim Look:** `[2026-12-14T20:00:00Z, 2027-03-14T20:00:00Z)` (`2,160` raw bars; max `2,156` right-censored 4h origins).
   - **180-Day Final Look:** `[2026-12-14T20:00:00Z, 2027-06-12T20:00:00Z)` (`4,320` raw bars; max `4,316` right-censored 4h origins).
2. **Primary Confirmatory Family (Overall FWER $\alpha = 0.05$, Bonferroni split $\alpha_k = 0.025$ one-sided each):**
   - **`PRIMARY_H1`:** Exact Sprint 40 binary HV-conditioned 4h forecast (`DERIVED_RESEARCH_CLASSIFIER_S40`, frozen means `62.2816%` / `30.6617%` from `<= 2026-11-15T21:00:00Z`) has lower paired squared-error loss than `CAUSAL_EWMA_LAMBDA_0_94` ($H_1: E[d_t] > 0$).
   - **`PRIMARY_H2`:** Exact Sprint 40 `HIGH_VOLATILITY` regime is associated with higher subsequent 4h realized volatility ($H_1: \Delta_{4h} > 0$).
   - **Secondary (Non-Confirmatory):** 12h `HIGH_VOLATILITY` association. Exploratory 6-regime S42 forecast, 24h/72h horizons, directional prediction, and trading profitability are strictly excluded from confirmatory claims.
3. **Dependence-Aware Primary Inference & Effective Sample Size:**
   - Primary test: One-sided **Diebold-Mariano / Newey-West Bartlett HAC Z-statistic** with deterministic lag $L = \max(h, \lfloor 4(N/100)^{2/9} \rfloor)$. Circular block bootstrap (`24h`, `2000` reps, `seed=42`) and non-overlapping 4h stride are predeclared sensitivity checks.
   - Effective sample size $N_{\text{eff}} = N / \max(1, \hat{\omega}_{\text{NW}}^2 / \hat{\sigma}^2)$; minimum gates: `N_eff >= 100` (90d) / `>= 200` (180d), `HV_obs >= 60` / `>= 120`, distinct `HV_episodes >= 4` / `>= 8`.
4. **Sequential Multiplicity Policy (Lan-DeMets O'Brien-Fleming):**
   - At planned midpoint $t_1 = 0.50$ per hypothesis ($\alpha_k = 0.025$ one-sided): interim $\alpha_1 = 0.001525$ ($z_1 = 2.9626$), final $z_2 = 1.9686$ (nominal $\alpha_2 = 0.024500$, exact total Type I error $= 0.025000$, family FWER $\le 0.050000$). Dynamic $t_1$ adjustment uses observed HAC information fraction $t_1 \in [0.15, 0.95]$ and exact bivariate-normal integration.
5. **Practical Significance & 5-Stage Promotion Governance:**
   - Minimum **`>= 5.0%`** relative 4h RMSE reduction vs EWMA + sequential rejection + lower 95% HAC CI > 0 + robustness consistency. Promotion is **never automatic** and requires all 5 governance stages including separate operator authorization.

---

## 3. Operational Archive Health Check (Section 20, Read-Only Metadata Only)

- Cron daemon on `srv1114257`: `active` (`5 * * * *`), wrapper image `6t63aehpaw0cw1bbt4zcm09g:2109d9e1...` preserved locally, lock cleanly released (`NO_LOCK`).
- Latest successful refresh observed: `2026-12-28T12:05:16Z` (`last_error: null`, `18` new candles, `5m: 2026-12-28T12:00:00Z`, `1h: 2026-12-28T11:00:00Z`, checksum `30414b88...67aa`).
- Post-Sprint 44.1 automatic cron run (`13:05:00Z`) has not yet arrived at current UTC (`~12:55Z`); truthfully reported as `PENDING_NEXT_SCHEDULED_RUN_1305Z` (no manual trigger, no unnecessary waiting).
