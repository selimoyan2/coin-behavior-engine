"""Sprint 39 Targeted Verification Suite: Market Data Recovery, Freshness & Dashboard V15 Hardening."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import pytest

from coin_behavior_engine.product.dashboard_api import ProductDashboardApiService
from coin_behavior_engine.product.dashboard_ui import DASHBOARD_VERSION, render_product_dashboard_html
from coin_behavior_engine.product.dataset_manager import DatasetManager
from coin_behavior_engine.product.dataset_registry import HistoricalDatasetRegistry
from coin_behavior_engine.product.navigation_v2 import MODULE_REGISTRY
from coin_behavior_engine.research.historical.sprint39_market_data_recovery import (
    CANONICAL_COLUMNS,
    SUPPORTED_INTERVALS,
    atomic_write_parquet,
    klines_to_dataframe,
    validate_ohlcv_dataframe,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ORIGINAL_MANIFEST_SHA256 = "1ff50222c31a486b094a7f2ac9f06d38b1258527e5492acbef5faf9a73c55f14"
VERSIONED_MANIFEST_PATH = REPO_ROOT / "data" / "versioned_datasets" / "cbe_btcusdt_spot_v2026_12_s39" / "dataset_manifest.json"


class TestSprint39DataFoundationAndHardening:
    def test_01_original_dataset_preserved_unchanged(self):
        reg = HistoricalDatasetRegistry()
        cov = reg.get_central_coverage()
        assert cov["dataset_manifest_hash"] == ORIGINAL_MANIFEST_SHA256
        assert cov["earliest_month"] == "2022-01"
        assert cov["latest_month"] == "2026-11"
        assert cov["total_months"] == 59
        assert cov["missing_candles"]["synthetic_candles_count"] == 0

    def test_02_versioned_dataset_manifest_valid(self):
        assert VERSIONED_MANIFEST_PATH.exists(), "Sprint 39 versioned dataset manifest must exist"
        manifest = json.loads(VERSIONED_MANIFEST_PATH.read_text(encoding="utf-8"))
        assert manifest["dataset_id"] == "cbe_btcusdt_spot_v2026_12_s39"
        assert manifest["validation_status"] == "PASSED"
        assert manifest["parent_dataset"]["preserved_unchanged"] is True
        assert manifest["parent_dataset"]["manifest_sha256_before"] == ORIGINAL_MANIFEST_SHA256
        assert manifest["parent_dataset"]["manifest_sha256_after"] == ORIGINAL_MANIFEST_SHA256
        assert manifest["recovery_metrics"]["duplicate_candles"] == 0
        assert manifest["recovery_metrics"]["synthetic_candles"] == 0
        assert manifest["recovery_metrics"]["incomplete_candles_imported"] == 0
        assert manifest["promoted_to_canonical_production"] is False
        assert manifest["future_out_of_sample_holdout_candidate"]["previously_used_in_training_or_selection"] is False

    def test_03_ohlcv_and_temporal_validator_catches_bad_data_and_accepts_good_data(self):
        # 3 valid 5m candles
        base_ms = 1794777600000  # 2026-11-15T21:20:00Z (aligned to 5m)
        step = SUPPORTED_INTERVALS["5m"]
        klines = [
            [base_ms + i * step, "65000.0", "65100.0", "64900.0", "65050.0", "12.5", base_ms + (i + 1) * step - 1, "812500.0", 100, "6.0", "390000.0", "0"]
            for i in range(3)
        ]
        df = klines_to_dataframe(klines)
        assert list(df.columns) == CANONICAL_COLUMNS
        server_time_ms = base_ms + 10 * step
        res = validate_ohlcv_dataframe(df, "5m", server_time_ms)
        assert res["valid"] is True
        assert res["duplicate_count"] == 0
        assert res["misaligned_count"] == 0
        assert res["incomplete_count"] == 0
        assert res["total_missing_bars"] == 0

        # Duplicate detection
        dup_df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        dup_res = validate_ohlcv_dataframe(dup_df, "5m", server_time_ms)
        assert dup_res["valid"] is False
        assert dup_res["duplicate_count"] == 1

        # Incomplete/open candle detection
        open_res = validate_ohlcv_dataframe(df, "5m", server_time_ms=base_ms + 2 * step)
        assert open_res["valid"] is False
        assert open_res["incomplete_count"] >= 1

        # OHLCV invariant violation (high < low)
        bad_ohlc = df.copy()
        bad_ohlc.loc[0, "high"] = 64000.0
        bad_res = validate_ohlcv_dataframe(bad_ohlc, "5m", server_time_ms)
        assert bad_res["valid"] is False
        assert bad_res["ohlcv_checks"]["high_ge_low"] is False

    def test_04_gap_detection_preserves_missing_bars_without_fabrication(self):
        base_ms = 1794777600000
        step = SUPPORTED_INTERVALS["5m"]
        # Skip index 1 (creating a 1-bar gap)
        klines = [
            [base_ms + i * step, "65000.0", "65100.0", "64900.0", "65050.0", "10.0", base_ms + (i + 1) * step - 1, "650000.0", 50, "5.0", "325000.0", "0"]
            for i in (0, 2)
        ]
        df = klines_to_dataframe(klines)
        res = validate_ohlcv_dataframe(df, "5m", base_ms + 10 * step)
        assert res["gap_count"] == 1
        assert res["total_missing_bars"] == 1

    def test_05_atomic_parquet_write_and_idempotent_reload(self, tmp_path: Path):
        base_ms = 1794777600000
        step = SUPPORTED_INTERVALS["5m"]
        klines = [
            [base_ms, "65000.0", "65100.0", "64900.0", "65050.0", "10.0", base_ms + step - 1, "650000.0", 50, "5.0", "325000.0", "0"]
        ]
        df = klines_to_dataframe(klines)
        target = tmp_path / "BTCUSDT-5m-test.parquet"
        atomic_write_parquet(df, target)
        atomic_write_parquet(df, target)  # idempotent overwrite
        reloaded = pd.read_parquet(target)
        assert len(reloaded) == 1
        assert int(reloaded.iloc[0]["open_time"]) == base_ms
        assert not target.with_suffix(".parquet.tmp").exists()

    def test_06_freshness_classification_deterministic_categories(self):
        assert DatasetManager.classify_freshness_status(100, 300, is_frozen_snapshot=True) == "FROZEN_RESEARCH_SNAPSHOT"
        assert DatasetManager.classify_freshness_status(100, 300, provider_available=False) == "PROVIDER_UNAVAILABLE"
        assert DatasetManager.classify_freshness_status(None, 300) == "UNKNOWN"
        assert DatasetManager.classify_freshness_status(300, 300) == "FRESH"
        assert DatasetManager.classify_freshness_status(1200, 300) == "DELAYED"
        assert DatasetManager.classify_freshness_status(7200, 300) == "STALE"

    def test_07_freshness_metrics_separate_archive_and_worker(self):
        dm = DatasetManager.get_instance()
        fm = dm.get_freshness_metrics()
        assert fm["archive_freshness_status"] == "FROZEN_RESEARCH_SNAPSHOT"
        assert fm["archive_latest_closed_candle_utc"] == "2026-11-15T21:15:00Z"
        assert fm["current_utc_timestamp"].endswith("Z")
        assert "worker_last_processed_bar_utc" in fm
        assert "worker_freshness_status" in fm
        assert fm["live_connectivity_implication"] == "ZERO_LIVE_CONNECTIVITY (STRICTLY_OFFLINE)"

    def test_08_fix1_regime_transition_matrix_handles_credible_interval_95_and_empty_state(self):
        html = render_product_dashboard_html()
        assert "credible_interval_95" in html
        assert "Rejim geçiş matrisi verisi şu anda mevcut değil." in html
        assert "Number.isFinite(lVal) && Number.isFinite(hVal)" in html

    def test_09_fix2_html_title_reflects_dashboard_v15_not_v13_or_v16(self):
        assert DASHBOARD_VERSION == "V15"
        html = render_product_dashboard_html()
        assert "<title>Coin Behavior Engine | Araştırma Portalı & Piyasa İstihbaratı V15</title>" in html
        assert "İstihbaratı V13</title>" not in html
        assert "V16" not in html[:1000]
        assert len(MODULE_REGISTRY) == 23

    def test_10_fix3_runtime_build_environment_truthful_when_unset(self, monkeypatch):
        monkeypatch.delenv("CBE_ENV", raising=False)
        rb_unset = ProductDashboardApiService.get_runtime_build()
        assert rb_unset["environment"] == "UNCONFIGURED"
        assert rb_unset["environment_configured"] is False

        monkeypatch.setenv("CBE_ENV", "production")
        rb_prod = ProductDashboardApiService.get_runtime_build()
        assert rb_prod["environment"] == "production"
        assert rb_prod["environment_configured"] is True

        monkeypatch.setenv("CBE_ENV", "staging")
        rb_stg = ProductDashboardApiService.get_runtime_build()
        assert rb_stg["environment"] == "staging"
        assert rb_stg["environment_configured"] is True

    def test_11_scientific_hypotheses_preserved_30_4_25_1(self):
        sc_path = REPO_ROOT / "research_outputs" / "sprint37_predictive_validity" / "09_scientific_scorecard.json"
        data = json.loads(sc_path.read_text(encoding="utf-8"))
        sc = data["scorecard"]
        counts = {}
        for item in sc:
            v = item.get("scientific_verdict") or item.get("verdict")
            counts[v] = counts.get(v, 0) + 1
        assert len(sc) == 30
        assert counts.get("SUPPORTED") == 4
        assert counts.get("NOT_SUPPORTED") == 25
        assert counts.get("INCONCLUSIVE") == 1

    def test_12_canonical_model_freeze_checksum_preserved(self):
        freeze_path = REPO_ROOT / "data" / "reports" / "sprint08" / "model_freeze_verification.json"
        data = json.loads(freeze_path.read_text(encoding="utf-8"))
        assert data["model_version"] == "CBE-0.7.0"
        assert data["verified"] is True
        assert data["canonical_hashes_verified"] == 29
        assert data["reproducibility_manifest_hash"] == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
