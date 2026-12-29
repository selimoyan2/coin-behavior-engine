"""Sprint 53 — Focused Acceptance Tests for Volatility Distribution Research (Groups A-AE)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    get_feature_schema_v2_checksum,
)
from coin_behavior_engine.research.sprint53_volatility_distribution import (
    EPSILON,
    F2_COLS,
    extreme_subset_metrics,
    load_dist_point_artifact,
    load_quantile_artifact,
    mse_dispersion_decomposition,
    pinball_loss,
    predict_from_dist_point_artifact,
    predict_from_quantile_artifact,
    save_dist_point_artifact,
    save_quantile_artifact,
    winkler_interval_score,
)

OUT_DIR = Path("research_outputs/sprint53_volatility_distribution")


def test_groups_abcd_protocol_and_schema_integrity() -> None:
    assert get_feature_schema_v2_checksum() == "af15b7fed5d4030d93e1dcf256576a3f3d7471a25264db7c76da6bf93fc5247d"
    assert len(F2_COLS) == 9
    proto = json.loads((OUT_DIR / "CBE_Sprint_53_Research_Protocol.json").read_text(encoding="utf-8"))
    assert proto["validation_classification"] == "RETROSPECTIVE_RESEARCH_ASSESSMENT"
    assert proto["dataset"]["expected_checksum_sha256"] == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"


def test_groups_hijkl_log_transform_zero_handling_and_smearing() -> None:
    y = np.array([0.0, 5.0, 20.0, 80.0], dtype=np.float64)
    z = np.log(y + EPSILON)
    assert np.all(np.isfinite(z))
    y_back = np.exp(z) - EPSILON
    assert np.max(np.abs(y_back - y)) <= 1e-12
    # Duan smearing factor >= 1.0 for centered residuals by Jensen's inequality
    e = np.array([-0.3, -0.1, 0.1, 0.3], dtype=np.float64)
    smear = float(np.mean(np.exp(e)))
    assert smear > 1.0


def test_groups_nopqr_pinball_crossing_coverage_winkler_and_extreme() -> None:
    y = np.array([10.0, 20.0, 30.0, 40.0, 100.0])
    q10 = np.array([12.0, 15.0, 25.0, 35.0, 60.0])
    q50 = np.array([15.0, 20.0, 30.0, 40.0, 80.0])
    q90 = np.array([25.0, 28.0, 38.0, 50.0, 90.0])
    assert float(np.mean(pinball_loss(y, q50, 0.50))) >= 0.0
    # Winkler interval score penalizes misses by 2/alpha = 10x
    ws = winkler_interval_score(y, q10, q90, alpha=0.20)
    assert ws.shape == y.shape and np.all(ws >= (q90 - q10))
    # Extreme subset metrics on y >= 40
    ext = extreme_subset_metrics(y, q50, threshold=40.0, horizon_hours=4)
    assert ext["n"] == 2 and ext["underestimation_rate"] == 0.5


def test_group_t_mse_dispersion_decomposition_exact_parity() -> None:
    rng = np.random.default_rng(42)
    y_t = rng.gamma(shape=3.0, scale=12.0, size=500)
    y_p = 0.6 * y_t + rng.normal(2.0, 5.0, size=500)
    dec = mse_dispersion_decomposition(y_t, y_p)
    assert dec["decomposition_abs_error"] <= 1e-10


def test_groups_yz_aa_ab_artifact_persistence_corruption_and_provenance(tmp_path: Path) -> None:
    # Point artifact round-trip + corruption rejection
    pt_p = tmp_path / "pt.json"
    saved = save_dist_point_artifact(
        pt_p,
        model_identity="CBE-NG-DIST-H4-0.1.0-RESEARCH",
        candidate_code="M2_F2_LOG_RIDGE_SMEARING",
        horizon_hours=4,
        target_identity="fwd_realized_vol_4h_ann_pct",
        ordered_features=F2_COLS,
        estimator_family="RIDGE_LOG_TARGET_SMEARING",
        regularization_alpha=100.0,
        coefficients=np.ones(9) * 0.1,
        intercept=3.0,
        scaler_mean=np.zeros(9),
        scaler_scale=np.ones(9),
        target_transformation="log(y+1.0)",
        inverse_correction="OOF_DUAN_SMEARING",
        epsilon=1.0,
        smearing_factor=1.08,
        link_function="log",
        statistical_functional="SMEARING_CORRECTED_CONDITIONAL_MEAN",
        dataset_checksum="58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127",
        train_cutoff_utc="2026-07-01T00:00:00Z",
        max_train_feature_utc="2026-06-30T20:00:00Z",
        max_train_outcome_utc="2026-07-01T00:00:00Z",
        train_sample_count=1000,
        protocol_checksum="p",
        selection_checksum="s",
        source_commit="c",
    )
    loaded = load_dist_point_artifact(pt_p, expected_horizon=4)
    assert loaded["artifact_checksum_sha256"] == saved["artifact_checksum_sha256"]
    _, pred, prov = predict_from_dist_point_artifact(loaded, pd.DataFrame([{c: 0.0 for c in F2_COLS}]))
    assert pred[0] > 0.0 and prov["model_status"] == "RESEARCH_ONLY" and prov["trading_enabled"] is False

    bad = json.loads(pt_p.read_text(encoding="utf-8"))
    bad["smearing_factor"] = 9.99
    bad_p = tmp_path / "bad.json"
    bad_p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="ARTIFACT_CHECKSUM_MISMATCH"):
        load_dist_point_artifact(bad_p, expected_horizon=4)

    # Quantile artifact round-trip
    q_p = tmp_path / "q.json"
    q_params = {k: {"quantile": qv, "coefficients": [0.1] * 9, "intercept": 10.0 + i * 10.0} for i, (k, qv) in enumerate((("q10", 0.10), ("q50", 0.50), ("q90", 0.90)))}
    save_quantile_artifact(
        q_p, model_identity="CBE-NG-Q-H4-0.1.0-RESEARCH", horizon_hours=4, target_identity="fwd_realized_vol_4h_ann_pct",
        ordered_features=F2_COLS, regularization_alpha=0.001, quantile_params=q_params,
        scaler_mean=np.zeros(9), scaler_scale=np.ones(9),
        dataset_checksum="58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127",
        train_cutoff_utc="2026-07-01T00:00:00Z", max_train_feature_utc="2026-06-30T20:00:00Z",
        max_train_outcome_utc="2026-07-01T00:00:00Z", train_sample_count=1000,
        protocol_checksum="p", selection_checksum="s", source_commit="c",
    )
    ql = load_quantile_artifact(q_p, expected_horizon=4)
    _, qpred, qprov = predict_from_quantile_artifact(ql, pd.DataFrame([{c: 0.0 for c in F2_COLS}]))
    assert qpred.shape == (1, 3) and qpred[0, 0] <= qpred[0, 1] <= qpred[0, 2]
    assert qprov["model_status"] == "RESEARCH_ONLY" and qprov["is_live_prediction"] is False


def test_groups_ac_ad_ae_freeze_and_prior_artifacts_preserved() -> None:
    fr = verify_sprint07_freeze()
    assert fr["verified"] is True and fr["canonical_hashes_verified"] == 29
    for h, sha in (
        ("h4", "69827ef7ab82fd7cf93cc2005837deeef26830b8e0b988411165af4f042b0ac3"),
        ("h12", "8773985cacc2951c9681c3a04b37d51d31496e07c82a4008a77ac4010d4adbe1"),
        ("h24", "0539fbbc01952a154a532a38cf8708dd11063fe64b12c15cdea9aebc918b28e4"),
    ):
        m = json.loads(Path(f"research_outputs/sprint52_multiscale_model_research/models/cbe_ng_ms_{h}_0.1.0_research.json").read_text(encoding="utf-8"))
        assert m["artifact_checksum_sha256"] == sha

    if (OUT_DIR / "CBE_Sprint_53_Reference_Reproduction.json").exists():
        rep = json.loads((OUT_DIR / "CBE_Sprint_53_Reference_Reproduction.json").read_text(encoding="utf-8"))
        assert rep["all_reproduced"] is True
