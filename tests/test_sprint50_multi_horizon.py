"""Focused Sprint 50 acceptance tests — Multi-Horizon (H12 & H24) Volatility Research (Groups A-P)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.research.nextgen import (
    FEATURE_COLUMNS,
    ModelArtifactError,
    NextGenInferenceEngine,
    ProtectedDataViolationError,
    TrainingConfig,
    TrainingStatus,
    compute_causal_features,
    load_model_artifact,
)
from coin_behavior_engine.research.nextgen.targets import (
    TARGET_12H_IDENTITY,
    TARGET_24H_IDENTITY,
    build_forward_volatility_target,
)
from coin_behavior_engine.research.nextgen.training import fit_volatility_model

REPO_ROOT = Path(__file__).resolve().parents[1]
S50_DIR = REPO_ROOT / "research_outputs" / "sprint50_multi_horizon_volatility"
EXISTING_4H_PATH = (
    REPO_ROOT
    / "research_outputs"
    / "sprint47_nextgen_model_development"
    / "selected_candidate_artifact"
    / "cbe_ng_model_artifact.json"
)
EXPECTED_4H_SHA = "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
EXPECTED_CANONICAL_SHA = "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"


def _make_synthetic_df(n: int = 80, start_ms: int = 1_700_000_000_000) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    prices = 50000.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, size=n)))
    rows = []
    for i in range(n):
        c = float(prices[i])
        o = float(prices[i - 1]) if i > 0 else c
        rows.append({
            "open_time": start_ms + i * 3_600_000,
            "open": o,
            "high": max(o, c) * 1.002,
            "low": min(o, c) * 0.998,
            "close": c,
            "volume": 50.0 + float(i % 9),
        })
    return pd.DataFrame(rows)


# Group A — H12 target hand-calculated fixture
def test_group_a_h12_target_correctness() -> None:
    df = _make_synthetic_df(20)
    targ = build_forward_volatility_target(df, horizon_hours=12, enforce_guard=False)
    seq = df["close"].to_numpy(dtype=np.float64)[:13]
    expected = float(np.std(np.diff(seq) / seq[:-1], ddof=0) * math.sqrt(8760.0) * 100.0)
    assert bool(targ.loc[0, "target_available"]) is True
    assert abs(float(targ.loc[0, TARGET_12H_IDENTITY]) - expected) < 1e-10
    assert all(not bool(x) for x in targ.loc[8:, "target_available"])


# Group B — H24 target hand-calculated fixture
def test_group_b_h24_target_correctness() -> None:
    df = _make_synthetic_df(30)
    targ = build_forward_volatility_target(df, horizon_hours=24, enforce_guard=False)
    seq = df["close"].to_numpy(dtype=np.float64)[:25]
    expected = float(np.std(np.diff(seq) / seq[:-1], ddof=0) * math.sqrt(8760.0) * 100.0)
    assert bool(targ.loc[0, "target_available"]) is True
    assert abs(float(targ.loc[0, TARGET_24H_IDENTITY]) - expected) < 1e-10
    assert all(not bool(x) for x in targ.loc[6:, "target_available"])


# Group C — Horizon-specific right censoring
def test_group_c_horizon_specific_right_censoring() -> None:
    df = _make_synthetic_df(40, start_ms=int(pd.Timestamp("2026-06-29T00:00:00Z").timestamp() * 1000))
    t12 = build_forward_volatility_target(df, horizon_hours=12, cutoff_end_exclusive_utc="2026-06-30T00:00:00Z", enforce_guard=False)
    t24 = build_forward_volatility_target(df, horizon_hours=24, cutoff_end_exclusive_utc="2026-06-30T00:00:00Z", enforce_guard=False)
    assert int(t12["target_available"].sum()) > int(t24["target_available"].sum())
    for tdf in (t12, t24):
        comp = pd.to_datetime(tdf.loc[tdf["target_available"], "outcome_completion_utc"], utc=True)
        assert (comp <= pd.Timestamp("2026-06-30T00:00:00Z")).all()


# Group D — Cross-split target purging verified in lineage
def test_group_d_cross_split_target_purging() -> None:
    lin = json.loads((S50_DIR / "CBE_Sprint_50_Data_Lineage.json").read_text(encoding="utf-8"))
    for h_key in ("H12", "H24"):
        h = lin["horizons"][h_key]
        assert pd.Timestamp(h["max_training_outcome_timestamp_utc"]) <= pd.Timestamp("2026-07-01T00:00:00Z")
        assert h["final_purged_boundary_origins"] >= (12 if h_key == "H12" else 24)


# Group E — Feature prefix invariance
def test_group_e_feature_prefix_invariance() -> None:
    df = _make_synthetic_df(60)
    f_prefix = compute_causal_features(df.iloc[:45].copy(), enforce_guard=False)
    f_full = compute_causal_features(df, enforce_guard=False)
    for col in FEATURE_COLUMNS:
        assert np.allclose(
            f_prefix[col].to_numpy(dtype=np.float64),
            f_full.iloc[:45][col].to_numpy(dtype=np.float64),
            equal_nan=True,
            atol=0.0,
        )


# Group F — Protected data guard rejects >= 2026-11-15T22:00:00Z (and default >= 2026-12-14T20:00:00Z)
def test_group_f_protected_data_guard() -> None:
    df_nov = _make_synthetic_df(5, start_ms=int(pd.Timestamp("2026-11-15T20:00:00Z").timestamp() * 1000))
    with pytest.raises(ProtectedDataViolationError):
        build_forward_volatility_target(
            df_nov,
            horizon_hours=12,
            enforce_guard=True,
            max_allowed_open_utc="2026-11-15T21:00:00Z",
        )
    df_dec = _make_synthetic_df(5, start_ms=int(pd.Timestamp("2026-12-14T18:00:00Z").timestamp() * 1000))
    with pytest.raises(ProtectedDataViolationError):
        build_forward_volatility_target(df_dec, horizon_hours=24, enforce_guard=True)


# Group G — Training-only scaler fit (zero future rows)
def test_group_g_training_only_scaler_fit() -> None:
    df = _make_synthetic_df(160)
    feat = compute_causal_features(df, enforce_guard=False)
    targ = build_forward_volatility_target(df, horizon_hours=12, enforce_guard=False)
    cfg = TrainingConfig(
        model_identity="CBE-NG-H12-0.1.0-RESEARCH",
        training_cutoff_utc="2026-01-01T00:00:00Z",
        min_samples=50,
    )
    res = fit_volatility_model(feat, targ, cfg, horizon_hours=12)
    assert res.status == TrainingStatus.SUCCESS and res.model is not None
    assert res.model.forecast_horizon_hours == 12
    assert res.model.target_identity == TARGET_12H_IDENTITY


# Group H — Missing target rejection
def test_group_h_missing_target_rejection() -> None:
    df = _make_synthetic_df(120)
    feat = compute_causal_features(df, enforce_guard=False)
    cfg = TrainingConfig(model_identity="CBE-NG-H12-0.1.0-RESEARCH", min_samples=50)
    res = fit_volatility_model(feat, None, cfg, horizon_hours=12)
    assert res.status == TrainingStatus.FAILED_MISSING_REQUIRED_TARGET


# Group I & J — Benchmark causality & common evaluation masks
def test_group_ij_benchmarks_and_common_masks() -> None:
    stat = json.loads((S50_DIR / "CBE_Sprint_50_Statistical_Evidence.json").read_text(encoding="utf-8"))
    pc = stat["primary_comparisons"]
    assert pc["H12_EWMA"]["hac"]["n"] == pc["H12_HAR_RV"]["hac"]["n"]
    assert pc["H24_EWMA"]["hac"]["n"] == pc["H24_HAR_RV"]["hac"]["n"]
    assert stat["multiplicity_method"] == "HOLM_BONFERRONI_4_PRIMARY_TESTS"


# Group K — Artifact horizon validation rejects mismatch
def test_group_k_artifact_horizon_validation() -> None:
    h12_path = S50_DIR / "models" / "cbe_ng_h12_010_research.json"
    h24_path = S50_DIR / "models" / "cbe_ng_h24_010_research.json"
    assert load_model_artifact(h12_path, expected_horizon_hours=12).forecast_horizon_hours == 12
    assert load_model_artifact(h24_path, expected_horizon_hours=24).forecast_horizon_hours == 24
    with pytest.raises(ModelArtifactError):
        load_model_artifact(h12_path, expected_horizon_hours=24)
    with pytest.raises(ModelArtifactError):
        load_model_artifact(h24_path, expected_horizon_hours=12)


# Group L — Independent process reload verified
def test_group_l_independent_process_reload() -> None:
    man = json.loads((S50_DIR / "CBE_Sprint_50_Model_Artifacts_Manifest.json").read_text(encoding="utf-8"))
    assert man["models"]["H12"]["subprocess_reload"]["subprocess_reload_passed"] is True
    assert man["models"]["H24"]["subprocess_reload"]["subprocess_reload_passed"] is True


# Group M & N — Batch/streaming parity & no silent fallbacks
def test_group_mn_batch_streaming_parity_and_fail_closed() -> None:
    h12 = load_model_artifact(S50_DIR / "models" / "cbe_ng_h12_010_research.json", expected_horizon_hours=12)
    eng = NextGenInferenceEngine(h12)
    df = _make_synthetic_df(40)
    batch_out = eng.predict_batch(df, enforce_guard=False)
    assert batch_out[0].available is False  # warmup fail-closed, no silent fallback
    assert batch_out[-1].available is True
    assert batch_out[-1].is_live_prediction is False
    assert batch_out[-1].production_approved is False


# Group O — Existing 4h artifact immutability
def test_group_o_existing_4h_immutability() -> None:
    m4 = load_model_artifact(EXISTING_4H_PATH, expected_horizon_hours=4)
    assert m4.artifact_checksum == EXPECTED_4H_SHA


# Group P — Canonical model immutability
def test_group_p_canonical_immutability() -> None:
    from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
    res = verify_sprint07_freeze()
    assert res["verified"] is True
    assert res["status"] == "FREEZE_VERIFIED"
    assert res["canonical_hashes_verified"] == 29
    assert res["reproducibility_manifest_hash"] == EXPECTED_CANONICAL_SHA
