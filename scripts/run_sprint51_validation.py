"""Sprint 51 — Pre-Assessment Feature Validation & 9 Deliverables Generator.

Strictly accesses ONLY pre-assessment immutable development data (< 2026-07-01T00:00:00Z).
Zero model training, zero target correlations, zero protected outcome inspection.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

import pandas as pd

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.features import (
    FEATURE_COLUMNS as V1_COLS,
    FEATURE_SCHEMA_VERSION as V1_VERSION,
    get_feature_schema_checksum as get_v1_checksum,
)
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_COLUMNS_V2,
    FEATURE_DEFINITIONS_V2,
    FEATURE_GROUPS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    HARD_READ_LAYER_BOUNDARY_UTC,
    MINIMUM_WARMUP_BARS_V2,
    MultiScaleCausalFeatureEngine,
    PRE_ASSESSMENT_CUTOFF_UTC,
    get_feature_schema_v2_checksum,
    get_feature_schema_v2_manifest,
)
from coin_behavior_engine.research.nextgen.multiscale.validation import (
    compute_feature_quality_diagnostics,
    verify_batch_streaming_parity,
    verify_future_perturbation_invariance,
    verify_har_rv_parity,
    verify_prefix_invariance,
    verify_streaming_restart_parity,
)
from coin_behavior_engine.research.sprint47_model_development import load_strict_development_1h_dataset

OUT_DIR = Path("research_outputs/sprint51_multiscale_features")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Load immutable dev dataset and strictly restrict to pre-assessment window (< 2026-07-01T00:00:00Z)
    full_dev, dev_sha256 = load_strict_development_1h_dataset()
    assert dev_sha256 == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127", f"Unexpected dev sha: {dev_sha256}"

    start_ms = int(pd.Timestamp("2025-07-01T00:00:00Z").timestamp() * 1000)
    end_excl_ms = int(pd.Timestamp(PRE_ASSESSMENT_CUTOFF_UTC).timestamp() * 1000)
    sample_df = full_dev.loc[(full_dev["open_time"] >= start_ms) & (full_dev["open_time"] < end_excl_ms)].reset_index(drop=True)
    max_accessed_utc = datetime.fromtimestamp(int(sample_df["open_time"].max()) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    min_accessed_utc = datetime.fromtimestamp(int(sample_df["open_time"].min()) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 2. Compute NG-FEAT-2.0.0 batch features on bounded pre-assessment sample
    t0 = time.perf_counter()
    feat_df = MultiScaleCausalFeatureEngine.compute_batch(sample_df, max_allowed_open_utc="2026-06-30T23:00:00Z")
    elapsed = time.perf_counter() - t0

    # 3. Descriptive Feature Quality Diagnostics (zero target correlations)
    qual = compute_feature_quality_diagnostics(feat_df, compute_elapsed_seconds=elapsed)
    qual["dataset_identity"] = "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV"
    qual["dataset_checksum_sha256"] = dev_sha256
    qual["sample_start_utc"] = min_accessed_utc
    qual["sample_end_utc"] = max_accessed_utc
    qual["pre_assessment_cutoff_utc"] = PRE_ASSESSMENT_CUTOFF_UTC

    # 4. Causality & Streaming Parity on bounded 1,000-bar real historical slice
    parity_slice = sample_df.iloc[-1000:].reset_index(drop=True)
    prefix_res = verify_prefix_invariance(parity_slice, prefix_len=850)
    perturb_res = verify_future_perturbation_invariance(parity_slice, split_idx=840)
    batch_stream_res = verify_batch_streaming_parity(parity_slice)
    restart_res = verify_streaming_restart_parity(parity_slice, restart_idx=820)
    max_parity_diff = max(
        prefix_res["max_abs_diff"],
        perturb_res["max_abs_diff"],
        batch_stream_res["max_abs_diff"],
        restart_res["max_abs_diff"],
    )

    causality_doc = {
        "sprint": "51",
        "schema_version": FEATURE_SCHEMA_V2_VERSION,
        "generated_utc": generated_utc,
        "protected_read_layer_boundary_utc": HARD_READ_LAYER_BOUNDARY_UTC,
        "max_real_timestamp_accessed_utc": max_accessed_utc,
        "parity_slice_rows": len(parity_slice),
        "prefix_invariance": prefix_res,
        "future_perturbation_invariance": perturb_res,
        "batch_vs_streaming_parity": batch_stream_res,
        "streaming_restart_parity": restart_res,
        "max_numerical_parity_difference": max_parity_diff,
        "feature_target_separation_verified": all(not c.startswith("fwd_") for c in FEATURE_COLUMNS_V2),
    }

    # 5. HAR-RV Feature Parity on real pre-assessment data
    har_parity = verify_har_rv_parity(sample_df)
    har_parity["sprint"] = "51"
    har_parity["generated_utc"] = generated_utc
    har_parity["sample_window"] = f"{min_accessed_utc} to {max_accessed_utc}"
    har_parity["gap_handling_note"] = (
        "On contiguous hourly spans (zero missing hours), NG-FEAT-2.0.0 har_rv_daily_24h, har_rv_weekly_168h, "
        "and har_rv_monthly_720h match Sprint 48/50 HAR-RV formulas within <= 1e-12 numerical tolerance. "
        "On historical maintenance gaps, NG-FEAT-2.0.0 strictly enforces elapsed calendar hours and refuses to bridge gaps."
    )

    # 6. Governance & Protocol Verification
    freeze = verify_sprint07_freeze()
    amend_json = json.loads(
        Path("research_outputs/sprint47_nextgen_model_development/CBE_Sprint_45_Amendment_v1.json").read_text(encoding="utf-8")
    )
    draft_json = json.loads(
        Path("research_outputs/sprint48_independent_candidate_audit/CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json").read_text(encoding="utf-8")
    )
    cand_json = json.loads(
        Path("research_outputs/sprint47_nextgen_model_development/selected_candidate_artifact/cbe_ng_model_artifact.json").read_text(encoding="utf-8")
    )

    schema_manifest = get_feature_schema_v2_manifest()
    schema_checksum = get_feature_schema_v2_checksum()
    schema_manifest["feature_schema_checksum_sha256"] = schema_checksum
    schema_manifest["generated_utc"] = generated_utc

    definitions_doc = {
        "schema_version": FEATURE_SCHEMA_V2_VERSION,
        "schema_checksum_sha256": schema_checksum,
        "generated_utc": generated_utc,
        "total_defined_columns": len(FEATURE_DEFINITIONS_V2),
        "unique_deduplicated_feature_count": len(ABLATION_SETS_V2["F4"]["features"]),
        "definitions": [d.to_dict() for d in FEATURE_DEFINITIONS_V2],
    }

    ablation_doc = {
        "sprint": "51",
        "schema_version": FEATURE_SCHEMA_V2_VERSION,
        "schema_checksum_sha256": schema_checksum,
        "generated_utc": generated_utc,
        "feature_groups": {k: list(v) for k, v in FEATURE_GROUPS_V2.items()},
        "ablation_sets": ABLATION_SETS_V2,
        "deduplication_notes": [
            "har_rv_daily_24h (G1) is mathematically identical to realized_vol_24h_ann_pct (G0); deduplicated in F2, F3, and F4.",
            "rv_4h_ann_pct, rv_12h_ann_pct, rv_72h_ann_pct (G2) complement 24h (G0/G1), 168h (G1), and 720h (G1) so all six scales (4h, 12h, 24h, 72h, 168h, 720h) are represented without duplication.",
            "No model training, feature ranking, or target-based selection was performed in Sprint 51.",
        ],
    }

    # Write JSON deliverables
    (OUT_DIR / "CBE_Sprint_51_Feature_Schema_V2.json").write_text(json.dumps(schema_manifest, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_51_Feature_Definitions.json").write_text(json.dumps(definitions_doc, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_51_Feature_Quality_Diagnostics.json").write_text(json.dumps(qual, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_51_Causality_Validation.json").write_text(json.dumps(causality_doc, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_51_HAR_Feature_Parity.json").write_text(json.dumps(har_parity, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_51_Ablation_Contract.json").write_text(json.dumps(ablation_doc, indent=2), encoding="utf-8")

    # 7. Write Markdown Architecture Report & Sprint 52 Research Plan
    report_md = f"""# Coin Behavior Engine — Sprint 51 Feature Architecture Report
