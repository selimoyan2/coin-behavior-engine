# CBE SPRINT 50 — MULTI-HORIZON VOLATILITY RESEARCH REPORT (H12 & H24)

**Document ID:** `CBE_SPRINT_50_MULTI_HORIZON_RESEARCH_REPORT_V1`  
**Scientific Base Commit:** `fe40973ad2fe0bd49a14c1b7e6d68b93e0a19bd3`  
**Pre-Outcome Protocol Commit:** `3f94301a8d32bbf0e42540e488c71dd3050de3bf` (`PROTOCOL_SHA256 = 351331b0d68676283695df8d5351a467a36d67e5286ed6be9af531a71c193988`)  
**Accepted Production Reference:** `5bac17e0a62ee7fb682187607e56665d09a652c9` (Dashboard V16, strictly untouched)  
**Canonical Model (`CBE-0.7.0`):** `STRICTLY_FROZEN` (`29/29` hashes verified, `a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9`)  
**Existing 4h Candidate (`CBE-NG-0.2.0-RESEARCH-CANDIDATE`):** Byte-for-byte unchanged (`242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa`, not retrained)  
**Retrospective Reuse Disclosure:** Reuses Sprint 47/48 historical assessment calendar (`2026-07-01T00:00:00Z` to `2026-11-15T22:00:00Z` exclusive); NOT an independent prospective holdout.  

---

## 1. Executive Scientific Conclusion

Extending the fixed `NG-FEAT-1.0.0` (7 short-horizon features $\le 24\text{h}$) standardized Ridge ($\alpha=100.0$) architecture to 12h and 24h forward realized volatility produced a **clear, asymmetric scientific finding**:

1. **Against Causal EWMA ($\lambda=0.94$):** Both `CBE-NG-H12-0.1.0-RESEARCH` (`-10.6238%` RMSE, Holm $p = 0.000168$) and `CBE-NG-H24-0.1.0-RESEARCH` (`-10.2472%` RMSE, Holm $p = 0.008244$) achieve **Class A (`A_STATISTICALLY_SUPPORTED_PRACTICAL_SATISFIED`)** under both Newey-West HAC and circular block bootstrap sensitivity checks.
2. **Against Causal HAR-RV (`24h/168h/720h`):** Neither horizon demonstrates incremental value over HAR-RV!
   - **H12:** Candidate RMSE `17.0855` vs HAR-RV `17.0674` (`-0.1065%`, MAE `12.6297` vs `12.2293`, HAC 95% CI `[-18.6749, +17.4336]`, Holm $p = 1.0$) $\to$ **Class D (`D_NO_DEMONSTRATED_INCREMENTAL_VALUE`)**.
   - **H24:** Candidate RMSE `15.7612` vs HAR-RV `15.4514` (`-2.0052%`, MAE `12.3383` vs `11.5631`, HAC 95% CI `[-29.7879, +10.4465]`, Holm $p = 1.0$) $\to$ **Class D (`D_NO_DEMONSTRATED_INCREMENTAL_VALUE`)**.

**Architectural Insight:** Because `NG-FEAT-1.0.0` contains only $\le 24\text{h}$ trailing features, it lacks the medium/long-range volatility persistence (`168h` weekly and `720h` monthly RV) that drives 12h and 24h realized volatility. Accordingly, **neither H12 nor H24 is recommended for prospective candidate promotion under `NG-FEAT-1.0.0`**; future multi-horizon research would require a versioned multi-scale feature schema (`NG-FEAT-2.0.0`) incorporating longer causal windows.

---

## 2. Primary Historical Assessment Results (`2026-07-01` to `2026-11-15T22:00Z`)

| Comparison | N | Cand RMSE | Bench RMSE | Rel RMSE Imp (%) | HAC $d_{\text{bar}}$ | HAC 95% CI | Boot 95% CI | Holm $p$ | Classification |
|---|---:|---:|---:|---:|---:|---|---|---:|---|
| `H12_EWMA` ($L=24$) | 3,298 | 17.0855 | 19.1164 | +10.6238% | +73.5221 | `[36.8892, 110.1550]` | `[39.7646, 112.2675]` | `0.000168` | **A** (Supported $\ge 5\%$) |
| `H12_HAR_RV` ($L=24$) | 3,298 | 17.0855 | 17.0674 | -0.1065% | -0.6207 | `[-18.6749, +17.4336]` | `[-16.8627, +19.2370]` | `1.000000` | **D** (No incremental value) |
| `H24_EWMA` ($L=48$) | 3,286 | 15.7612 | 17.5607 | +10.2472% | +59.9617 | `[17.6330, 102.2904]` | `[18.3088, 103.4302]` | `0.008244` | **A** (Supported $\ge 5\%$) |
| `H24_HAR_RV` ($L=48$) | 3,286 | 15.7612 | 15.4514 | -2.0052% | -9.6707 | `[-29.7879, +10.4465]` | `[-26.5993, +9.7830]` | `1.000000` | **D** (No incremental value) |

---

## 3. Calibration, Dispersion & Regime Robustness

- **H12 Calibration (`N=3,298`):** Mean signed error `+3.2070%` (pred `32.7715%` vs realized `29.5645%`), forecast std `8.7670%` vs realized std `18.0366%`, OLS calibration intercept `3.8836`, slope `0.7836`, `0` negative raw predictions, monotonic 5-quantile ordering (`20.00% < 25.93% < 30.96% < 31.99% < 38.97%`).
- **H24 Calibration (`N=3,286`):** Mean signed error `+4.3579%` (pred `35.6694%` vs realized `31.3115%`), forecast std `7.8846%` vs realized std `15.9601%`, OLS calibration intercept `6.2381`, slope `0.7029`, `0` negative raw predictions, monotonic 5-quantile ordering (`24.28% < 27.94% < 31.98% < 33.20% < 39.18%`).
- **Regime Robustness:** Across both horizons, `HIGH_VOLATILITY`, `TRENDING_BEAR`, and `POSSIBLE_REVERSAL` are flagged `SMALL_SAMPLE_DESCRIPTIVE_ONLY` ($N < 100$); HAR-RV matches or outperforms the candidate in the dominant `SIDEWAYS` ($N=1,509$) regime at both H12 (`16.4626` vs `16.8976`) and H24 (`14.9658` vs `15.6754`).

---

## 4. Engineering, Governance & Post-Sprint 49.1 Archive Check

- **Model Persistence & Reload:** Both `cbe_ng_h12_010_research.json` (`e03bbe7e...8729`) and `cbe_ng_h24_010_research.json` (`a25c9ecd...a6af`) saved atomically in `CBE-NG-ARTIFACT-V1.0` JSON format, independently reloaded in subprocess with `0.0` prediction diff, and strictly reject horizon/target mismatches.
- **Post-Sprint 49.1 Archive Cron Check (`2026-12-28T22:19:14Z`):** `cron` active, latest refresh `2026-12-28T22:05:13Z` (`last_error=null`, `17` new candles, `5m: 2026-12-28T22:00:00Z`, `1h: 2026-12-28T21:00:00Z`); first post-release scheduled run (`2026-12-28T23:05:00Z`) had not yet occurred at check time (`PENDING_NEXT_SCHEDULED_RUN`).
- **Governance:** Zero protected data access (`max bar open = 2026-11-15T21:00:00Z`), `CBE-0.7.0` `29/29` hashes intact, existing 4h candidate untouched, Dashboard V16 untouched, production untouched, live trading permanently prohibited.
