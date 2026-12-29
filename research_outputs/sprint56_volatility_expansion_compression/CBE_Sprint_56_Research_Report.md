# COIN BEHAVIOR ENGINE — MASTER SPRINT 56 RESEARCH REPORT
## Volatility Expansion & Compression Dynamics (Causal Relative Volatility Research)

- **Status:** `SPRINT56_VOLATILITY_EXPANSION_COMPRESSION_RESEARCH_COMPLETE`
- **Validation Classification:** `RETROSPECTIVE_RESEARCH_REUSE`
- **Protocol Commit:** `022c17df5b12cd654386ccc63f58047ed8733f8c` (`SHA-256: 2692b4cc42f0783694859b0d833416fc9cde8d65e6270e9791a70b45430dfcbc`)
- **Dataset:** `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`SHA-256: 58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127`, max open `2026-11-15T21:00:00Z`)
- **Protected Outcome Inspection:** `STRICTLY_NONE` | **Production Deployment:** `STRICTLY_NOT_DEPLOYED`

## 1. Continuous Log-Ratio Results (Primary Family vs Matched-Estimand `B3_LOG_HAR_DIRECT`)

| Horizon | Candidate | N | Cand RMSE | B3 Log-HAR RMSE | Rel Imp (%) | Holm p | Boot 95% CI | Class |
|---|---|---:|---:|---:|---:|---:|---|---|
| H4 | M1_F2_RIDGE_LOG_RATIO | 3306 | 0.666743 | 0.677689 | +1.62% | 0.0838 | [-0.00098, 0.03151] | **CLASS_C** |
| H12 | M1_F2_RIDGE_LOG_RATIO | 3298 | 0.534313 | 0.529985 | -0.82% | 1.0000 | [-0.01860, 0.00999] | **CLASS_D** |
| H24 | M1_F2_RIDGE_LOG_RATIO | 3286 | 0.504331 | 0.480721 | -4.91% | 1.0000 | [-0.04257, -0.00487] | **CLASS_D** |

## 2. Execution Timing
- Phase 1 (Data & Features): `133.132s`
- Phase 2 (Modeling, Inference & Subprocess Reload): `16.288s`
- Phase 3 (Visualizations): `2.9s`
- Total: `152.979s`
