"""Sprint 50 — Multi-Horizon Volatility Research Engine (H12 and H24 Causal Models).

Strictly offline retrospective historical research using immutable BTCUSDT 1h data
<= 2026-11-15T21:00:00Z. Reuses NG-FEAT-1.0.0 and Sprint 46/47 nextgen architecture.
Preserves CBE-0.7.0 and CBE-NG-0.2.0-RESEARCH-CANDIDATE (4h) byte-for-byte.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    NextGenInferenceEngine,
    TrainingConfig,
    TrainingStatus,
    compute_causal_features,
    get_feature_schema_checksum,
    load_model_artifact,
    save_model_artifact,
)
from coin_behavior_engine.research.nextgen.inference import _predict_row_raw
from coin_behavior_engine.research.nextgen.targets import (
    SUPPORTED_HORIZONS,
    build_forward_volatility_target,
)
from coin_behavior_engine.research.nextgen.training import fit_volatility_model
from coin_behavior_engine.research.sprint40_temporal_replication import assign_causal_regimes
from coin_behavior_engine.research.sprint47_model_development import (
    MAX_DEV_BAR_OPEN_UTC,
    load_strict_development_1h_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint50_multi_horizon_volatility"
MODELS_DIR = OUT_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

EXISTING_4H_PATH = (
    REPO_ROOT
    / "research_outputs"
    / "sprint47_nextgen_model_development"
    / "selected_candidate_artifact"
    / "cbe_ng_model_artifact.json"
)
EXPECTED_4H_SHA = "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"

FOLDS = [
    ("FOLD_1_2024", "2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
    ("FOLD_2_2025", "2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    ("FOLD_3_H1_2026", "2026-01-01T00:00:00Z", "2026-07-01T00:00:00Z"),
]
FINAL_START_UTC = "2026-07-01T00:00:00Z"
FINAL_END_EXCL_UTC = "2026-11-15T22:00:00Z"

HAC_BANDWIDTH = {12: 24, 24: 48}
MODEL_IDENTITIES = {
    12: "CBE-NG-H12-0.1.0-RESEARCH",
    24: "CBE-NG-H24-0.1.0-RESEARCH",
}


def _norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _hac_one_sided(d: np.ndarray, lag: int) -> Dict[str, Any]:
    n = int(len(d))
    mean_d = float(np.mean(d))
    dm = d - mean_d
    gamma0 = float(np.dot(dm, dm) / n)
    lrv = gamma0
    for k in range(1, lag + 1):
        w = 1.0 - k / (lag + 1.0)
        gk = float(np.dot(dm[k:], dm[:-k]) / n)
        lrv += 2.0 * w * gk
    lrv = max(lrv, 1e-12)
    se = math.sqrt(lrv / n)
    z = mean_d / se
    p_one = float(_norm_sf(z))
    ci_lo = mean_d - 1.959964 * se
    ci_hi = mean_d + 1.959964 * se
    n_eff = float(n * (gamma0 / lrv)) if gamma0 > 0 else float(n)
    return {
        "n": n,
        "mean_paired_loss_diff": round(mean_d, 4),
        "hac_se": round(se, 4),
        "hac_z_stat": round(z, 4),
        "raw_p_one_sided": round(p_one, 6),
        "hac_95_ci": [round(ci_lo, 4), round(ci_hi, 4)],
        "hac_bandwidth_L": int(lag),
        "effective_sample_size_n_eff": round(n_eff, 2),
    }


def _circular_block_bootstrap(d: np.ndarray, block_len: int = 24, n_boot: int = 2000, seed: int = 42) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    n = len(d)
    n_blocks = int(math.ceil(n / block_len))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_len)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    idx = idx.reshape(n_boot, -1)[:, :n]
    means = np.mean(d[idx], axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {
        "mean": round(float(np.mean(d)), 4),
        "ci_95": [round(float(lo), 4), round(float(hi), 4)],
        "block_length_hours": int(block_len),
        "n_boot": int(n_boot),
        "seed": int(seed),
    }


def _metrics(y: np.ndarray, yhat: np.ndarray, ewma_rmse: float | None = None) -> Dict[str, Any]:
    err = yhat - y
    rmse = float(math.sqrt(np.mean(err**2)))
    mae = float(np.mean(np.abs(err)))
    mse_signed = float(np.mean(err))
    rel = round((1.0 - rmse / ewma_rmse) * 100.0, 4) if ewma_rmse else 0.0
    return {
        "n": int(len(y)),
        "rmse": round(rmse, 4),
        "mae": round(mae, 4),
        "mean_signed_error": round(mse_signed, 4),
        "forecast_std": round(float(np.std(yhat, ddof=1)), 4),
        "realized_std": round(float(np.std(y, ddof=1)), 4),
        "relative_rmse_improvement_vs_ewma_pct": rel,
    }


def _fit_har_rv(X_tr: np.ndarray, y_tr: np.ndarray) -> np.ndarray:
    Xd = np.column_stack([np.ones(len(X_tr)), X_tr])
    beta, _, _, _ = np.linalg.lstsq(Xd, y_tr, rcond=None)
    return beta


def _predict_har_rv(beta: np.ndarray, X_ev: np.ndarray) -> np.ndarray:
    Xd = np.column_stack([np.ones(len(X_ev)), X_ev])
    return np.maximum(0.0, Xd @ beta)


def _classify_comparison(
    holm_p: float,
    rel_imp_pct: float,
    d_bar: float,
    hac_ci: List[float],
    boot_ci: List[float],
) -> str:
    if d_bar < 0.0 and hac_ci[1] < 0.0:
        return "E_EVIDENCE_FAVORS_BENCHMARK"
    if d_bar <= 0.0:
        return "D_NO_DEMONSTRATED_INCREMENTAL_VALUE"
    hac_sig = holm_p < 0.05 and hac_ci[0] > 0.0
    boot_sig = boot_ci[0] > 0.0
    if hac_sig and not boot_sig:
        return "F_INCONCLUSIVE_ROBUSTNESS_DISAGREEMENT"
    if hac_sig and boot_sig:
        if rel_imp_pct >= 5.0:
            return "A_STATISTICALLY_SUPPORTED_PRACTICAL_SATISFIED"
        return "B_STATISTICALLY_SUPPORTED_BELOW_PRACTICAL_THRESHOLD"
    return "C_LOWER_POINT_RMSE_SUPERIORITY_NOT_ESTABLISHED"


def _verify_subprocess_reload(artifact_path: Path, horizon_hours: int, sample_x: List[float], expected_pred: float) -> Dict[str, Any]:
    code = (
        "import json, pathlib, numpy as np; "
        "from coin_behavior_engine.research.nextgen import load_model_artifact; "
        "from coin_behavior_engine.research.nextgen.inference import _predict_row_raw; "
        f"m = load_model_artifact(pathlib.Path(r'{artifact_path}'), expected_horizon_hours={horizon_hours}); "
        f"p = float(max(0.0, _predict_row_raw(m, np.array({sample_x}, dtype=np.float64)))); "
        "print(json.dumps({'identity': m.model_identity, 'horizon': m.forecast_horizon_hours, 'target': m.target_identity, 'pred': p, 'checksum': m.artifact_checksum}))"
    )
    out = subprocess.check_output([sys.executable, "-c", code], text=True).strip()
    parsed = json.loads(out)
    diff = abs(float(parsed["pred"]) - float(expected_pred))
    return {
        "subprocess_reload_passed": diff < 1e-12 and parsed["horizon"] == horizon_hours,
        "prediction_abs_diff": diff,
        "loaded_identity": parsed["identity"],
        "loaded_horizon_hours": parsed["horizon"],
        "loaded_target_identity": parsed["target"],
        "loaded_checksum": parsed["checksum"],
    }


def run_sprint50() -> Dict[str, Any]:
    # 0. Verify existing 4h artifact byte-for-byte before & after
    existing_4h_sha_before = load_model_artifact(EXISTING_4H_PATH, expected_horizon_hours=4).artifact_checksum
    assert existing_4h_sha_before == EXPECTED_4H_SHA

    raw_df, dataset_sha = load_strict_development_1h_dataset()
    feat_df = compute_causal_features(raw_df, max_allowed_open_utc=MAX_DEV_BAR_OPEN_UTC)
    s40 = assign_causal_regimes(raw_df)
    feat_df["s40_regime"] = s40["regime"].values
    feat_df["ewma_vol_pct"] = s40["ewma_vol_pct"].values

    lr = feat_df["log_return_1h"].astype(np.float64)
    ann = math.sqrt(24.0 * 365.0) * 100.0
    feat_df["har_vol_24h"] = feat_df["realized_vol_24h_ann_pct"]
    feat_df["har_vol_168h"] = lr.rolling(168, min_periods=168).std(ddof=1) * ann
    feat_df["har_vol_720h"] = lr.rolling(720, min_periods=720).std(ddof=1) * ann
    har_avail = (
        feat_df["feature_available"].to_numpy(dtype=bool)
        & np.isfinite(feat_df["har_vol_24h"].to_numpy(dtype=np.float64))
        & np.isfinite(feat_df["har_vol_168h"].to_numpy(dtype=np.float64))
        & np.isfinite(feat_df["har_vol_720h"].to_numpy(dtype=np.float64))
        & np.isfinite(feat_df["ewma_vol_pct"].to_numpy(dtype=np.float64))
    )
    dt_open = pd.to_datetime(feat_df["open_time"], unit="ms", utc=True)

    lineage: Dict[str, Any] = {
        "document_id": "CBE_SPRINT_50_DATA_LINEAGE_V1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset_identity": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
        "dataset_checksum_sha256": dataset_sha,
        "total_raw_bars": int(len(raw_df)),
        "first_bar_open_utc": dt_open.iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_real_research_bar_open_utc": dt_open.iloc[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "protected_boundary_enforced": True,
        "horizons": {},
    }

    csv_rows: List[Dict[str, Any]] = []
    raw_tests: Dict[str, Dict[str, Any]] = {}
    regime_and_cal: Dict[str, Any] = {"document_id": "CBE_SPRINT_50_REGIME_AND_CALIBRATION_V1", "horizons": {}}
    artifacts_manifest: Dict[str, Any] = {"document_id": "CBE_SPRINT_50_MODEL_ARTIFACTS_MANIFEST_V1", "models": {}}

    for h in (12, 24):
        target_col = SUPPORTED_HORIZONS[h]
        targ_df = build_forward_volatility_target(
            raw_df,
            horizon_hours=h,
            cutoff_end_exclusive_utc=FINAL_END_EXCL_UTC,
            max_allowed_open_utc=MAX_DEV_BAR_OPEN_UTC,
        )
        comp_ts = pd.to_datetime(targ_df["outcome_completion_utc"], utc=True, errors="coerce")
        common_base = har_avail & targ_df["target_available"].to_numpy(dtype=bool) & comp_ts.notna().to_numpy()

        X_all = feat_df[list(FEATURE_COLUMNS)].to_numpy(dtype=np.float64)
        X_har_all = feat_df[["har_vol_24h", "har_vol_168h", "har_vol_720h"]].to_numpy(dtype=np.float64)
        y_all = targ_df[target_col].to_numpy(dtype=np.float64)
        ewma_all = feat_df["ewma_vol_pct"].to_numpy(dtype=np.float64)
        b1_all = feat_df["realized_vol_24h_ann_pct"].to_numpy(dtype=np.float64)
        reg_all = feat_df["s40_regime"].to_numpy()

        # 1. Development folds (2024, 2025, H1 2026)
        fold_summary = {}
        for fold_id, v_start, v_end in FOLDS:
            vs, ve = pd.Timestamp(v_start), pd.Timestamp(v_end)
            tr_mask = common_base & (comp_ts <= vs).to_numpy()
            va_mask = common_base & (dt_open >= vs).to_numpy() & (dt_open < ve).to_numpy() & (comp_ts <= ve).to_numpy()
            purged_n = int(np.sum(common_base & (dt_open < vs).to_numpy() & (comp_ts > vs).to_numpy()))

            cfg = TrainingConfig(
                estimator_type="RIDGE_STANDARDIZED",
                ridge_alpha=100.0,
                model_identity=MODEL_IDENTITIES[h],
                model_status="HISTORICAL_RESEARCH_FOLD",
                training_dataset_identity="BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
                training_cutoff_utc=v_start,
                source_commit="3f94301a8d32bbf0e42540e488c71dd3050de3bf",
            )
            tr_res = fit_volatility_model(feat_df.loc[tr_mask].reset_index(drop=True), targ_df.loc[tr_mask].reset_index(drop=True), cfg, horizon_hours=h)
            assert tr_res.status == TrainingStatus.SUCCESS and tr_res.model is not None

            m_va = tr_res.model
            cand_va = np.array([max(0.0, _predict_row_raw(m_va, X_all[i])) for i in np.where(va_mask)[0]], dtype=np.float64)
            y_va = y_all[va_mask]
            ewma_va = ewma_all[va_mask]
            har_beta = _fit_har_rv(X_har_all[tr_mask], y_all[tr_mask])
            har_va = _predict_har_rv(har_beta, X_har_all[va_mask])

            ewma_r = float(math.sqrt(np.mean((ewma_va - y_va) ** 2)))
            cand_r = float(math.sqrt(np.mean((cand_va - y_va) ** 2)))
            har_r = float(math.sqrt(np.mean((har_va - y_va) ** 2)))
            fold_summary[fold_id] = {
                "train_n": int(np.sum(tr_mask)),
                "val_n": int(np.sum(va_mask)),
                "purged_boundary_origins": purged_n,
                "candidate_rmse": round(cand_r, 4),
                "ewma_rmse": round(ewma_r, 4),
                "har_rv_rmse": round(har_r, 4),
            }
            csv_rows.append({
                "horizon": f"H{h}",
                "split": fold_id,
                "model_id": MODEL_IDENTITIES[h],
                "n": int(np.sum(va_mask)),
                "rmse": round(cand_r, 4),
                "mae": round(float(np.mean(np.abs(cand_va - y_va))), 4),
                "mean_signed_error": round(float(np.mean(cand_va - y_va)), 4),
                "rel_rmse_vs_ewma_pct": round((1.0 - cand_r / ewma_r) * 100.0, 4),
            })

        # 2. Final Historical Assessment (train <= 2026-07-01T00:00Z, eval [2026-07-01..2026-11-15T22:00Z))
        fs, fe = pd.Timestamp(FINAL_START_UTC), pd.Timestamp(FINAL_END_EXCL_UTC)
        tr_final = common_base & (comp_ts <= fs).to_numpy()
        ev_final = common_base & (dt_open >= fs).to_numpy() & (dt_open < fe).to_numpy() & (comp_ts <= fe).to_numpy()
        purged_final = int(np.sum(common_base & (dt_open < fs).to_numpy() & (comp_ts > fs).to_numpy()))

        final_cfg = TrainingConfig(
            estimator_type="RIDGE_STANDARDIZED",
            ridge_alpha=100.0,
            model_identity=MODEL_IDENTITIES[h],
            model_status="RESEARCH_ONLY",
            training_dataset_identity="BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
            training_cutoff_utc=FINAL_START_UTC,
            source_commit="3f94301a8d32bbf0e42540e488c71dd3050de3bf",
        )
        final_res = fit_volatility_model(
            feat_df.loc[tr_final].reset_index(drop=True),
            targ_df.loc[tr_final].reset_index(drop=True),
            final_cfg,
            horizon_hours=h,
        )
        assert final_res.status == TrainingStatus.SUCCESS and final_res.model is not None
        art_path = MODELS_DIR / f"cbe_ng_h{h}_010_research.json"
        save_model_artifact(final_res.model, art_path)
        reloaded = load_model_artifact(art_path, expected_horizon_hours=h)

        # Predictions on common final assessment mask
        ev_idx = np.where(ev_final)[0]
        raw_cand_preds = np.array([_predict_row_raw(reloaded, X_all[i]) for i in ev_idx], dtype=np.float64)
        neg_raw_cnt = int(np.sum(raw_cand_preds < 0.0))
        cand_pred = np.maximum(0.0, raw_cand_preds)
        y_ev = y_all[ev_final]

        # Independent subprocess reload & batch/streaming parity check
        sub_check = _verify_subprocess_reload(art_path, h, [float(v) for v in X_all[ev_idx[0]]], float(cand_pred[0]))

        # Benchmarks (training-only fits)
        b0_pred = np.full(len(y_ev), float(np.mean(y_all[tr_final])), dtype=np.float64)
        b1_pred = b1_all[ev_final]
        b2_pred = ewma_all[ev_final]

        hv_tr = reg_all[tr_final] == "HIGH_VOLATILITY"
        hv_mean = float(np.mean(y_all[tr_final][hv_tr]))
        non_hv_mean = float(np.mean(y_all[tr_final][~hv_tr]))
        b3_pred = np.where(reg_all[ev_final] == "HIGH_VOLATILITY", hv_mean, non_hv_mean)

        har_beta_final = _fit_har_rv(X_har_all[tr_final], y_all[tr_final])
        b4_pred = _predict_har_rv(har_beta_final, X_har_all[ev_final])

        ewma_rmse_val = float(math.sqrt(np.mean((b2_pred - y_ev) ** 2)))
        har_rmse_val = float(math.sqrt(np.mean((b4_pred - y_ev) ** 2)))
        cand_rmse_val = float(math.sqrt(np.mean((cand_pred - y_ev) ** 2)))

        model_preds = {
            "B0_UNCOND_MEAN": b0_pred,
            "B1_TRAILING_24H": b1_pred,
            "B2_CAUSAL_EWMA": b2_pred,
            "B3_S40_BINARY_REGIME": b3_pred,
            "B4_HAR_RV": b4_pred,
            MODEL_IDENTITIES[h]: cand_pred,
        }
        for mid, pr in model_preds.items():
            met = _metrics(y_ev, pr, ewma_rmse=ewma_rmse_val)
            csv_rows.append({
                "horizon": f"H{h}",
                "split": "FINAL_HISTORICAL_ASSESSMENT",
                "model_id": mid,
                "n": met["n"],
                "rmse": met["rmse"],
                "mae": met["mae"],
                "mean_signed_error": met["mean_signed_error"],
                "rel_rmse_vs_ewma_pct": met["relative_rmse_improvement_vs_ewma_pct"],
            })

        # Paired loss tests vs EWMA and HAR-RV
        for bname, bpred, brmse in (("EWMA", b2_pred, ewma_rmse_val), ("HAR_RV", b4_pred, har_rmse_val)):
            tkey = f"H{h}_{bname}"
            d_vec = (y_ev - bpred) ** 2 - (y_ev - cand_pred) ** 2
            hac = _hac_one_sided(d_vec, lag=HAC_BANDWIDTH[h])
            boot = _circular_block_bootstrap(d_vec, block_len=max(24, h), n_boot=2000, seed=42)
            non_ov = d_vec[::h]
            raw_tests[tkey] = {
                "horizon": f"H{h}",
                "benchmark": bname,
                "candidate_rmse": round(cand_rmse_val, 4),
                "benchmark_rmse": round(brmse, 4),
                "relative_rmse_improvement_pct": round((1.0 - cand_rmse_val / brmse) * 100.0, 4),
                "candidate_mae": round(float(np.mean(np.abs(cand_pred - y_ev))), 4),
                "benchmark_mae": round(float(np.mean(np.abs(bpred - y_ev))), 4),
                "hac": hac,
                "circular_block_bootstrap": boot,
                "non_overlapping_stride": {
                    "stride_hours": h,
                    "start_offset": 0,
                    "n_stride": int(len(non_ov)),
                    "mean_paired_loss_diff": round(float(np.mean(non_ov)), 4),
                },
            }

        # Regime robustness (6 regimes)
        reg_ev = reg_all[ev_final]
        reg_dict = {}
        for rname in ("HIGH_VOLATILITY", "SIDEWAYS", "TRENDING_BULL", "TRENDING_BEAR", "UNCERTAIN", "POSSIBLE_REVERSAL"):
            rm = reg_ev == rname
            rn = int(np.sum(rm))
            if rn == 0:
                continue
            cr = float(math.sqrt(np.mean((cand_pred[rm] - y_ev[rm]) ** 2)))
            er = float(math.sqrt(np.mean((b2_pred[rm] - y_ev[rm]) ** 2)))
            hr = float(math.sqrt(np.mean((b4_pred[rm] - y_ev[rm]) ** 2)))
            reg_dict[rname] = {
                "n": rn,
                "candidate_rmse": round(cr, 4),
                "ewma_rmse": round(er, 4),
                "har_rv_rmse": round(hr, 4),
                "rel_improvement_vs_ewma_pct": round((1.0 - cr / er) * 100.0, 4),
                "rel_improvement_vs_har_rv_pct": round((1.0 - cr / hr) * 100.0, 4),
                "adequacy": "ADEQUATE" if rn >= 100 else "SMALL_SAMPLE_DESCRIPTIVE_ONLY",
            }

        # 5-quantile calibration + OLS calibration intercept & slope (y = a + b * yhat)
        order = np.argsort(cand_pred, kind="mergesort")
        chunks = np.array_split(order, 5)
        q_labels = ["Q1_LOWEST", "Q2", "Q3", "Q4", "Q5_HIGHEST"]
        q_table = []
        for ql, ch in zip(q_labels, chunks):
            q_table.append({
                "quantile": ql,
                "n": int(len(ch)),
                "mean_predicted_vol_pct": round(float(np.mean(cand_pred[ch])), 4),
                "mean_realized_vol_pct": round(float(np.mean(y_ev[ch])), 4),
                "mean_signed_error_pct": round(float(np.mean(cand_pred[ch] - y_ev[ch])), 4),
            })
        cal_X = np.column_stack([np.ones(len(cand_pred)), cand_pred])
        cal_beta, _, _, _ = np.linalg.lstsq(cal_X, y_ev, rcond=None)

        regime_and_cal["horizons"][f"H{h}"] = {
            "regime_robustness": reg_dict,
            "calibration": {
                "n": int(len(y_ev)),
                "mean_predicted_vol_pct": round(float(np.mean(cand_pred)), 4),
                "mean_realized_vol_pct": round(float(np.mean(y_ev)), 4),
                "mean_signed_error_pct": round(float(np.mean(cand_pred - y_ev)), 4),
                "forecast_std_pct": round(float(np.std(cand_pred, ddof=1)), 4),
                "realized_std_pct": round(float(np.std(y_ev, ddof=1)), 4),
                "ols_calibration_intercept": round(float(cal_beta[0]), 4),
                "ols_calibration_slope": round(float(cal_beta[1]), 4),
                "negative_raw_predictions": neg_raw_cnt,
                "five_quantile_calibration_table": q_table,
            },
        }

        lineage["horizons"][f"H{h}"] = {
            "target_identity": target_col,
            "development_folds": fold_summary,
            "final_training_sample_count": int(np.sum(tr_final)),
            "final_assessment_sample_count": int(np.sum(ev_final)),
            "final_purged_boundary_origins": purged_final,
            "max_training_feature_timestamp_utc": reloaded.max_training_feature_timestamp_utc,
            "max_training_outcome_timestamp_utc": reloaded.max_training_outcome_timestamp_utc,
            "b3_s40_train_means": {"hv_mean": round(hv_mean, 4), "non_hv_mean": round(non_hv_mean, 4)},
            "b4_har_rv_train_beta": [round(float(x), 6) for x in har_beta_final],
        }

        artifacts_manifest["models"][f"H{h}"] = {
            "model_identity": reloaded.model_identity,
            "forecast_horizon_hours": reloaded.forecast_horizon_hours,
            "target_identity": reloaded.target_identity,
            "feature_schema": FEATURE_SCHEMA_VERSION,
            "feature_schema_checksum": get_feature_schema_checksum(),
            "artifact_path": str(art_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "artifact_checksum_sha256": reloaded.artifact_checksum,
            "subprocess_reload": sub_check,
            "provenance": "RESEARCH_ONLY",
            "is_live_prediction": False,
            "production_approved": False,
        }

    # Apply Holm-Bonferroni correction across all 4 primary tests
    keys_sorted = sorted(raw_tests.keys(), key=lambda k: raw_tests[k]["hac"]["raw_p_one_sided"])
    m_tests = len(keys_sorted)
    running_max = 0.0
    for rank, k in enumerate(keys_sorted):
        adj = min(1.0, (m_tests - rank) * raw_tests[k]["hac"]["raw_p_one_sided"])
        running_max = max(running_max, adj)
        raw_tests[k]["holm_adjusted_p_one_sided"] = round(running_max, 6)
        raw_tests[k]["scientific_classification"] = _classify_comparison(
            holm_p=running_max,
            rel_imp_pct=raw_tests[k]["relative_rmse_improvement_pct"],
            d_bar=raw_tests[k]["hac"]["mean_paired_loss_diff"],
            hac_ci=raw_tests[k]["hac"]["hac_95_ci"],
            boot_ci=raw_tests[k]["circular_block_bootstrap"]["ci_95"],
        )

    # Verify existing 4h artifact still unchanged
    existing_4h_sha_after = load_model_artifact(EXISTING_4H_PATH, expected_horizon_hours=4).artifact_checksum
    assert existing_4h_sha_after == EXPECTED_4H_SHA

    stat_evidence = {
        "document_id": "CBE_SPRINT_50_STATISTICAL_EVIDENCE_V1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "multiplicity_method": "HOLM_BONFERRONI_4_PRIMARY_TESTS",
        "family_alpha": 0.05,
        "practical_threshold_rel_rmse_pct": 5.0,
        "existing_4h_candidate_checksum_unchanged": existing_4h_sha_after == EXPECTED_4H_SHA,
        "primary_comparisons": raw_tests,
    }

    # Write all artifacts
    (OUT_DIR / "CBE_Sprint_50_Data_Lineage.json").write_text(json.dumps(lineage, indent=2), encoding="utf-8")
    with open(OUT_DIR / "CBE_Sprint_50_Model_Comparison.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["horizon", "split", "model_id", "n", "rmse", "mae", "mean_signed_error", "rel_rmse_vs_ewma_pct"])
        w.writeheader()
        w.writerows(csv_rows)
    (OUT_DIR / "CBE_Sprint_50_Statistical_Evidence.json").write_text(json.dumps(stat_evidence, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_50_Regime_And_Calibration.json").write_text(json.dumps(regime_and_cal, indent=2), encoding="utf-8")
    (OUT_DIR / "CBE_Sprint_50_Model_Artifacts_Manifest.json").write_text(json.dumps(artifacts_manifest, indent=2), encoding="utf-8")

    return {"lineage": lineage, "statistical_evidence": stat_evidence, "artifacts_manifest": artifacts_manifest}


if __name__ == "__main__":
    out = run_sprint50()
    print(json.dumps(out["statistical_evidence"]["primary_comparisons"], indent=2))
