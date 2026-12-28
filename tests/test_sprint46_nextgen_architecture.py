"""Comprehensive Sprint 46 Next-Gen Architecture Acceptance Tests (Groups A through S)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    MODEL_IDENTITY,
    MODEL_STATUS,
    MODULE_CAPABILITY_REGISTRY,
    ModelArtifactError,
    NextGenInferenceEngine,
    OutputProvenance,
    ProtectedDataViolationError,
    RegimeStatus,
    StreamingRegimeClassifier,
    TARGET_4H_IDENTITY,
    TrainingConfig,
    TrainingStatus,
    build_forward_volatility_4h_target,
    calibrate_frozen_thresholds,
    classify_regimes_batch,
    compute_causal_features,
    compute_reference_baselines,
    enforce_protected_data_boundary,
    fit_volatility_4h_model,
    get_feature_schema_checksum,
    load_model_artifact,
    save_model_artifact,
    unavailable_module_output,
    validate_fitted_model,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_synthetic_ohlcv(n: int = 240, start_utc: str = "2026-06-01T00:00:00Z", seed: int = 42) -> pd.DataFrame:
    """Deterministic synthetic OHLCV fixture strictly prior to protected holdout."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start_utc, periods=n, freq="1h", tz="UTC")
    rets = rng.normal(0.0, 0.006, size=n)
    # Inject a deterministic high-volatility cluster when fixture is long enough
    if n >= 175:
        rets[150:175] = rng.normal(0.0, 0.025, size=25)
    closes = 50000.0 * np.exp(np.cumsum(rets))
    opens = np.concatenate([[50000.0], closes[:-1]])
    spread = np.abs(rng.normal(0.003, 0.001, size=n))
    highs = np.maximum(opens, closes) * (1.0 + spread)
    lows = np.minimum(opens, closes) * (1.0 - spread)
    vols = rng.uniform(50.0, 500.0, size=n)
    open_ms = (idx.view("int64") // 10**6) if idx.dtype == "datetime64[ns, UTC]" else idx.as_unit("ms").asi8
    return pd.DataFrame({
        "open_time": open_ms,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": vols,
    })


def test_a_protected_timestamp_rejection():
    """Group A: Protected holdout timestamps (>= 2026-12-14T20:00:00Z) are rejected before feature/target/training."""
    bad_df = _make_synthetic_ohlcv(n=40, start_utc="2026-12-14T10:00:00Z")
    with pytest.raises(ProtectedDataViolationError):
        enforce_protected_data_boundary(bad_df, context="test_a")
    with pytest.raises(ProtectedDataViolationError):
        compute_causal_features(bad_df)
    with pytest.raises(ProtectedDataViolationError):
        build_forward_volatility_4h_target(bad_df)


def test_b_c_feature_prefix_invariance_and_target_separation():
    """Groups B & C: Appending future rows never alters historical features; targets never enter features."""
    full_df = _make_synthetic_ohlcv(n=200)
    prefix_df = full_df.iloc[:120].copy()

    f_full = compute_causal_features(full_df)
    f_pref = compute_causal_features(prefix_df)

    # Targets must never appear in feature DataFrame
    assert TARGET_4H_IDENTITY not in f_full.columns
    assert not any(c.startswith("fwd_") for c in f_full.columns)

    # Exact prefix invariance across all feature columns
    for col in FEATURE_COLUMNS:
        a = f_full.loc[:119, col].to_numpy(dtype=np.float64)
        b = f_pref[col].to_numpy(dtype=np.float64)
        np.testing.assert_allclose(a, b, rtol=0.0, atol=1e-12, equal_nan=True)


def test_d_target_availability_and_right_censoring():
    """Group D: Right-boundary censoring excludes outcomes extending beyond cutoff; gaps excluded."""
    df = _make_synthetic_ohlcv(n=60, start_utc="2026-06-01T00:00:00Z")
    cutoff = "2026-06-03T00:00:00Z"  # 48h mark
    tdf = build_forward_volatility_4h_target(df, cutoff_end_exclusive_utc=cutoff)
    valid_comp = pd.to_datetime(tdf.loc[tdf["target_available"], "outcome_completion_utc"], utc=True)
    assert len(valid_comp) > 0
    assert (valid_comp <= pd.Timestamp(cutoff)).all()

    # Drop one candle to create a missing-bar gap and confirm adjacent origins are excluded
    gapped = df.drop(index=20).reset_index(drop=True)
    tdf_gap = build_forward_volatility_4h_target(gapped)
    assert bool(tdf_gap.loc[19, "target_available"]) is False


def test_e_f_single_bar_regime_context_and_batch_streaming_parity():
    """Groups E & F: Single-bar regime never collapses; insufficient context -> NOT_AVAILABLE; batch==streaming 100%."""
    df = _make_synthetic_ohlcv(n=220)
    feat = compute_causal_features(df)

    # 1. Insufficient context returns NOT_AVAILABLE_INSUFFICIENT_CONTEXT (never DELEVERAGING_STRESS)
    streamer_exp = StreamingRegimeClassifier(frozen_thresholds=None, min_context_bars=100)
    early_dec = streamer_exp.classify_observation(
        vol_24h_pct=float(feat.loc[30, "realized_vol_24h_ann_pct"]),
        mom_24h_pct=float(feat.loc[30, "momentum_24h_pct"]),
        feature_available=True,
    )
    assert early_dec.regime_label is None
    assert early_dec.regime_status == RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value

    # 2. Exact batch vs streaming parity under BOTH causal expanding and frozen calibrated thresholds
    batch_exp = classify_regimes_batch(feat, frozen_thresholds=None, min_context_bars=100)
    streamer_exp2 = StreamingRegimeClassifier(frozen_thresholds=None, min_context_bars=100)
    stream_labels = []
    for i in range(len(feat)):
        d = streamer_exp2.classify_observation(
            vol_24h_pct=None if pd.isna(feat.loc[i, "realized_vol_24h_ann_pct"]) else float(feat.loc[i, "realized_vol_24h_ann_pct"]),
            mom_24h_pct=None if pd.isna(feat.loc[i, "momentum_24h_pct"]) else float(feat.loc[i, "momentum_24h_pct"]),
            feature_available=bool(feat.loc[i, "feature_available"]),
        )
        stream_labels.append(d.regime_label)
    batch_labels = [None if pd.isna(x) else x for x in batch_exp["regime_label"].tolist()]
    assert stream_labels == batch_labels

    # 3. Frozen calibrated thresholds yield diverse regimes (no single-state collapse)
    th = calibrate_frozen_thresholds(feat)
    batch_frz = classify_regimes_batch(feat, frozen_thresholds=th)
    non_null = set(x for x in batch_frz["regime_label"].tolist() if x is not None)
    assert len(non_null) >= 2
    assert "DELEVERAGING_STRESS" not in non_null

    # 4. Constant-value and zero-volume edge cases do not crash
    const_df = df.iloc[:50].copy()
    const_df["open"] = 50000.0
    const_df["high"] = 50000.0
    const_df["low"] = 50000.0
    const_df["close"] = 50000.0
    const_df["volume"] = 0.0
    const_feat = compute_causal_features(const_df)
    assert bool(const_feat["feature_available"].iloc[-1]) is True


def test_g_h_i_training_contract_fail_closed_and_success():
    """Groups G, H & I: Missing target rejected, empty model rejected, valid Ridge model verified."""
    df = _make_synthetic_ohlcv(n=220)
    feat = compute_causal_features(df)
    cfg = TrainingConfig(training_dataset_identity="SYNTH_DEV", training_cutoff_utc="2026-07-01T00:00:00Z")

    # Missing target -> FAILED_MISSING_REQUIRED_TARGET
    res_missing = fit_volatility_4h_model(feat, None, cfg)
    assert res_missing.status == TrainingStatus.FAILED_MISSING_REQUIRED_TARGET
    assert res_missing.model is None

    # Empty model validation -> rejected
    ok_none, _ = validate_fitted_model(None)
    assert ok_none is False

    # Valid target -> SUCCESS with non-empty finite coefficients
    tdf = build_forward_volatility_4h_target(df, cutoff_end_exclusive_utc="2026-07-01T00:00:00Z")
    res_ok = fit_volatility_4h_model(feat, tdf, cfg)
    assert res_ok.status == TrainingStatus.SUCCESS
    assert res_ok.model is not None
    assert len(res_ok.model.coefficients) == len(FEATURE_COLUMNS)
    assert np.all(np.isfinite(res_ok.model.coefficients))
    assert np.isfinite(res_ok.model.intercept)


def test_j_k_l_m_n_o_p_q_persistence_subprocess_reload_parity_and_provenance(tmp_path: Path):
    """Groups J-Q: Atomic persistence, checksum/corruption/schema rejection, independent subprocess reload, batch/stream parity, provenance."""
    df = _make_synthetic_ohlcv(n=240)
    train_df = df.iloc[:190].copy()
    eval_df = df.iloc[160:].copy().reset_index(drop=True)  # includes 30h warmup overlap

    feat_tr = compute_causal_features(train_df)
    targ_tr = build_forward_volatility_4h_target(train_df, cutoff_end_exclusive_utc="2026-07-01T00:00:00Z")
    cfg = TrainingConfig(training_dataset_identity="SYNTH_DEV_SUBPROC", training_cutoff_utc="2026-07-01T00:00:00Z")
    tr_res = fit_volatility_4h_model(feat_tr, targ_tr, cfg)
    assert tr_res.status == TrainingStatus.SUCCESS and tr_res.model is not None

    # Save atomically
    art_path = save_model_artifact(tr_res.model, tmp_path / "model_art")
    loaded = load_model_artifact(art_path)
    assert loaded.artifact_checksum is not None
    assert loaded.model_identity == MODEL_IDENTITY

    # Corrupted checksum rejection (Group L)
    corrupt_path = tmp_path / "corrupt.json"
    env = json.loads(art_path.read_text(encoding="utf-8"))
    env["payload"]["parameters"]["intercept"] = 99999.0
    corrupt_path.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(ModelArtifactError, match="ARTIFACT_CHECKSUM_MISMATCH"):
        load_model_artifact(corrupt_path)

    # Feature schema mismatch rejection (Group M)
    bad_schema_path = tmp_path / "bad_schema.json"
    env2 = json.loads(art_path.read_text(encoding="utf-8"))
    env2["payload"]["feature_schema_version"] = "NG-FEAT-9.9.9"
    raw_p = json.dumps(env2["payload"], sort_keys=True, separators=(",", ":")).encode("utf-8")
    env2["artifact_checksum_sha256"] = hashlib.sha256(raw_p).hexdigest()
    bad_schema_path.write_text(json.dumps(env2), encoding="utf-8")
    with pytest.raises(ModelArtifactError, match="FEATURE_SCHEMA_VERSION_MISMATCH"):
        load_model_artifact(bad_schema_path)

    # Batch vs streaming forecast parity (Group O)
    eng = NextGenInferenceEngine(loaded)
    batch_outs = eng.predict_batch(eval_df)
    for idx in range(25, len(eval_df)):
        single_out = eng.predict(eval_df.iloc[: idx + 1])
        b_out = batch_outs[idx]
        assert single_out.available == b_out.available
        assert single_out.regime_label == b_out.regime_label
        assert single_out.is_live_prediction is False
        assert single_out.production_approved is False
        assert single_out.research_label == "RESEARCH_DEVELOPMENT_ONLY"
        if b_out.available:
            assert single_out.output_provenance == OutputProvenance.FITTED_RESEARCH_MODEL_OUTPUT.value
            assert abs(single_out.value - b_out.value) < 1e-10
        else:
            assert single_out.value is None
            assert single_out.output_provenance == OutputProvenance.NOT_AVAILABLE.value

    # Independent subprocess reload parity (Group N — mandatory gate)
    eval_csv = tmp_path / "eval_fixture.csv"
    eval_df.to_csv(eval_csv, index=False)
    sub_code = (
        "import json, pandas as pd; "
        "from pathlib import Path; "
        "from coin_behavior_engine.research.nextgen import load_model_artifact, NextGenInferenceEngine; "
        f"m = load_model_artifact(Path(r'{art_path}')); "
        f"df = pd.read_csv(r'{eval_csv}'); "
        "eng = NextGenInferenceEngine(m); "
        "outs = [o.to_dict() for o in eng.predict_batch(df)]; "
        "print(json.dumps({'checksum': m.artifact_checksum, 'identity': m.model_identity, 'values': [o['value'] for o in outs], 'regimes': [o['regime_label'] for o in outs]}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", sub_code],
        capture_output=True,
        text=True,
        check=True,
    )
    reloaded = json.loads(proc.stdout)
    assert reloaded["checksum"] == loaded.artifact_checksum
    assert reloaded["identity"] == MODEL_IDENTITY
    assert reloaded["regimes"] == [o.regime_label for o in batch_outs]
    for v_sub, o_orig in zip(reloaded["values"], batch_outs):
        if o_orig.value is None:
            assert v_sub is None
        else:
            assert abs(v_sub - o_orig.value) < 1e-10

    # Unavailable module provenance & zero silent fallback (Groups P & Q)
    for mod in ("TAIL_RISK", "JUMP_RISK", "DIRECTIONAL_PROBABILITY", "ECONOMIC_TRADING_SIGNAL"):
        u = unavailable_module_output(
            mod,
            "2026-06-10T00:00:00Z",
            "2026-06-10T01:00:00Z",
            FEATURE_SCHEMA_VERSION,
            get_feature_schema_checksum(),
        )
        assert u["value"] is None
        assert u["available"] is False
        assert u["output_provenance"] == OutputProvenance.NOT_AVAILABLE.value
        assert u["is_live_prediction"] is False