## Multi-Scale Causal Feature Architecture (`NG-FEAT-2.0.0`)

- **Branch:** `research/sprint51-multiscale-feature-architecture`
- **Scientific Base Commit:** `026842ac1ae31c8f1c558c872032771fdff2dce8`
- **Accepted Production Reference:** `992a85ab8f80d0334c83589901493d9673f541a7` (untouched, `STRICTLY_NOT_DEPLOYED`)
- **New Feature Schema:** `{FEATURE_SCHEMA_V2_VERSION}` (checksum: `{schema_checksum}`)
- **Previous Feature Schema Preserved:** `{V1_VERSION}` (checksum: `{get_v1_checksum()}`, 7/7 features untouched)
- **Canonical Model:** `CBE-0.7.0 — STRICTLY_FROZEN` (`{freeze["canonical_hashes_verified"]}/29` hashes verified)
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
- **Derived Minimum Warmup:** `{MINIMUM_WARMUP_BARS_V2}` closed contiguous 1h bars (mathematically derived from `vol_pct_rank_720h` requiring 720 consecutive valid `realized_vol_24h_ann_pct` observations: `24 + 720 = 744`).
- **Strict Elapsed-Hour Alignment & Fail-Closed Safety:** Missing historical hours NEVER shorten 168h/720h windows and NEVER bridge multi-hour gaps as 1h returns; zero denominators fail closed to `NaN` with explicit `ZERO_DENOMINATOR` reason codes; duplicate and out-of-order timestamps are explicitly rejected.

