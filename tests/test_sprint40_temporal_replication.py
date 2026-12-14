"""Sprint 40 Focused Verification Suite: Temporal Predictive Validity Replication & Integrity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from coin_behavior_engine.research.sprint40_temporal_replication import (
    EVAL_END_1H_UTC,
    EVAL_START_1H_UTC,
    OUTPUT_DIR,
    PROTOCOL_PATH,
    WARMUP_END_1H_UTC,
    block_bootstrap_diff_in_means,
    holm_bonferroni,
    load_causal_1h_series_from_sprint39_dataset,
    sha256_file,
    verify_prefix_invariance,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_PROTOCOL_SHA256 = "86dae7d9e09b2af5f826cbd150352c4f45235b68a49456080552721a2458f14c"
EXPECTED_ORIGINAL_MANIFEST_SHA256 = "1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14"
EXPECTED_SPRINT39_DATASET_SHA256 = "a3e6cc8837689e507f31a81e9b2b0c6e723eaeb0327d0db8586afafbea51c778"


class TestSprint40TemporalReplication:
    def test_01_protocol_immutability_and_checksum(self):
        assert PROTOCOL_PATH.exists()
        assert sha256_file(PROTOCOL_PATH) == EXPECTED_PROTOCOL_SHA256
        proto = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
        assert proto["protocol_status"] == "PREREGISTERED_BEFORE_OUTCOME_INSPECTION"
        assert len(proto["hypotheses_family"]) == 4
        ids = [h["hypothesis_id"] for h in proto["hypotheses_family"]]
        assert ids == [
            "H_HIGH_VOLATILITY_4h",
            "H_HIGH_VOLATILITY_12h",
            "H_HIGH_VOLATILITY_24h",
            "H_HIGH_VOLATILITY_72h",
        ]

    def test_02_datasets_and_previous_30_hypotheses_preserved(self):
        res = json.loads((OUTPUT_DIR / "CBE_Sprint_40_Hypothesis_Replication_Results.json").read_text(encoding="utf-8"))
        assert res["original_dataset_checksum_sha256"] == EXPECTED_ORIGINAL_MANIFEST_SHA256
        assert res["evaluation_dataset_checksum_sha256"] == EXPECTED_SPRINT39_DATASET_SHA256
        assert res["protocol_sha256"] == EXPECTED_PROTOCOL_SHA256

        # Previous 30 Sprint 37 hypotheses strictly untouched
        sc = json.loads((REPO_ROOT / "research_outputs" / "sprint37_predictive_validity" / "09_scientific_scorecard.json").read_text(encoding="utf-8"))["scorecard"]
        assert len(sc) == 30
        assert sum(1 for x in sc if x["scientific_verdict"] == "SUPPORTED") == 4
        assert sum(1 for x in sc if x["scientific_verdict"] == "NOT_SUPPORTED") == 25
        assert sum(1 for x in sc if x["scientific_verdict"] == "INCONCLUSIVE") == 1

    def test_03_prefix_invariance_zero_lookahead_bias(self):
        raw_1h = load_causal_1h_series_from_sprint39_dataset()
        audit = verify_prefix_invariance(raw_1h, pd.Timestamp(WARMUP_END_1H_UTC))
        assert audit["prefix_invariance_passed"] is True
        assert audit["regime_label_mismatches"] == 0
        assert audit["historical_bars_checked"] > 40000

    def test_04_right_censoring_and_warmup_exclusion(self):
        res = json.loads((OUTPUT_DIR / "CBE_Sprint_40_Hypothesis_Replication_Results.json").read_text(encoding="utf-8"))
        cov = json.loads((OUTPUT_DIR / "CBE_Sprint_40_Regime_Coverage.json").read_text(encoding="utf-8"))
        assert cov["total_evaluation_1h_bars"] == 694
        # Strictly right-censored eligible counts: 694 - h
        for h_res in res["hypotheses"]:
            h = h_res["horizon_hours"]
            assert h_res["new_eligible_total_obs"] == 694 - h

    def test_05_holm_bonferroni_and_block_bootstrap_determinism(self):
        adj = holm_bonferroni([0.005, 0.009, 0.042, 0.279])
        assert adj == [0.02, 0.027, 0.084, 0.279]

        rng = np.random.default_rng(123)
        is_hv = rng.random(200) < 0.3
        vals = np.where(is_hv, rng.normal(60, 10, 200), rng.normal(30, 10, 200))
        b1 = block_bootstrap_diff_in_means(is_hv, vals, block_length=24, n_boot=500, seed=42)
        b2 = block_bootstrap_diff_in_means(is_hv, vals, block_length=24, n_boot=500, seed=42)
        assert b1 == b2
        assert b1["observed_delta_pct"] > 0

    def test_06_replication_results_and_baselines_valid(self):
        res = json.loads((OUTPUT_DIR / "CBE_Sprint_40_Hypothesis_Replication_Results.json").read_text(encoding="utf-8"))
        bl = json.loads((OUTPUT_DIR / "CBE_Sprint_40_Baseline_Comparison.json").read_text(encoding="utf-8"))
        assert sum(res["summary_counts"].values()) == 4
        assert set(bl["horizons"].keys()) == {"4h", "12h", "24h", "72h"}
        for h_key, h_bl in bl["horizons"].items():
            assert h_bl["regime_conditioned_historical_mean_vol"]["rmse"] > 0
            assert h_bl["causal_ewma_vol_lambda_0_94"]["rmse"] > 0

    def test_07_canonical_model_cbe_070_strictly_frozen(self):
        freeze_path = REPO_ROOT / "data" / "reports" / "sprint08" / "model_freeze_verification.json"
        data = json.loads(freeze_path.read_text(encoding="utf-8"))
        assert data["model_version"] == "CBE-0.7.0"
        assert data["verified"] is True
        assert data["canonical_hashes_verified"] == 29
        assert data["reproducibility_manifest_hash"] == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
