"""Master Sprint 57 — Focused Governance, Backup Dry-Run, Snapshot & Auth Gate Test Matrix (A–S)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.data_guard import ProtectedDataViolationError, enforce_protected_data_boundary
from coin_behavior_engine.research.sprint57_governance_observation_readiness import (
    EXPECTED_GOV_COMMIT,
    EXPECTED_NG_CAND_SHA,
    EXPECTED_NG_FEAT1_SHA,
    EXPECTED_NG_LOCK_SHA,
    EXPECTED_S45_LOCK_SHA,
    GOVERNANCE_BRANCH,
    OUT_DIR,
    evaluate_authorization_gate,
    format_ist,
    run_synthetic_backup_restore_dry_run,
    run_synthetic_snapshot_dry_run,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a_to_f_governance_identity_backup_inventory_and_synthetic_restore():
    """A-F: Governance commit/checksums, 10-category backup inventory, synthetic restore & corruption rejection."""
    gov_sha = subprocess.check_output(["git", "rev-parse", GOVERNANCE_BRANCH], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == EXPECTED_GOV_COMMIT
    s45 = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45 == EXPECTED_S45_LOCK_SHA and ng == EXPECTED_NG_LOCK_SHA

    inv = json.loads((OUT_DIR / "CBE_Sprint_57_Governance_Backup_Inventory.json").read_text(encoding="utf-8"))
    assert len(inv["categories"]) == 10
    assert inv["real_backup_created"] is False
    assert inv["governance_remote_push_performed"] is False

    dr = run_synthetic_backup_restore_dry_run()
    assert dr["all_checks_passed"] is True
    assert dr["proves_real_backup_exists"] is False


def test_g_to_k_calendar_istanbul_and_synthetic_snapshot_dry_run():
    """G-K: Exact UTC boundaries, IANA Istanbul conversion, target eligibility, missing/dup/generation checks."""
    assert format_ist("2027-01-01T00:00:00Z") == "2027-01-01 03:00 TSİ"
    assert format_ist("2027-03-14T20:00:00Z") == "2027-03-14 23:00 TSİ"
    assert format_ist("2027-06-12T20:00:00Z") == "2027-06-12 23:00 TSİ"
    assert format_ist("2027-07-01T00:00:00Z") == "2027-07-01 03:00 TSİ"

    snap = run_synthetic_snapshot_dry_run()
    assert snap["all_15_cases_passed"] is True


def test_l_to_o_authorization_gate_zero_interim_and_protected_guard():
    """L-O: Unauthorized, premature, and NextGen interim-look evaluations rejected; protected read guard enforced."""
    # Premature + unauthorized
    g1 = evaluate_authorization_gate(
        protocol_identity="CBE_NG_020_PROSPECTIVE_VALIDATION",
        protocol_checksum=EXPECTED_NG_LOCK_SHA,
        expected_protocol_checksum=EXPECTED_NG_LOCK_SHA,
        model_checksum=EXPECTED_NG_CAND_SHA,
        expected_model_checksum=EXPECTED_NG_CAND_SHA,
        feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        expected_feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        current_utc=datetime(2027, 4, 1, 0, 0, tzinfo=timezone.utc),
        window_end_exclusive_utc="2027-07-01T00:00:00Z",
        target_completion_satisfied=True,
        snapshot_verified=True,
        data_support_satisfied=True,
        explicit_operator_authorization=False,
        is_nextgen_interim_look=True,
    )
    assert g1["EVALUATION_AUTHORIZED"] is False
    assert g1["NEXTGEN_INTERIM_LOOKS_ALLOWED"] == 0
    assert "NEXTGEN_ZERO_INTERIM_LOOKS_VIOLATION" in g1["blocking_reasons"]
    assert "OBSERVATION_WINDOW_NOT_YET_CLOSED" in g1["blocking_reasons"]
    assert "MISSING_EXPLICIT_OPERATOR_EVALUATION_AUTHORIZATION" in g1["blocking_reasons"]

    # Authorized after window closure with all 9 conditions satisfied
    g2 = evaluate_authorization_gate(
        protocol_identity="CBE_NG_020_PROSPECTIVE_VALIDATION",
        protocol_checksum=EXPECTED_NG_LOCK_SHA,
        expected_protocol_checksum=EXPECTED_NG_LOCK_SHA,
        model_checksum=EXPECTED_NG_CAND_SHA,
        expected_model_checksum=EXPECTED_NG_CAND_SHA,
        feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        expected_feature_schema_checksum=EXPECTED_NG_FEAT1_SHA,
        current_utc=datetime(2027, 7, 2, 0, 0, tzinfo=timezone.utc),
        window_end_exclusive_utc="2027-07-01T00:00:00Z",
        target_completion_satisfied=True,
        snapshot_verified=True,
        data_support_satisfied=True,
        explicit_operator_authorization=True,
        is_nextgen_interim_look=False,
    )
    assert g2["EVALUATION_AUTHORIZED"] is True

    bad_df = pd.DataFrame({"open_time": [int(pd.Timestamp("2027-01-05T00:00:00Z").timestamp() * 1000)]})
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, max_allowed_open_utc="2026-11-15T21:00:00Z", context="sprint57_test")


def test_p_to_s_sprint55_56_canonical_freeze_and_manifest():
    """P-S: Sprint 55/56 preserved, 29/29 canonical freeze verified, 11-item Sprint 57 manifest intact."""
    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    s55_reg = json.loads((REPO_ROOT / "research_outputs" / "sprint55_unified_uncertainty" / "CBE_Sprint_55_Scientific_Evidence_Registry.json").read_text(encoding="utf-8"))
    assert s55_reg["registered_model_count"] == 18

    s56_man = json.loads((REPO_ROOT / "research_outputs" / "sprint56_volatility_expansion_compression" / "CBE_Sprint_56_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert s56_man["artifact_count"] == 18

    s57_man = json.loads((OUT_DIR / "CBE_Sprint_57_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert s57_man["artifact_count"] == 11
