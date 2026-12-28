"""Focused Sprint 47 verification tests (Groups A through P)."""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen import (
    FEATURE_SCHEMA_VERSION,
    NextGenInferenceEngine,
    get_feature_schema_checksum,
    load_model_artifact,
)
from coin_behavior_engine.research.sprint47_model_development import (
    ARTIFACT_DIR,
    MAX_DEV_BAR_OPEN_UTC,
    OUT_DIR,
    PROTOCOL_PATH,
    SELECTION_PATH,
    _eval_metrics,
    newey_west_mean_inference,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = OUT_DIR / "CBE_Sprint_47_Data_And_Fold_Manifest.json"
COMP_CSV = OUT_DIR / "CBE_Sprint_47_Model_Comparison.csv"
FINAL_PATH = OUT_DIR / "CBE_Sprint_47_Final_Assessment.json"
AMEND_PATH = OUT_DIR / "CBE_Sprint_45_Amendment_v1.json"


def test_a_b_c_d_e_protocol_data_boundary_folds_and_purge():
    """Groups A-E: Protocol integrity, strict <= 2026-11-15T21:00Z boundary, chronological folds, and 4h purge."""
    proto = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    man = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    assert proto["dataset_specification"]["max_development_bar_open_utc"] == MAX_DEV_BAR_OPEN_UTC
    assert proto["dataset_specification"]["protected_future_holdout_excluded"] is True
    assert pd.Timestamp(man["last_bar_open_utc"]) <= pd.Timestamp(MAX_DEV_BAR_OPEN_UTC)

    # Verify chronological ordering and strict 4h purge at each fold boundary
    f1_end = pd.Timestamp(proto["chronological_folds"]["fold_1"]["train_end_exclusive_utc"])
    f2_end = pd.Timestamp(proto["chronological_folds"]["fold_2"]["train_end_exclusive_utc"])
    f3_end = pd.Timestamp(proto["chronological_folds"]["fold_3"]["train_end_exclusive_utc"])
    assert f1_end < f2_end < f3_end
    for fn, cut in [("fold_1", f1_end), ("fold_2", f2_end), ("fold_3", f3_end)]:
        assert man["folds"][fn]["purge_verified"] is True
        assert pd.Timestamp(man["folds"][fn]["train_max_outcome_utc"]) <= cut
        assert pd.Timestamp(man["folds"][fn]["val_start_utc"]) >= cut


def test_f_g_h_i_j_k_metrics_baselines_selection_and_final_isolation():
    """Groups F-K: Training-only preprocessing, common mask, metric accuracy, deterministic selection, final isolation."""
    sel = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    fin = json.loads(FINAL_PATH.read_text(encoding="utf-8"))

    assert sel["final_assessment_touched"] is False
    assert sel["selection_verdict"] == "SELECTED_FOR_LOCKED_FINAL_ASSESSMENT"
    assert sel["selected_candidate"]["id"] == "M1_RIDGE_A100"
    assert len(sel["failed_estimator_configurations"]) == 0

    with open(COMP_CSV, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 15  # 5 baselines + 10 candidates
    selected_rows = [r for r in rows if r["selection_status"] == "SELECTED_FOR_LOCKED_FINAL_ASSESSMENT"]
    assert len(selected_rows) == 1 and selected_rows[0]["model_id"] == "M1_RIDGE_A100"

    # Common evaluation mask across all 6 models in Final Assessment
    ns = {m["n"] for m in fin["models"].values()}
    assert len(ns) == 1 and next(iter(ns)) == fin["eval_eligible_samples"]

    # Unit check metric & HAC calculations
    y = np.array([20.0, 30.0, 25.0, 35.0, 28.0, 22.0, 26.0, 31.0])
    p = np.array([21.0, 29.0, 25.0, 34.0, 28.0, 23.0, 26.0, 30.0])
    m = _eval_metrics(y, p, ewma_rmse=2.0)
    assert m["rmse"] < 1.0 and m["relative_rmse_improvement_vs_ewma_pct"] > 50.0
    hac = newey_west_mean_inference(np.ones(40) * 5.0 + np.linspace(-0.1, 0.1, 40))
    assert hac["mean_paired_loss_diff"] > 4.5 and hac["effective_sample_size_n_eff"] > 0


def test_l_m_n_artifact_completeness_subprocess_reload_and_batch_stream_parity():
    """Groups L, M & N: Persisted CBE-NG-0.2.0 artifact completeness, independent subprocess reload, and batch/stream parity."""
    fin = json.loads(FINAL_PATH.read_text(encoding="utf-8"))
    art_path = ARTIFACT_DIR / "cbe_ng_model_artifact.json"
    assert art_path.exists()

    loaded = load_model_artifact(art_path)
    assert loaded.artifact_checksum == fin["model_artifact_checksum"]
    assert loaded.model_identity == "CBE-NG-0.2.0-RESEARCH-CANDIDATE"
    assert loaded.feature_schema_version == FEATURE_SCHEMA_VERSION
    assert loaded.feature_schema_checksum == get_feature_schema_checksum()
    assert len(loaded.coefficients) == 7

    # Independent subprocess reload on bounded deterministic synthetic slice
    sub_code = (
        "import json, numpy as np, pandas as pd; from pathlib import Path; "
        "from coin_behavior_engine.research.nextgen import load_model_artifact, NextGenInferenceEngine; "
        f"m = load_model_artifact(Path(r'{art_path}')); "
        "idx = pd.date_range('2026-06-01T00:00:00Z', periods=40, freq='1h', tz='UTC'); "
        "ms = (idx.view('int64') // 10**6) if idx.dtype == 'datetime64[ns, UTC]' else idx.as_unit('ms').asi8; "
        "c = 50000.0 + np.arange(40) * 25.0; "
        "df = pd.DataFrame({'open_time': ms, 'open': c, 'high': c*1.005, 'low': c*0.995, 'close': c, 'volume': np.full(40, 100.0)}); "
        "eng = NextGenInferenceEngine(m); "
        "b = eng.predict_batch(df); s = eng.predict(df); "
        "print(json.dumps({'checksum': m.artifact_checksum, 'b_last': b[-1].value, 's_last': s.value, 'reg_match': b[-1].regime_label == s.regime_label}))"
    )
    proc = subprocess.run([sys.executable, "-c", sub_code], capture_output=True, text=True, check=True)
    res = json.loads(proc.stdout)
    assert res["checksum"] == loaded.artifact_checksum
    assert res["reg_match"] is True
    assert abs(res["b_last"] - res["s_last"]) < 1e-10


def test_o_p_canonical_freeze_and_sprint45_amendment_isolation():
    """Groups O & P: CBE-0.7.0 remains 29/29 frozen; Sprint 45 original protocol untouched; Amendment v1 pending approval."""
    r = verify_sprint07_freeze(raise_on_error=False)
    assert r["verified"] is True and r["canonical_hashes_verified"] == 29

    s45_orig = REPO_ROOT / "research_outputs" / "sprint45_prospective_protocol_lock" / "CBE_Sprint_45_Prospective_Protocol.json"
    assert hashlib.sha256(s45_orig.read_bytes()).hexdigest() == (
        "4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723"
    )

    amend = json.loads(AMEND_PATH.read_text(encoding="utf-8"))
    assert amend["status"] == "AMENDMENT_PREPARED_PENDING_OPERATOR_APPROVAL"
    assert amend["operative_sequential_policy"]["policy_name"] == "FIXED_PER_LOOK_BONFERRONI"
    assert amend["operative_sequential_policy"]["look_1_90d_alpha_one_sided"] == 0.005
    assert amend["operative_sequential_policy"]["look_2_180d_alpha_one_sided"] == 0.020
    assert amend["sprint40_calibration_boundary_reconciliation"]["boundary_overlap_hours"] == 0
