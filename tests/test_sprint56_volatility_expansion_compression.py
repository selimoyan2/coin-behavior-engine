"""Master Sprint 56 — Focused Functional & Statistical Test Matrix (Requirements A through U)."""

from __future__ import annotations

import hashlib
import json
import math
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
from coin_behavior_engine.research.sprint56_volatility_expansion_compression import (
    COMPRESSION_LOG_THRESH,
    EXPANSION_LOG_THRESH,
    F2_COLS,
    HAR_COLS,
    OUT_DIR,
    REL_ARTIFACT_SCHEMA,
    build_s56_purged_masks,
    classify_log_ratio_events,
    compute_log_volatility_ratio,
    continuous_metrics,
    load_and_validate_relative_vol_artifact,
    predict_from_relative_vol_artifact,
    save_relative_vol_artifact,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a_protected_physical_read_boundary():
    """A: Protected physical read boundary blocks any timestamp >= 2026-11-15T22:00:00Z."""
    bad_df = pd.DataFrame({"open_time": [int(pd.Timestamp("2026-12-20T00:00:00Z").timestamp() * 1000)]})
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, max_allowed_open_utc="2026-11-15T21:00:00Z", context="sprint56_test")


def test_b_to_h_ratio_zero_handling_and_event_boundaries():
    """B-H: Exact ratio, zero denominator & zero forward exclusion, non-finite rejection, symmetric event boundaries."""
    fwd = np.array([60.0, 40.0, 20.0, 0.0, 50.0, np.nan])
    den = np.array([40.0, 40.0, 30.0, 40.0, 0.0, 40.0])
    ratio, lr, counts = compute_log_volatility_ratio(fwd, den)
    assert counts["valid_rows"] == 3
    assert counts["excluded_zero_or_neg_denominator"] == 1
    assert counts["excluded_zero_or_neg_forward_vol"] == 1
    assert counts["excluded_nonfinite_inputs"] == 1
    assert ratio[0] == pytest.approx(1.50)
    assert lr[0] == pytest.approx(EXPANSION_LOG_THRESH)
    assert ratio[2] == pytest.approx(2.0 / 3.0)
    assert lr[2] == pytest.approx(COMPRESSION_LOG_THRESH)

    cls = classify_log_ratio_events(lr[:3])
    assert list(cls) == ["EXPANSION", "NEUTRAL", "COMPRESSION"]


def test_i_to_l_purging_and_common_mask():
    """I-L: Causal purging drops targets crossing split boundaries."""
    rng = np.random.default_rng(11)
    ts = pd.date_range("2025-12-30T00:00:00Z", periods=96, freq="h")
    df = pd.DataFrame({"timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ")})
    df["fwd_realized_vol_12h_ann_pct"] = rng.uniform(15.0, 80.0, size=len(df))
    df["ewma_vol_pct"] = rng.uniform(15.0, 60.0, size=len(df))
    for col in set(F2_COLS + HAR_COLS):
        df[col] = rng.uniform(10.0, 60.0, size=len(df))
    masks, _ = build_s56_purged_masks(df, 12, "fwd_realized_vol_12h_ann_pct", F2_COLS)
    tr_ts = pd.to_datetime(df.loc[masks["train"], "timestamp_utc"], utc=True)
    assert (tr_ts + pd.to_timedelta(12, unit="h") < pd.Timestamp("2026-01-01T00:00:00Z")).all()


def test_m_to_o_metrics_hac_bootstrap_and_holm():
    """M-O: Continuous metrics, deterministic HAC/bootstrap, Holm-Bonferroni."""
    y = np.array([0.0, 0.5, -0.5, 0.2])
    p = np.array([0.0, 0.4, -0.4, 0.2])
    m = continuous_metrics(y, p)
    assert m["mse"] == pytest.approx(0.005)
    assert m["rmse"] == pytest.approx(math.sqrt(0.005), rel=1e-4)

    rng = np.random.default_rng(42)
    se1 = rng.uniform(0.05, 0.3, size=180)
    se2 = se1 - rng.normal(0.01, 0.02, size=180)
    assert circular_block_bootstrap_paired(se1, se2, block_len=24, n_boot=200, seed=42) == circular_block_bootstrap_paired(se1, se2, block_len=24, n_boot=200, seed=42)
    hac = newey_west_hac_test(se1 - se2, horizon_hours=4)
    assert 0.0 <= hac["p_one_sided"] <= 1.0
    adj = holm_bonferroni_adjust([0.01, 0.04, 0.20])
    assert adj[0] == pytest.approx(0.03)


def test_p_to_q_artifact_reload_and_corruption_rejection(tmp_path):
    """P-Q: Atomic JSON persistence, exact reload, horizon/feature/checksum rejection."""
    art_path = tmp_path / "rel_test.json"
    payload = {
        "artifact_schema_version": REL_ARTIFACT_SCHEMA,
        "model_identity": "TEST-REL-H4",
        "forecast_horizon_hours": 4,
        "ordered_feature_names": list(F2_COLS),
        "scaler_mean": [0.0] * len(F2_COLS),
        "scaler_scale": [1.0] * len(F2_COLS),
        "coefficients": [0.1] * len(F2_COLS),
        "intercept": 0.05,
    }
    saved = save_relative_vol_artifact(art_path, payload)
    loaded = load_and_validate_relative_vol_artifact(art_path, expected_horizon=4, expected_features=F2_COLS)
    assert loaded["artifact_checksum_sha256"] == saved["artifact_checksum_sha256"]
    pred = predict_from_relative_vol_artifact(loaded, np.ones((2, len(F2_COLS))))
    assert np.allclose(pred, 0.05 + 0.1 * len(F2_COLS))

    with pytest.raises(ValueError, match="HORIZON_MISMATCH"):
        load_and_validate_relative_vol_artifact(art_path, expected_horizon=12)

    corrupted = json.loads(art_path.read_text(encoding="utf-8"))
    corrupted["intercept"] = 9.99
    art_path.write_text(json.dumps(corrupted), encoding="utf-8")
    with pytest.raises(ValueError, match="CORRUPTED_ARTIFACT_CHECKSUM"):
        load_and_validate_relative_vol_artifact(art_path)


def test_r_to_u_sprint55_governance_freeze_and_manifest():
    """R-U: Sprint 55 preserved, governance locks intact, 29/29 canonical freeze, 18-item manifest."""
    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    # Sprint 55 registry untouched
    s55_reg = json.loads((REPO_ROOT / "research_outputs" / "sprint55_unified_uncertainty" / "CBE_Sprint_55_Scientific_Evidence_Registry.json").read_text(encoding="utf-8"))
    assert s55_reg["registered_model_count"] == 18

    # Governance lock branch & checksums intact
    gov_sha = subprocess.check_output(["git", "rev-parse", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == "169fadc62a692293b3f7fa0adca56ac0bfceaf1f"
    s45_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45_sha == "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2"
    assert ng_sha == "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_56_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifact_count"] == 18
    ext = json.loads((OUT_DIR / "CBE_Sprint_56_Uncertainty_Contract_Extension.json").read_text(encoding="utf-8"))
    assert ext["is_live_prediction"] is False and ext["production_approved"] is False
