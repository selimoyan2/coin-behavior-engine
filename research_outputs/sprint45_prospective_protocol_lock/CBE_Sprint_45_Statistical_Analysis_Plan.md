# Coin Behavior Engine — Sprint 45 Statistical Analysis Plan (SAP)

**Protocol ID:** `CBE_SPRINT_45_PROSPECTIVE_PROTOCOL_V1`  
**Status:** `PROTOCOL_COMPLETED_AFTER_COLLECTION_START_BEFORE_PROTECTED_OUTCOME_INSPECTION` (`PREREGISTRATION_COMPLETED_PENDING_REVIEW`)  
**Protected Asset & Timeframe:** `BTCUSDT` | `BINANCE` | `SPOT` | `1h`  
**Nested Windows:** 90d `[2026-12-14T20:00:00Z, 2027-03-14T20:00:00Z)` (`2,160` raw bars) & 180d `[2026-12-14T20:00:00Z, 2027-06-12T20:00:00Z)` (`4,320` raw bars)  

---

## 1. Primary Inferential Method (Single Predeclared Primary Test)

Because 4h forward volatility outcomes overlap by 3 hours and volatility regimes cluster persistently, naive i.i.d. standard errors are invalid.

- **Primary Test for `PRIMARY_H1` (Paired Loss Differential vs Causal EWMA):**
  - **Statistic:** One-sided **Diebold-Mariano (1995) HAC Z-statistic** on the paired squared-error loss differential $d_t = (y_t - \hat{y}_{\text{EWMA},t})^2 - (y_t - \hat{y}_{\text{S40},t})^2$:
    $$Z_{\text{H1}} = \frac{\bar{d}}{\sqrt{\widehat{\text{Var}}_{\text{NW}}(\bar{d})}}$$
  - **Long-Run Variance Estimator:** **Newey-West (1987) Bartlett kernel HAC** with deterministic predeclared lag truncation $L = \max\left(h, \lfloor 4 (N/100)^{2/9} \rfloor\right)$ (for $N \approx 2156$, $L = 7$; for $N \approx 4316$, $L = 9$, strictly covering the $h-1 = 3$ overlap lags plus volatility-clustering autocorrelation).
- **Primary Test for `PRIMARY_H2` (`HIGH_VOLATILITY` 4h Association):**
  - **Statistic:** One-sided **Newey-West HAC OLS t/Z-statistic** on $y_t = \beta_0 + \beta_1 \mathbf{1}\{\text{regime}_t = \text{HIGH\_VOLATILITY}\} + \varepsilon_t$ with the identical Newey-West Bartlett lag rule $L = \max\left(h, \lfloor 4 (N/100)^{2/9} \rfloor\right)$.
- **Predeclared Sensitivity Analyses (Non-Confirmatory):**
  1. **Circular Moving-Block Bootstrap** (`block_length = 24` hours, `n_boot = 2000`, `seed = 42`) for 95% confidence intervals and centered null p-values (exact Sprint 40 implementation).
  2. **Non-Overlapping 4h Stride Analysis** (`iloc[::4]`).
  3. **Exploratory 6-Regime Forecast (`DERIVED_SIX_REGIME_FORECAST_S42`)** reported strictly as `EXPLORATORY_SENSITIVITY_ONLY`.

---

## 2. Effective Sample Size ($N_{\text{eff}}$) & Minimum Information Requirements

Raw bar count $N$ overstates independent information under serial correlation. We define effective sample size using the Newey-West long-run variance ratio (Bartlett kernel):
$$N_{\text{eff}} = \frac{N}{\max\left(1.0, \; \hat{\omega}_{\text{NW}}^2 / \hat{\sigma}^2\right)}$$
where $\hat{\sigma}^2$ is the sample variance of $d_t$ (for `PRIMARY_H1`) or $\hat{\varepsilon}_t$ (for `PRIMARY_H2`), and $\hat{\omega}_{\text{NW}}^2$ is its Newey-West long-run variance at lag $L$.

**Minimum Information Gates (if unmet -> `INCONCLUSIVE`, never forced pass/fail):**
- **90-Day Interim Look:** Eligible origins $N \ge 1,800$; non-overlapping 4h windows $\ge 450$; `HIGH_VOLATILITY` bars $\ge 60$; distinct `HIGH_VOLATILITY` episodes $\ge 4$; effective sample size $N_{\text{eff}} \ge 100$.
- **180-Day Final Look:** Eligible origins $N \ge 3,600$; non-overlapping 4h windows $\ge 900$; `HIGH_VOLATILITY` bars $\ge 120$; distinct `HIGH_VOLATILITY` episodes $\ge 8$; effective sample size $N_{\text{eff}} \ge 200$.

---

## 3. Calibration & Parameter Freeze Rules

- **Frozen Conditional Means (`DERIVED_RESEARCH_CLASSIFIER_S40`):** Strictly frozen at the Sprint 40 pre-holdout calibration cutoff `2026-11-15T21:00:00Z` (`historical_hv_mean_vol_pct = 62.2816%`, `historical_non_hv_mean_vol_pct = 30.6617%` for 4h from `CBE_Sprint_40_Baseline_Comparison.json`). Zero refitting using Sprint 40 holdout (`2026-11-15..2026-12-14`) or protected future data (`>= 2026-12-14T20:00:00Z`).
- **Causal Rolling & Expanding Features:** Permitted strictly as defined in locked `assign_causal_regimes` (`rolling(24).std()`, `expanding(min_periods=100).quantile(0.75) * 1.3`) and `CAUSAL_EWMA_LAMBDA_0_94` (`lambda = 0.94`), warmed up continuously from `2022-01-01T00:00:00Z`. No adaptive hyperparameter tuning or threshold modification.

---

## 4. Statistical References

- Diebold, F. X., & Mariano, R. S. (1995). Comparing Predictive Accuracy. *Journal of Business & Economic Statistics*, 13(3), 253–263.
- Newey, W. K., & West, K. D. (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. *Econometrica*, 55(3), 703–708.
- O'Brien, P. C., & Fleming, T. R. (1979). A Multiple Testing Procedure for Clinical Trials. *Biometrics*, 35(3), 549–556.
- Lan, K. K. G., & DeMets, D. L. (1983). Discrete Sequential Boundaries for Clinical Trials. *Biometrika*, 70(3), 659–663.
