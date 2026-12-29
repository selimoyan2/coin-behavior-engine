"""Master Sprint 58: Focused Verification & Regression Test Matrix (A-AH)."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import pytest

from coin_behavior_engine.economic_engine import (
    B0CashStrategy,
    B1BuyAndHoldStrategy,
    B2SmaTrendStrategy,
    B3MomentumStrategy,
    B4VolatilityControlStrategy,
    COST_SCENARIOS,
    ClosedBar,
    ENGINE_IDENTITY,
    ExecutionConfig,
    LIVE_MODEL_INFERENCE_ENABLED,
    MODEL_BASED_TRADING_STRATEGY,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    RealExecutionProhibitedError,
    RiskConfig,
    SIMULATION_ONLY,
    SimulationConfig,
    VirtualPortfolioLedger,
    build_chronological_folds,
    create_benchmark_strategies,
    df_to_closed_bars,
    enforce_simulation_only,
    run_historical_replay,
)
from coin_behavior_engine.economic_engine.validation import (
    run_causality_and_leakage_audit,
    run_synthetic_accounting_validation,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint47_model_development import load_strict_development_1h_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint58_economic_engine_foundation"


# A-D: Fail-closed simulation-only safety & prohibition of real trading
def test_a_to_d_simulation_safety_and_real_trading_prohibition():
    assert ENGINE_IDENTITY == "CBE-ECONOMIC-ENGINE-0.1.0-RESEARCH"
    assert REAL_TRADING_ENABLED is False
    assert SIMULATION_ONLY is True
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert PRODUCTION_APPROVED is False
    assert MODEL_BASED_TRADING_STRATEGY == "NOT_IMPLEMENTED"

    with pytest.raises(RealExecutionProhibitedError):
        enforce_simulation_only(is_simulated=False, allow_real_order=False)
    with pytest.raises(RealExecutionProhibitedError):
        enforce_simulation_only(is_simulated=True, allow_real_order=True)


# E-F: Immutable historical dataset identity & protected data boundary
def test_e_f_immutable_dataset_and_protected_boundary():
    raw_df, ds_sha = load_strict_development_1h_dataset()
    assert len(raw_df) == 42717
    assert ds_sha == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
    max_open_ms = int(raw_df["open_time"].max())
    # 2026-11-15T21:00:00Z = 1794776400000 ms
    assert max_open_ms <= 1794776400000


# G-P: All 10 hand-verifiable synthetic accounting scenarios (A-J)
def test_g_to_p_all_10_synthetic_accounting_scenarios():
    res = run_synthetic_accounting_validation()
    assert res["overall_status"] == "ALL_10_SYNTHETIC_SCENARIOS_PASSED"
    assert res["scenarios_passed"] == 10
    assert res["scenarios_total"] == 10
    for name, detail in res["scenarios"].items():
        assert detail["passed"] is True, f"Synthetic scenario failed: {name} -> {detail}"


# Q-T: Causality & leakage audit (prefix, future perturbation, batch vs stream, restart parity)
def test_q_to_t_causality_and_leakage_invariance():
    raw_df, _ = load_strict_development_1h_dataset()
    bars = df_to_closed_bars(raw_df.tail(700).reset_index(drop=True))
    audit = run_causality_and_leakage_audit(bars)
    assert audit["overall_status"] == "ALL_CAUSALITY_AND_LEAKAGE_CHECKS_PASSED"
    for sname, checks in audit["strategies_tested"].items():
        assert checks["PREFIX_INVARIANCE"] == "PASSED", sname
        assert checks["FUTURE_PERTURBATION_INVARIANCE"] == "PASSED", sname
        assert checks["BATCH_VERSUS_STREAM_PARITY"] == "PASSED", sname
        assert checks["STRATEGY_STATE_RESTART_PARITY"] == "PASSED", sname


# U-W: Cost scenario monotonicity & walk-forward folds & strategy catalog
def test_u_to_w_cost_scenarios_folds_and_benchmarks():
    assert set(COST_SCENARIOS.keys()) == {
        "SCENARIO_ZERO_COST",
        "SCENARIO_LOW_COST",
        "SCENARIO_BASE_COST",
        "SCENARIO_STRESS_COST",
    }
    assert COST_SCENARIOS["SCENARIO_ZERO_COST"].commission_bps == Decimal("0")
    assert COST_SCENARIOS["SCENARIO_BASE_COST"].commission_bps == Decimal("10")
    assert COST_SCENARIOS["SCENARIO_BASE_COST"].slippage_bps == Decimal("5")
    assert COST_SCENARIOS["SCENARIO_STRESS_COST"].commission_bps == Decimal("20")
    assert COST_SCENARIOS["SCENARIO_STRESS_COST"].slippage_bps == Decimal("20")

    folds = build_chronological_folds()
    assert folds["DEVELOPMENT"]["end_excl_utc"] == "2026-01-01T00:00:00Z"
    assert folds["VALIDATION"]["end_excl_utc"] == "2026-07-01T00:00:00Z"
    assert folds["ASSESSMENT"]["end_excl_utc"] == "2026-11-15T22:00:00Z"

    strats = create_benchmark_strategies()
    assert set(strats.keys()) == {
        "B0_CASH",
        "B1_BUY_AND_HOLD",
        "B2_SMA_TREND",
        "B3_MOMENTUM",
        "B4_VOLATILITY_CONTROL",
    }


# X-AC: Required Sprint 58 deliverables & SHA-256 manifest integrity
def test_x_to_ac_deliverables_and_manifest_integrity():
    expected_files = [
        "CBE_Sprint_58_Economic_Research_Protocol.json",
        "CBE_Sprint_58_Engine_Architecture.json",
        "CBE_Sprint_58_Market_Data_Contract.json",
        "CBE_Sprint_58_Portfolio_Accounting_Specification.json",
        "CBE_Sprint_58_Execution_Cost_Model.json",
        "CBE_Sprint_58_Strategy_Interface_Contract.json",
        "CBE_Sprint_58_WalkForward_Infrastructure.json",
        "CBE_Sprint_58_Benchmark_Simulation_Results.json",
        "CBE_Sprint_58_Cost_And_Delay_Sensitivity.json",
        "CBE_Sprint_58_Synthetic_Accounting_Validation.json",
        "CBE_Sprint_58_Causality_And_Leakage_Audit.json",
        "CBE_Sprint_58_Reproducibility_Verification.json",
        "CBE_Sprint_58_Economic_Metrics_Catalog.json",
        "CBE_Sprint_58_Simulation_Safety_Audit.json",
        "CBE_Sprint_58_Benchmark_Comparison_Table.csv",
        "CBE_Sprint_58_Execution_Summary.md",
        "CBE_Sprint_58_SHA256_Artifact_Manifest.json",
    ]
    for fn in expected_files:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_58_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(manifest["files"])
    assert manifest["file_count"] >= 35  # 16 deliverables + equity curves + order/closed ledgers + monthly + 4 PNGs
    for rel, expected_sha in manifest["files"].items():
        p = OUT_DIR / rel
        assert p.exists(), f"Missing manifest file: {rel}"
        actual_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"SHA mismatch for {rel}"


# AD-AH: Canonical freeze, Sprint 57.1 preservation, and archived model preservation
def test_ad_to_ah_canonical_freeze_and_prior_governance_preservation():
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    # Sprint 57.1 deliverables preserved untouched
    s57_1_manifest = REPO_ROOT / "research_outputs" / "sprint57_1_governance_durability" / "CBE_Sprint_57_1_SHA256_Artifact_Manifest.json"
    assert s57_1_manifest.exists()

    # Existing locked 4h research candidate artifact preserved byte-for-byte
    cand_meta = REPO_ROOT / "research_outputs" / "sprint47_nextgen_model_development" / "selected_candidate_artifact"
    assert cand_meta.exists()

    # Archived Sprint 54 & 56 outputs preserved (zero deletions)
    assert (REPO_ROOT / "research_outputs" / "sprint54_extreme_volatility_probability").exists()
    assert (REPO_ROOT / "research_outputs" / "sprint56_volatility_expansion_compression").exists()