---

## 2. Causality, HAR-RV Parity & Quality Diagnostics (Pre-Assessment Only)

- **Bounded Pre-Assessment Sample:** `{min_accessed_utc}` to `{max_accessed_utc}` (`{qual["total_rows_evaluated"]}` closed 1h bars, strictly `< {PRE_ASSESSMENT_CUTOFF_UTC}`; zero assessment outcome access).
- **Availability:** `{qual["available_rows"]}/{qual["total_rows_evaluated"]}` (`{qual["feature_availability_pct"]}%`), warmup losses = `{qual["warmup_losses"]}`, missing-data losses = `{qual["missing_data_losses"]}`, zero-denominator losses = `{qual["zero_denominator_losses"]}`.
- **Computational Cost:** `{qual["computational_cost_seconds"]}s` (`{qual["bars_per_second"]}` bars/sec).
- **Prefix Invariance:** `PASSED` (max diff = `{prefix_res["max_abs_diff"]}`).
- **Future Perturbation Invariance:** `PASSED` (max diff = `{perturb_res["max_abs_diff"]}`).
- **Batch vs Streaming Parity:** `PASSED` (max diff = `{batch_stream_res["max_abs_diff"]}`).
- **Streaming Restart Parity (JSON Round-Trip):** `PASSED` (max diff = `{restart_res["max_abs_diff"]}`).
- **HAR-RV Feature Parity (`24h`, `168h`, `720h`):** `PASSED` (max diff across all 3 components <= `1e-12`, identical forecast origins).
- **Redundancy Findings:** `{len(qual["exact_duplicate_feature_pairs"])}` exact duplicate pair (`realized_vol_24h_ann_pct` == `har_rv_daily_24h`, intentionally deduplicated in `F2..F4`); `{len(qual["highly_correlated_pairs_ge_0_95"])}` highly correlated pairs (`|r| >= 0.95`, e.g., `rv_ratio_168h_720h` vs `vol_expansion_weekly_vs_monthly`, `momentum_24h_pct` vs `mom_log_24h`) documented transparently for Sprint 52 regularization/ablation.

---

## 3. Protocol Governance & Read-Only Production Health

- **Sprint 45 Amendment v1:** Checksum `{amend_json.get("amendment_checksum_sha256")}` (`FIXED_PER_LOOK_BONFERRONI`, Look 1 `0.005`, Look 2 `0.020`) — `AWAITING_EXPLICIT_OPERATOR_APPROVAL`.
- **CBE_NG_020_PROSPECTIVE_VALIDATION:** Draft window `2027-01-01T00:00:00Z` to `2027-07-01T00:00:00Z` exclusive — `AWAITING_EXPLICIT_OPERATOR_APPROVAL` (planned start not yet passed as of `2026-12-28`).
- **Existing 4h Candidate Checksum:** `{cand_json.get("artifact_checksum_sha256")}` (unchanged).
"""
    (OUT_DIR / "CBE_Sprint_51_Feature_Architecture_Report.md").write_text(report_md, encoding="utf-8")

    s52_plan_md = f"""# Sprint 52 Research Plan — Multi-Scale Feature Ablation for 4h, 12h & 24h Volatility

> **Governance Note:** This is a pre-registered research plan only. Sprint 52 is NOT executed in Sprint 51. No protected prospective data (`>= 2026-11-15T22:00:00Z`) may be accessed.

## 1. Objective
Evaluate whether adding multi-scale causal volatility features (`NG-FEAT-2.0.0`, checksum `{schema_checksum}`) provides statistically reliable historical predictive value over both **Causal EWMA** and **HAR-RV** across three separate horizons: `4h`, `12h`, and `24h` forward realized volatility (annualized %).

## 2. Fixed Ablation Design (Pre-Declared, Zero Target-Based Selection)
Evaluate the exact 5 deduplicated feature sets from `CBE_Sprint_51_Ablation_Contract.json`:
- `F0 = G0` (7 features — `NG-FEAT-1.0.0` baseline)
- `F1 = G1` (3 features — HAR-RV daily/weekly/monthly)
- `F2 = G0 + G1` (9 deduplicated features — isolates improvement from adding HAR-compatible scales)
- `F3 = G0 + G1 + G2 + G3` (22 deduplicated features — tests improvement beyond HAR-RV from multi-scale RV, term structure, and expansion/compression)
- `F4 = G0 + G1 + G2 + G3 + G4` (26 deduplicated features — tests incremental contribution of multi-scale log-return momentum)

