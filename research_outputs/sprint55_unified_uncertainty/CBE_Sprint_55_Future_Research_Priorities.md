# COIN BEHAVIOR ENGINE — FUTURE RESEARCH PRIORITIES (SPRINT 55)

| Track | Scientific Question | Key Benchmark | Main Risks | Complexity | Priority |
|---|---|---|---|---|---|
| **TRACK A: Causal Market Regime Transition Probabilities** | Do causal multi-scale features predict 4h/12h/24h transitions into `HIGH_VOLATILITY` or `TRENDING_BEAR` better than Markov transition baselines? | Stationary empirical Markov chain + EWMA | Overlapping label dependence, regime label circularity | Medium | **#2** |
| **TRACK B: Volatility Expansion & Compression Dynamics** | Can causal compression ratios (`vol_compression_6h_24h`, range compression) forecast volatility expansion ratios (`y_h / rv_24h`)? | HAR-RV ratio + constant expansion baseline | Ratio instability near zero volatility | Low-Medium | **#1 (Recommended Sprint 56)** |
| **TRACK C: Jump-Event & Tail-Risk Modeling** | Can bipower variation / jump components predict realized jump arrivals over 4h–24h? | Constant jump intensity + EWMA | Extreme sparsity (low positive event counts), calibration instability | High | **#4** |
| **TRACK D: Distribution Shift & Model Abstention Research** | Can causal covariate-shift detectors identify regimes where volatility intervals lose coverage without peeking at targets? | Static uncalibrated interval + rolling residual variance | Nonstationarity, threshold tuning leakage on reused 2026 assessment | Medium | **#3** |
| **TRACK E: Cross-Asset Volatility Information** | Do ETH/SOL/BNB causal volatility spillovers add incremental 4h/12h BTCUSDT forecast value beyond BTC HAR-RV? | BTC-only HAR-RV & F2 Ridge | Cross-exchange sync gaps, multiplicity across assets | High | **#5** |

## Recommended Bounded Sprint 56 Scope
**TRACK B — Volatility Expansion & Compression Ratio Dynamics (Offline Research Only):**
Narrowly scoped, zero unrestricted model tournament, predeclared ratio target `log(y_h + 1) - log(rv_24h + 1)` evaluated against HAR-RV and persistence baselines using the Sprint 55 Evidence Registry and Abstention Architecture. Do NOT start Sprint 56 without explicit operator authorization.
