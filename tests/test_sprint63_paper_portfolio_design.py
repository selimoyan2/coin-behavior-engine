"""Master Sprint 63: Focused Verification Tests for Paper Portfolio Protocol Design & Consolidation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from coin_behavior_engine.economic_engine.paper_portfolio_design import (
    OBSERVATION_ACTIVE,
    PAPER_PORTFOLIO_DESIGN_IDENTITY,
    PRODUCTION_APPROVED,
    PROTOCOL_LOCKED,
    REAL_EXECUTION_ALLOWED,
    SIMULATION_ONLY,
    run_15_synthetic_lifecycle_verifications,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S62_MANIFEST = REPO_ROOT / "research_outputs" / "sprint62_multi_asset_economic_validation" / "CBE_Sprint_62_SHA256_Artifact_Manifest.json"


def test_sprint63_design_flags_and_canonical_freeze():
    assert PAPER_PORTFOLIO_DESIGN_IDENTITY == "CBE-PAPER-PORTFOLIO-0.1.0-DESIGN"
    assert SIMULATION_ONLY is True
    assert REAL_EXECUTION_ALLOWED is False
    assert PRODUCTION_APPROVED is False
    assert OBSERVATION_ACTIVE is False
    assert PROTOCOL_LOCKED is False

    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29
    assert hashlib.sha256(S62_MANIFEST.read_bytes()).hexdigest() == "a82c5f1e6aa6aa404150905de2d6e28eda7b0d6e22a6cc06cf8784b9e66ce15d"


def test_sprint63_15_synthetic_lifecycle_scenarios():
    res = run_15_synthetic_lifecycle_verifications()
    assert res["overall_status"] == "ALL_15_SYNTHETIC_LIFECYCLE_SCENARIOS_PASSED"
    assert res["scenarios_passed"] == 15
    assert res["scenarios_total"] == 15


def test_sprint63_all_18_deliverables_and_sha256_manifest():
    required = [
        "CBE_Sprint_63_Research_Consolidation_Report.md",
        "CBE_Economic_Evidence_Registry_V1.json",
        "CBE_Sprint_63_Strategy_Disposition.json",
        "CBE_Sprint_63_Passive_Portfolio_Registry.json",
        "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json",
        "CBE_Sprint_63_Activation_Authorization_Gate.json",
        "CBE_Sprint_63_Operational_Data_Inventory.json",
        "CBE_Sprint_63_Scientific_Isolation_Assessment.json",
        "CBE_Sprint_63_Paper_Execution_Contract.json",
        "CBE_Sprint_63_Portfolio_State_Machine.json",
        "CBE_Sprint_63_Persistence_Contract.json",
        "CBE_Sprint_63_Valuation_Contract.json",
        "CBE_Sprint_63_Economic_Evaluation_Design.json",
        "CBE_Sprint_63_Dashboard_V17_Contract_TR.json",
        "CBE_Sprint_63_Synthetic_Verification.json",
        "CBE_Sprint_63_Independent_Audit_Checklist.md",
        "CBE_Sprint_63_Future_Roadmap.md",
        "CBE_Sprint_63_SHA256_Artifact_Manifest.json",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_63_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_excludes_self"] is True
    assert manifest["file_count"] == 17
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel


def test_sprint63_protocol_draft_operational_honesty_and_p4_method():
    proto = json.loads((OUT_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_text(encoding="utf-8"))
    assert proto["status"] == "DRAFT_NOT_LOCKED"
    assert proto["protocol_locked"] is False
    assert proto["observation_active"] is False
    assert proto["actual_start_timestamp_utc"] is None
    assert len(proto["portfolios"]) == 6

    ops = json.loads((OUT_DIR / "CBE_Sprint_63_Operational_Data_Inventory.json").read_text(encoding="utf-8"))
    assert ops["status"] == "MULTI_ASSET_OPERATIONAL_DATA_NOT_READY"
    assert ops["multi_asset_operational_data_ready"] is False
    assert ops["new_collector_required"] is True

    reg = json.loads((OUT_DIR / "CBE_Sprint_63_Passive_Portfolio_Registry.json").read_text(encoding="utf-8"))
    assert "INVERSE_VOLATILITY" in reg["p4_allocation_method_verified"]
    assert reg["operator_design_approval"] == "GRANTED"
    assert reg["total_proposed_virtual_capital_usdt"] == 60000.0

    disp = json.loads((OUT_DIR / "CBE_Sprint_63_Strategy_Disposition.json").read_text(encoding="utf-8"))
    assert disp["operator_archival_authorization_status"] == "GRANTED"
    assert disp["artifacts_deleted"] == 0
    assert disp["dispositions"]["E1_TREND_HYSTERESIS"] == "ARCHIVED_INCONCLUSIVE_EVIDENCE"
    assert disp["dispositions"]["E2_TREND_VOLATILITY_EXPOSURE"] == "ARCHIVED_INCONCLUSIVE_EVIDENCE"
    assert disp["dispositions"]["E3_MULTI_HORIZON_CONFIRMATION"] == "ARCHIVED_NEGATIVE_ECONOMIC_EVIDENCE"
    assert disp["dispositions"]["P2_MULTI_ASSET_INVERSE_VOLATILITY"] == "FURTHER_OPTIMIZATION_STOPPED"
    assert disp["dispositions"]["P3_MULTI_ASSET_RISK_BUDGET"] == "FURTHER_OPTIMIZATION_STOPPED"
