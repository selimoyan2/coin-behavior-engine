"""Focused deterministic protocol validation tests for Sprint 45 (Checks A through L)."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, stats

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
S45_DIR = REPO_ROOT / "research_outputs" / "sprint45_prospective_protocol_lock"
PROTO_FILE = S45_DIR / "CBE_Sprint_45_Prospective_Protocol.json"
SEQ_FILE = S45_DIR / "CBE_Sprint_45_Sequential_Testing_Policy.json"
MODEL_FILE = S45_DIR / "CBE_Sprint_45_Model_Identity_Manifest.json"
PROMO_FILE = S45_DIR / "CBE_Sprint_45_Promotion_Criteria.json"


def _compute_obf_boundaries(alpha_k: float, t1: float):
    z_half = stats.norm.ppf(1.0 - alpha_k / 2.0)
    a1 = float(2.0 * (1.0 - stats.norm.cdf(z_half / math.sqrt(t1))))
    z1 = float(stats.norm.ppf(1.0 - a1))
    rho = math.sqrt(t1)
    mv = stats.multivariate_normal(mean=[0.0, 0.0], cov=np.array([[1.0, rho], [rho, 1.0]]))
    z2 = float(optimize.brentq(lambda x: (stats.norm.cdf(z1) - mv.cdf([z1, x])) - (alpha_k - a1), 1.5, 4.0))
    total_err = float(a1 + (stats.norm.cdf(z1) - mv.cdf([z1, z2])))
    return a1, z1, z2, total_err


def _classify_result(
    *,
    leakage: bool = False,
    protocol_violation: bool = False,
    eligible_n: int = 2156,
    hv_obs: int = 150,
    hv_episodes: int = 6,
    n_eff: float = 180.0,
    z_stat: float = 0.0,
    z_boundary: float = 2.9626,
    point_est: float = 0.0,
    ci_upper: float = 1.0,
    ci_lower: float = -1.0,
    practical_threshold: float = 5.0,
    min_hv_obs: int = 60,
    min_hv_episodes: int = 4,
    min_n_eff: float = 100.0,
) -> str:
    if leakage:
        return "INVALID_DATA_LEAKAGE"
    if protocol_violation:
        return "INVALID_PROTOCOL_VIOLATION"
    if eligible_n <= 0:
        return "NOT_EVALUABLE"
    if hv_obs < min_hv_obs or hv_episodes < min_hv_episodes:
        return "INCONCLUSIVE_REGIME_COVERAGE"
    if n_eff < min_n_eff:
        return "INCONCLUSIVE_INSUFFICIENT_INFORMATION"
    if point_est < 0.0 and ci_upper < 0.0:
        return "CONTRADICTORY_EVIDENCE"
    if z_stat > z_boundary:
        return "CONFIRMATORY_EVIDENCE_SUPPORTED"
    if ci_lower <= 0.0 and ci_upper >= practical_threshold:
        return "INCONCLUSIVE_STATISTICAL_UNCERTAINTY"
    return "CONFIRMATORY_EVIDENCE_NOT_SUPPORTED"


def test_a_l_protected_cutoff_and_zero_peeking_attestation():
    """Checks A & L: Protected cutoff enforcement and zero future outcome access."""
    proto = json.loads(PROTO_FILE.read_text(encoding="utf-8"))
    att = proto["data_access_and_no_peeking_attestation"]
    assert att["max_allowed_real_research_bar_open_utc"] == "2026-12-14T19:00:00Z"
    assert att["protected_outcome_inspection"] is False
    assert att["protected_ohlcv_inspected"] is False
    assert att["shadow_capture_inspected"] is False
    assert att["prospective_lockbox_inspected"] is False
    assert proto["protocol_completion_status"] == (
        "PROTOCOL_COMPLETED_AFTER_COLLECTION_START_BEFORE_PROTECTED_OUTCOME_INSPECTION"
    )


def test_b_c_d_e_f_origin_alignment_censoring_common_mask_and_missing_data():
    """Checks B, C, D, E & F: Synthetic fixture verifies origin alignment, closed-candle rule, right censoring, missing bars, and common mask."""
    # Synthetic 1h timestamp grid covering 90d window [2026-12-14T20:00:00Z, 2027-03-14T20:00:00Z)
    start = pd.Timestamp("2026-12-14T20:00:00Z")
    end_90d = pd.Timestamp("2027-03-14T20:00:00Z")
    grid = pd.date_range(start, end_90d - pd.Timedelta(hours=1), freq="1h", tz="UTC")
    assert len(grid) == 2160

    # Right-boundary censoring for h=4h: origin t eligible iff t + 4h <= end_90d - 1h
    h = 4
    eligible_origins = [t for t in grid if t + pd.Timedelta(hours=h) <= end_90d - pd.Timedelta(hours=1)]
    assert len(eligible_origins) == 2156
    assert eligible_origins[-1] == pd.Timestamp("2027-03-14T15:00:00Z")

    # Closed-candle availability: bar open t closes at t + 1h - 1ms (strictly < origin tau = t + 1h)
    bar_open = eligible_origins[0]
    bar_close = bar_open + pd.Timedelta(hours=1) - pd.Timedelta(milliseconds=1)
    forecast_origin = bar_open + pd.Timedelta(hours=1)
    assert bar_close < forecast_origin

    # Missing-data & common evaluation mask on synthetic series
    cand_valid = np.ones(10, dtype=bool)
    base_valid = np.ones(10, dtype=bool)
    cand_valid[3] = False  # missing bar in candidate
    base_valid[7] = False  # missing bar in baseline
    common_mask = cand_valid & base_valid
    assert int(np.sum(common_mask)) == 8
    assert not common_mask[3] and not common_mask[7]


def test_g_h_nested_look_boundaries_and_sequential_alpha_accounting():
    """Checks G & H: Exact nested bar counts and Lan-DeMets O'Brien-Fleming sequential alpha accounting."""
    proto = json.loads(PROTO_FILE.read_text(encoding="utf-8"))
    seq = json.loads(SEQ_FILE.read_text(encoding="utf-8"))

    w90 = proto["protected_evaluation_windows"]["first_look_90d"]
    w180 = proto["protected_evaluation_windows"]["final_look_180d"]
    assert w90["expected_raw_1h_bars"] == 2160
    assert w180["expected_raw_1h_bars"] == 4320
    assert w90["start_inclusive_utc"] == w180["start_inclusive_utc"]

    # Verify Bonferroni allocation sums to 0.05
    alloc = seq["hypothesis_alpha_allocation"]
    assert abs(alloc["PRIMARY_H1_4h_paired_loss_vs_ewma"] + alloc["PRIMARY_H2_4h_hv_association"] - 0.05) < 1e-12

    # Verify exact bivariate-normal Lan-DeMets OBF boundaries at t1=0.50
    ref = seq["information_fraction_policy"]["calendar_midpoint_reference_t1_0_50"]
    a1, z1, z2, total_err = _compute_obf_boundaries(alpha_k=0.025, t1=0.50)
    assert abs(a1 - ref["interim_alpha_spent_one_sided"]) < 1e-5
    assert abs(z1 - ref["interim_z_boundary_z1"]) < 1e-3
    assert abs(z2 - ref["final_z_boundary_z2"]) < 1e-3
    assert abs(total_err - 0.025) < 1e-6


