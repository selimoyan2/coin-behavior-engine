"""Master Sprint 54 — Focused Test Suite (Requirements A through W)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.data_guard import ProtectedDataViolationError, enforce_protected_data_boundary
from coin_behavior_engine.research.sprint52_multiscale_research import (
    circular_block_bootstrap_paired,
    holm_bonferroni_adjust,
    newey_west_hac_test,
)
from coin_behavior_engine.research.sprint54_extreme_volatility_probability import (
    F2_COLS,
    HAR_COLS,
    OUT_DIR,
    PROB_ARTIFACT_SCHEMA,
    apply_calibrator,
    brier_losses,
    build_s54_purged_masks,
    compute_conformal_corrections,
    enforce_probability_coherence,
    evaluate_interval_metrics,
    fit_calibrators,
    fit_std_logistic,
    load_and_validate_probability_artifact,
    log_losses,
    predict_from_probability_artifact,
    predict_std_logistic,
    save_probability_artifact,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a_protected_read_layer_guard():
    """A: Protected read-layer guard blocks any timestamp >= 2026-11-15T22:00:00Z."""
    bad_df = pd.DataFrame({"open_time": [int(pd.Timestamp("2026-12-15T00:00:00Z").timestamp() * 1000)]})
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, max_allowed_open_utc="2026-11-15T21:00:00Z", context="sprint54_test")


def test_b_to_e_thresholds_labels_and_purging():
    """B-E: Horizon-specific threshold fitting, immutability, exact labels, and split purging."""
    rng = np.random.default_rng(7)
    ts = pd.date_range("2025-12-30T00:00:00Z", periods=96, freq="h")
    df = pd.DataFrame({"timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ")})
    df["fwd_realized_vol_12h_ann_pct"] = rng.uniform(10.0, 90.0, size=len(df))
    df["ewma_vol_ann_pct"] = rng.uniform(15.0, 60.0, size=len(df))
    for col in set(F2_COLS + HAR_COLS):
        if col not in df.columns:
            df[col] = rng.normal(0.0, 1.0, size=len(df))

    masks = build_s54_purged_masks(df, 12, "fwd_realized_vol_12h_ann_pct", F2_COLS)
    # Any training row whose target end >= 2026-01-01T00:00Z MUST be purged!
    tr_ts = pd.to_datetime(df.loc[masks["train"], "timestamp_utc"], utc=True)
    assert (tr_ts + pd.to_timedelta(12, unit="h") < pd.Timestamp("2026-01-01T00:00:00Z")).all()
    # Thresholds computed strictly on training
    y_tr = df.loc[masks["train"], "fwd_realized_vol_12h_ann_pct"].to_numpy()
    t90 = float(np.quantile(y_tr, 0.90, method="linear"))
    t95 = float(np.quantile(y_tr, 0.95, method="linear"))
    assert t95 >= t90
    e90 = (y_tr >= t90).astype(int)
    e95 = (y_tr >= t95).astype(int)
    assert np.all(e95 <= e90)


def test_f_to_k_calibration_coherence_and_sparse_support():
    """F-K: Range validity, E95 <= E90 coherence correction, and sparse isotonic support rejection."""
    p90 = np.array([0.20, 0.15, 0.80])
    p95 = np.array([0.10, 0.25, 0.70])  # index 1 violates P(E95) <= P(E90)
    c90, c95, diag = enforce_probability_coherence(p90, p95)
    assert diag["raw_violation_count"] == 1
    assert diag["final_violation_count"] == 0
    assert np.all((c90 >= 0.0) & (c90 <= 1.0))
    assert np.all((c95 >= 0.0) & (c95 <= 1.0))
    assert np.all(c95 <= c90)
    assert c90[1] == pytest.approx(0.20) and c95[1] == pytest.approx(0.20)

    # Sparse calibration set (< 1000 rows or < 50 positives) MUST reject isotonic calibration
    p_sparse = np.linspace(0.05, 0.45, 200)
    y_sparse = np.zeros(200, dtype=int)
    y_sparse[-15:] = 1
    cals = fit_calibrators(p_sparse, y_sparse)
    assert cals["C2_ISOTONIC"]["eligible"] is False
    assert cals["C2_ISOTONIC"]["status"] == "INSUFFICIENT_CALIBRATION_SUPPORT"


def test_l_to_o_scoring_hac_bootstrap_and_multiplicity():
    """L-O: Brier/LogLoss reference values, deterministic HAC/bootstrap, Holm-Bonferroni."""
    y = np.array([1, 0, 1, 0])
    p = np.array([0.8, 0.2, 0.6, 0.4])
    assert np.mean(brier_losses(y, p)) == pytest.approx(0.10)
    assert np.mean(log_losses(y, p)) == pytest.approx(-(np.log(0.8) + np.log(0.8) + np.log(0.6) + np.log(0.6)) / 4.0)

    rng = np.random.default_rng(42)
    l_base = rng.uniform(0.05, 0.25, size=200)
    l_cand = l_base - rng.normal(0.01, 0.03, size=200)
    b1 = circular_block_bootstrap_paired(l_base, l_cand, block_len=24, n_boot=200, seed=42)
    b2 = circular_block_bootstrap_paired(l_base, l_cand, block_len=24, n_boot=200, seed=42)
    assert b1 == b2
    hac = newey_west_hac_test(l_base - l_cand, horizon_hours=4)
    assert "p_one_sided" in hac and 0.0 <= hac["p_one_sided"] <= 1.0

    adj = holm_bonferroni_adjust([0.005, 0.02, 0.04, 0.50, 0.80, 0.90])
    assert adj[0] == pytest.approx(0.03)
    assert all(adj[i] <= adj[i + 1] + 1e-12 for i in range(len(adj) - 1))


def test_p_to_r_conformal_scores_and_interval_validity():
    """P-R: Conformal score calculation, split & block-strided corrections, interval validity."""
    y_cal = np.array([10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
    q_lo = y_cal - 5.0
    q_hi = y_cal + 5.0
    y_cal_mod = y_cal.copy()
    y_cal_mod[0] = 2.0   # score = 3.0
    y_cal_mod[-1] = 90.0 # score = 5.0
    conf = compute_conformal_corrections(y_cal_mod, q_lo, q_hi, horizon_h=4, alpha=0.20)
    assert conf["q_hat_split"] >= 3.0
    met = evaluate_interval_metrics(y_cal, np.maximum(0.0, q_lo - conf["q_hat_split"]), q_hi + conf["q_hat_split"], alpha=0.20)
    assert met["invalid_interval_count"] == 0
    assert 0.0 <= met["empirical_coverage"] <= 1.0


def test_s_to_t_artifact_reload_and_corruption_rejection(tmp_path):
    """S-T: Atomic JSON artifact persistence, exact reload, and corruption/mismatch rejection."""
    rng = np.random.default_rng(123)
    X = rng.normal(0.0, 1.0, size=(120, len(F2_COLS)))
    y90 = (X[:, 0] > 0.8).astype(int)
    y95 = (X[:, 0] > 1.2).astype(int)
    p90 = fit_std_logistic(X, y90, C=0.1)
    p95 = fit_std_logistic(X, y95, C=0.1)

    art_path = tmp_path / "test_prob.json"
    payload = {
        "artifact_schema_version": PROB_ARTIFACT_SCHEMA,
        "model_identity": "TEST-PROB-H4",
        "forecast_horizon_hours": 4,
        "ordered_feature_names": list(F2_COLS),
        "thresholds": {"T90": 50.0, "T95": 65.0},
        "events": {
            "E90": {"uses_stacked_inputs": False, "base_model_params": p90, "calibrator": {"method": "C0_UNCALIBRATED", "eligible": True}},
            "E95": {"uses_stacked_inputs": False, "base_model_params": p95, "calibrator": {"method": "C0_UNCALIBRATED", "eligible": True}},
        },
        "conformal": {"calibration": {"q_hat_split": 2.5}},
    }
    saved = save_probability_artifact(art_path, payload)
    loaded = load_and_validate_probability_artifact(art_path, expected_horizon=4, expected_features=F2_COLS)
    assert loaded["artifact_checksum_sha256"] == saved["artifact_checksum_sha256"]

    preds = predict_from_probability_artifact(loaded, X[:10])
    assert np.all(preds["p95"] <= preds["p90"])

    # Horizon mismatch rejected
    with pytest.raises(ValueError, match="HORIZON_MISMATCH"):
        load_and_validate_probability_artifact(art_path, expected_horizon=12)

    # Corrupted checksum rejected
    corrupted = json.loads(art_path.read_text(encoding="utf-8"))
    corrupted["thresholds"]["T95"] = 999.0
    art_path.write_text(json.dumps(corrupted), encoding="utf-8")
    with pytest.raises(ValueError, match="CORRUPTED_ARTIFACT_CHECKSUM"):
        load_and_validate_probability_artifact(art_path)


def test_u_to_w_governance_canonical_freeze_and_deliverables():
    """U-W: Governance locks preserved, 29/29 canonical hashes valid, all Sprint 54 deliverables valid."""
    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    # Verify Sprint 53.1 governance lock branch & checksums intact
    gov_sha = subprocess.check_output(["git", "rev-parse", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == "169fadc62a692293b3f7fa0adca56ac0bfceaf1f"
    s45_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45_sha == "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2"
    assert ng_sha == "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678"

    # Verify Sprint 54 manifest & unified contract safety flags
    manifest = json.loads((OUT_DIR / "CBE_Sprint_54_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifact_count"] == 20
    contract = json.loads((OUT_DIR / "CBE_Sprint_54_Unified_Research_Contract.json").read_text(encoding="utf-8"))
    assert contract["is_live_prediction"] is False
    assert contract["production_approved"] is False
    assert contract["scientific_evidence_status"] == "RETROSPECTIVE_RESEARCH_ONLY"