def test_bounded_30day_real_historical_development_integration(tmp_path: Path):
    """Section 20: Bounded 30-day real BTCUSDT historical development slice strictly < 2026-11-15T22:00:00Z."""
    pq_sep = REPO_ROOT / "data" / "binance_spot_multiyear" / "1h" / "BTCUSDT-1h-2026-09.parquet"
    pq_oct = REPO_ROOT / "data" / "binance_spot_multiyear" / "1h" / "BTCUSDT-1h-2026-10.parquet"
    assert pq_sep.exists() and pq_oct.exists()

    df_raw = pd.concat([pd.read_parquet(pq_sep).tail(120), pd.read_parquet(pq_oct)], ignore_index=True)
    df_raw = df_raw.sort_values("open_time").drop_duplicates("open_time").reset_index(drop=True)
    max_open = enforce_protected_data_boundary(df_raw, max_allowed_open_utc="2026-11-15T21:00:00Z", context="dev_30d")
    assert max_open <= pd.Timestamp("2026-10-31T23:00:00Z")

    # Chronological split: first 75% train, last 25% dev-eval (FUNCTIONAL_INTEGRATION_ONLY)
    split_idx = int(len(df_raw) * 0.75)
    train_raw = df_raw.iloc[:split_idx].copy()
    eval_raw = df_raw.iloc[split_idx - 30 :].copy().reset_index(drop=True)

    train_cutoff = (pd.to_datetime(train_raw["open_time"], unit="ms", utc=True).max() + pd.Timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    feat_tr = compute_causal_features(train_raw, max_allowed_open_utc="2026-11-15T21:00:00Z")
    targ_tr = build_forward_volatility_4h_target(
        train_raw, cutoff_end_exclusive_utc=train_cutoff, max_allowed_open_utc="2026-11-15T21:00:00Z"
    )
    cfg = TrainingConfig(
        training_dataset_identity="BTCUSDT_1H_2026_09_TO_2026_10_DEV_SLICE",
        training_cutoff_utc=train_cutoff,
    )
    res = fit_volatility_4h_model(feat_tr, targ_tr, cfg)
    assert res.status == TrainingStatus.SUCCESS and res.model is not None

    art_path = save_model_artifact(res.model, tmp_path / "dev_30d_model")
    loaded = load_model_artifact(art_path)
    eng = NextGenInferenceEngine(loaded)
    outs = eng.predict_batch(eval_raw)
    avail_outs = [o for o in outs if o.available]
    assert len(avail_outs) >= 150

    # Baseline interface alignment check
    feat_ev = compute_causal_features(eval_raw, max_allowed_open_utc="2026-11-15T21:00:00Z")
    base_df = compute_reference_baselines(feat_ev, targ_tr)
    assert int(base_df["baseline_available"].sum()) == len(avail_outs)


def test_r_s_canonical_freeze_and_sprint45_artifacts_preserved():
    """Groups R & S: CBE-0.7.0 remains 29/29 frozen and Sprint 45 protocol SHA-256 is untouched."""
    res = verify_sprint07_freeze(raise_on_error=False)
    assert res["verified"] is True
    assert res["canonical_hashes_verified"] == 29
    assert (
        res["legacy_manifest_sha256"]
        == "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
    )

    s45_proto = REPO_ROOT / "research_outputs" / "sprint45_prospective_protocol_lock" / "CBE_Sprint_45_Prospective_Protocol.json"
    assert s45_proto.exists()
    assert hashlib.sha256(s45_proto.read_bytes()).hexdigest() == (
        "4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723"
    )
