# Sprint 45 Prospective Protocol — Gate A Statistical Review Addendum

**Document ID:** `CBE_SPRINT_46_PROTOCOL_REVIEW_ADDENDUM_V1`  
**Reviewed Artifact:** `research_outputs/sprint45_prospective_protocol_lock/CBE_Sprint_45_Prospective_Protocol.json` (`4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723`)  
**Original Sprint 45 Artifacts Modified:** `FALSE` (read-only review; zero mutations)  
**Sprint 45 Formal Lock Status:** **`OPERATOR_AMENDMENT_APPROVAL_REQUIRED`**  

---

## 1. Review A — Dynamic Information Fraction (`t1 = clip(I1 / I_max, 0.15, 0.95)`)

**Finding:** `REQUIRES_CONSERVATIVE_AMENDMENT_BEFORE_FORMAL_LOCK`.
- In Sprint 45 (`CBE_Sprint_45_Sequential_Testing_Policy.json`), $I_{\max}$ was not fixed as a pre-specified constant prior to Look 1, and $t_1 = \text{clip}(\hat{I}_1 / \hat{I}_{\max}, 0.15, 0.95)$ depends on random HAC variance estimates under volatility clustering.
- A fixed-$t$ bivariate-normal integral with $\rho = \sqrt{t_1}$ does **not** unconditionally guarantee exact Type I error control when $t_1$ is a random, clipped, data-dependent ratio of dependent HAC variances (especially if Look 1 variance shifts due to a transient volatility regime).
- **Proposed Conservative Amendment (Operator Choice Required):**
  - **Option A1 (Recommended — Unconditionally Valid Fixed Per-Look Bonferroni):** Within each primary hypothesis ($\alpha_k = 0.025$ one-sided), fix non-data-dependent per-look rejection thresholds: **Look 1 (90d):** $\alpha_{k,1} = 0.005$ ($z_1 = 2.5758$); **Look 2 (180d):** $\alpha_{k,2} = 0.020$ ($z_2 = 2.0537$). By the union bound, total Type I error is **unconditionally $\le 0.025$ per hypothesis ($\le 0.05$ family-wide)** regardless of serial correlation, random information times, or variance regime shifts!
  - **Option A2 (Fixed Calendar Information Fraction):** Fix $t_1 = 0.50$ strictly by pre-specified calendar sample fraction without data-dependent clipping, acknowledging slight conservatism/anti-conservatism if variance differs sharply between `[0, 90d)` and `[90d, 180d)`.

---

## 2. Review B — `PRIMARY_H2` Regime Association Estimator

**Finding:** `SPECIFIED_AND_SEPARATED_FROM_DIEBOLD_MARIANO`.
- `PRIMARY_H2` is a **regime association estimand**, NOT a paired forecast-loss Diebold-Mariano test:
  - **HIGH_VOLATILITY group:** $G_t = \mathbf{1}\{\text{regime}_t = \text{HIGH\_VOLATILITY}\}$.
  - **Comparison group:** $1 - G_t = \mathbf{1}\{\text{regime}_t \neq \text{HIGH\_VOLATILITY}\}$.
  - **Estimand & Estimator:** $\Delta_{4h} = E[Y_t \mid G_t = 1] - E[Y_t \mid G_t = 0]$, estimated via OLS indicator regression $Y_t = \beta_0 + \beta_1 G_t + \varepsilon_t$ ($\hat{\beta}_1 = \bar{Y}_{G=1} - \bar{Y}_{G=0}$).
  - **Influence Function:** $\psi_t = \frac{(G_t - \bar{G})(Y_t - \hat{\beta}_0 - \hat{\beta}_1 G_t)}{\bar{G}(1 - \bar{G})}$, with Newey-West Bartlett HAC variance $\widehat{\text{Var}}_{\text{NW}}(\hat{\beta}_1) = \frac{1}{N^2}\sum_{l=-L}^{L}(1 - \frac{|l|}{L+1})\sum_t \psi_t \psi_{t-l}$.
  - **Null & One-Sided Statistic:** $H_0: \beta_1 \le 0$ vs $H_1: \beta_1 > 0$, $Z_{\text{H2}} = \hat{\beta}_1 / \sqrt{\widehat{\text{Var}}_{\text{NW}}(\hat{\beta}_1)}$, effective information $I_{\text{H2}} = 1 / \widehat{\text{Var}}_{\text{NW}}(\hat{\beta}_1)$.

---

## 3. Review C — Calibration Cutoff, Precision & State Continuity

1. **4-Hour Boundary Overlap at Sprint 40 Cutoff (`2026-11-15T21:00:00Z`):** In Sprint 40, the last 4 training origins (`18:00..21:00Z`) had 4h forward outcomes extending into `2026-11-15T22:00:00Z..2026-11-16T01:00:00Z` (still 29 days prior to the `2026-12-14T20:00:00Z` prospective window, so **zero leakage into the prospective holdout**, but noted for strictness).
2. **Full Float64 Precision:** Prospective evaluation MUST compute frozen conditional means in full `float64` precision directly from the `<= 2026-11-15T21:00:00Z` historical series rather than using 4-decimal rounded display values (`62.2816` / `30.6617`).
3. **Missing Expanding-History & EWMA Continuity:** If a 1h gap occurs in the archive, `assign_causal_regimes` and EWMA state carry forward the last valid state across the gap without synthetic candle imputation, while the affected origin rows inside `[t-24h, t+h]` are strictly excluded from the evaluation mask.