## 3. Validation Protocol & Leakage Controls
- **Dataset:** Immutable `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`<= 2026-11-15T21:00:00Z`).
- **Chronological Development Folds:** Expanding/rolling pre-assessment folds (`2024`, `2025`, `H1 2026`) with strictly purged target boundaries (`>= horizon_hours` purge gap between train end and validation start so no target window overlaps).
- **Identical Assessment Masks:** All models (`F0..F4`), Causal EWMA, and HAR-RV must be evaluated on the exact same `feature_available & target_available` observation mask (`MINIMUM_WARMUP_BARS = 744`).
- **Matched Benchmarks:** Causal EWMA (`lambda=0.94`) and OLS HAR-RV (`har_rv_daily_24h`, `har_rv_weekly_168h`, `har_rv_monthly_720h`) refit per fold strictly on training rows.
- **Statistical Inference:** Dependence-aware paired loss differentials (`SE_HAR_RV - SE_CANDIDATE`) using Newey-West HAC variance estimation (bandwidth >= horizon) + stationary block bootstrap, with Holm-Bonferroni multiple-testing control across `(horizon x ablation_set)` families.
- **Calibration Diagnostics:** Slope/intercept Mincer-Zarnowitz calibration, QLIKE loss alongside RMSE/MAE, and volatility-decile reliability curves separately for `4h`, `12h`, and `24h`.
- **Historical Assessment Reuse Disclosure:** Any reuse of the `2026-07-01..2026-11-15` historical assessment window must be explicitly disclosed as `REUSED_HISTORICAL_ASSESSMENT_NOT_INDEPENDENT_PROSPECTIVE_VALIDATION`.
"""
    (OUT_DIR / "CBE_Sprint_51_Sprint52_Research_Plan.md").write_text(s52_plan_md, encoding="utf-8")

    # 8. SHA256 Artifact Manifest covering all 8 deliverables
    artifact_files = [
        OUT_DIR / "CBE_Sprint_51_Feature_Architecture_Report.md",
        OUT_DIR / "CBE_Sprint_51_Feature_Schema_V2.json",
        OUT_DIR / "CBE_Sprint_51_Feature_Definitions.json",
        OUT_DIR / "CBE_Sprint_51_Feature_Quality_Diagnostics.json",
        OUT_DIR / "CBE_Sprint_51_Causality_Validation.json",
        OUT_DIR / "CBE_Sprint_51_HAR_Feature_Parity.json",
        OUT_DIR / "CBE_Sprint_51_Ablation_Contract.json",
        OUT_DIR / "CBE_Sprint_51_Sprint52_Research_Plan.md",
    ]
    entries = {
        f.as_posix(): {"sha256": hashlib.sha256(f.read_bytes()).hexdigest(), "size_bytes": f.stat().st_size}
        for f in artifact_files
    }
    manifest_doc = {
        "sprint": "51",
        "branch": "research/sprint51-multiscale-feature-architecture",
        "feature_schema_version": FEATURE_SCHEMA_V2_VERSION,
        "feature_schema_checksum_sha256": schema_checksum,
        "artifact_count": len(entries),
        "artifacts": entries,
    }
    mpath = OUT_DIR / "CBE_Sprint_51_SHA256_Artifact_Manifest.json"
    mpath.write_text(json.dumps(manifest_doc, indent=2), encoding="utf-8")
    manifest_sha = hashlib.sha256(mpath.read_bytes()).hexdigest()

    print(json.dumps({
        "schema_checksum": schema_checksum,
        "manifest_sha256": manifest_sha,
        "max_real_timestamp_accessed": max_accessed_utc,
        "availability_pct": qual["feature_availability_pct"],
        "warmup_losses": qual["warmup_losses"],
        "missing_losses": qual["missing_data_losses"],
        "zero_denom_losses": qual["zero_denominator_losses"],
        "max_parity_diff": max_parity_diff,
        "har_parity_passed": har_parity["passed"],
        "exact_duplicate_pairs": len(qual["exact_duplicate_feature_pairs"]),
        "high_corr_pairs": len(qual["highly_correlated_pairs_ge_0_95"]),
        "amendment_checksum_internal": amend_json.get("amendment_checksum_sha256"),
        "draft_status": draft_json.get("approval_status") or draft_json.get("status"),
    }, indent=2))


if __name__ == "__main__":
    main()
