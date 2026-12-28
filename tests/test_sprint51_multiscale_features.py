"""Sprint 51 — Focused Acceptance Tests for Multi-Scale Causal Feature Architecture NG-FEAT-2.0.0 (Groups A-P)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.data_guard import ProtectedDataViolationError
from coin_behavior_engine.research.nextgen.features import (
    FEATURE_COLUMNS as V1_COLS,
    FEATURE_SCHEMA_VERSION as V1_VERSION,
    get_feature_schema_checksum as get_v1_checksum,
)
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_COLUMNS_V2,
    FEATURE_DEFINITIONS_V2,
    FEATURE_GROUPS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    HOUR_MS,
    MINIMUM_WARMUP_BARS_V2,
    MultiScaleCausalFeatureEngine,
    MultiScaleStreamingState,
    get_feature_schema_v2_checksum,
    get_feature_schema_v2_manifest,
)
from coin_behavior_engine.research.nextgen.multiscale.schema import ANNUALIZATION_FACTOR
from coin_behavior_engine.research.nextgen.multiscale.validation import (
    verify_batch_streaming_parity,
    verify_future_perturbation_invariance,
    verify_har_rv_parity,
    verify_prefix_invariance,
    verify_streaming_restart_parity,
)


def _make_synthetic_1h(n_bars: int = 820, start_iso: str = "2025-01-01T00:00:00Z", seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    t0 = int(pd.Timestamp(start_iso).timestamp() * 1000)
    rets = rng.normal(0.0001, 0.006, size=n_bars)
    closes = 50000.0 * np.exp(np.cumsum(rets))
    rows = []
    for i in range(n_bars):
        c = float(closes[i])
        o = float(closes[i - 1]) if i > 0 else c
        h = max(o, c) * (1.0 + float(abs(rng.normal(0.0, 0.002))))
        l = min(o, c) * (1.0 - float(abs(rng.normal(0.0, 0.002))))
        v = float(100.0 + abs(rng.normal(50.0, 20.0)))
        rows.append({"open_time": t0 + i * HOUR_MS, "open": o, "high": h, "low": l, "close": c, "volume": v})
    return pd.DataFrame(rows)


def test_group_a_ng_feat_1_0_0_strictly_preserved() -> None:
    assert V1_VERSION == "NG-FEAT-1.0.0"
    assert len(V1_COLS) == 7
    assert get_v1_checksum() == "074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073"
    assert FEATURE_GROUPS_V2["G0"] == V1_COLS


def test_group_b_ng_feat_2_0_0_schema_integrity() -> None:
    assert FEATURE_SCHEMA_V2_VERSION == "NG-FEAT-2.0.0"
    assert MINIMUM_WARMUP_BARS_V2 == 744
    manifest = get_feature_schema_v2_manifest()
    assert manifest["total_defined_columns"] == 27
    assert manifest["unique_deduplicated_feature_count"] == 26
    assert get_feature_schema_v2_checksum() == get_feature_schema_v2_checksum()
    for defn in FEATURE_DEFINITIONS_V2:
        assert defn.name and defn.mathematical_definition and defn.units and defn.availability_timestamp


def test_group_c_protected_read_layer_boundary_enforced() -> None:
    # Bar at 2026-11-15T22:00:00Z must be rejected in BOTH batch and streaming
    df_bad = _make_synthetic_1h(10, start_iso="2026-11-15T15:00:00Z")
    with pytest.raises(ProtectedDataViolationError):
        MultiScaleCausalFeatureEngine.compute_batch(df_bad)

    st = MultiScaleStreamingState()
    bad_bar = {
        "open_time": int(pd.Timestamp("2026-11-15T22:00:00Z").timestamp() * 1000),
        "open": 90000.0, "high": 90100.0, "low": 89900.0, "close": 90050.0, "volume": 100.0,
    }
    with pytest.raises(ProtectedDataViolationError):
        MultiScaleCausalFeatureEngine.step_stream(st, bad_bar)


def test_group_d_hand_calculated_multiscale_volatility_fixture() -> None:
    closes = [100.0, 102.0, 101.0, 104.0, 103.0, 106.0]
    t0 = int(pd.Timestamp("2025-02-01T00:00:00Z").timestamp() * 1000)
    rows = [
        {"open_time": t0 + i * HOUR_MS, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 50.0}
        for i, c in enumerate(closes)
    ]
    out = MultiScaleCausalFeatureEngine.compute_batch(pd.DataFrame(rows))
    # At index 4 (5th bar), 4h RV uses log returns at indices 1,2,3,4
    lr_4 = [math.log(closes[i] / closes[i - 1]) for i in range(1, 5)]
    expected_rv4 = float(np.std(lr_4, ddof=1) * ANNUALIZATION_FACTOR)
    assert abs(out.loc[4, "rv_4h_ann_pct"] - expected_rv4) <= 1e-12


def test_group_e_har_rv_feature_parity() -> None:
    df = _make_synthetic_1h(800, seed=7)
    res = verify_har_rv_parity(df, tol=1e-12)
    assert res["passed"] is True
    assert res["forecast_origin_identical"] is True
    for comp in res["components"].values():
        assert comp["within_tolerance"] is True
        assert comp["max_abs_diff"] <= 1e-12


def test_group_f_feature_timestamp_availability_contract() -> None:
    df = _make_synthetic_1h(30, start_iso="2025-03-01T00:00:00Z")
    out = MultiScaleCausalFeatureEngine.compute_batch(df)
    assert out.loc[0, "candle_open_utc"] == "2025-03-01T00:00:00Z"
    assert out.loc[0, "candle_close_utc"] == "2025-03-01T00:59:59Z"
    assert out.loc[0, "feature_observation_utc"] == "2025-03-01T01:00:00Z"
    assert out.loc[0, "forecast_origin_utc"] == "2025-03-01T01:00:00Z"


def test_groups_ghij_causality_and_streaming_parity() -> None:
    df = _make_synthetic_1h(820, seed=11)
    assert verify_prefix_invariance(df, prefix_len=780)["passed"] is True
    assert verify_future_perturbation_invariance(df, split_idx=770)["passed"] is True
    assert verify_batch_streaming_parity(df)["passed"] is True
    assert verify_streaming_restart_parity(df, restart_idx=760)["passed"] is True


def test_group_k_warmup_and_historical_gap_handling() -> None:
    df = _make_synthetic_1h(820, seed=19)
    out = MultiScaleCausalFeatureEngine.compute_batch(df)
    # Exactly 744 closed bars warmup -> index 742 unavailable, index 743 available
    assert bool(out.loc[742, "feature_available"]) is False
    assert out.loc[742, "unavailability_reason"] == "INSUFFICIENT_WARMUP"
    assert bool(out.loc[743, "feature_available"]) is True

    # Drop a single historical hour (gap at index 760) -> must NOT bridge 2h return as 1h return
    df_gap = df.drop(index=760).reset_index(drop=True)
    out_gap = MultiScaleCausalFeatureEngine.compute_batch(df_gap)
    assert math.isnan(out_gap.loc[760, "log_return_1h"])
    assert math.isnan(out_gap.loc[760, "rv_4h_ann_pct"])
    assert math.isnan(out_gap.loc[760, "har_rv_weekly_168h"])
    assert bool(out_gap.loc[760, "feature_available"]) is False


def test_group_l_duplicate_and_out_of_order_rejection() -> None:
    df = _make_synthetic_1h(10)
    df_dup = pd.concat([df.iloc[:5], df.iloc[4:5], df.iloc[5:]], ignore_index=True)
    with pytest.raises(ValueError, match="DUPLICATE_TIMESTAMP"):
        MultiScaleCausalFeatureEngine.compute_batch(df_dup)

    df_ooo = pd.concat([df.iloc[:4], df.iloc[5:6], df.iloc[4:5], df.iloc[6:]], ignore_index=True)
    with pytest.raises(ValueError, match="OUT_OF_ORDER_TIMESTAMP"):
        MultiScaleCausalFeatureEngine.compute_batch(df_ooo)


def test_group_m_numerical_and_denominator_safety() -> None:
    # Constant price -> zero volatility -> ratios must fail closed (NaN, ZERO_DENOMINATOR), NEVER 0/1/Inf
    t0 = int(pd.Timestamp("2025-04-01T00:00:00Z").timestamp() * 1000)
    const_rows = [
        {"open_time": t0 + i * HOUR_MS, "open": 50000.0, "high": 50000.0, "low": 50000.0, "close": 50000.0, "volume": 0.0}
        for i in range(760)
    ]
    out_c = MultiScaleCausalFeatureEngine.compute_batch(pd.DataFrame(const_rows))
    assert bool(out_c.loc[750, "feature_available"]) is False
    assert out_c.loc[750, "unavailability_reason"] == "ZERO_DENOMINATOR"
    assert math.isnan(out_c.loc[750, "rv_ratio_4h_24h"])
    assert math.isnan(out_c.loc[750, "relative_volume_24h"])

    # Invalid OHLC (high < low) and NaN price -> INVALID_OHLCV_INPUT
    df_inv = _make_synthetic_1h(30)
    df_inv.loc[15, "high"] = df_inv.loc[15, "low"] - 10.0
    out_inv = MultiScaleCausalFeatureEngine.compute_batch(df_inv)
    assert out_inv.loc[15, "unavailability_reason"] == "INVALID_OHLCV_INPUT"
    assert math.isnan(out_inv.loc[15, "log_return_1h"])


def test_groups_no_feature_target_separation_and_ablation_contracts() -> None:
    for col in FEATURE_COLUMNS_V2:
        assert not col.startswith("fwd_")
    assert len(ABLATION_SETS_V2["F0"]["features"]) == 7
    assert len(ABLATION_SETS_V2["F1"]["features"]) == 3
    assert len(ABLATION_SETS_V2["F2"]["features"]) == 9
    assert len(ABLATION_SETS_V2["F3"]["features"]) == 22
    assert len(ABLATION_SETS_V2["F4"]["features"]) == 26
    # Deduplicated har_rv_daily_24h in F2/F3/F4
    assert "realized_vol_24h_ann_pct" in ABLATION_SETS_V2["F2"]["features"]
    assert "har_rv_daily_24h" not in ABLATION_SETS_V2["F2"]["features"]


def test_group_p_canonical_freeze_and_candidate_preserved() -> None:
    fr = verify_sprint07_freeze()
    assert fr["verified"] is True
    assert fr["status"] == "FREEZE_VERIFIED"
    assert fr["canonical_hashes_verified"] == 29
    cand_meta = json.loads(
        Path("research_outputs/sprint47_nextgen_model_development/selected_candidate_artifact/cbe_ng_model_artifact.json").read_text(encoding="utf-8")
    )
    assert cand_meta["artifact_checksum_sha256"] == "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
