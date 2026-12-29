# COIN BEHAVIOR ENGINE — RECOMMENDED SPRINT 58 SCOPE
## Track: Causal Market Regime Transition Dynamics (Offline Research Only)

- **Scientific Question:** Can causal multi-scale volatility and market-behavior features (`NG-FEAT-2.0.0`, `F2`) forecast 4h/12h/24h transitions into `HIGH_VOLATILITY` or `TRENDING_BEAR` better than a stationary empirical Markov transition matrix and persistence baseline?
- **Canonical Limitation Preserved:** Frozen canonical `CBE-0.7.0` `predict_bar()` suffers from single-row percentile collapse (Sprint 42/43 Defect A) and MUST NOT be used; use only verified causal offline historical regime labels.
- **Methodological Guardrails:** Predeclare rare-transition minimum support (`>= 25` transitions), Brier/LogLoss proper scoring rules, calibration diagnostics, Newey-West HAC + circular block bootstrap, Holm-Bonferroni multiplicity control, and strict `RETROSPECTIVE_RESEARCH_REUSE` disclosure (zero protected outcome access).
- **Status:** `RECOMMENDATION_ONLY — DO NOT START SPRINT 58 WITHOUT OPERATOR AUTHORIZATION`.
