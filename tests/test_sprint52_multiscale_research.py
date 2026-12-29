"""Sprint 52 — Focused Acceptance Tests for Multi-Scale Volatility Model Research (Groups A-X)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.features import get_feature_schema_checksum
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    get_feature_schema_v2_checksum,
)
from coin_behavior_engine.research.sprint52_multiscale_research import (
    circular_block_bootstrap_paired,
    holm_bonferroni_adjust,
    load_multiscale_artifact,
    newey_west_hac_test,
    predict_from_multiscale_artifact,
    save_multiscale_artifact,
    _calibration_metrics,
)

OUT_DIR = Path("research_outputs/sprint52_multiscale_model_research")


def test_groups_ab_schema_and_protocol_integrity() -> None:
    assert get_feature_schema_checksum() == "074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073"
    assert get_feature_schema_v2_checksum() == "af15b7fed5d4030d93e1dcf256576a3f3d7471a25264db7c76da6bf93fc5247d"
    proto = json.loads((OUT_DIR / "CBE_Sprint_52_Research_Protocol.json").read_text(encoding="utf-8"))
    assert proto["validation_classification"] == "RETROSPECTIVE_RESEARCH_ASSESSMENT"
    assert proto["dataset"]["expected_checksum_sha256"] == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"


def test_groups_mno_hac_and_holm_and_bootstrap_determinism() -> None:
    rng = np.random.default_rng(123)
    d_pos = rng.normal(2.5, 1.0, size=400)
    hac = newey_west_hac_test(d_pos, horizon_hours=4)
    assert hac["status"] == "VALID"
    assert hac["mean_d"] > 0.0 and hac["p_one_sided"] < 0.01
    assert hac["ci_95_two_sided"][0] < hac["mean_d"] < hac["ci_95_two_sided"][1]

    # Degenerate zero-variance array -> INFERENCE_NOT_AVAILABLE (fail closed)
    hac_zero = newey_west_hac_test(np.zeros(100), horizon_hours=4)
    assert hac_zero["status"] == "INFERENCE_NOT_AVAILABLE"

    # Holm-Bonferroni monotonicity & exact step-down bounds
    raw_p = [0.005, 0.02, 0.04, 0.50, 0.80, 1.0]
    adj = holm_bonferroni_adjust(raw_p)
    assert abs(adj[0] - 0.03) <= 1e-12
    assert abs(adj[1] - 0.10) <= 1e-12
    assert all(0.0 <= p <= 1.0 for p in adj)

    # Circular block bootstrap determinism with fixed seed=42
    se_b = rng.uniform(10.0, 50.0, size=300)
    se_c = se_b * 0.9
    b1 = circular_block_bootstrap_paired(se_b, se_c, block_len=24, n_boot=500, seed=42)
    b2 = circular_block_bootstrap_paired(se_b, se_c, block_len=24, n_boot=500, seed=42)
    assert b1 == b2
    assert b1["status"] == "VALID" and b1["prob_d_gt_0"] > 0.95


def test_group_r_calibration_metrics_correctness() -> None:
    y_true = np.linspace(20.0, 80.0, 100)
    y_pred = y_true + 2.0
    cal = _calibration_metrics(y_true, y_pred, y_pred)
    assert abs(cal["rmse"] - 2.0) <= 1e-6
    assert abs(cal["mean_signed_error"] - 2.0) <= 1e-6
    assert abs(cal["dispersion_ratio"] - 1.0) <= 1e-6
    assert len(cal["five_quantile_calibration"]) == 5


def test_groups_stu_artifact_persistence_corruption_rejection_and_provenance(tmp_path: Path) -> None:
    feats = list(ABLATION_SETS_V2["F2"]["features"])
    n_f = len(feats)
    ap = tmp_path / "test_art.json"
    saved = save_multiscale_artifact(
        ap,
        model_identity="CBE-NG-MS-H4-0.1.0-RESEARCH",
        horizon_hours=4,
        target_identity="fwd_realized_vol_4h_ann_pct",
        feature_group="F2",
        ordered_features=feats,
        ridge_alpha=100.0,
        coefficients=np.ones(n_f, dtype=np.float64) * 0.5,
        intercept=10.0,
        scaler_mean=np.zeros(n_f, dtype=np.float64),
        scaler_scale=np.ones(n_f, dtype=np.float64),
        dataset_checksum="58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127",
        train_cutoff_utc="2026-07-01T00:00:00Z",
        max_train_feature_utc="2026-06-30T20:00:00Z",
        max_train_outcome_utc="2026-07-01T00:00:00Z",
        train_sample_count=1000,
        protocol_checksum="proto_sha",
        selection_checksum="sel_sha",
        source_commit="abc123",
    )
    loaded = load_multiscale_artifact(ap, expected_horizon_hours=4)
    assert loaded["artifact_checksum_sha256"] == saved["artifact_checksum_sha256"]

    # Wrong horizon rejected
    with pytest.raises(ValueError, match="HORIZON_MISMATCH"):
        load_multiscale_artifact(ap, expected_horizon_hours=12)

    # Corrupted weight rejected
    corrupt = json.loads(ap.read_text(encoding="utf-8"))
    corrupt["intercept"] = 999.0
    ap_bad = tmp_path / "corrupt.json"
    ap_bad.write_text(json.dumps(corrupt), encoding="utf-8")
    with pytest.raises(ValueError, match="ARTIFACT_CHECKSUM_MISMATCH"):
        load_multiscale_artifact(ap_bad, expected_horizon_hours=4)

    # Provenance strictly RESEARCH_ONLY
    df_in = pd.DataFrame([{c: 1.0 for c in feats}])
    _, pred, prov = predict_from_multiscale_artifact(loaded, df_in)
    assert pred.shape == (1,)
    assert prov["model_status"] == "RESEARCH_ONLY"
    assert prov["is_live_prediction"] is False
    assert prov["production_approved"] is False
    assert prov["trading_enabled"] is False


def test_groups_vwx_canonical_freeze_and_prior_artifacts_preserved() -> None:
    fr = verify_sprint07_freeze()
    assert fr["verified"] is True and fr["canonical_hashes_verified"] == 29

    h4 = json.loads(Path("research_outputs/sprint47_nextgen_model_development/selected_candidate_artifact/cbe_ng_model_artifact.json").read_text(encoding="utf-8"))
    h12 = json.loads(Path("research_outputs/sprint50_multi_horizon_volatility/models/cbe_ng_h12_010_research.json/cbe_ng_model_artifact.json").read_text(encoding="utf-8"))
    h24 = json.loads(Path("research_outputs/sprint50_multi_horizon_volatility/models/cbe_ng_h24_010_research.json/cbe_ng_model_artifact.json").read_text(encoding="utf-8"))
    assert h4["artifact_checksum_sha256"] == "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
    assert h12["artifact_checksum_sha256"] == "e03bbe7eb6ceb5aeb844869dd4c09b09ad636300696dad23071616a4685e8729"
    assert h24["artifact_checksum_sha256"] == "a25c9ecd980837caabeb8ebb7f5c9e7dd0cc3397f4d80448da22214efffda6af"

    # Sprint 52 deliverables integrity (runs after Stage 2)
    if (OUT_DIR / "CBE_Sprint_52_SHA256_Artifact_Manifest.json").exists():
        sel = json.loads((OUT_DIR / "CBE_Sprint_52_PreAssessment_Selection.json").read_text(encoding="utf-8"))
        assert sel["assessment_outcomes_accessed"] is False
        splits = json.loads((OUT_DIR / "CBE_Sprint_52_Chronological_Splits.json").read_text(encoding="utf-8"))
        for hk in ("H4", "H12", "H24"):
            assert splits[hk]["RETROSPECTIVE_ASSESSMENT"]["train_purged_boundary_count"] > 0
            assert splits[hk]["RETROSPECTIVE_ASSESSMENT"]["eval_eligible_count"] > 1000
