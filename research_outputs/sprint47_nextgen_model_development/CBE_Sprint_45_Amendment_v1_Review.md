# Sprint 45 Protocol Amendment v1 — Review Document (`FIXED_PER_LOOK_BONFERRONI`)

**Amendment ID:** `CBE_SPRINT_45_AMENDMENT_V1`  
**Status:** **`AMENDMENT_PREPARED_PENDING_OPERATOR_APPROVAL`**  
**Original Sprint 45 Protocol SHA-256:** `4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723` *(unmodified)*  

---

## 1. Exact Amendment Differences (Option A1)

| Element | Original Sprint 45 (`dbc75ccb`) | Proposed Amendment v1 (`Option A1`) |
|---|---|---|
| **Sequential Error Control** | Lan-DeMets O'Brien-Fleming with data-dependent `t1 = clip(I1/I_max, 0.15, 0.95)` | **`FIXED_PER_LOOK_BONFERRONI`** (dynamic clipped `t1` removed) |
| **Look 1 (90d) Boundary per Primary H** | `z1 = 2.9626` (`alpha1 = 0.001525` at `t1=0.50`) | **`z1 = 2.575829`** (`alpha1 = 0.005` one-sided) |
| **Look 2 (180d) Boundary per Primary H** | `z2 = 1.9686` (depends on random `t1` & `rho=sqrt(t1)`) | **`z2 = 2.053749`** (`alpha2 = 0.020` one-sided) |
| **Family-Wide Error Guarantee** | Conditional on fixed-$t$ Gaussian covariance | **Unconditional union bound:** `2 * (0.005 + 0.020) = 0.0500` (conditional only on valid asymptotic marginal HAC tests) |
| **Calibration Means Precision** | 4-decimal display values (`62.2816` / `30.6617`) | Exact `float64` (`62.281620880966344` / `30.661706885550657`) |

---

## 2. `PRIMARY_H2` Association Estimand & Finite-Sample HAC Note

- `PRIMARY_H2` tests the exact Sprint 40 **absolute mean difference** $\Delta_{4h} = E[\text{fwd\_vol\_4h\_pct} \mid \text{HV}] - E[\text{fwd\_vol\_4h\_pct} \mid \neg \text{HV}]$ via OLS indicator regression $y_t = \beta_0 + \beta_1 \mathbf{1}\{\text{HV}_t\} + \varepsilon_t$ with Newey-West Bartlett HAC SE on the OLS influence function.
- Relative percentage uplift ($\hat{\beta}_1 / \hat{\beta}_0$), if reported descriptively, uses the first-order delta method on the joint HAC covariance of $(\hat{\beta}_0, \hat{\beta}_1)$ and never replaces the absolute $\beta_1$ confirmatory test.
- Because Newey-West HAC p-values are asymptotic, finite-sample volatility clustering is cross-checked with circular block bootstrap (`24h`, `2000` reps, `seed=42`) and non-overlapping 4h stride sensitivity analyses.

---

## 3. Sprint 40 Calibration Boundary Reconciliation

Exact verification on the immutable historical series (`<= 2026-11-15T21:00:00Z`, `N = 42,709` eligible origins) confirms:
- **Last calibration feature bar open:** `2026-11-15T21:00:00Z`
- **Last eligible calibration forecast origin open:** `2026-11-15T17:00:00Z`
- **Last calibration 4h target completion:** `2026-11-15T21:59:59.999Z`
- **First original Sprint 40 evaluation origin open:** `2026-11-15T22:00:00Z`
- **Boundary overlap:** **`0` hours** (`ZERO_BOUNDARY_OVERLAP_VERIFIED`). Original Sprint 40 claims require no methodological qualification and no refitting of `DERIVED_RESEARCH_CLASSIFIER_S40`.

**Operator Action Required:** Explicit operator sign-off is required to adopt `CBE_Sprint_45_Amendment_v1.json` as the locked prospective testing rule prior to Look 1 (`2027-03-14T20:00:00Z`).
