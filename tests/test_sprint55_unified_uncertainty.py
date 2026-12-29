"""Master Sprint 55 — Focused Functional Test Matrix (Requirements A through W)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.data_guard import ProtectedDataViolationError, enforce_protected_data_boundary
from coin_behavior_engine.research.sprint55_unified_uncertainty import (
    ABSTENTION_CATALOG,
    DEPLOYMENT_STATUS_ENUM,
    FUNCTIONAL_STATUS_ENUM,
    HISTORICAL_EVIDENCE_STATUS_ENUM,
    OUT_DIR,
    PROSPECTIVE_STATUS_ENUM,
    RELIABILITY_DIMENSIONS,
    build_scientific_evidence_registry,
    build_unified_uncertainty_output,
    evaluate_abstention,
    validate_cross_component_consistency,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a_to_f_registry_identities_checksums_classification_and_exclusions():
    """A-F: Registry identities, checksums, independent classification dimensions, locked candidate, archived S54, conformal exclusion."""
    reg = build_scientific_evidence_registry()
    assert reg["registered_model_count"] >= 14
    by_id = {m["model_identity"]: m for m in reg["models"]}

    # Locked candidate preserved distinctly from Sprint 52
    assert "CBE-NG-0.2.0-RESEARCH-CANDIDATE" in by_id
    assert by_id["CBE-NG-0.2.0-RESEARCH-CANDIDATE"]["model_checksum"] == "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
    assert by_id["CBE-NG-0.2.0-RESEARCH-CANDIDATE"]["prospective_status"] == "FORMALLY_LOCKED"

    # Independent evidence classification dimensions verified on every entry
    for m in reg["models"]:
        assert m["functional_status"] in FUNCTIONAL_STATUS_ENUM
        assert m["historical_evidence_status"] in HISTORICAL_EVIDENCE_STATUS_ENUM
        assert m["prospective_status"] in PROSPECTIVE_STATUS_ENUM
        assert m["deployment_status"] in DEPLOYMENT_STATUS_ENUM
        assert m["deployment_status"] != "PRODUCTION_ACTIVE"

    # Sprint 54 probability models restricted & archived
    for h in ("H4", "H12", "H24"):
        pm = by_id[f"CBE-NG-PROB-{h}-0.1.0-RESEARCH"]
        assert pm["proposed_disposition"] == "PROPOSED_ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE"
        assert pm["historical_evidence_status"] == "RETROSPECTIVE_NO_INCREMENTAL_VALUE"
        assert pm["model_checksum"] and len(pm["model_checksum"]) == 64

    # Conformal excluded as default; Sprint 53 Q retained as reference
    disp = json.loads((OUT_DIR / "CBE_Sprint_55_Model_Disposition_Proposal.json").read_text(encoding="utf-8"))
    assert disp["sprint54_conformal_intervals"]["proposed_disposition"] == "PROPOSED_ARCHIVED_INSUFFICIENT_DEMONSTRATED_VALUE"
    assert disp["sprint53_quantile_models"]["proposed_disposition"] == "RETAIN_AS_REFERENCE_CONDITIONAL_QUANTILE_INTERVAL_ARCHITECTURE"


def test_g_to_i_point_quantile_and_probability_null_contracts():
    """G-I: Point forecast, quantile interval validity, and probability null handling."""
    u_doc = json.loads((OUT_DIR / "CBE_Sprint_55_Unified_Uncertainty_Contract.json").read_text(encoding="utf-8"))
    ex = u_doc["synthetic_fixture_example"]
    assert ex["compatibility_status"] == "COMPATIBLE_OFFLINE_RESEARCH_COMPONENTS"
    assert ex["is_live_prediction"] is False
    assert ex["production_approved"] is False
    assert ex["model_provenance"]["provenance_classification"] == "SYNTHETIC_FIXTURE_ONLY"
    assert ex["extreme_probability"]["extreme_probability_90"] is None
    assert ex["extreme_probability"]["extreme_probability_95"] is None
    assert ex["extreme_probability"]["probability_available"] is False
    assert ex["extreme_probability"]["probability_unavailable_reason"] == "NO_VALIDATED_INCREMENTAL_PROBABILITY_MODEL"
    assert ex["quantile_interval"]["lower_quantile"] <= ex["quantile_interval"]["upper_quantile"]


def test_j_to_n_abstention_engine_conditions():
    """J-N: Missing data, artifact corruption, schema mismatch, unsupported horizon, insufficient scientific evidence."""
    assert len(ABSTENTION_CATALOG) == 14

    r_miss = evaluate_abstention(horizon_hours=4, missing_data=True)
    assert r_miss["abstain_all_forecasts"] is True
    assert "MISSING_DATA" in r_miss["blocking_reason_codes"]
    assert r_miss["silent_fallback_used"] is False
    assert r_miss["fabricated_default_used"] is False

    r_corrupt = evaluate_abstention(horizon_hours=4, artifact_corrupted=True)
    assert "ARTIFACT_INTEGRITY_FAILURE" in r_corrupt["blocking_reason_codes"]

    r_schema = evaluate_abstention(horizon_hours=4, schema_mismatch=True)
    assert "FEATURE_SCHEMA_MISMATCH" in r_schema["blocking_reason_codes"]

    r_hor = evaluate_abstention(horizon_hours=72)
    assert "UNSUPPORTED_HORIZON" in r_hor["blocking_reason_codes"]

    r_prob = evaluate_abstention(horizon_hours=12, request_default_probability=True)
    codes = {t["reason_code"] for t in r_prob["triggered_conditions"]}
    assert "INSUFFICIENT_SCIENTIFIC_EVIDENCE" in codes
    assert "UNVALIDATED_PROBABILITY_CALIBRATION" in codes


def test_o_to_s_cross_component_rejection_and_no_fabricated_confidence():
    """O-S: Origin/unit mismatch rejection, synthetic provenance, no fabricated confidence score, no auto promotion."""
    pt = {
        "forecast_origin_utc": "2026-08-15T12:00:00Z",
        "forecast_horizon_hours": 4,
        "target_definition": "fwd_realized_vol_4h_ann_pct",
        "target_units": "annualized_pct",
        "model_identity": "CBE-NG-MS-H4-0.1.0-RESEARCH",
        "model_checksum": "abc",
        "availability_status": "AVAILABLE",
    }
    q_bad_origin = {
        "forecast_origin_utc": "2026-08-15T13:00:00Z",  # mismatch!
        "forecast_horizon_hours": 4,
        "target_definition": "fwd_realized_vol_4h_ann_pct",
        "target_units": "bps",  # unit mismatch!
        "lower_quantile": 20.0,
        "upper_quantile": 50.0,
        "model_identity": "CBE-NG-Q-H4-0.1.0-RESEARCH",
        "model_checksum": "def",
        "availability_status": "AVAILABLE",
    }
    prob_ok = {"extreme_probability_90": None, "extreme_probability_95": None, "probability_available": False}
    ok, errs = validate_cross_component_consistency(
        asset="BTCUSDT", market="BINANCE_SPOT", forecast_origin_utc="2026-08-15T12:00:00Z",
        forecast_horizon_hours=4, point_component=pt, quantile_component=q_bad_origin, probability_component=prob_ok,
    )
    assert ok is False
    assert "QUANTILE_ORIGIN_MISMATCH" in errs
    assert "QUANTILE_TARGET_UNITS_MISMATCH" in errs

    # Fabricated confidence score rejected
    with pytest.raises(ValueError, match="FABRICATED_CONFIDENCE_SCORE_PROHIBITED"):
        build_unified_uncertainty_output(
            forecast_origin_utc="2026-08-15T12:00:00Z",
            forecast_horizon_hours=4,
            point_forecast=pt,
            quantile_interval=q_bad_origin,
            reliability_diagnostics={"weighted_confidence_score": "85%"},
            abstention=evaluate_abstention(horizon_hours=4),
        )

    # Promotion policy prohibits automatic promotion
    prom = json.loads((OUT_DIR / "CBE_Sprint_55_Model_Promotion_Proposal.json").read_text(encoding="utf-8"))
    assert prom["automatic_stage_transition_prohibited"] is True
    assert len(prom["stages"]) == 7


def test_t_to_w_protected_guard_governance_freeze_and_manifest():
    """T-W: Protected data guard, governance lock preservation, 29/29 canonical freeze, 14-item manifest."""
    bad_df = pd.DataFrame({"open_time": [int(pd.Timestamp("2026-12-20T00:00:00Z").timestamp() * 1000)]})
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, max_allowed_open_utc="2026-11-15T21:00:00Z", context="sprint55_test")

    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    gov_sha = subprocess.check_output(["git", "rev-parse", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == "169fadc62a692293b3f7fa0adca56ac0bfceaf1f"
    s45_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45_sha == "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2"
    assert ng_sha == "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_55_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifact_count"] == 14
    assert len(RELIABILITY_DIMENSIONS) == 9
