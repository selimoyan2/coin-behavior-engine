"""Sprint 41 Focused Verification Suite: Cross-Asset Transferability, Synchronized Resampling & Integrity."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from coin_behavior_engine.research.sprint40_temporal_replication import holm_bonferroni, sha256_file
from coin_behavior_engine.research.sprint41_cross_asset_validity import (
    DATASET_MANIFEST_PATH,
    OUTPUT_DIR,
    PROTOCOL_PATH,
    eval_paired_loss_diff_with_indices,
    generate_synchronized_block_indices,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_PROTOCOL_SHA256 = "c101cf6f2c4798823fa3763532d7b90c1d2d87fb00fbc2cce83f6c8512f67a51"


class TestSprint41CrossAssetValidity:
    def test_01_protocol_immutability_and_checksum(self):
        assert PROTOCOL_PATH.exists()
        assert sha256_file(PROTOCOL_PATH) == EXPECTED_PROTOCOL_SHA256
        proto = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
        assert proto["protocol_status"] == "PREREGISTERED_BEFORE_OUTCOME_INSPECTION"
        assert proto["classifier_identity"]["parameters_unchanged_from_btc"] is True
        assert proto["forecast_calibration_policy"] == "FIXED_CLASSIFIER_WITH_ASSET_LOCAL_CALIBRATION"
        assert proto["confirmatory_test_family"]["total_confirmatory_tests"] == 9

    def test_02_dataset_manifest_valid_and_zero_synthetic(self):
        m = json.loads(DATASET_MANIFEST_PATH.read_text(encoding="utf-8"))
        assert m["all_assets_valid"] is True
        assert set(m["assets"].keys()) == {"ETHUSDT", "SOLUSDT", "BNBUSDT"}
        for sym, info in m["assets"].items():
            assert info["duplicate_count"] == 0
            assert info["synthetic_candles"] == 0
            assert info["incomplete_count"] == 0
            assert info["misaligned_count"] == 0
            assert info["validation_passed"] is True

    def test_03_synchronized_block_indices_and_paired_loss_determinism(self):
        idx1 = generate_synchronized_block_indices(n=690, block_length=24, n_boot=500, seed=42)
        idx2 = generate_synchronized_block_indices(n=690, block_length=24, n_boot=500, seed=42)
        assert np.array_equal(idx1, idx2)
        assert idx1.shape == (500, 690)

        rng = np.random.default_rng(7)
        loss_diff = rng.normal(500.0, 200.0, size=690)
        p1 = eval_paired_loss_diff_with_indices(loss_diff, idx1, block_length=24, hac_maxlags=4)
        p2 = eval_paired_loss_diff_with_indices(loss_diff, idx2, block_length=24, hac_maxlags=4)
        assert p1 == p2
        assert p1["mean_squared_error_diff"] > 0

    def test_04_cross_asset_results_and_m9_holm_consistency(self):
        res = json.loads((OUTPUT_DIR / "CBE_Sprint_41_Cross_Asset_Results.json").read_text(encoding="utf-8"))
        assert res["protocol_sha256"] == EXPECTED_PROTOCOL_SHA256
        assert all(v["prefix_invariance_passed"] for v in res["prefix_invariance_audits"].values())
        assert len(res["association_results"]) == 6
        assert len(res["forecast_superiority_4h_results"]) == 3

        # Re-verify joint Holm-Bonferroni across all 9 tests
        raw_p9 = [r["block_bootstrap"]["p_value_one_sided_pos"] for r in res["association_results"]] + [
            f["paired_loss"]["p_value_one_sided_pos"] for f in res["forecast_superiority_4h_results"]
        ]
        expected_holm = holm_bonferroni(raw_p9)
        actual_holm = [r["holm_9_adj_p_one_sided_pos"] for r in res["association_results"]] + [
            f["holm_9_adj_p_one_sided_pos"] for f in res["forecast_superiority_4h_results"]
        ]
        assert actual_holm == expected_holm

    def test_05_prospective_btc_90d_180d_plan_boundaries(self):
        plan = json.loads((OUTPUT_DIR / "CBE_Sprint_41_Prospective_Research_Plan.json").read_text(encoding="utf-8"))
        assert plan["next_evaluation_start_boundaries"]["1h_start_utc"] == "2026-12-14T20:00:00Z"
        assert plan["next_evaluation_start_boundaries"]["5m_start_utc"] == "2026-12-14T20:20:00Z"
        assert plan["isolation_rules"]["executed_in_sprint41"] is False
        assert plan["isolation_rules"]["prospective_lockbox_reused"] is False
        assert plan["isolation_rules"]["production_cron_modified"] is False

    def test_06_sprint40_artifacts_and_canonical_model_untouched(self):
        s40_proto = REPO_ROOT / "research_outputs" / "sprint40_temporal_replication" / "CBE_Sprint_40_Preregistered_Protocol.json"
        assert sha256_file(s40_proto) == "86dae7d9e09b2af5f826cbd150352c4f45235b68a49456080552721a2458f14c"
        freeze = json.loads((REPO_ROOT / "data" / "reports" / "sprint08" / "model_freeze_verification.json").read_text(encoding="utf-8"))
        assert freeze["model_version"] == "CBE-0.7.0"
        assert freeze["canonical_hashes_verified"] == 29
        assert freeze["reproducibility_manifest_hash"] == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
