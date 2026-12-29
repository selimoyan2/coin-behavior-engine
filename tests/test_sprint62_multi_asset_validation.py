"""Master Sprint 62: Focused Verification Tests for Multi-Asset Walk-Forward Economic Validation."""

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
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint62_multi_asset_economic_validation"
S61_MANIFEST = REPO_ROOT / "research_outputs" / "sprint61_risk_capital_allocation" / "CBE_Sprint_61_SHA256_Artifact_Manifest.json"


def test_sprint62_safety_freeze_and_prior_preservation():
    assert REAL_TRADING_ENABLED is False
    assert SIMULATION_ONLY is True
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert PRODUCTION_APPROVED is False

    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    assert hashlib.sha256(S61_MANIFEST.read_bytes()).hexdigest() == "81ba821bff9ed2487fbff0c50cdd6e10dd7ea7eb5099894ac6d3af8f5147b70d"
    assert hashlib.sha256((OUT_DIR / "CBE_Sprint_62_Economic_Validation_Protocol.json").read_bytes()).hexdigest() == "930b6f3ae67efddd1960836d5fbbfa090208b77197b5e21e006df9974ac7a840"


def test_sprint62_all_19_deliverables_6_charts_and_sha256_manifest():
    required = [
        "CBE_Sprint_62_Research_Report.md",
        "CBE_Sprint_62_Economic_Validation_Protocol.json",
        "CBE_Sprint_62_Data_Lineage_Audit.json",
        "CBE_Sprint_62_Outer_Fold_Results.csv",
        "CBE_Sprint_62_Continuous_Portfolio_Results.csv",
        "CBE_Sprint_62_Rebalance_Comparison.json",
        "CBE_Sprint_62_Reserve_Matched_Comparison.json",
        "CBE_Sprint_62_Risk_Matched_Comparison.json",
        "CBE_Sprint_62_Return_Attribution.json",
        "CBE_Sprint_62_Regime_Attribution.json",
        "CBE_Sprint_62_Drawdown_Analysis.json",
        "CBE_Sprint_62_Cost_Robustness.json",
        "CBE_Sprint_62_Execution_Delay_Analysis.json",
        "CBE_Sprint_62_Statistical_Validation.json",
        "CBE_Sprint_62_Economic_Acceptance_Matrix.json",
        "CBE_Sprint_62_Accounting_Causality_Audit.json",
        "CBE_Sprint_62_Strategy_Disposition_Proposal.json",
        "CBE_Sprint_62_Future_Research_Recommendation.md",
        "CBE_Sprint_62_SHA256_Artifact_Manifest.json",
        "visualizations/01_continuous_equity_curves.png",
        "visualizations/02_weekly_vs_monthly_comparison.png",
        "visualizations/03_portfolio_drawdown_curves.png",
        "visualizations/04_outer_fold_risk_adjusted.png",
        "visualizations/05_gross_vs_net_cost_comparison.png",
        "visualizations/06_reserve_matched_comparison.png",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_62_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_excludes_self"] is True
    assert manifest["file_count"] == len(manifest["files"])
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel


def test_sprint62_causality_parity_and_lineage_audit():
    audit = json.loads((OUT_DIR / "CBE_Sprint_62_Accounting_Causality_Audit.json").read_text(encoding="utf-8"))
    assert audit["p0_r50_exact_parity"] is True
    assert audit["prefix_invariance"] == "PASSED"
    assert audit["future_perturbation_invariance"] == "PASSED"
    assert audit["reproducibility_bit_identical"] is True
    assert audit["canonical_hashes_verified"] == "29/29"

    lin = json.loads((OUT_DIR / "CBE_Sprint_62_Data_Lineage_Audit.json").read_text(encoding="utf-8"))
    assert lin["protected_data_read_count"] == 0
    assert lin["actual_common_bars"] == 42717
