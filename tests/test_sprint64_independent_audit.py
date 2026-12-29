"""Master Sprint 64: Focused Verification Tests for Independent Economic Audit & Offline Collector."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from coin_behavior_engine.economic_engine.operational_collector import (
    COLLECTOR_ENABLED,
    COLLECTOR_IDENTITY,
    NETWORK_FETCH_ENABLED,
    PRODUCTION_APPROVED,
    run_20_synthetic_collector_verifications,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint64_independent_economic_audit"
S63_MANIFEST = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design" / "CBE_Sprint_63_SHA256_Artifact_Manifest.json"
S63_PROTO = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design" / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json"


def test_sprint64_collector_defaults_and_canonical_freeze():
    assert COLLECTOR_IDENTITY == "CBE-MULTI-ASSET-OPERATIONAL-COLLECTOR-0.1.0"
    assert COLLECTOR_ENABLED is False
    assert NETWORK_FETCH_ENABLED is False
    assert PRODUCTION_APPROVED is False

    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    # Sprint 63 manifest & DRAFT_V1 preserved byte-for-byte
    assert hashlib.sha256(S63_MANIFEST.read_bytes()).hexdigest() == "ad00deef266967cc79f4cc0a5e3f9cfa1d3bff512591ed8e024612bec3c44c46"
    assert hashlib.sha256(S63_PROTO.read_bytes()).hexdigest() == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"


def test_sprint64_20_synthetic_collector_scenarios():
    res = run_20_synthetic_collector_verifications()
    assert res["overall_status"] == "ALL_20_SYNTHETIC_COLLECTOR_SCENARIOS_PASSED"
    assert res["scenarios_passed"] == 20
    assert res["scenarios_total"] == 20
    assert res["real_market_data_downloaded"] is False
    assert res["collector_activated"] is False


def test_sprint64_all_19_deliverables_and_sha256_manifest():
    required = [
        "CBE_Sprint_64_Independent_Audit_Report.md",
        "CBE_Sprint_64_Audit_Findings.json",
        "CBE_Sprint_64_Economic_Evidence_Audit.json",
        "CBE_Sprint_64_Accounting_Audit.json",
        "CBE_Sprint_64_Portfolio_Policy_Parity.json",
        "CBE_Sprint_64_Prospective_Execution_Audit.json",
        "CBE_Sprint_64_Collector_Architecture.json",
        "CBE_Sprint_64_Collector_Validation.json",
        "CBE_Sprint_64_Operational_Data_Readiness.json",
        "CBE_Sprint_64_Persistence_Recovery_Audit.json",
        "CBE_Sprint_64_Protocol_Completeness_Audit.json",
        "CBE_Sprint_64_Scientific_Isolation_Audit.json",
        "CBE_Sprint_64_Backup_Retention_Status.json",
        "CBE_Sprint_64_Real_Execution_Safety_Audit.json",
        "CBE_Sprint_64_Dashboard_V17_Readiness.json",
        "CBE_Sprint_64_Remediation_Report.md",
        "CBE_Sprint_64_Activation_Readiness_Matrix.json",
        "CBE_Sprint_64_Future_Roadmap.md",
        "CBE_Sprint_64_SHA256_Artifact_Manifest.json",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_64_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_excludes_self"] is True
    assert manifest["file_count"] == 18
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel


def test_sprint64_audit_decisions_and_honesty():
    findings = json.loads((OUT_DIR / "CBE_Sprint_64_Audit_Findings.json").read_text(encoding="utf-8"))
    assert findings["external_third_party_audit_performed"] is False
    assert findings["counts"]["P0_CRITICAL"] == 0
    assert findings["counts"]["P1_HIGH"] == 0

    v17 = json.loads((OUT_DIR / "CBE_Sprint_64_Dashboard_V17_Readiness.json").read_text(encoding="utf-8"))
    assert v17["decision"] == "DASHBOARD_V17_IMPLEMENTATION_READY"
    assert v17["dashboard_v17_implemented"] is False

    act = json.loads((OUT_DIR / "CBE_Sprint_64_Activation_Readiness_Matrix.json").read_text(encoding="utf-8"))
    assert act["paper_observation_activation_readiness"] == "PAPER_OBSERVATION_ACTIVATION_BLOCKED"
    assert act["paper_observation_active"] is False
