"""Master Sprint 61: Focused Verification Tests for Multi-Asset Risk & Capital Allocation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from coin_behavior_engine.economic_engine.contracts import (
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
)
from coin_behavior_engine.economic_engine.multi_asset import (
    MULTI_ASSET_ENGINE_IDENTITY,
    run_synthetic_multi_asset_accounting_validation,
    run_synthetic_stress_tests,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint61_risk_capital_allocation"
S60_MANIFEST = REPO_ROOT / "research_outputs" / "sprint60_walk_forward_economic_validation" / "CBE_Sprint_60_SHA256_Artifact_Manifest.json"


def test_sprint61_safety_freeze_and_prior_preservation():
    assert MULTI_ASSET_ENGINE_IDENTITY == "CBE-MULTI-ASSET-PORTFOLIO-0.1.0-RESEARCH"
    assert REAL_TRADING_ENABLED is False
    assert SIMULATION_ONLY is True
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert PRODUCTION_APPROVED is False

    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    assert hashlib.sha256(S60_MANIFEST.read_bytes()).hexdigest() == "053280305335b51de0e23a25280d54456f7226920c4d248db624ed97515528aa"
    assert hashlib.sha256((OUT_DIR / "CBE_Sprint_61_Capital_Allocation_Protocol.json").read_bytes()).hexdigest() == "628ff63f8aa1c10cb262b269cbbf8c7163e78d5ac1610fe13c7cba1cc8492807"


def test_sprint61_15_synthetic_accounting_and_8_stress_tests():
    acc = run_synthetic_multi_asset_accounting_validation()
    assert acc["overall_status"] == "ALL_15_MULTI_ASSET_SYNTHETIC_SCENARIOS_PASSED"
    assert acc["scenarios_passed"] == 15

    stress = run_synthetic_stress_tests()
    assert stress["overall_status"] == "ALL_8_SYNTHETIC_STRESS_TESTS_PASSED"


def test_sprint61_all_18_deliverables_charts_and_sha256_manifest():
    required = [
        "CBE_Sprint_61_Research_Report.md",
        "CBE_Sprint_61_Capital_Allocation_Protocol.json",
        "CBE_Sprint_61_Strategy_Disposition.json",
        "CBE_Sprint_61_Track_B_Research_Reference.json",
        "CBE_Sprint_61_Multi_Asset_Data_Inventory.json",
        "CBE_Sprint_61_Data_Eligibility_Report.json",
        "CBE_Sprint_61_Portfolio_Engine_Contract.json",
        "CBE_Sprint_61_Portfolio_Policy_Registry.json",
        "CBE_Sprint_61_Risk_Allocation_Contract.json",
        "CBE_Sprint_61_Accounting_Validation.json",
        "CBE_Sprint_61_Correlation_Concentration_Analysis.json",
        "CBE_Sprint_61_Stress_Test_Evidence.json",
        "CBE_Sprint_61_Portfolio_Comparison.csv",
        "CBE_Sprint_61_Execution_Cost_Analysis.json",
        "CBE_Sprint_61_Dashboard_Contract_TR.json",
        "CBE_Sprint_61_Future_Data_Acquisition_Proposal.md",
        "CBE_Sprint_61_Future_Research_Recommendation.md",
        "CBE_Sprint_61_SHA256_Artifact_Manifest.json",
        "visualizations/sprint61_full_history_equity.png",
        "visualizations/sprint61_assessment_equity_drawdown.png",
        "visualizations/sprint61_correlation_and_weights.png",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_61_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(manifest["files"])
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel


def test_sprint61_governance_dispositions_and_track_b_preserved():
    disp = json.loads((OUT_DIR / "CBE_Sprint_61_Strategy_Disposition.json").read_text(encoding="utf-8"))
    assert disp["artifacts_deleted"] == 0
    assert disp["disposition_status"] == "PROPOSED_PRESERVED_AWAITING_EXPLICIT_OPERATOR_ARCHIVAL_AUTHORIZATION"

    tb = json.loads((OUT_DIR / "CBE_Sprint_61_Track_B_Research_Reference.json").read_text(encoding="utf-8"))
    assert tb["reference_identity"] == "CBE-DYNAMIC-SELECTION-0.1.0-RESEARCH-REFERENCE"
    assert tb["promoted"] is False
    assert tb["dynamic_selection_chained_metrics"]["net_return_pct"] == 156.29

    inv = json.loads((OUT_DIR / "CBE_Sprint_61_Multi_Asset_Data_Inventory.json").read_text(encoding="utf-8"))
    for sym in ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        assert len(inv["assets"][sym]["sha256_64hex"]) == 64
        assert inv["assets"][sym]["bars"] == 42717
