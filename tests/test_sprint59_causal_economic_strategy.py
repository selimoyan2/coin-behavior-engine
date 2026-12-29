"""Master Sprint 59: Focused Verification Tests for Causal Economic Strategies (E1-E5 + B5)."""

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
from coin_behavior_engine.economic_engine.sprint59_strategies import fit_chronological_e5_replicas
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint47_model_development import load_strict_development_1h_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint59_causal_economic_strategy"
S58_MANIFEST = REPO_ROOT / "research_outputs" / "sprint58_economic_engine_foundation" / "CBE_Sprint_58_SHA256_Artifact_Manifest.json"


def test_sprint59_safety_flags_and_canonical_freeze():
    assert REAL_TRADING_ENABLED is False
    assert SIMULATION_ONLY is True
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert PRODUCTION_APPROVED is False
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29


def test_sprint59_protocol_and_sprint58_preservation():
    proto_sha = hashlib.sha256((OUT_DIR / "CBE_Sprint_59_Economic_Research_Protocol.json").read_bytes()).hexdigest()
    assert proto_sha == "5c36adae735d1d79491da859c04871d2721cb9df87993b7e8d74788de39f44bc"

    s58_sha = hashlib.sha256(S58_MANIFEST.read_bytes()).hexdigest()
    assert s58_sha == "0bb73d21cd0131973cd662855d0e99100f938236bcfcdf71ca8b62698875fef1"


def test_sprint59_e5_chronological_purge_and_lineage():
    raw_df, ds_sha = load_strict_development_1h_dataset()
    assert len(raw_df) == 42717
    assert ds_sha == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
    replicas, audit = fit_chronological_e5_replicas(raw_df, ridge_alpha=100.0)
    assert audit["status"] == "CHRONOLOGICAL_ISOLATED_REPLICAS_VERIFIED"
    assert audit["existing_persisted_models_modified"] is False
    assert audit["archived_s54_s56_models_used"] is False
    assert audit["canonical_predict_bar_used"] is False
    for r in replicas:
        # Strict 4h forward-target purge: last train open <= valid_from - 4h
        assert r.train_end_incl_ms <= r.valid_from_ms - 4 * 3600 * 1000
        assert r.train_rows > 10000


def test_sprint59_all_18_deliverables_and_sha256_manifest():
    required = [
        "CBE_Sprint_59_Research_Report.md",
        "CBE_Sprint_59_Governance_Reconciliation.json",
        "CBE_Sprint_59_Economic_Research_Protocol.json",
        "CBE_Sprint_59_Strategy_Registry.json",
        "CBE_Sprint_59_Strategy_Definitions.json",
        "CBE_Sprint_59_Benchmark_Comparison.csv",
        "CBE_Sprint_59_Cost_Sensitivity.csv",
        "CBE_Sprint_59_Execution_Delay_Analysis.json",
        "CBE_Sprint_59_Risk_Adjusted_Comparison.json",
        "CBE_Sprint_59_Abstention_Analysis.json",
        "CBE_Sprint_59_Exposure_Analysis.json",
        "CBE_Sprint_59_Market_Condition_Diagnostics.json",
        "CBE_Sprint_59_Statistical_Evidence.json",
        "CBE_Sprint_59_Model_Lineage_Audit.json",
        "CBE_Sprint_59_Causality_Validation.json",
        "CBE_Sprint_59_Dashboard_Contract_TR.json",
        "CBE_Sprint_59_Future_Validation_Proposal.md",
        "CBE_Sprint_59_SHA256_Artifact_Manifest.json",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_59_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(manifest["files"])
    assert manifest["file_count"] >= 35
    for rel, expected_sha in manifest["files"].items():
        p = OUT_DIR / rel
        assert p.exists(), f"Missing manifest file: {rel}"
        assert hashlib.sha256(p.read_bytes()).hexdigest() == expected_sha, f"SHA mismatch: {rel}"


def test_sprint59_causality_and_registry_constraints():
    causal = json.loads((OUT_DIR / "CBE_Sprint_59_Causality_Validation.json").read_text(encoding="utf-8"))
    assert causal["overall_status"] == "ALL_SPRINT59_CAUSALITY_AND_ACCOUNTING_CHECKS_PASSED"
    assert causal["reproducibility_verification"]["bit_identical"] is True

    reg = json.loads((OUT_DIR / "CBE_Sprint_59_Strategy_Registry.json").read_text(encoding="utf-8"))
    assert reg["registry_id"] == "CBE-ECONOMIC-STRATEGY-REGISTRY-1.0.0"
    assert reg["automatic_promotion_enabled"] is False
    for entry in reg["strategies"]:
        assert entry["production_approved"] is False
        assert entry["live_execution_allowed"] is False
        assert entry["simulation_only"] is True
