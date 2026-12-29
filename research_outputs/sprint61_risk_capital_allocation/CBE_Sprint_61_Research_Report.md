# CBE Master Sprint 61 — Multi-Asset Risk & Capital Allocation Research Report

- **Engine Identity:** `CBE-MULTI-ASSET-PORTFOLIO-0.1.0-RESEARCH`
- **Data Status:** `ALL_4_ASSETS_ELIGIBLE_AND_VERIFIED` (`42,717` closed 1h bars each, `2022-01-01` to `2026-11-15T21:00:00Z`)
- **Evidence Classification:** `RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE`
- **Mean Pairwise Daily Asset Correlation (2022–2026):** `0.7521`
- **Synthetic Accounting Validation:** `15/15 PASSED` | **Synthetic Stress Tests:** `8/8 PASSED`
- **Execution Time:** `346.75s`

## Full Eligible History (2022-01-08 to 2026-11-15T22:00Z, BASE COST, Weekly 168h Rebalance)

| Policy | Final Equity | Net Return | Ann Ret | Max DD | Sharpe | Sortino | Calmar | Fills | Costs (USDT) | Avg Reserve | Eff. N | Holm p vs P0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_CASH` | 10000.00 | +0.00% | 0.00% | 0.00% | null | null | null | 0 | $0.00 | 100.0% | 0.00 | ref |
| `B1_BUY_AND_HOLD` | 15447.91 | +54.48% | 9.37% | -67.38% | 0.433 | 0.614 | 0.139 | 1 | $14.98 | 0.0% | 1.00 | ref |
| `P50_INITIAL_50PCT_BTC` | 12723.95 | +27.24% | 5.08% | -40.29% | 0.322 | 0.456 | 0.126 | 1 | $7.49 | 45.5% | 1.00 | ref |
| `P0_BTC_CASH_REFERENCE` | 14006.29 | +40.06% | 7.18% | -40.83% | 0.406 | 0.580 | 0.176 | 14 | $22.48 | 49.7% | 1.00 | ref |
| `P1_MULTI_ASSET_EQUAL_WEIGHT` | 12996.71 | +29.97% | 5.54% | -62.70% | 0.360 | 0.505 | 0.088 | 29 | $34.28 | 20.3% | 3.96 | 1.0000 |
| `P2_MULTI_ASSET_INVERSE_VOLATILITY` | 10622.08 | +6.22% | 1.25% | -58.74% | 0.259 | 0.353 | 0.021 | 140 | $160.65 | 20.7% | 3.70 | 1.0000 |
| `P3_MULTI_ASSET_RISK_BUDGET` | 11287.83 | +12.88% | 2.53% | -58.33% | 0.287 | 0.392 | 0.043 | 136 | $160.91 | 21.0% | 3.72 | 1.0000 |
| `P4_CONSERVATIVE_MULTI_ASSET_RESERVE` | 13558.22 | +35.58% | 6.47% | -36.14% | 0.380 | 0.530 | 0.179 | 55 | $64.58 | 51.8% | 3.66 | 1.0000 |

## Common Assessment Window (2026-07-01 to 2026-11-15T22:00Z, BASE COST)

| Policy | Final Equity | Net Return | Max DD | Sharpe | Fills | Costs (USDT) | Avg Reserve | Holm p vs P0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_CASH` | 10000.00 | +0.00% | 0.00% | null | 0 | $0.00 | 100.0% | ref |
| `B1_BUY_AND_HOLD` | 11074.28 | +10.74% | -28.16% | 0.729 | 1 | $14.98 | 0.0% | ref |
| `P50_INITIAL_50PCT_BTC` | 10537.14 | +5.37% | -16.83% | 0.605 | 1 | $7.49 | 44.4% | ref |
| `P0_BTC_CASH_REFERENCE` | 10683.75 | +6.84% | -14.80% | 0.821 | 2 | $8.77 | 48.7% | ref |
| `P1_MULTI_ASSET_EQUAL_WEIGHT` | 10635.89 | +6.36% | -30.08% | 0.488 | 4 | $11.99 | 16.4% | 1.0000 |
| `P2_MULTI_ASSET_INVERSE_VOLATILITY` | 10569.18 | +5.69% | -28.27% | 0.472 | 12 | $21.73 | 21.8% | 1.0000 |
| `P3_MULTI_ASSET_RISK_BUDGET` | 10754.72 | +7.55% | -27.21% | 0.612 | 9 | $17.48 | 22.4% | 1.0000 |
| `P4_CONSERVATIVE_MULTI_ASSET_RESERVE` | 10709.03 | +7.09% | -17.10% | 0.818 | 6 | $9.39 | 48.9% | 1.0000 |
