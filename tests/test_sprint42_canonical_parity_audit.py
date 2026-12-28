"""Focused verification tests for Sprint 42 Canonical Model Parity & Predictive Value Audit."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint42_canonical_parity_audit import (
    FUTURE_HOLDOUT_BOUNDARY_1H_UTC,
    OUTPUT_DIR,
    binary_2x2_metrics,
    cohens_kappa,
    project_comparable_buckets,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_FILE = OUTPUT_DIR / "CBE_Sprint_42_Model_Audit_Protocol.json"
IDENTITY_FILE = OUTPUT_DIR / "CBE_Sprint_42_Model_Identity.json"
MAPPING_FILE = OUTPUT_DIR / "CBE_Sprint_42_Regime_Mapping.json"
PARITY_FILE = OUTPUT_DIR / "CBE_Sprint_42_Parity_Results.json"
EXPLORATORY_FILE = OUTPUT_DIR / "CBE_Sprint_42_Exploratory_Comparison.json"


def test_01_canonical_freeze_integrity():
    """Canonical CBE-0.7.0 remains strictly frozen with 29/29 verified hashes."""
    res = verify_sprint07_freeze(raise_on_error=False)
    assert res["verified"] is True
    assert res["status"] == "FREEZE_VERIFIED"
    assert res["canonical_hashes_verified"] == 29
    assert (
        res["legacy_manifest_sha256"]
        == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
    )


def test_02_preregistered_protocol_and_model_identity():
    """Protocol and model identity artifacts exist and enforce exploratory audit governance."""
    proto = json.loads(PROTOCOL_FILE.read_text(encoding="utf-8"))
    ident = json.loads(IDENTITY_FILE.read_text(encoding="utf-8"))

    assert proto["audit_classification"] == "RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT"
    assert proto["confirmatory_status"] == "NOT_CONFIRMATORY_OUT_OF_SAMPLE"
    assert proto["governance_restrictions"]["production_deployment"] == "STRICTLY_NOT_DEPLOYED"
    assert proto["governance_restrictions"]["live_trading_policy"] == "PERMANENTLY_PROHIBITED"
    assert proto["governance_restrictions"]["future_post_cutoff_outcomes_inspected"] is False

    assert ident["canonical_model_cbe_0_7_0"]["policy"] == "STRICTLY_FROZEN"
    assert ident["derived_research_classifier"]["accepted_reference_commit"] == (
        "05660c5c3aa6dfdd4810c0274c6b9e4a4337188a"
    )


def test_03_frozen_regime_mapping_and_incompatible_label_handling():
    """Regime mapping freezes semantic classes and never forces incompatible labels together."""
    mapping = json.loads(MAPPING_FILE.read_text(encoding="utf-8"))
    assert mapping["frozen_before_comparison"] is True

    by_canon = {row["canonical_label"]: row for row in mapping["canonical_to_derived_mapping"]}
    assert by_canon["HIGH_VOLATILITY"]["compatibility_class"] == "PARTIAL_SEMANTIC_MATCH"
    assert by_canon["TAIL_RISK_ELEVATED"]["compatibility_class"] == "PARTIAL_SEMANTIC_MATCH"
    for unmapped in [
        "COMPRESSION",
        "EXPANSION_WATCH",
        "DELEVERAGING_STRESS",
        "EVENT_SHOCK_ACTIVE",
        "JUMP_RISK_ELEVATED",
    ]:
        assert by_canon[unmapped]["compatibility_class"] == "NOT_COMPARABLE"
        assert by_canon[unmapped]["derived_label"] is None

    derived_unmapped = {row["derived_label"]: row for row in mapping["derived_unmapped_regimes"]}
    for d_lbl in ["TRENDING_BULL", "TRENDING_BEAR", "POSSIBLE_REVERSAL"]:
        assert derived_unmapped[d_lbl]["compatibility_class"] == "NOT_COMPARABLE"

    # Unit test incompatible bucket projection
    c_s = pd.Series(["HIGH_VOLATILITY", "TAIL_RISK_ELEVATED", "COMPRESSION", "NORMAL"])
    d_s = pd.Series(["HIGH_VOLATILITY", "HIGH_VOLATILITY", "TRENDING_BULL", "SIDEWAYS"])
    proj = project_comparable_buckets(c_s, d_s)
    assert proj["canonical_only_structure_bars"] == 1
    assert proj["derived_only_directional_bars"] == 1
    assert proj["comparable_subset_bars"] == 3
    assert proj["comparable_subset_exact_agreement_pct"] == 100.0


def test_04_agreement_metric_correctness():
    """Unit verify Cohen's kappa and binary 2x2 breakdown calculations."""
    a = np.array([1, 1, 0, 0, 1, 0])
    b = np.array([1, 1, 0, 0, 1, 0])
    assert abs(cohens_kappa(a, b) - 1.0) < 1e-9

    c = np.array([1, 1, 0, 0])
    d = np.array([0, 0, 1, 1])
    assert abs(cohens_kappa(c, d) - (-1.0)) < 1e-9

    m = binary_2x2_metrics(np.array([True, True, False, False]), np.array([True, False, True, False]))
    assert m["BOTH"] == 1
    assert m["CANONICAL_ONLY"] == 1
    assert m["RESEARCH_ONLY"] == 1
    assert m["NEITHER"] == 1
    assert m["exact_agreement_pct"] == 50.0


