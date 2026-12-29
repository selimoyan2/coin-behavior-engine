"""Master Sprint 57.1 — Focused Governance Durability, Archival & Retention Tests (A–R)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.data_guard import ProtectedDataViolationError, enforce_protected_data_boundary
from coin_behavior_engine.research.sprint57_1_governance_durability import (
    OUT_DIR,
    REGISTRY_V11_IDENTITY,
    run_synthetic_retention_storage_verification,
)
from coin_behavior_engine.research.sprint57_governance_observation_readiness import (
    EXPECTED_GOV_COMMIT,
    EXPECTED_NG_LOCK_SHA,
    EXPECTED_S45_LOCK_SHA,
    GOVERNANCE_BRANCH,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a_to_f_governance_and_honest_backup_blocker():
    """A-F: Governance commit/checksums verified; backup blocker reported honestly without fabricating off-host success."""
    gov_sha = subprocess.check_output(["git", "rev-parse", GOVERNANCE_BRANCH], cwd=str(REPO_ROOT), text=True).strip()
    assert gov_sha == EXPECTED_GOV_COMMIT
    s45 = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert s45 == EXPECTED_S45_LOCK_SHA and ng == EXPECTED_NG_LOCK_SHA

    bm = json.loads((OUT_DIR / "CBE_Sprint_57_1_Backup_Manifest.json").read_text(encoding="utf-8"))
    assert bm["backup_status"] == "BLOCKED_AWAITING_AUTHORIZED_DESTINATION_OR_KEY"
    assert bm["actual_backup_created"] is False
    assert bm["backup_off_host_verified"] is False


def test_g_to_i_finalized_archival_and_registry_v11():
    """G-I: Finalized Sprint 54/56 archival dispositions, original artifacts preserved, registry 1.1.0 valid."""
    arch = json.loads((OUT_DIR / "CBE_Sprint_57_1_Model_Archival_Dispositions.json").read_text(encoding="utf-8"))
    assert arch["status"] == "FINALIZED_OPERATOR_APPROVED"
    assert arch["deletion_performed"] is False
    assert arch["sprint54_probability_models"]["final_disposition"] == "ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE"
    assert arch["sprint54_conformal_intervals"]["final_disposition"] == "ARCHIVED_INSUFFICIENT_DEMONSTRATED_VALUE"
    assert arch["sprint56_relative_volatility_models"]["H4"]["final_disposition"] == "ARCHIVED_INCONCLUSIVE_EVIDENCE"
    assert arch["sprint56_relative_volatility_models"]["H12"]["final_disposition"] == "ARCHIVED_NEGATIVE_INCREMENTAL_EVIDENCE"
    assert arch["sprint56_relative_volatility_models"]["H24"]["final_disposition"] == "ARCHIVED_NEGATIVE_INCREMENTAL_EVIDENCE"

    reg11 = json.loads((OUT_DIR / "CBE_Sprint_57_1_Scientific_Registry_Update.json").read_text(encoding="utf-8"))
    assert reg11["registry_identity"] == REGISTRY_V11_IDENTITY
    assert reg11["registered_model_count"] == 21
    # Original Sprint 55 registry untouched at 18
    reg10 = json.loads((REPO_ROOT / "research_outputs" / "sprint55_unified_uncertainty" / "CBE_Sprint_55_Scientific_Evidence_Registry.json").read_text(encoding="utf-8"))
    assert reg10["registered_model_count"] == 18


def test_j_to_r_retention_storage_protected_guard_and_freeze():
    """J-R: Atomic write-once storage, corruption/unauth/premature rejection, protected read guard, canonical freeze."""
    ev = run_synthetic_retention_storage_verification()
    assert ev["synthetic_storage_verification_passed"] is True
    assert ev["storage_immutability_level"] == "APPLICATION_WRITE_ONCE"
    assert ev["actual_protected_snapshot_created"] is False

    bad_df = pd.DataFrame({"open_time": [int(pd.Timestamp("2027-01-05T00:00:00Z").timestamp() * 1000)]})
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, max_allowed_open_utc="2026-11-15T21:00:00Z", context="sprint57_1_test")

    assert FROZEN_MODEL_VERSION == "CBE-0.7.0"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    man = json.loads((OUT_DIR / "CBE_Sprint_57_1_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert man["artifact_count"] == 10
