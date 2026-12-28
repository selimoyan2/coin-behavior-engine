"""Focused Sprint 43 verification tests: Defect A/B reproduction, fallback semantics, RMSE reconciliation, and governance."""

from __future__ import annotations

import csv
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from coin_behavior_engine.market_state.engine import UnifiedMarketStateEngine
from coin_behavior_engine.product.btc_timing_research.canonical_model_research_bridge import (
    CanonicalModelResearchBridge,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = REPO_ROOT / "research_outputs" / "sprint43_functional_integrity_audit"
FINDINGS_FILE = AUDIT_DIR / "CBE_Sprint_43_Forensic_Findings.json"
MATRIX_FILE = AUDIT_DIR / "CBE_Sprint_43_Production_Impact_Matrix.csv"
REMEDIATION_FILE = AUDIT_DIR / "CBE_Sprint_43_Remediation_Plan.json"
LOCKBOX_PKL = REPO_ROOT / "data" / "models" / "cbe_070_canonical_frozen_lockbox.pkl"


def test_01_canonical_freeze_v2_unmodified():
    """Canonical CBE-0.7.0 remains strictly frozen with 29/29 verified hashes."""
    res = verify_sprint07_freeze(raise_on_error=False)
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert (
        res["legacy_manifest_sha256"]
        == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
    )


def test_02_defect_a_single_row_percentile_collapse_reproduced():
    """Small synthetic unit-test fixtures deterministically reproduce Defect A in predict_bar()."""
    bridge = CanonicalModelResearchBridge(enforce_read_only=True, auto_load_lockbox=True)
    # Synthetic unit-test fixtures spanning extreme calm to extreme volatility
    fixtures = [
        {"datetime_open": "2026-11-16T00:00:00Z", "volatility_realized_24h": 0.05, "volatility_compression_ratio": 1.5, "volume_zscore": -1.0},
        {"datetime_open": "2026-11-16T01:00:00Z", "volatility_realized_24h": 0.30, "volatility_compression_ratio": 1.0, "volume_zscore": 0.0},
        {"datetime_open": "2026-11-16T02:00:00Z", "volatility_realized_24h": 1.20, "volatility_compression_ratio": 0.4, "volume_zscore": 3.0},
    ]
    states = [bridge.predict_bar_authoritative(fx)["current_market_state"] for fx in fixtures]
    assert states == ["DELEVERAGING_STRESS", "DELEVERAGING_STRESS", "DELEVERAGING_STRESS"]


def test_03_defect_b_empty_submodels_and_passthrough_fallback_reproduced():
    """Frozen lockbox pickle contains empty vol/tail/jump submodels and falls back to trailing vol_24h."""
    with open(LOCKBOX_PKL, "rb") as f:
        state = pickle.load(f)
    assert all(len(v) == 0 for v in state["vol_models"].values())
    assert all(len(v) == 0 for v in state["tail_models"].values())
    assert all(len(v) == 0 for v in state["jump_models"].values())

    bridge = CanonicalModelResearchBridge(enforce_read_only=True, auto_load_lockbox=True)
    fx = {
        "datetime_open": "2026-11-16T00:00:00Z",
        "volatility_realized_24h": 0.371234,
        "volatility_compression_ratio": 0.95,
        "volume_zscore": 0.1,
    }
    pred = bridge.predict_bar_authoritative(fx)
    assert abs(pred["volatility_forecasts"]["4h"]["mean"] - 0.371234) < 1e-12
    assert pred["tail_risk_probabilities"]["4h"] == 0.05
    assert pred["jump_risk_probabilities"]["4h"] == 0.01
    assert pred["research_diagnostics"]["directional_probability_up"] == 0.50
    assert pred["research_diagnostics"]["trading_execution_permitted"] is False


def test_04_production_impact_matrix_covers_23_modules_and_p1_finding():
    """Impact matrix audits all 23 Dashboard V15 modules plus mounted intelligence API endpoints."""
    with open(MATRIX_FILE, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    dashboard_rows = [r for r in rows if not r["MODULE"].startswith("api_intelligence_")]
    assert len(dashboard_rows) == 23

    prob_row = next(r for r in rows if r["MODULE"] == "api_intelligence_probability_provenance")
    assert prob_row["IMPACT_SEVERITY"] == "P1"


def test_05_rmse_reconciliation_and_protected_holdout_documented():
    """Forensic findings accurately reconcile Sprint 40 vs 42 RMSE and preserve future holdout."""
    findings = json.loads(FINDINGS_FILE.read_text(encoding="utf-8"))
    rec = findings["task_f_rmse_reconciliation"]
    assert rec["status"] == "EXPLAINED_OTHER_METHODOLOGICAL_DIFFERENCE"
    assert rec["sprint40_btc_4h_derived_rmse"] == 42.5917
    assert rec["sprint42_btc_4h_derived_rmse"] == 42.0319
    assert rec["eval_n"] == 690
    assert rec["ewma_rmse"] == 46.3004

    assert findings["task_g_protected_data_collection_health"]["future_outcomes_inspected"] is False

    plan = json.loads(REMEDIATION_FILE.read_text(encoding="utf-8"))
    assert plan["status"] == "PLAN_ONLY_NOT_IMPLEMENTED"
    assert set(plan["tracks"].keys()) == {
        "TRACK_A_PRODUCTION_OUTPUT_TRANSPARENCY",
        "TRACK_B_SINGLE_ROW_INFERENCE_RESEARCH",
        "TRACK_C_MODEL_TRAINING_AND_ARTIFACT_PROVENANCE",
        "TRACK_D_FUTURE_INDEPENDENT_SCIENTIFIC_VALIDATION",
    }
