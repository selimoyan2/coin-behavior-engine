# Coin Behavior Engine — Sprint 51 Feature Architecture Report
## Multi-Scale Causal Feature Architecture (`NG-FEAT-2.0.0`)

- **Branch:** `research/sprint51-multiscale-feature-architecture`
- **Scientific Base Commit:** `026842ac1ae31c8f1c558c872032771fdff2dce8`
- **Accepted Production Reference:** `992a85ab8f80d0334c83589901493d9673f541a7` (untouched, `STRICTLY_NOT_DEPLOYED`)
- **New Feature Schema:** `NG-FEAT-2.0.0` (checksum: `af15b7fed5d4030d93e1dcf256576a3f3d7471a25264db7c76da6bf93fc5247d`)
- **Previous Feature Schema Preserved:** `NG-FEAT-1.0.0` (checksum: `074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073`, 7/7 features untouched)
- **Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`29/29` hashes verified)
- **Model Training Performed:** `FALSE` (feature architecture validation only)

---

## 1. Architecture Summary

`NG-FEAT-2.0.0` introduces an independent, strictly causal multi-scale feature package (`src/coin_behavior_engine/research/nextgen/multiscale/`) designed to support Sprint 52 multi-horizon (`4h`, `12h`, `24h`) volatility ablation research without altering `NG-FEAT-1.0.0`, `CBE-0.7.0`, or any existing research candidate.

- **27 defined columns / 26 unique deduplicated features** across 5 fixed groups (`G0..G4`):
  - `G0` (7): Original `NG-FEAT-1.0.0` features preserved verbatim.
  - `G1` (3): HAR-RV compatible daily (`24h`), weekly (`168h`), and monthly (`720h`) annualized realized volatility.
  - `G2` (3): Additional multi-scale realized volatility (`4h`, `12h`, `72h`) completing the 6-scale spectrum (`4h, 12h, 24h, 72h, 168h, 720h`).
  - `G3` (10): Volatility term structure ratios (`4h/24h`, `12h/24h`, `24h/168h`, `168h/720h`, `24h/720h`) and descriptive expansion/compression measurements (`vol_expansion_short_vs_weekly`, `vol_expansion_weekly_vs_monthly`, `vol_change_24h`, `vol_accel_24h`, causal `vol_pct_rank_720h`).
  - `G4` (4): Backward-looking multi-scale log-return momentum (`24h`, `72h`, `168h`, `720h`).
- **Derived Minimum Warmup:** `744` closed contiguous 1h bars (mathematically derived from `vol_pct_rank_720h` requiring 720 consecutive valid `realized_vol_24h_ann_pct` observations: `24 + 720 = 744`).
- **Strict Elapsed-Hour Alignment & Fail-Closed Safety:** Missing historical hours NEVER shorten 168h/720h windows and NEVER bridge multi-hour gaps as 1h returns; zero denominators fail closed to `NaN` with explicit `ZERO_DENOMINATOR` reason codes; duplicate and out-of-order timestamps are explicitly rejected.

---

## 2. Causality, HAR-RV Parity & Quality Diagnostics (Pre-Assessment Only)

- **Bounded Pre-Assessment Sample:** `2025-07-01T00:00:00Z` to `2026-06-30T23:00:00Z` (`8760` closed 1h bars, strictly `< 2026-07-01T00:00:00Z`; zero assessment outcome access).
- **Availability:** `8017/8760` (`91.5183%`), warmup losses = `743`, missing-data losses = `0`, zero-denominator losses = `0`.
- **Computational Cost:** `2.2117s` (`3960.7` bars/sec).
- **Prefix Invariance:** `PASSED` (max diff = `0.0`).
- **Future Perturbation Invariance:** `PASSED` (max diff = `0.0`).
- **Batch vs Streaming Parity:** `PASSED` (max diff = `0.0`).
- **Streaming Restart Parity (JSON Round-Trip):** `PASSED` (max diff = `0.0`).
- **HAR-RV Feature Parity (`24h`, `168h`, `720h`):** `PASSED` (max diff across all 3 components <= `1e-12`, identical forecast origins).
- **Redundancy Findings:** `2` exact duplicate pair (`realized_vol_24h_ann_pct` == `har_rv_daily_24h`, intentionally deduplicated in `F2..F4`); `1` highly correlated pairs (`|r| >= 0.95`, e.g., `rv_ratio_168h_720h` vs `vol_expansion_weekly_vs_monthly`, `momentum_24h_pct` vs `mom_log_24h`) documented transparently for Sprint 52 regularization/ablation.

---

## 3. Protocol Governance & Read-Only Production Health

- **Sprint 45 Amendment v1:** Checksum `None` (`FIXED_PER_LOOK_BONFERRONI`, Look 1 `0.005`, Look 2 `0.020`) — `AWAITING_EXPLICIT_OPERATOR_APPROVAL`.
- **CBE_NG_020_PROSPECTIVE_VALIDATION:** Draft window `2027-01-01T00:00:00Z` to `2027-07-01T00:00:00Z` exclusive — `AWAITING_EXPLICIT_OPERATOR_APPROVAL` (planned start not yet passed as of `2026-12-28`).
- **Existing 4h Candidate Checksum:** `242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa` (unchanged).
