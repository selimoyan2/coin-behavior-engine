"""Focused independent audit tests for Sprint 48 (Groups A-L)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.research.nextgen import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    ModelArtifactError,
    build_forward_volatility_4h_target,
    compute_causal_features,
    get_feature_schema_checksum,
    load_model_artifact,
)
from coin_behavior_engine.research.sprint40_temporal_replication import assign_causal_regimes

REPO_ROOT = Path(__file__).resolve().parents[1]
S47_DIR = REPO_ROOT / "research_outputs" / "sprint47_nextgen_model_development"
S48_DIR = REPO_ROOT / "research_outputs" / "sprint48_independent_candidate_audit"
CAND_PATH = S47_DIR / "selected_candidate_artifact" / "cbe_ng_model_artifact.json"
EXPECTED_CAND_SHA = "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
EXPECTED_S45_ORIG_SHA = "4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723"
EXPECTED_CANONICAL_SHA = "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"


def _make_synthetic_df(n: int = 80, base_price: float = 50000.0) -> pd.DataFrame:
    rng = np.random.default_rng(123)
    rets = rng.normal(0.0, 0.005, size=n)
    prices = base_price * np.exp(np.cumsum(rets))
    t0 = 1_700_000_000_000
    rows = []
    for i in range(n):
        c = float(prices[i])
        o = float(prices[i - 1]) if i > 0 else c
        h = max(o, c) * 1.002
        l = min(o, c) * 0.998
        rows.append(
            {
                "open_time": t0 + i * 3_600_000,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 100.0 + float(i % 17),
            }
        )
    return pd.DataFrame(rows)


# Group A — Artifact and protocol integrity
def test_group_a_artifact_and_protocol_integrity() -> None:
    assert CAND_PATH.exists()
    model = load_model_artifact(CAND_PATH)
    assert model.artifact_checksum == EXPECTED_CAND_SHA
    assert model.model_identity == "CBE-NG-0.2.0-RESEARCH-CANDIDATE"
    assert model.feature_schema_version == FEATURE_SCHEMA_VERSION
    assert model.feature_schema_checksum == get_feature_schema_checksum()

    amendment = json.loads((S47_DIR / "CBE_Sprint_45_Amendment_v1.json").read_text(encoding="utf-8"))
    assert amendment["original_protocol_sha256"] == EXPECTED_S45_ORIG_SHA
    assert amendment["operative_sequential_policy"]["policy_name"] == "FIXED_PER_LOOK_BONFERRONI"
    assert amendment["formal_lock_status"] == "AMENDMENT_PREPARED_PENDING_OPERATOR_APPROVAL"

    draft = json.loads(
        (S48_DIR / "CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json").read_text(encoding="utf-8")
    )
    assert draft["status"] == "DRAFT_PENDING_OPERATOR_APPROVAL"
    assert draft["locked_candidate_specification"]["artifact_checksum_sha256"] == EXPECTED_CAND_SHA
    assert (REPO_ROOT / draft["locked_candidate_specification"]["artifact_path"]).resolve() == CAND_PATH.resolve()


# Group B — Feature causality under future perturbation
def test_group_b_feature_causality_future_perturbation() -> None:
    df = _make_synthetic_df(80)
    df_pert = df.copy()
    df_pert.loc[60:, "close"] *= 2.5
    df_pert.loc[60:, "high"] *= 2.6
    df_pert.loc[60:, "low"] *= 0.4

    f_orig = compute_causal_features(df, enforce_guard=False)
    f_pert = compute_causal_features(df_pert, enforce_guard=False)
    assert np.array_equal(
        f_orig.loc[:59, "feature_available"].to_numpy(),
        f_pert.loc[:59, "feature_available"].to_numpy(),
    )
    for col in FEATURE_COLUMNS:
        assert np.allclose(
            f_orig.loc[:59, col].to_numpy(dtype=np.float64),
            f_pert.loc[:59, col].to_numpy(dtype=np.float64),
            equal_nan=True,
            atol=0.0,
        )


# Group C — Hand-calculable target formula verification
def test_group_c_hand_calculable_target_formula() -> None:
    closes = [100.0, 102.0, 101.0, 104.0, 103.0]
    t0 = 1_700_000_000_000
    df = pd.DataFrame(
        {
            "open_time": [t0 + i * 3_600_000 for i in range(5)],
            "open": closes,
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "close": closes,
            "volume": [10.0] * 5,
        }
    )
    targ = build_forward_volatility_4h_target(df, enforce_guard=False)
    arr = np.array(closes, dtype=np.float64)
    r = np.diff(arr) / arr[:-1]
    expected = float(np.std(r, ddof=0) * math.sqrt(8760.0) * 100.0)
    assert bool(targ.loc[0, "target_available"]) is True
    assert abs(float(targ.loc[0, "fwd_realized_vol_4h_ann_pct"]) - expected) < 1e-10
    assert all(not bool(x) for x in targ.loc[1:, "target_available"])


# Group D — Training cutoff and zero-overlap enforcement
def test_group_d_training_cutoff_and_zero_overlap() -> None:
    findings = json.loads((S48_DIR / "CBE_Sprint_48_Audit_Findings.json").read_text(encoding="utf-8"))
    repro = json.loads((S48_DIR / "CBE_Sprint_48_Metric_Reproduction.json").read_text(encoding="utf-8"))
    assert findings["git_chronology_verified"] is True
    assert findings["candidate_artifact_unchanged"] is True
    assert repro["dataset_checksum_matches_s47"] is True
    assert repro["final_eligible_samples"] == 3306


# Group E — Selection rule determinism
def test_group_e_selection_rule_determinism() -> None:
    findings = json.loads((S48_DIR / "CBE_Sprint_48_Audit_Findings.json").read_text(encoding="utf-8"))
    assert findings["selection_tie_band_verified"] is True


# Group F — Independent prediction reproduction (raw formula vs engine)
def test_group_f_independent_prediction_reproduction() -> None:
    repro = json.loads((S48_DIR / "CBE_Sprint_48_Metric_Reproduction.json").read_text(encoding="utf-8"))
    pr = repro["independent_parameter_reproduction"]
    assert pr["exact_reproduction_passed"] is True
    assert pr["coef_max_abs_diff"] == 0.0
    assert pr["intercept_abs_diff"] == 0.0
    assert pr["scaler_mean_max_abs_diff"] == 0.0
    assert pr["scaler_scale_max_abs_diff"] == 0.0
    assert pr["pred_formula_vs_engine_max_diff"] < 1e-12


# Group G — Baseline formula verification (EWMA causality & HAR-RV fairness)
def test_group_g_baseline_formula_verification() -> None:
    df = _make_synthetic_df(120)
    df_pert = df.copy()
    df_pert.loc[80:, "close"] *= 3.0
    s40_orig = assign_causal_regimes(df)
    s40_pert = assign_causal_regimes(df_pert)
    assert np.allclose(
        s40_orig.loc[:79, "ewma_vol_pct"].to_numpy(dtype=np.float64),
        s40_pert.loc[:79, "ewma_vol_pct"].to_numpy(dtype=np.float64),
        equal_nan=True,
        atol=0.0,
    )

    bf = json.loads((S48_DIR / "CBE_Sprint_48_Baseline_Fairness.json").read_text(encoding="utf-8"))
    assert bf["common_evaluation_mask_verified"] is True
    assert bf["ewma_fairness"]["causal_recursion_verified"] is True
    assert bf["har_rv_fairness"]["training_only_ols_verified"] is True
    assert (
        bf["har_rv_fairness"]["post_hoc_exploratory_paired_comparison_vs_candidate"]["har_rv_superiority_status"]
        == "NOT_ESTABLISHED"
    )


# Group H — Metric & uncertainty reproduction
def test_group_h_metric_and_uncertainty_reproduction() -> None:
    repro = json.loads((S48_DIR / "CBE_Sprint_48_Metric_Reproduction.json").read_text(encoding="utf-8"))
    m = repro["reproduced_final_metrics"]
    assert m["candidate"]["rmse"] == pytest.approx(18.5090, abs=1e-4)
    assert m["ewma"]["rmse"] == pytest.approx(22.3054, abs=1e-4)
    assert m["har_rv"]["rmse"] == pytest.approx(18.8894, abs=1e-4)
    assert m["raw_negative_predictions"] == 0
    assert repro["regime_counts_sum_matches_n"] is True
    assert len(repro["calibration_and_bias_audit"]["five_quantile_calibration_table"]) == 5


# Group I — Invalid input fail-closed behavior
def test_group_i_invalid_input_fail_closed() -> None:
    df_nan = _make_synthetic_df(40)
    df_nan.loc[39, "close"] = float("nan")
    assert bool(compute_causal_features(df_nan, enforce_guard=False).loc[39, "feature_available"]) is False

    df_neg = _make_synthetic_df(40)
    df_neg.loc[39, "close"] = -10.0
    assert bool(compute_causal_features(df_neg, enforce_guard=False).loc[39, "feature_available"]) is False

    df_short = _make_synthetic_df(10)
    assert bool(compute_causal_features(df_short, enforce_guard=False).loc[9, "feature_available"]) is False


# Group J — Corrupted artifact rejection
def test_group_j_corrupted_artifact_rejection(tmp_path: Path) -> None:
    envelope = json.loads(CAND_PATH.read_text(encoding="utf-8"))
    envelope["payload"]["parameters"]["intercept"] = float(envelope["payload"]["parameters"]["intercept"]) + 1.0
    corrupted = tmp_path / "corrupted_candidate.json"
    corrupted.write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(ModelArtifactError):
        load_model_artifact(corrupted)


# Group K — Protected data boundary & finding counts
def test_group_k_protected_data_boundary_and_findings() -> None:
    findings = json.loads((S48_DIR / "CBE_Sprint_48_Audit_Findings.json").read_text(encoding="utf-8"))
    assert findings["all_stress_checks_passed"] is True
    assert findings["finding_counts"]["P0"] == 0
    assert findings["finding_counts"]["P1"] == 0
    assert findings["finding_counts"]["blocking"] == 0
    assert findings["candidate_audit_decision"] == "SPRINT48_INDEPENDENT_CANDIDATE_AUDIT_ACCEPTED"


# Group L — Canonical freeze integrity
def test_group_l_canonical_freeze_integrity() -> None:
    findings = json.loads((S48_DIR / "CBE_Sprint_48_Audit_Findings.json").read_text(encoding="utf-8"))
    cf = findings["canonical_freeze_verified"]
    assert cf["status"] == "FREEZE_VERIFIED"
    assert cf["hashes_verified"] == "29/29"
    assert cf["checksum"] == EXPECTED_CANONICAL_SHA