def test_05_replay_determinism_prefix_invariance_and_timestamp_alignment():
    """Audit output confirms 100% determinism, prefix invariance, and strict future holdout exclusion."""
    parity = json.loads(PARITY_FILE.read_text(encoding="utf-8"))
    rv = parity["replay_verification"]
    assert rv["replay_determinism_passed"] is True
    assert rv["prefix_invariance_passed"] is True
    assert rv["authoritative_predict_bar_diagnostic"]["single_row_percentile_collapse_confirmed"] is True
    assert rv["authoritative_predict_bar_diagnostic"]["lockbox_u0_vol_models_empty"] is True

    cutoff = pd.Timestamp(FUTURE_HOLDOUT_BOUNDARY_1H_UTC)
    for asset in ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]:
        meta = parity["assets"][asset]["replay_metadata"]
        assert meta["total_aligned_bars"] == 43411
        assert meta["strict_future_holdout_excluded"] is True
        assert pd.Timestamp(meta["last_timestamp_utc"]) < cutoff
        eval_w = parity["assets"][asset]["sprint40_41_audit_window"]
        assert eval_w["aligned_observations"] == 694


def test_06_exploratory_comparison_alignment_and_labeling():
    """Exploratory comparison enforces EXPLORATORY_ONLY labeling and aligned evaluation counts."""
    expl = json.loads(EXPLORATORY_FILE.read_text(encoding="utf-8"))
    assert expl["exploratory_only"] is True
    assert expl["confirmatory_claims_permitted"] is False
    assert expl["audit_classification"] == "RETROSPECTIVE_EXPLORATORY_MODEL_AUDIT"

    for asset in ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]:
        for h in ["4h", "12h"]:
            h_res = expl["assets"][asset]["horizons"][h]
            assert h_res["exploratory_status"] == "EXPLORATORY_ONLY"
            assert h_res["eval_n"] > 600
            for model_key in [
                "CANONICAL_LABEL_CONDITIONED_RESEARCH_FORECAST",
                "CANONICAL_ELEVATED_VOL_BINARY_FORECAST",
                "NATIVE_CANONICAL_VOL_PASSTHROUGH",
                "DERIVED_RESEARCH_CLASSIFIER",
                "CAUSAL_EWMA_LAMBDA_0_94",
            ]:
                assert model_key in h_res["models"]
                assert h_res["models"][model_key]["eval_n"] == h_res["eval_n"]


def test_07_future_evaluation_interval_reconciliation():
    """Half-open UTC intervals yield exact 2160 (90d) and 4320 (180d) 1h bars."""
    proto = json.loads(PROTOCOL_FILE.read_text(encoding="utf-8"))
    fep = proto["future_evaluation_protection_policy"]
    assert fep["interval_convention"] == "HALF_OPEN_UTC_[start, end)"

    s90 = pd.Timestamp(fep["btc_90d_window"]["start_inclusive_1h_utc"])
    e90 = pd.Timestamp(fep["btc_90d_window"]["end_exclusive_1h_utc"])
    assert int((e90 - s90).total_seconds() // 3600) == 2160
    assert fep["btc_90d_window"]["exact_1h_bars"] == 2160

    s180 = pd.Timestamp(fep["btc_180d_window"]["start_inclusive_1h_utc"])
    e180 = pd.Timestamp(fep["btc_180d_window"]["end_exclusive_1h_utc"])
    assert int((e180 - s180).total_seconds() // 3600) == 4320
    assert fep["btc_180d_window"]["exact_1h_bars"] == 4320


def test_08_sprint40_and_sprint41_artifacts_preserved():
    """Prior Sprint 40 and Sprint 41 accepted scientific artifacts remain intact."""
    s40 = REPO_ROOT / "research_outputs" / "sprint40_temporal_replication" / "CBE_Sprint_40_Hypothesis_Replication_Results.json"
    s41 = REPO_ROOT / "research_outputs" / "sprint41_cross_asset_validity" / "CBE_Sprint_41_Cross_Asset_Results.json"
    s41_plan = REPO_ROOT / "research_outputs" / "sprint41_cross_asset_validity" / "CBE_Sprint_41_Prospective_Research_Plan.json"
    assert s40.exists()
    assert s41.exists()
    assert s41_plan.exists()