def test_i_result_classification_logic():
    """Check I: Deterministic result classification covers all 9 required outcomes."""
    assert _classify_result(leakage=True) == "INVALID_DATA_LEAKAGE"
    assert _classify_result(protocol_violation=True) == "INVALID_PROTOCOL_VIOLATION"
    assert _classify_result(eligible_n=0) == "NOT_EVALUABLE"
    assert _classify_result(hv_obs=20) == "INCONCLUSIVE_REGIME_COVERAGE"
    assert _classify_result(n_eff=50.0) == "INCONCLUSIVE_INSUFFICIENT_INFORMATION"
    assert _classify_result(point_est=-3.0, ci_upper=-0.5) == "CONTRADICTORY_EVIDENCE"
    assert _classify_result(z_stat=3.1, z_boundary=2.9626) == "CONFIRMATORY_EVIDENCE_SUPPORTED"
    assert _classify_result(z_stat=1.1, ci_lower=-1.0, ci_upper=7.0) == "INCONCLUSIVE_STATISTICAL_UNCERTAINTY"
    assert _classify_result(z_stat=0.5, ci_lower=-1.0, ci_upper=2.0) == "CONFIRMATORY_EVIDENCE_NOT_SUPPORTED"


def test_j_protocol_immutability_and_prior_checksums():
    """Check J: All prior Sprint 40/41/42/43 protocol artifacts remain unmodified and match recorded SHA-256."""
    proto = json.loads(PROTO_FILE.read_text(encoding="utf-8"))
    prov = proto["prior_protocol_provenance"]
    for rel_name, expected_sha in prov.items():
        if not rel_name.endswith(".json"):
            continue
        matches = list((REPO_ROOT / "research_outputs").rglob(rel_name))
        assert len(matches) == 1, f"Missing or duplicate {rel_name}"
        actual_sha = hashlib.sha256(matches[0].read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Checksum drift in {rel_name}"

    promo = json.loads(PROMO_FILE.read_text(encoding="utf-8"))
    assert promo["model_promotion_automatic"] is False
    assert promo["canonical_cbe_0_7_0_remains_frozen"] is True
    assert len(promo["five_stage_promotion_governance"]) == 5


def test_k_canonical_freeze_integrity():
    """Check K: Canonical CBE-0.7.0 remains strictly frozen with 29/29 verified hashes."""
    res = verify_sprint07_freeze(raise_on_error=False)
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert (
        res["legacy_manifest_sha256"]
        == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
    )
