"""Master Sprint 60: Focused Verification Tests for Walk-Forward Economic Validation."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import pandas as pd

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
    SimulationConfig,
)
from coin_behavior_engine.economic_engine.replay import df_to_closed_bars, run_historical_replay
from coin_behavior_engine.economic_engine.sprint60_runner import InitialStaticAllocationStrategy, _find_breakeven_bps
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint47_model_development import load_strict_development_1h_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint60_walk_forward_economic_validation"
S59_MANIFEST = REPO_ROOT / "research_outputs" / "sprint59_causal_economic_strategy" / "CBE_Sprint_59_SHA256_Artifact_Manifest.json"


def test_sprint60_safety_freeze_and_prior_preservation():
    assert REAL_TRADING_ENABLED is False
    assert SIMULATION_ONLY is True
    assert LIVE_MODEL_INFERENCE_ENABLED is False
    assert PRODUCTION_APPROVED is False

    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True
    assert freeze["canonical_hashes_verified"] == 29

    # Sprint 59 manifest preserved byte-for-byte
    assert hashlib.sha256(S59_MANIFEST.read_bytes()).hexdigest() == "cf34c00e4fe536ea0ea1c6afd765ed8d06279d4772456a4fc1853bfe226db3a2"

    # Sprint 60 pre-outcome protocol preserved byte-for-byte
    proto_sha = hashlib.sha256((OUT_DIR / "CBE_Sprint_60_Walk_Forward_Protocol.json").read_bytes()).hexdigest()
    assert proto_sha == "b1af170d0de9bd390f33da9248b1c4f5ad70ca65fbacbbead2eca05c7021cd6d"


def test_sprint60_static_initial_allocation_single_fill_and_drift():
    raw_df, ds_sha = load_strict_development_1h_dataset()
    assert len(raw_df) == 42717
    assert ds_sha == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
    bars = df_to_closed_bars(raw_df.tail(500).reset_index(drop=True))
    strat = InitialStaticAllocationStrategy("P50_TEST", Decimal("0.50"))
    res = run_historical_replay(
        bars=bars, strategy=strat,
        config=SimulationConfig("S60_P50_UNIT", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]),
        eval_start_ms=bars[0].open_time_ms, eval_end_excl_ms=bars[-1].open_time_ms + 3600000,
    )
    assert res["metrics"]["FILL_COUNT"] == 1
    assert 0.35 <= res["equity_curve"]["exposure"].mean() <= 0.65


def test_sprint60_cost_breakeven_interpolation_and_null_handling():
    be, rsn = _find_breakeven_bps([0, 10, 20], [0.10, 0.05, -0.05], 0.0)
    assert be == 15.0 and rsn == "INTERPOLATED_CROSSING_IN_RANGE"
    be_n, rsn_n = _find_breakeven_bps([0, 10, 20], [-0.01, -0.05, -0.10], 0.0)
    assert be_n is None and rsn_n == "NEVER_ABOVE_TARGET_EVEN_AT_ZERO_COST"


def test_sprint60_all_18_deliverables_charts_and_manifest():
    required = [
        "CBE_Sprint_60_Research_Report.md",
        "CBE_Sprint_60_Walk_Forward_Protocol.json",
        "CBE_Sprint_60_Fold_Definitions.json",
        "CBE_Sprint_60_Fixed_Strategy_Results.csv",
        "CBE_Sprint_60_Nested_Selection_Results.csv",
        "CBE_Sprint_60_Passive_Benchmark_Audit.json",
        "CBE_Sprint_60_Parameter_Stability.json",
        "CBE_Sprint_60_Cost_Breakeven.json",
        "CBE_Sprint_60_Execution_Delay_Analysis.json",
        "CBE_Sprint_60_Exposure_Comparison.json",
        "CBE_Sprint_60_Model_Lineage_Audit.json",
        "CBE_Sprint_60_Statistical_Evidence.json",
        "CBE_Sprint_60_Strategy_Stability_Scorecard.json",
        "CBE_Sprint_60_Research_Overfitting_Audit.json",
        "CBE_Sprint_60_Strategy_Disposition_Proposal.json",
        "CBE_Sprint_60_Future_Research_Recommendation.md",
        "CBE_Sprint_60_Validation_Evidence.json",
        "CBE_Sprint_60_SHA256_Artifact_Manifest.json",
        "visualizations/chronological_fold_performance.png",
        "visualizations/passive_vs_active_risk_return.png",
        "visualizations/cost_breakeven.png",
        "visualizations/execution_delay_sensitivity.png",
        "visualizations/parameter_stability.png",
    ]
    for fn in required:
        assert (OUT_DIR / fn).exists(), f"Missing deliverable: {fn}"

    manifest = json.loads((OUT_DIR / "CBE_Sprint_60_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(manifest["files"])
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel


def test_sprint60_fold_isolation_e5_eligibility_and_reproducibility():
    df_a = pd.read_csv(OUT_DIR / "CBE_Sprint_60_Fixed_Strategy_Results.csv")
    e5_f1 = df_a[(df_a["fold_id"] == "FOLD_1_2023") & (df_a["strategy"] == "E5_FORECAST_AWARE_EXPOSURE")]
    assert len(e5_f1) == 1
    assert e5_f1["status"].iloc[0] == "E5_NOT_ELIGIBLE_IN_FOLD"

    val = json.loads((OUT_DIR / "CBE_Sprint_60_Validation_Evidence.json").read_text(encoding="utf-8"))
    assert val["reproducibility_bit_identical"] is True
    assert val["canonical_hashes_verified"] == "29/29"

    disp = json.loads((OUT_DIR / "CBE_Sprint_60_Strategy_Disposition_Proposal.json").read_text(encoding="utf-8"))
    assert disp["status"] == "PROPOSED_ONLY_AWAITING_OPERATOR_APPROVAL"
    assert disp["strategies_deleted"] == 0
