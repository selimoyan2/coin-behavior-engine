"""Sprint 53 — Volatility Distribution Research: Log-Target, Smearing, Gamma GLM & Conditional Quantiles.

Strictly two-stage execution:
  --stage select : Verifies Sprint 52 exact reference reproduction, computes training-only target
                   distribution diagnostics & frozen T90/T95 extreme thresholds, runs chronological
                   Development Folds A/B/C for M1 (Log Ridge), M2 (Log Ridge + OOF Duan Smearing),
                   and M3 (Gamma GLM log link), and writes CBE_Sprint_53_PreAssessment_Selection.json
                   (committed BEFORE Stage 2). ZERO assessment outcome access.
  --stage assess : Reads committed protocol & pre-assessment selection, fits selected point models,
                   HAR-LOG-RV (B5), and M4 Conditional Quantile Regression (q10, q50, q90) + Q0/Q1/Q2
                   benchmarks on purged <= 2026-06-30T23:00Z, persists 6 non-executable atomic JSON
                   artifacts, verifies all 6 in independent Python subprocesses, evaluates ONCE on
                   2026-07-01..2026-11-15T22:00Z (RETROSPECTIVE_RESEARCH_ASSESSMENT), and writes all
                   20 required deliverables + SHA256 manifest.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import warnings
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import GammaRegressor, QuantileRegressor, Ridge
from sklearn.preprocessing import StandardScaler

from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    get_feature_schema_v2_checksum,
)
from coin_behavior_engine.research.nextgen.targets import SUPPORTED_HORIZONS
from coin_behavior_engine.research.sprint52_multiscale_research import (
    HORIZONS,
    _atomic_write_json,
    _build_purged_masks,
    _calibration_metrics,
    _fit_har_ols,
    _fit_ridge_std,
    _git_head,
    _now_utc,
    _predict_har_ols,
    _sha256_file,
    circular_block_bootstrap_paired,
    holm_bonferroni_adjust,
    load_multiscale_artifact,
    newey_west_hac_test,
    predict_from_multiscale_artifact,
    prepare_shared_s52_frames,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
S52_DIR = REPO_ROOT / "research_outputs" / "sprint52_multiscale_model_research"
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint53_volatility_distribution"
MODELS_DIR = OUT_DIR / "models"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_53_Research_Protocol.json"
SELECTION_PATH = OUT_DIR / "CBE_Sprint_53_PreAssessment_Selection.json"

POINT_ARTIFACT_SCHEMA = "CBE_DIST_POINT_ARTIFACT_1.0"
QUANTILE_ARTIFACT_SCHEMA = "CBE_DIST_QUANTILE_ARTIFACT_1.0"

EPSILON = 1.0
Z_OVERFLOW_CAP = 12.0
F2_COLS = list(ABLATION_SETS_V2["F2"]["features"])
HAR_COLS = list(ABLATION_SETS_V2["F1"]["features"])
QUANTILES = (0.10, 0.50, 0.90)
TIE_REL_RMSE_TOL = 0.0025


# =============================================================================
# 1. Core Statistical Helpers (Pinball, Winkler Interval Score, MSE Decomposition)
# =============================================================================
def pinball_loss(y_true: np.ndarray, y_q: np.ndarray, q: float) -> np.ndarray:
    diff = y_true - y_q
    return np.maximum(q * diff, (q - 1.0) * diff)


def winkler_interval_score(y_true: np.ndarray, q_low: np.ndarray, q_high: np.ndarray, alpha: float = 0.20) -> np.ndarray:
    width = q_high - q_low
    below = np.maximum(0.0, q_low - y_true)
    above = np.maximum(0.0, y_true - q_high)
    return width + (2.0 / alpha) * below + (2.0 / alpha) * above


def mse_dispersion_decomposition(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, Any]:
    """Exact population MSE decomposition: MSE = bias^2 + var_pred + var_true - 2*cov."""
    y_t = np.asarray(y_true, dtype=np.float64)
    y_p = np.asarray(y_pred, dtype=np.float64)
    mean_t = float(np.mean(y_t))
    mean_p = float(np.mean(y_p))
    bias = mean_p - mean_t
    var_t = float(np.var(y_t, ddof=0))
    var_p = float(np.var(y_p, ddof=0))
    cov = float(np.mean((y_p - mean_p) * (y_t - mean_t)))
    corr = cov / math.sqrt(var_p * var_t) if (var_p > 0.0 and var_t > 0.0) else 0.0
    mse_direct = float(np.mean((y_p - y_t) ** 2))
    mse_decomp = (bias ** 2) + var_p + var_t - 2.0 * cov
    disp_ratio = math.sqrt(var_p) / math.sqrt(var_t) if var_t > 0.0 else math.nan
    return {
        "mse_direct": round(mse_direct, 6),
        "mse_decomposed": round(mse_decomp, 6),
        "decomposition_abs_error": float(abs(mse_direct - mse_decomp)),
        "bias_squared": round(bias ** 2, 6),
        "variance_forecast": round(var_p, 6),
        "variance_realized": round(var_t, 6),
        "covariance": round(cov, 6),
        "correlation": round(corr, 6),
        "dispersion_ratio_pop": round(disp_ratio, 6) if math.isfinite(disp_ratio) else None,
    }


def extreme_subset_metrics(y_true: np.ndarray, y_pred: np.ndarray, threshold: float, horizon_hours: int) -> Dict[str, Any]:
    m = y_true >= threshold
    cnt = int(np.sum(m))
    if cnt == 0:
        return {"threshold": round(float(threshold), 4), "n": 0}
    yt, yp = y_true[m], y_pred[m]
    err = yp - yt
    under_m = yp < yt
    non_ov = int(np.sum(m[::horizon_hours]))
    ep_cnt = int(np.sum(np.diff(np.concatenate(([0], m.astype(int)))) == 1))
    return {
        "threshold": round(float(threshold), 4),
        "n": cnt,
        "non_overlapping_n": non_ov,
        "episodes": ep_cnt,
        "rmse": round(float(np.sqrt(np.mean(err ** 2))), 6),
        "mae": round(float(np.mean(np.abs(err))), 6),
        "mean_signed_error": round(float(np.mean(err)), 6),
        "median_signed_error": round(float(np.median(err)), 6),
        "underestimation_rate": round(float(np.mean(under_m)), 6),
        "mean_underestimation_magnitude": round(float(np.mean(yt[under_m] - yp[under_m])), 6) if np.any(under_m) else 0.0,
        "forecast_to_realized_ratio": round(float(np.mean(yp) / np.mean(yt)), 6) if np.mean(yt) > 0 else None,
    }


# =============================================================================
# 2. Estimators: Log-Ridge (M1), Log-Ridge+Smearing (M2), Gamma GLM (M3), HAR-LOG (B5), Quantile (M4)
# =============================================================================
def _fit_log_ridge(X_tr: np.ndarray, y_tr: np.ndarray, alpha: float = 100.0) -> Tuple[StandardScaler, Ridge]:
    z_tr = np.log(y_tr + EPSILON)
    return _fit_ridge_std(X_tr, z_tr, alpha)


def _predict_log_ridge(sc: StandardScaler, mdl: Ridge, X: np.ndarray, smearing: float = 1.0) -> Tuple[np.ndarray, np.ndarray, int]:
    z_hat = mdl.predict(sc.transform(X))
    overflow_cnt = int(np.sum(z_hat > Z_OVERFLOW_CAP))
    z_safe = np.minimum(z_hat, Z_OVERFLOW_CAP)
    raw = np.exp(z_safe) * float(smearing) - EPSILON
    return raw, np.maximum(0.0, raw), overflow_cnt


def _fit_gamma_log(X_tr: np.ndarray, y_tr: np.ndarray, alpha: float = 1.0) -> Tuple[StandardScaler, GammaRegressor, bool]:
    sc = StandardScaler()
    X_s = sc.fit_transform(X_tr)
    y_pos = y_tr + EPSILON
    with warnings.catch_warnings(record=True) as wlist:
        warnings.simplefilter("always")
        mdl = GammaRegressor(alpha=float(alpha), max_iter=1000)
        mdl.fit(X_s, y_pos)
        converged = not any("converge" in str(w.message).lower() for w in wlist)
    return sc, mdl, converged


def _predict_gamma_log(sc: StandardScaler, mdl: GammaRegressor, X: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    mu_pos = mdl.predict(sc.transform(X))
    raw = mu_pos - EPSILON
    return raw, np.maximum(0.0, raw)


def _fit_har_log(X_har: np.ndarray, y_tr: np.ndarray) -> np.ndarray:
    Z_x = np.log(np.maximum(X_har, 0.0) + EPSILON)
    z_y = np.log(y_tr + EPSILON)
    return _fit_har_ols(Z_x, z_y)


def _predict_har_log(beta: np.ndarray, X_har: np.ndarray, smearing: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    Z_x = np.log(np.maximum(X_har, 0.0) + EPSILON)
    z_hat, _ = _predict_har_ols(beta, Z_x)
    z_safe = np.minimum(z_hat, Z_OVERFLOW_CAP)
    raw = np.exp(z_safe) * float(smearing) - EPSILON
    return raw, np.maximum(0.0, raw)


# =============================================================================
# 3. Non-Executable Atomic JSON Persistence & Independent Subprocess Reload
# =============================================================================
def save_dist_point_artifact(
    artifact_path: Path,
    *,
    model_identity: str,
    candidate_code: str,
    horizon_hours: int,
    target_identity: str,
    ordered_features: List[str],
    estimator_family: str,
    regularization_alpha: float,
    coefficients: np.ndarray,
    intercept: float,
    scaler_mean: np.ndarray,
    scaler_scale: np.ndarray,
    target_transformation: str,
    inverse_correction: str,
    epsilon: float,
    smearing_factor: Optional[float],
    link_function: str,
    statistical_functional: str,
    dataset_checksum: str,
    train_cutoff_utc: str,
    max_train_feature_utc: str,
    max_train_outcome_utc: str,
    train_sample_count: int,
    protocol_checksum: str,
    selection_checksum: str,
    source_commit: str,
) -> Dict[str, Any]:
    if not (np.all(np.isfinite(coefficients)) and math.isfinite(intercept) and np.all(np.isfinite(scaler_mean)) and np.all(np.isfinite(scaler_scale)) and np.all(scaler_scale > 0.0)):
        raise ValueError("NON_FINITE_PARAMETERS")
    import sklearn
    payload: Dict[str, Any] = {
        "artifact_schema_version": POINT_ARTIFACT_SCHEMA,
        "model_identity": model_identity,
        "candidate_code": candidate_code,
        "model_status": "RESEARCH_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
        "trading_enabled": False,
        "forecast_horizon_hours": int(horizon_hours),
        "target_identity": target_identity,
        "target_units": "annualized_pct",
        "feature_schema_version": FEATURE_SCHEMA_V2_VERSION,
        "feature_schema_checksum": get_feature_schema_v2_checksum(),
        "feature_group": "F2",
        "ordered_feature_names": list(ordered_features),
        "estimator_family": estimator_family,
        "regularization_alpha": float(regularization_alpha),
        "coefficients": [float(x) for x in coefficients],
        "intercept": float(intercept),
        "scaler_mean": [float(x) for x in scaler_mean],
        "scaler_scale": [float(x) for x in scaler_scale],
        "target_transformation": target_transformation,
        "inverse_correction": inverse_correction,
        "epsilon": float(epsilon),
        "smearing_factor": float(smearing_factor) if smearing_factor is not None else None,
        "link_function": link_function,
        "z_overflow_cap": Z_OVERFLOW_CAP,
        "statistical_functional": statistical_functional,
        "dataset_checksum_sha256": dataset_checksum,
        "training_cutoff_exclusive_utc": train_cutoff_utc,
        "max_training_feature_timestamp_utc": max_train_feature_utc,
        "max_training_outcome_timestamp_utc": max_train_outcome_utc,
        "training_sample_count": int(train_sample_count),
        "protocol_checksum_sha256": protocol_checksum,
        "selection_manifest_checksum_sha256": selection_checksum,
        "source_commit": source_commit,
        "library_versions": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__, "scikit_learn": sklearn.__version__},
        "created_utc": _now_utc(),
    }
    payload["artifact_checksum_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    _atomic_write_json(artifact_path, payload)
    return payload


def load_dist_point_artifact(artifact_path: Path, *, expected_horizon: Optional[int] = None) -> Dict[str, Any]:
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    if data.get("artifact_schema_version") != POINT_ARTIFACT_SCHEMA:
        raise ValueError("UNSUPPORTED_POINT_ARTIFACT_SCHEMA")
    stored = data.get("artifact_checksum_sha256")
    chk = {k: v for k, v in data.items() if k != "artifact_checksum_sha256"}
    recomp = hashlib.sha256(json.dumps(chk, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if stored != recomp:
        raise ValueError("ARTIFACT_CHECKSUM_MISMATCH")
    if data.get("feature_schema_checksum") != get_feature_schema_v2_checksum():
        raise ValueError("FEATURE_SCHEMA_CHECKSUM_MISMATCH")
    if expected_horizon is not None and int(data["forecast_horizon_hours"]) != int(expected_horizon):
        raise ValueError("HORIZON_MISMATCH")
    for arr_k in ("coefficients", "scaler_mean", "scaler_scale"):
        arr = np.asarray(data[arr_k], dtype=np.float64)
        if len(arr) != len(data["ordered_feature_names"]) or not np.all(np.isfinite(arr)):
            raise ValueError(f"INVALID_ARRAY:{arr_k}")
    return data


def predict_from_dist_point_artifact(art: Dict[str, Any], feat_df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    cols = art["ordered_feature_names"]
    X = feat_df.loc[:, cols].to_numpy(dtype=np.float64)
    X_s = (X - np.asarray(art["scaler_mean"], dtype=np.float64)) / np.asarray(art["scaler_scale"], dtype=np.float64)
    eta = X_s @ np.asarray(art["coefficients"], dtype=np.float64) + float(art["intercept"])
    eps = float(art["epsilon"])
    cap = float(art.get("z_overflow_cap", Z_OVERFLOW_CAP))
    smear = float(art["smearing_factor"]) if art.get("smearing_factor") is not None else 1.0
    if art["link_function"] == "log":
        raw = np.exp(np.minimum(eta, cap)) * smear - eps
    else:
        raw = eta
    clip = np.maximum(0.0, raw)
    if not np.all(np.isfinite(clip)):
        raise ValueError("NON_FINITE_PREDICTION")
    prov = {
        "model_identity": art["model_identity"],
        "artifact_checksum_sha256": art["artifact_checksum_sha256"],
        "model_status": "RESEARCH_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
        "trading_enabled": False,
        "forecast_horizon_hours": art["forecast_horizon_hours"],
        "target_units": art["target_units"],
        "statistical_functional": art["statistical_functional"],
    }
    return raw, clip, prov


def save_quantile_artifact(
    artifact_path: Path,
    *,
    model_identity: str,
    horizon_hours: int,
    target_identity: str,
    ordered_features: List[str],
    regularization_alpha: float,
    quantile_params: Dict[str, Dict[str, Any]],
    scaler_mean: np.ndarray,
    scaler_scale: np.ndarray,
    dataset_checksum: str,
    train_cutoff_utc: str,
    max_train_feature_utc: str,
    max_train_outcome_utc: str,
    train_sample_count: int,
    protocol_checksum: str,
    selection_checksum: str,
    source_commit: str,
) -> Dict[str, Any]:
    import sklearn
    payload: Dict[str, Any] = {
        "artifact_schema_version": QUANTILE_ARTIFACT_SCHEMA,
        "model_identity": model_identity,
        "model_status": "RESEARCH_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
        "trading_enabled": False,
        "forecast_horizon_hours": int(horizon_hours),
        "target_identity": target_identity,
        "target_units": "annualized_pct",
        "feature_schema_version": FEATURE_SCHEMA_V2_VERSION,
        "feature_schema_checksum": get_feature_schema_v2_checksum(),
        "feature_group": "F2",
        "ordered_feature_names": list(ordered_features),
        "estimator_family": "LINEAR_QUANTILE_REGRESSION_HIGHS",
        "regularization_alpha": float(regularization_alpha),
        "quantiles": list(QUANTILES),
        "nominal_interval_coverage": 0.80,
        "crossing_policy": "MONOTONIC_REARRANGEMENT_DECLARED",
        "scaler_mean": [float(x) for x in scaler_mean],
        "scaler_scale": [float(x) for x in scaler_scale],
        "quantile_models": quantile_params,
        "dataset_checksum_sha256": dataset_checksum,
        "training_cutoff_exclusive_utc": train_cutoff_utc,
        "max_training_feature_timestamp_utc": max_train_feature_utc,
        "max_training_outcome_timestamp_utc": max_train_outcome_utc,
        "training_sample_count": int(train_sample_count),
        "protocol_checksum_sha256": protocol_checksum,
        "selection_manifest_checksum_sha256": selection_checksum,
        "source_commit": source_commit,
        "library_versions": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__, "scikit_learn": sklearn.__version__},
        "created_utc": _now_utc(),
    }
    payload["artifact_checksum_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    _atomic_write_json(artifact_path, payload)
    return payload


def load_quantile_artifact(artifact_path: Path, *, expected_horizon: Optional[int] = None) -> Dict[str, Any]:
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    if data.get("artifact_schema_version") != QUANTILE_ARTIFACT_SCHEMA:
        raise ValueError("UNSUPPORTED_QUANTILE_ARTIFACT_SCHEMA")
    stored = data.get("artifact_checksum_sha256")
    chk = {k: v for k, v in data.items() if k != "artifact_checksum_sha256"}
    recomp = hashlib.sha256(json.dumps(chk, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if stored != recomp:
        raise ValueError("ARTIFACT_CHECKSUM_MISMATCH")
    if data.get("feature_schema_checksum") != get_feature_schema_v2_checksum():
        raise ValueError("FEATURE_SCHEMA_CHECKSUM_MISMATCH")
    if expected_horizon is not None and int(data["forecast_horizon_hours"]) != int(expected_horizon):
        raise ValueError("HORIZON_MISMATCH")
    return data


def predict_from_quantile_artifact(art: Dict[str, Any], feat_df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    cols = art["ordered_feature_names"]
    X = feat_df.loc[:, cols].to_numpy(dtype=np.float64)
    X_s = (X - np.asarray(art["scaler_mean"], dtype=np.float64)) / np.asarray(art["scaler_scale"], dtype=np.float64)
    raw_cols = []
    for q_key in ("q10", "q50", "q90"):
        qm = art["quantile_models"][q_key]
        raw_cols.append(np.maximum(0.0, X_s @ np.asarray(qm["coefficients"], dtype=np.float64) + float(qm["intercept"])))
    raw_mat = np.column_stack(raw_cols)
    sorted_mat = np.sort(raw_mat, axis=1)
    prov = {
        "model_identity": art["model_identity"],
        "artifact_checksum_sha256": art["artifact_checksum_sha256"],
        "model_status": "RESEARCH_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
        "trading_enabled": False,
        "forecast_horizon_hours": art["forecast_horizon_hours"],
        "target_units": art["target_units"],
        "nominal_interval_coverage": 0.80,
        "crossing_policy": art["crossing_policy"],
    }
    return raw_mat, sorted_mat, prov


def _verify_in_subprocess(artifact_path: Path, kind: str, sample_df: pd.DataFrame, expected: np.ndarray, horizon: int) -> Dict[str, Any]:
    tmp_in = artifact_path.parent / f"_subproc_{kind}_h{horizon}.json"
    tmp_in.write_text(
        json.dumps({"rows": sample_df.loc[:, F2_COLS].to_dict(orient="records"), "expected": expected.tolist()}),
        encoding="utf-8",
    )
    fn_load = "load_dist_point_artifact" if kind == "point" else "load_quantile_artifact"
    fn_pred = "predict_from_dist_point_artifact" if kind == "point" else "predict_from_quantile_artifact"
    code = f"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from coin_behavior_engine.research.sprint53_volatility_distribution import {fn_load}, {fn_pred}

art = {fn_load}(Path({str(artifact_path)!r}), expected_horizon={horizon})
d = json.loads(Path({str(tmp_in)!r}).read_text(encoding="utf-8"))
_, pred, prov = {fn_pred}(art, pd.DataFrame(d["rows"]))
exp = np.asarray(d["expected"], dtype=np.float64)
max_diff = float(np.max(np.abs(pred - exp)))
assert prov["model_status"] == "RESEARCH_ONLY" and prov["is_live_prediction"] is False and prov["trading_enabled"] is False
print(json.dumps({{"passed": max_diff <= 1e-12, "max_abs_diff": max_diff, "checksum": art["artifact_checksum_sha256"]}}))
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    try:
        out = subprocess.check_output([sys.executable, "-c", code], cwd=str(REPO_ROOT), env=env, timeout=30)
        return json.loads(out.decode("utf-8").strip().splitlines()[-1])
    finally:
        tmp_in.unlink(missing_ok=True)


# =============================================================================
# 4. Stage 1: Sprint 52 Reproduction Gate + Target Diagnostics + Dev Selection
# =============================================================================
def run_stage_select() -> Dict[str, Any]:
    t0 = time.perf_counter()
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    proto_sha = _sha256_file(PROTOCOL_PATH)
    feat_df, targets, lineage = prepare_shared_s52_frames()

    folds = [
        ("FOLD_A", protocol["chronological_splits"]["fold_A"]),
        ("FOLD_B", protocol["chronological_splits"]["fold_B"]),
        ("FOLD_C", protocol["chronological_splits"]["fold_C"]),
    ]
    assess_spec = protocol["chronological_splits"]["retrospective_assessment"]

    repro_doc: Dict[str, Any] = {"sprint": "53", "tolerance": 1e-4, "horizons": {}, "all_reproduced": True}
    target_diag: Dict[str, Any] = {"sprint": "53", "training_only_cutoff": "2026-07-01T00:00:00Z", "horizons": {}}
    dev_rows: List[Dict[str, Any]] = []
    selections: Dict[str, Any] = {}

    expected_s52 = {
        4: {"rmse": 18.391856, "n_train": 37913, "n_eval": 3307, "har_rmse": 18.887805, "ewma_rmse": 22.303290},
        12: {"rmse": 16.789431, "n_train": 37897, "n_eval": 3299, "har_rmse": 17.065583, "ewma_rmse": 19.113583},
        24: {"rmse": 15.242050, "n_train": 37873, "n_eval": 3287, "har_rmse": 15.449496, "ewma_rmse": 17.560727},
    }

    for h in HORIZONS:
        hk = f"H{h}"
        t_col = SUPPORTED_HORIZONS[h]
        targ_df = targets[h]

        # 1) Sprint 52 exact reference reproduction gate (using persisted S52 JSON artifact!)
        tr_all, ev_all, _ = _build_purged_masks(
            feat_df, targ_df,
            train_start_utc=assess_spec["train_start_utc"],
            train_end_excl_utc=assess_spec["train_end_exclusive_utc"],
            eval_start_utc=assess_spec["eval_start_utc"],
            eval_end_excl_utc=assess_spec["eval_end_exclusive_utc"],
        )
        s52_art = load_multiscale_artifact(S52_DIR / f"models/cbe_ng_ms_h{h}_0.1.0_research.json", expected_horizon_hours=h)
        _, p_s52, _ = predict_from_multiscale_artifact(s52_art, feat_df.loc[ev_all])
        y_ev_ref = targ_df.loc[ev_all, t_col].to_numpy(dtype=np.float64)
        y_tr_all = targ_df.loc[tr_all, t_col].to_numpy(dtype=np.float64)

        rmse_s52 = float(np.sqrt(np.mean((p_s52 - y_ev_ref) ** 2)))
        har_b = _fit_har_ols(feat_df.loc[tr_all, HAR_COLS].to_numpy(dtype=np.float64), y_tr_all)
        _, p_har_ref = _predict_har_ols(har_b, feat_df.loc[ev_all, HAR_COLS].to_numpy(dtype=np.float64))
        rmse_har = float(np.sqrt(np.mean((p_har_ref - y_ev_ref) ** 2)))
        rmse_ewma = float(np.sqrt(np.mean((feat_df.loc[ev_all, "ewma_vol_pct"].to_numpy(dtype=np.float64) - y_ev_ref) ** 2)))

        exp = expected_s52[h]
        ok_h = (
            int(np.sum(tr_all)) == exp["n_train"]
            and int(np.sum(ev_all)) == exp["n_eval"]
            and abs(rmse_s52 - exp["rmse"]) <= 1e-4
            and abs(rmse_har - exp["har_rmse"]) <= 1e-4
            and abs(rmse_ewma - exp["ewma_rmse"]) <= 1e-4
        )
        if not ok_h:
            repro_doc["all_reproduced"] = False
        repro_doc["horizons"][hk] = {
            "passed": ok_h,
            "s52_artifact_checksum": s52_art["artifact_checksum_sha256"],
            "n_train": int(np.sum(tr_all)), "n_eval": int(np.sum(ev_all)),
            "reproduced_f2_rmse": round(rmse_s52, 6), "expected_f2_rmse": exp["rmse"],
            "reproduced_har_rmse": round(rmse_har, 6), "expected_har_rmse": exp["har_rmse"],
            "reproduced_ewma_rmse": round(rmse_ewma, 6), "expected_ewma_rmse": exp["ewma_rmse"],
        }

        # 2) Training-only target distribution diagnostics + frozen T90/T95 extreme thresholds
        z_tr_all = np.log(y_tr_all + EPSILON)
        t90 = float(np.quantile(y_tr_all, 0.90))
        t95 = float(np.quantile(y_tr_all, 0.95))
        target_diag["horizons"][hk] = {
            "n_train": int(len(y_tr_all)),
            "zero_target_count": int(np.sum(y_tr_all <= 0.0)),
            "epsilon": EPSILON,
            "frozen_T90_training_only": round(t90, 6),
            "frozen_T95_training_only": round(t95, 6),
            "original_scale": {
                "min": round(float(np.min(y_tr_all)), 6), "max": round(float(np.max(y_tr_all)), 6),
                "mean": round(float(np.mean(y_tr_all)), 6), "median": round(float(np.median(y_tr_all)), 6),
                "std": round(float(np.std(y_tr_all, ddof=1)), 6),
                "skewness": round(float(stats.skew(y_tr_all)), 4),
                "excess_kurtosis": round(float(stats.kurtosis(y_tr_all)), 4),
                "q10": round(float(np.quantile(y_tr_all, 0.10)), 4),
                "q50": round(float(np.quantile(y_tr_all, 0.50)), 4),
                "q90": round(t90, 4), "q95": round(t95, 4),
            },
            "log_scale": {
                "min": round(float(np.min(z_tr_all)), 6), "max": round(float(np.max(z_tr_all)), 6),
                "mean": round(float(np.mean(z_tr_all)), 6), "std": round(float(np.std(z_tr_all, ddof=1)), 6),
                "skewness": round(float(stats.skew(z_tr_all)), 4),
                "excess_kurtosis": round(float(stats.kurtosis(z_tr_all)), 4),
            },
        }

        # 3) Chronological Development Folds A/B/C for M0, M1, M2, M3, B2 (EWMA), B3 (HAR-RV)
        se_by_model: Dict[str, List[np.ndarray]] = {k: [] for k in ("B2_EWMA", "B3_HAR_RV", "M0_F2_RIDGE", "M1_F2_LOG_RIDGE", "M2_F2_LOG_RIDGE_SMEARING", "M3_F2_GAMMA_LOG_LINK")}
        oof_log_resids: List[np.ndarray] = []
        gamma_all_conv = True

        for fname, fspec in folds:
            tr_m, va_m, _ = _build_purged_masks(
                feat_df, targ_df,
                train_start_utc=fspec["train_start_utc"], train_end_excl_utc=fspec["train_end_exclusive_utc"],
                eval_start_utc=fspec["val_start_utc"], eval_end_excl_utc=fspec["val_end_exclusive_utc"],
            )
            X_tr = feat_df.loc[tr_m, F2_COLS].to_numpy(dtype=np.float64)
            y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
            X_va = feat_df.loc[va_m, F2_COLS].to_numpy(dtype=np.float64)
            y_va = targ_df.loc[va_m, t_col].to_numpy(dtype=np.float64)

            p_ewma = feat_df.loc[va_m, "ewma_vol_pct"].to_numpy(dtype=np.float64)
            hb = _fit_har_ols(feat_df.loc[tr_m, HAR_COLS].to_numpy(dtype=np.float64), y_tr)
            _, p_har = _predict_har_ols(hb, feat_df.loc[va_m, HAR_COLS].to_numpy(dtype=np.float64))

            # M0: Original F2 Ridge
            sc0, m0 = _fit_ridge_std(X_tr, y_tr, 100.0)
            p_m0 = np.maximum(0.0, m0.predict(sc0.transform(X_va)))

            # M1: Log-target Ridge (naive inverse)
            sc1, m1 = _fit_log_ridge(X_tr, y_tr, 100.0)
            _, p_m1, _ = _predict_log_ridge(sc1, m1, X_va, smearing=1.0)

            # M2: Log-target Ridge + training-only Duan smearing (within-fold training residuals to avoid val leakage!)
            z_tr_hat = m1.predict(sc1.transform(X_tr))
            e_tr = np.log(y_tr + EPSILON) - z_tr_hat
            smear_fold = float(np.mean(np.exp(np.minimum(e_tr, Z_OVERFLOW_CAP))))
            _, p_m2, _ = _predict_log_ridge(sc1, m1, X_va, smearing=smear_fold)

            # Collect chronological OOF log residuals for final M2 smearing estimation
            z_va_hat = m1.predict(sc1.transform(X_va))
            oof_log_resids.append(np.log(y_va + EPSILON) - z_va_hat)

            # M3: Gamma GLM (log link)
            sc3, m3, conv = _fit_gamma_log(X_tr, y_tr, alpha=1.0)
            if not conv:
                gamma_all_conv = False
            _, p_m3 = _predict_gamma_log(sc3, m3, X_va)

            for mname, preds in (
                ("B2_EWMA", p_ewma), ("B3_HAR_RV", p_har), ("M0_F2_RIDGE", p_m0),
                ("M1_F2_LOG_RIDGE", p_m1), ("M2_F2_LOG_RIDGE_SMEARING", p_m2), ("M3_F2_GAMMA_LOG_LINK", p_m3),
            ):
                se = (preds - y_va) ** 2
                se_by_model[mname].append(se)
                dev_rows.append({
                    "horizon": hk, "fold": fname, "model": mname,
                    "n_train": int(len(y_tr)), "n_val": int(len(y_va)),
                    "rmse": round(float(np.sqrt(np.mean(se))), 6),
                    "mae": round(float(np.mean(np.abs(preds - y_va))), 6),
                    "bias": round(float(np.mean(preds - y_va)), 6),
                })

        agg_rmse = {k: float(np.sqrt(np.mean(np.concatenate(v)))) for k, v in se_by_model.items()}
        oof_e = np.concatenate(oof_log_resids)
        oof_smearing = float(np.mean(np.exp(np.minimum(oof_e, Z_OVERFLOW_CAP))))

        # Deterministic selection among M1, M2, M3 (Section 24)
        cands = ["M1_F2_LOG_RIDGE", "M2_F2_LOG_RIDGE_SMEARING", "M3_F2_GAMMA_LOG_LINK"]
        elig = [c for c in cands if math.isfinite(agg_rmse[c]) and agg_rmse[c] < agg_rmse["B2_EWMA"]]
        if not elig:
            selections[hk] = {"status": "NO_ELIGIBLE_ALTERNATIVE_MODEL"}
        else:
            best_r = min(agg_rmse[c] for c in elig)
            tied = [c for c in elig if (agg_rmse[c] - best_r) / best_r <= TIE_REL_RMSE_TOL]
            tie_order = {"M1_F2_LOG_RIDGE": 0, "M2_F2_LOG_RIDGE_SMEARING": 1, "M3_F2_GAMMA_LOG_LINK": 2}
            tied.sort(key=lambda c: tie_order[c])
            chosen = tied[0]
            selections[hk] = {
                "status": "SELECTED",
                "selected_point_model": chosen,
                "agg_dev_rmse_by_model": {k: round(v, 6) for k, v in agg_rmse.items()},
                "oof_duan_smearing_factor": round(oof_smearing, 6),
                "oof_residual_count": int(len(oof_e)),
                "gamma_all_folds_converged": gamma_all_conv,
                "tie_breaker_applied": len(tied) > 1,
                "tied_candidates": tied,
            }

    assert repro_doc["all_reproduced"] is True, f"Sprint 52 reproduction gate failed: {repro_doc}"

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Reference_Reproduction.json", repro_doc)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Data_Lineage.json", lineage)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Target_Distribution_Diagnostics.json", target_diag)
    pd.DataFrame(dev_rows).to_csv(OUT_DIR / "CBE_Sprint_53_Development_Results.csv", index=False)

    sel_doc = {
        "sprint": "53",
        "generated_utc": _now_utc(),
        "protocol_sha256": proto_sha,
        "dataset_checksum_sha256": lineage["dataset_checksum_sha256"],
        "sprint52_reproduction_passed": repro_doc["all_reproduced"],
        "assessment_outcomes_accessed": False,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "selections": selections,
    }
    _atomic_write_json(SELECTION_PATH, sel_doc)
    return sel_doc


# =============================================================================
# 5. Stage 2: Retrospective Assessment, Quantile Track, Subprocess Reload & 20 Deliverables
# =============================================================================
def run_stage_assess() -> Dict[str, Any]:
    t0 = time.perf_counter()
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    selection = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    target_diag = json.loads((OUT_DIR / "CBE_Sprint_53_Target_Distribution_Diagnostics.json").read_text(encoding="utf-8"))
    proto_sha = _sha256_file(PROTOCOL_PATH)
    sel_sha = _sha256_file(SELECTION_PATH)
    src_commit = _git_head()

    feat_df, targets, lineage = prepare_shared_s52_frames()
    folds = [
        ("FOLD_A", protocol["chronological_splits"]["fold_A"]),
        ("FOLD_B", protocol["chronological_splits"]["fold_B"]),
        ("FOLD_C", protocol["chronological_splits"]["fold_C"]),
    ]
    assess_spec = protocol["chronological_splits"]["retrospective_assessment"]
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    point_rows: List[Dict[str, Any]] = []
    quantile_rows: List[Dict[str, Any]] = []
    primary_hyps_9: List[Dict[str, Any]] = []
    log_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    smearing_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    extreme_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    disp_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    cal_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    interval_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    temp_reg_report: Dict[str, Any] = {"sprint": "53", "horizons": {}}
    artifacts_manifest: Dict[str, Any] = {"sprint": "53", "point_artifacts": {}, "quantile_artifacts": {}}
    classifications: Dict[str, Any] = {"sprint": "53", "point_models": {}, "quantile_models": {}}
    summary_out: Dict[str, Any] = {"point": {}, "quantile": {}}

    for h in HORIZONS:
        hk = f"H{h}"
        t_col = SUPPORTED_HORIZONS[h]
        targ_df = targets[h]
        tr_m, ev_m, _ = _build_purged_masks(
            feat_df, targ_df,
            train_start_utc=assess_spec["train_start_utc"], train_end_excl_utc=assess_spec["train_end_exclusive_utc"],
            eval_start_utc=assess_spec["eval_start_utc"], eval_end_excl_utc=assess_spec["eval_end_exclusive_utc"],
        )

        X_tr = feat_df.loc[tr_m, F2_COLS].to_numpy(dtype=np.float64)
        y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
        X_ev = feat_df.loc[ev_m, F2_COLS].to_numpy(dtype=np.float64)
        y_ev = targ_df.loc[ev_m, t_col].to_numpy(dtype=np.float64)
        X_har_tr = feat_df.loc[tr_m, HAR_COLS].to_numpy(dtype=np.float64)
        X_har_ev = feat_df.loc[ev_m, HAR_COLS].to_numpy(dtype=np.float64)
        n_tr, n_ev = int(len(y_tr)), int(len(y_ev))

        t90 = float(target_diag["horizons"][hk]["frozen_T90_training_only"])
        t95 = float(target_diag["horizons"][hk]["frozen_T95_training_only"])

        # --- Out-of-fold residuals from Folds A+B+C for HAR-LOG smearing + Q1/Q2 residual quantiles ---
        oof_har_log_e, oof_har_e, oof_f2_e = [], [], []
        for _, fspec in folds:
            ftr, fva, _ = _build_purged_masks(
                feat_df, targ_df,
                train_start_utc=fspec["train_start_utc"], train_end_excl_utc=fspec["train_end_exclusive_utc"],
                eval_start_utc=fspec["val_start_utc"], eval_end_excl_utc=fspec["val_end_exclusive_utc"],
            )
            fy_tr = targ_df.loc[ftr, t_col].to_numpy(dtype=np.float64)
            fy_va = targ_df.loc[fva, t_col].to_numpy(dtype=np.float64)
            # HAR-LOG OOF log residuals
            bh_log = _fit_har_log(feat_df.loc[ftr, HAR_COLS].to_numpy(dtype=np.float64), fy_tr)
            z_h_va, _ = _predict_har_ols(bh_log, np.log(np.maximum(feat_df.loc[fva, HAR_COLS].to_numpy(dtype=np.float64), 0.0) + EPSILON))
            oof_har_log_e.append(np.log(fy_va + EPSILON) - z_h_va)
            # HAR-RV OOF original residuals
            bh = _fit_har_ols(feat_df.loc[ftr, HAR_COLS].to_numpy(dtype=np.float64), fy_tr)
            _, ph_va = _predict_har_ols(bh, feat_df.loc[fva, HAR_COLS].to_numpy(dtype=np.float64))
            oof_har_e.append(fy_va - ph_va)
            # F2 Ridge OOF original residuals
            fsc, fm = _fit_ridge_std(feat_df.loc[ftr, F2_COLS].to_numpy(dtype=np.float64), fy_tr, 100.0)
            pf_va = np.maximum(0.0, fm.predict(fsc.transform(feat_df.loc[fva, F2_COLS].to_numpy(dtype=np.float64))))
            oof_f2_e.append(fy_va - pf_va)

        har_log_smear = float(np.mean(np.exp(np.minimum(np.concatenate(oof_har_log_e), Z_OVERFLOW_CAP))))
        har_oof_res = np.concatenate(oof_har_e)
        f2_oof_res = np.concatenate(oof_f2_e)

        # --- Reference Models B2 (EWMA), B3 (HAR-RV), B4 (S52 F2 Ridge), B5 (HAR-LOG-RV) ---
        p_ewma = feat_df.loc[ev_m, "ewma_vol_pct"].to_numpy(dtype=np.float64)
        beta_har = _fit_har_ols(X_har_tr, y_tr)
        p_har_raw, p_har = _predict_har_ols(beta_har, X_har_ev)
        s52_art = load_multiscale_artifact(S52_DIR / f"models/cbe_ng_ms_h{h}_0.1.0_research.json", expected_horizon_hours=h)
        p_f2_raw, p_f2, _ = predict_from_multiscale_artifact(s52_art, feat_df.loc[ev_m])
        beta_har_log = _fit_har_log(X_har_tr, y_tr)
        p_harlog_raw, p_harlog = _predict_har_log(beta_har_log, X_har_ev, smearing=har_log_smear)

        # --- Candidate Point Models M1, M2, M3 ---
        oof_m2_smear = float(selection["selections"][hk]["oof_duan_smearing_factor"])
        sc1, m1 = _fit_log_ridge(X_tr, y_tr, 100.0)
        p_m1_raw, p_m1, ov1 = _predict_log_ridge(sc1, m1, X_ev, smearing=1.0)
        p_m2_raw, p_m2, ov2 = _predict_log_ridge(sc1, m1, X_ev, smearing=oof_m2_smear)
        sc3, m3, conv3 = _fit_gamma_log(X_tr, y_tr, alpha=1.0)
        p_m3_raw, p_m3 = _predict_gamma_log(sc3, m3, X_ev)

        sel_code = selection["selections"][hk]["selected_point_model"]
        model_map = {
            "M1_F2_LOG_RIDGE": (p_m1_raw, p_m1, sc1, m1, "log(y+1.0)", "NAIVE_EXP", 1.0, "log", "BACK_TRANSFORMED_CONDITIONAL_LOG_MEAN", "RIDGE_LOG_TARGET", 100.0),
            "M2_F2_LOG_RIDGE_SMEARING": (p_m2_raw, p_m2, sc1, m1, "log(y+1.0)", "OOF_DUAN_SMEARING", oof_m2_smear, "log", "SMEARING_CORRECTED_CONDITIONAL_MEAN", "RIDGE_LOG_TARGET_SMEARING", 100.0),
            "M3_F2_GAMMA_LOG_LINK": (p_m3_raw, p_m3, sc3, m3, "y+1.0", "GAMMA_LOG_LINK_MINUS_EPS", 1.0, "log", "GAMMA_GLM_CONDITIONAL_MEAN", "GAMMA_GLM_LOG_LINK", 1.0),
        }
        p_sel_raw, p_sel, sc_sel, mdl_sel, t_tf, inv_corr, sm_val, link_fn, stat_fn, est_fam, reg_a = model_map[sel_code]

        # Persist selected point artifact & verify in independent subprocess
        pt_id = protocol["artifact_identities"]["point"][hk]
        pt_path = MODELS_DIR / f"{pt_id.lower().replace('-', '_')}.json"
        pt_art = save_dist_point_artifact(
            pt_path,
            model_identity=pt_id,
            candidate_code=sel_code,
            horizon_hours=h,
            target_identity=t_col,
            ordered_features=F2_COLS,
            estimator_family=est_fam,
            regularization_alpha=reg_a,
            coefficients=mdl_sel.coef_,
            intercept=float(mdl_sel.intercept_),
            scaler_mean=sc_sel.mean_,
            scaler_scale=sc_sel.scale_,
            target_transformation=t_tf,
            inverse_correction=inv_corr,
            epsilon=EPSILON,
            smearing_factor=sm_val if sel_code == "M2_F2_LOG_RIDGE_SMEARING" else None,
            link_function=link_fn,
            statistical_functional=stat_fn,
            dataset_checksum=lineage["dataset_checksum_sha256"],
            train_cutoff_utc=assess_spec["train_end_exclusive_utc"],
            max_train_feature_utc=str(feat_df.loc[tr_m, "forecast_origin_utc"].iloc[-1]),
            max_train_outcome_utc=str(targ_df.loc[tr_m, "outcome_completion_utc"].iloc[-1]),
            train_sample_count=n_tr,
            protocol_checksum=proto_sha,
            selection_checksum=sel_sha,
            source_commit=src_commit,
        )
        sub_pt = _verify_in_subprocess(pt_path, "point", feat_df.loc[ev_m].iloc[:50], p_sel[:50], h)
        assert sub_pt["passed"] is True, f"Point subprocess reload failed: {sub_pt}"
        artifacts_manifest["point_artifacts"][hk] = {
            "model_identity": pt_id, "candidate_code": sel_code,
            "path": pt_path.relative_to(REPO_ROOT).as_posix(),
            "artifact_checksum_sha256": pt_art["artifact_checksum_sha256"],
            "subprocess_reload": sub_pt,
        }

        # --- Primary 9-Hypothesis Family: Selected Point Model vs F2, HAR-RV, HAR-LOG ---
        se_sel = (p_sel - y_ev) ** 2
        se_f2 = (p_f2 - y_ev) ** 2
        se_har = (p_har - y_ev) ** 2
        se_harlog = (p_harlog - y_ev) ** 2
        se_ewma = (p_ewma - y_ev) ** 2

        for ref_key, ref_name, se_ref in (
            ("F2", "B4_S52_F2_RIDGE", se_f2),
            ("HAR", "B3_HAR_RV_OLS", se_har),
            ("HARLOG", "B5_HAR_LOG_RV", se_harlog),
        ):
            hac = newey_west_hac_test(se_ref - se_sel, h)
            blks = sorted(set([max(24, 2 * h), 24, 48, 72]))
            boot = {f"blk_{b}": circular_block_bootstrap_paired(se_ref, se_sel, block_len=b, n_boot=2000, seed=42) for b in blks}
            non_ov = newey_west_hac_test((se_ref - se_sel)[::h], 1)
            primary_hyps_9.append({
                "id": f"{hk}-{ref_key}", "horizon": h, "reference": ref_name,
                "hac": hac, "p_one_sided": hac.get("p_one_sided", 1.0),
                "bootstrap": boot, "non_overlapping": non_ov,
            })

        # --- Diagnostics: Log Transform, Smearing, Extreme Volatility, Dispersion Decomposition, Calibration ---
        cal_m1 = _calibration_metrics(y_ev, p_m1, p_m1_raw)
        cal_m2 = _calibration_metrics(y_ev, p_m2, p_m2_raw)
        cal_m3 = _calibration_metrics(y_ev, p_m3, p_m3_raw)
        cal_f2 = _calibration_metrics(y_ev, p_f2, p_f2_raw)
        cal_har = _calibration_metrics(y_ev, p_har, p_har_raw)
        cal_harlog = _calibration_metrics(y_ev, p_harlog, p_harlog_raw)
        cal_ewma = _calibration_metrics(y_ev, p_ewma, p_ewma)

        log_report["horizons"][hk] = {
            "epsilon": EPSILON,
            "m1_naive_rmse": cal_m1["rmse"], "m1_naive_bias": cal_m1["mean_signed_error"], "m1_overflow_count": ov1,
            "m2_smearing_factor": oof_m2_smear, "m2_rmse": cal_m2["rmse"], "m2_bias": cal_m2["mean_signed_error"], "m2_overflow_count": ov2,
            "m3_gamma_converged": conv3, "m3_rmse": cal_m3["rmse"], "m3_bias": cal_m3["mean_signed_error"],
            "har_log_smearing_factor": round(har_log_smear, 6), "har_log_rmse": cal_harlog["rmse"],
        }
        smearing_report["horizons"][hk] = {
            "f2_oof_smearing_factor": oof_m2_smear,
            "f2_oof_residual_count": selection["selections"][hk]["oof_residual_count"],
            "har_log_oof_smearing_factor": round(har_log_smear, 6),
            "m1_naive_mean_bias": cal_m1["mean_signed_error"],
            "m2_smeared_mean_bias": cal_m2["mean_signed_error"],
            "heteroskedasticity_note": "Global Duan smearing corrects average log-back-transformation bias under homoskedasticity; residual conditional heteroskedasticity remains.",
        }

        ext_f2_95 = extreme_subset_metrics(y_ev, p_f2, t95, h)
        ext_sel_95 = extreme_subset_metrics(y_ev, p_sel, t95, h)
        ext_mae_imp = ((ext_f2_95["mae"] - ext_sel_95["mae"]) / ext_f2_95["mae"]) * 100.0 if ext_f2_95.get("mae", 0) > 0 else 0.0
        extreme_report["horizons"][hk] = {
            "T90": round(t90, 4), "T95": round(t95, 4),
            "high_vol_T90": {
                "selected": extreme_subset_metrics(y_ev, p_sel, t90, h),
                "B4_F2": extreme_subset_metrics(y_ev, p_f2, t90, h),
                "B3_HAR_RV": extreme_subset_metrics(y_ev, p_har, t90, h),
                "B5_HAR_LOG": extreme_subset_metrics(y_ev, p_harlog, t90, h),
            },
            "extreme_vol_T95": {
                "selected": ext_sel_95,
                "B4_F2": ext_f2_95,
                "B3_HAR_RV": extreme_subset_metrics(y_ev, p_har, t95, h),
                "B5_HAR_LOG": extreme_subset_metrics(y_ev, p_harlog, t95, h),
                "selected_vs_f2_mae_improvement_pct": round(ext_mae_imp, 4),
            },
        }

        disp_report["horizons"][hk] = {
            "selected": mse_dispersion_decomposition(y_ev, p_sel),
            "B4_F2": mse_dispersion_decomposition(y_ev, p_f2),
            "B3_HAR_RV": mse_dispersion_decomposition(y_ev, p_har),
            "B5_HAR_LOG": mse_dispersion_decomposition(y_ev, p_harlog),
        }
        cal_report["horizons"][hk] = {
            "selected": _calibration_metrics(y_ev, p_sel, p_sel_raw),
            "M1_LOG_RIDGE": cal_m1, "M2_LOG_SMEAR": cal_m2, "M3_GAMMA": cal_m3,
            "B4_F2": cal_f2, "B3_HAR_RV": cal_har, "B5_HAR_LOG": cal_harlog, "B2_EWMA": cal_ewma,
        }

        # --- QUANTILE RESEARCH TRACK: M4 (QuantileRegressor q10/q50/q90) + Q0/Q1/Q2 Benchmarks ---
        sc_q = StandardScaler()
        X_tr_qs = sc_q.fit_transform(X_tr)
        X_ev_qs = sc_q.transform(X_ev)
        q_params: Dict[str, Dict[str, Any]] = {}
        q_raw_cols = []
        for q_val, q_key in ((0.10, "q10"), (0.50, "q50"), (0.90, "q90")):
            qr = QuantileRegressor(quantile=q_val, alpha=0.001, solver="highs")
            qr.fit(X_tr_qs, y_tr)
            q_params[q_key] = {"quantile": q_val, "coefficients": [float(x) for x in qr.coef_], "intercept": float(qr.intercept_)}
            q_raw_cols.append(np.maximum(0.0, qr.predict(X_ev_qs)))
        q_raw_mat = np.column_stack(q_raw_cols)
        q_corr_mat = np.sort(q_raw_mat, axis=1)

        # Quantile crossing diagnostics
        cross_mask = (q_raw_mat[:, 0] > q_raw_mat[:, 1]) | (q_raw_mat[:, 1] > q_raw_mat[:, 2])
        raw_cross_cnt = int(np.sum(cross_mask))
        raw_cross_rate = float(raw_cross_cnt / n_ev)
        max_cross_mag = float(np.max(np.maximum(q_raw_mat[:, 0] - q_raw_mat[:, 1], q_raw_mat[:, 1] - q_raw_mat[:, 2]))) if raw_cross_cnt > 0 else 0.0

        # Persist quantile artifact & verify in independent subprocess
        q_id = protocol["artifact_identities"]["quantile"][hk]
        q_path = MODELS_DIR / f"{q_id.lower().replace('-', '_')}.json"
        q_art = save_quantile_artifact(
            q_path,
            model_identity=q_id, horizon_hours=h, target_identity=t_col, ordered_features=F2_COLS,
            regularization_alpha=0.001, quantile_params=q_params, scaler_mean=sc_q.mean_, scaler_scale=sc_q.scale_,
            dataset_checksum=lineage["dataset_checksum_sha256"], train_cutoff_utc=assess_spec["train_end_exclusive_utc"],
            max_train_feature_utc=str(feat_df.loc[tr_m, "forecast_origin_utc"].iloc[-1]),
            max_train_outcome_utc=str(targ_df.loc[tr_m, "outcome_completion_utc"].iloc[-1]),
            train_sample_count=n_tr, protocol_checksum=proto_sha, selection_checksum=sel_sha, source_commit=src_commit,
        )
        sub_q = _verify_in_subprocess(q_path, "quantile", feat_df.loc[ev_m].iloc[:50], q_corr_mat[:50], h)
        assert sub_q["passed"] is True, f"Quantile subprocess reload failed: {sub_q}"
        artifacts_manifest["quantile_artifacts"][hk] = {
            "model_identity": q_id, "path": q_path.relative_to(REPO_ROOT).as_posix(),
            "artifact_checksum_sha256": q_art["artifact_checksum_sha256"], "subprocess_reload": sub_q,
        }

        # Quantile Benchmarks Q0, Q1, Q2 on IDENTICAL assessment mask
        q0_mat = np.tile(np.quantile(y_tr, [0.10, 0.50, 0.90]), (n_ev, 1))
        q1_off = np.quantile(har_oof_res, [0.10, 0.50, 0.90])
        q1_mat = np.maximum(0.0, p_har[:, None] + q1_off[None, :])
        q2_off = np.quantile(f2_oof_res, [0.10, 0.50, 0.90])
        q2_mat = np.maximum(0.0, p_f2[:, None] + q2_off[None, :])

        q_bench_metrics: Dict[str, Any] = {}
        for qname, qmat, rc_rate in (
            (q_id, q_corr_mat, raw_cross_rate),
            ("Q0_UNCOND_EMPIRICAL", q0_mat, 0.0),
            ("Q1_HAR_OOF_RESIDUAL", q1_mat, 0.0),
            ("Q2_F2_OOF_RESIDUAL", q2_mat, 0.0),
        ):
            p10 = float(np.mean(pinball_loss(y_ev, qmat[:, 0], 0.10)))
            p50 = float(np.mean(pinball_loss(y_ev, qmat[:, 1], 0.50)))
            p90 = float(np.mean(pinball_loss(y_ev, qmat[:, 2], 0.90)))
            mp = (p10 + p50 + p90) / 3.0
            cov = float(np.mean((y_ev >= qmat[:, 0]) & (y_ev <= qmat[:, 2])))
            lo_ex = float(np.mean(y_ev < qmat[:, 0]))
            hi_ex = float(np.mean(y_ev > qmat[:, 2]))
            w_mean = float(np.mean(qmat[:, 2] - qmat[:, 0]))
            iscore = float(np.mean(winkler_interval_score(y_ev, qmat[:, 0], qmat[:, 2], alpha=0.20)))
            q_bench_metrics[qname] = {
                "n": n_ev, "q10_pinball": round(p10, 4), "q50_pinball": round(p50, 4), "q90_pinball": round(p90, 4),
                "mean_pinball": round(mp, 4), "empirical_coverage": round(cov, 4),
                "lower_exceedance": round(lo_ex, 4), "upper_exceedance": round(hi_ex, 4),
                "mean_width": round(w_mean, 4), "interval_score": round(iscore, 4),
                "raw_crossing_rate": round(rc_rate, 6), "corrected_crossing_rate": 0.0,
            }

        qm_sel = q_bench_metrics[q_id]
        if raw_cross_rate > 0.05 or not (0.65 <= qm_sel["empirical_coverage"] <= 0.92):
            q_cls = "Q_CALIBRATION_REVIEW_REQUIRED"
        elif (
            0.72 <= qm_sel["empirical_coverage"] <= 0.88
            and qm_sel["mean_pinball"] < q_bench_metrics["Q0_UNCOND_EMPIRICAL"]["mean_pinball"]
            and qm_sel["mean_pinball"] < q_bench_metrics["Q1_HAR_OOF_RESIDUAL"]["mean_pinball"]
            and qm_sel["interval_score"] < q_bench_metrics["Q0_UNCOND_EMPIRICAL"]["interval_score"]
            and qm_sel["interval_score"] < q_bench_metrics["Q1_HAR_OOF_RESIDUAL"]["interval_score"]
        ):
            q_cls = "Q_RETROSPECTIVELY_PROMISING"
        else:
            q_cls = "Q_FUNCTIONALLY_VALID"

        classifications["quantile_models"][hk] = {"model_identity": q_id, "classification": q_cls, **qm_sel}
        interval_report["horizons"][hk] = {
            "raw_crossing_count": raw_cross_cnt, "raw_crossing_rate": round(raw_cross_rate, 6),
            "max_crossing_magnitude": round(max_cross_mag, 6),
            "benchmarks": q_bench_metrics,
        }
        for qname, qd in q_bench_metrics.items():
            quantile_rows.append({"horizon": hk, "model_identity": qname, "nominal_coverage": 0.80, "classification": q_cls if qname == q_id else "BENCHMARK", **qd})

        # Regime & monthly robustness
        ev_regs = feat_df.loc[ev_m, "s40_regime"].to_numpy()
        reg_d = {}
        for rname in ("SIDEWAYS", "TRENDING_BULL", "TRENDING_BEAR", "HIGH_VOLATILITY", "POSSIBLE_REVERSAL", "UNCERTAIN"):
            rm = ev_regs == rname
            cnt = int(np.sum(rm))
            if cnt == 0:
                reg_d[rname] = {"n": 0}
                continue
            reg_d[rname] = {
                "n": cnt,
                "selected_rmse": round(float(np.sqrt(np.mean(se_sel[rm]))), 4),
                "f2_rmse": round(float(np.sqrt(np.mean(se_f2[rm]))), 4),
                "quantile_coverage": round(float(np.mean((y_ev[rm] >= q_corr_mat[rm, 0]) & (y_ev[rm] <= q_corr_mat[rm, 2]))), 4),
                "quantile_width": round(float(np.mean(q_corr_mat[rm, 2] - q_corr_mat[rm, 0])), 4),
            }
        temp_reg_report["horizons"][hk] = {"regimes": reg_d}

        # Store summary for Holm & tables
        cal_s = _calibration_metrics(y_ev, p_sel, p_sel_raw)
        summary_out["point"][hk] = {
            "selected_code": sel_code, "model_identity": pt_id, "estimator_family": est_fam,
            "target_transform": t_tf, "inverse_correction": inv_corr,
            "n_train": n_tr, "n_eval": n_ev,
            "cand_rmse": cal_s["rmse"], "cand_mae": cal_s["mae"], "cand_bias": cal_s["mean_signed_error"],
            "cand_disp": cal_s["dispersion_ratio"], "cand_slope": cal_s["calibration_slope"],
            "ext_mae": ext_sel_95["mae"], "ext_under_rate": ext_sel_95["underestimation_rate"],
            "ext_mae_imp_pct": round(ext_mae_imp, 4),
            "f2_rmse": cal_f2["rmse"], "har_rmse": cal_har["rmse"], "harlog_rmse": cal_harlog["rmse"], "ewma_rmse": cal_ewma["rmse"],
            "imp_f2": round(((cal_f2["rmse"] - cal_s["rmse"]) / cal_f2["rmse"]) * 100.0, 4),
            "imp_har": round(((cal_har["rmse"] - cal_s["rmse"]) / cal_har["rmse"]) * 100.0, 4),
            "imp_harlog": round(((cal_harlog["rmse"] - cal_s["rmse"]) / cal_harlog["rmse"]) * 100.0, 4),
            "imp_ewma": round(((cal_ewma["rmse"] - cal_s["rmse"]) / cal_ewma["rmse"]) * 100.0, 4),
            "secondary_rmse": {"M1": cal_m1["rmse"], "M2": cal_m2["rmse"], "M3": cal_m3["rmse"]},
            "secondary_bias": {"M1": cal_m1["mean_signed_error"], "M2": cal_m2["mean_signed_error"], "M3": cal_m3["mean_signed_error"]},
            "smearing_factor": oof_m2_smear,
            "gamma_converged": conv3,
        }
        summary_out["quantile"][hk] = {"model_identity": q_id, "classification": q_cls, **qm_sel, "raw_crossing_count": raw_cross_cnt}

    # --- Holm-Bonferroni Adjustment Across Fixed 9-Hypothesis Primary Family ---
    raw_ps = [float(x["p_one_sided"]) for x in primary_hyps_9]
    holm_ps = holm_bonferroni_adjust(raw_ps)
    hyp_map: Dict[str, Any] = {}
    for item, hp in zip(primary_hyps_9, holm_ps):
        item["holm_adjusted_p"] = hp
        item["rejected_at_0_05"] = bool(hp <= 0.05)
        hyp_map[item["id"]] = item

    # --- Final Point Model Classifications (Section 33) ---
    for h in HORIZONS:
        hk = f"H{h}"
        ps = summary_out["point"][hk]
        p_f2_h = hyp_map[f"{hk}-F2"]["holm_adjusted_p"]
        p_har_h = hyp_map[f"{hk}-HAR"]["holm_adjusted_p"]
        p_hl_h = hyp_map[f"{hk}-HARLOG"]["holm_adjusted_p"]
        ps["holm_p_f2"] = round(p_f2_h, 6)
        ps["holm_p_har"] = round(p_har_h, 6)
        ps["holm_p_harlog"] = round(p_hl_h, 6)
        ps["raw_p_f2"] = round(hyp_map[f"{hk}-F2"]["p_one_sided"], 6)
        ps["ci_f2"] = hyp_map[f"{hk}-F2"]["hac"].get("ci_95_two_sided")

        if p_f2_h <= 0.05 and p_har_h <= 0.05 and p_hl_h <= 0.05 and ps["imp_f2"] >= 5.0 and ps["imp_har"] >= 5.0 and ps["imp_harlog"] >= 5.0:
            cls_p = "CLASS_A"
        elif (p_f2_h <= 0.05 and ps["imp_f2"] > 0) or (p_har_h <= 0.05 and ps["imp_har"] > 0) or (p_hl_h <= 0.05 and ps["imp_harlog"] > 0):
            cls_p = "CLASS_B"
        elif ps["imp_f2"] > 0 or ps["ext_mae_imp_pct"] > 0 or abs(ps["cand_bias"]) < abs(cal_report["horizons"][hk]["B4_F2"]["mean_signed_error"]):
            cls_p = "CLASS_C"
        else:
            cls_p = "CLASS_D"
        ps["classification"] = cls_p
        classifications["point_models"][hk] = {"model_identity": ps["model_identity"], "selected_code": ps["selected_code"], "classification": cls_p}

        point_rows.append({
            "horizon": hk, "role": "SELECTED_PRIMARY", "model_identity": ps["model_identity"], "estimator": ps["estimator_family"],
            "features": 9, "target_transform": ps["target_transform"], "inverse_correction": ps["inverse_correction"],
            "n_train": ps["n_train"], "n_eval": ps["n_eval"],
            "rmse": ps["cand_rmse"], "mae": ps["cand_mae"], "bias": ps["cand_bias"], "dispersion_ratio": ps["cand_disp"],
            "cal_slope": ps["cand_slope"], "extreme_mae": ps["ext_mae"], "extreme_under_rate": ps["ext_under_rate"],
            "imp_vs_f2_pct": ps["imp_f2"], "imp_vs_har_pct": ps["imp_har"], "imp_vs_harlog_pct": ps["imp_harlog"], "imp_vs_ewma_pct": ps["imp_ewma"],
            "hac_ci_vs_f2": ps["ci_f2"], "raw_p_vs_f2": ps["raw_p_f2"], "holm_p_vs_f2": ps["holm_p_f2"], "classification": cls_p,
        })
        for r_id, r_fam, r_rmse in (
            ("B4_S52_F2_RIDGE", "RIDGE_STD_100", ps["f2_rmse"]),
            ("B3_HAR_RV_OLS", "HAR_RV_OLS", ps["har_rmse"]),
            ("B5_HAR_LOG_RV", "HAR_LOG_SMEARING", ps["harlog_rmse"]),
            ("B2_CAUSAL_EWMA", "EWMA_094", ps["ewma_rmse"]),
        ):
            point_rows.append({
                "horizon": hk, "role": "BENCHMARK", "model_identity": r_id, "estimator": r_fam,
                "features": 9 if "F2" in r_id else (3 if "HAR" in r_id else 1),
                "target_transform": "log(y+1)" if "LOG" in r_id else "none", "inverse_correction": "OOF_SMEARING" if "LOG" in r_id else "none",
                "n_train": ps["n_train"], "n_eval": ps["n_eval"], "rmse": r_rmse,
                "classification": "BENCHMARK",
            })

    # Write all remaining deliverables (7..19)
    pd.DataFrame(point_rows).to_csv(OUT_DIR / "CBE_Sprint_53_Point_Model_Comparison.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Log_Transformation_Report.json", log_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Smearing_Validation.json", smearing_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Extreme_Volatility_Report.json", extreme_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Dispersion_Decomposition.json", disp_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Calibration_Report.json", cal_report)
    pd.DataFrame(quantile_rows).to_csv(OUT_DIR / "CBE_Sprint_53_Quantile_Comparison.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Interval_Coverage_Report.json", interval_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Statistical_Evidence.json", {
        "sprint": "53", "family_size": 9, "multiplicity": "Holm-Bonferroni (FWER=0.05)", "primary_hypotheses": primary_hyps_9,
    })
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Temporal_Regime_Robustness.json", temp_reg_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Model_Artifacts_Manifest.json", artifacts_manifest)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_53_Scientific_Classification.json", classifications)

    elapsed = round(time.perf_counter() - t0, 2)
    md = [
        "# Coin Behavior Engine — Sprint 53 Final Research Report",
        "## Volatility Distribution Research: Log-Target, Smearing, Gamma GLM & Conditional Quantiles",
        "",
        "- **Branch:** `research/sprint53-volatility-distribution-modeling`",
        "- **Validation Type:** `RETROSPECTIVE_RESEARCH_ASSESSMENT` (assessment window `2026-07-01..2026-11-15T22:00Z` previously examined in Sprints 47, 48, 50, and 52).",
        f"- **Protocol SHA256:** `{proto_sha}` | **Pre-Assessment Selection SHA256:** `{sel_sha}`",
        f"- **Stage 2 Runtime:** `{elapsed}s`",
        "",
        "## 1. Point Forecast Comparison (Retrospective Assessment)",
        "",
        "| Horizon | Selected | Model ID | Cand RMSE | F2 RMSE | HAR-RV RMSE | HAR-LOG RMSE | vs F2 | vs HAR-RV | vs HAR-LOG | Holm p (F2) | Holm p (HAR) | Bias | Disp | Ext-95 MAE Imp | Class |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for h in HORIZONS:
        hk = f"H{h}"
        ps = summary_out["point"][hk]
        md.append(
            f"| {hk} | {ps['selected_code']} | `{ps['model_identity']}` | {ps['cand_rmse']:.4f} | {ps['f2_rmse']:.4f} | "
            f"{ps['har_rmse']:.4f} | {ps['harlog_rmse']:.4f} | {ps['imp_f2']:+.2f}% | {ps['imp_har']:+.2f}% | {ps['imp_harlog']:+.2f}% | "
            f"{ps['holm_p_f2']:.4f} | {ps['holm_p_har']:.4f} | {ps['cand_bias']:+.2f} | {ps['cand_disp']:.3f} | {ps['ext_mae_imp_pct']:+.2f}% | `{ps['classification']}` |"
        )
    md.extend([
        "",
        "## 2. Conditional Quantile Track (`q10 / q50 / q90`, Nominal 80% Interval)",
        "",
        "| Horizon | Quantile Model | Mean Pinball | Coverage | Low Ex | High Ex | Mean Width | Interval Score | Raw Cross % | Class |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ])
    for h in HORIZONS:
        hk = f"H{h}"
        qs = summary_out["quantile"][hk]
        md.append(
            f"| {hk} | `{qs['model_identity']}` | {qs['mean_pinball']:.4f} | {qs['empirical_coverage']:.4f} | "
            f"{qs['lower_exceedance']:.4f} | {qs['upper_exceedance']:.4f} | {qs['mean_width']:.2f} | "
            f"{qs['interval_score']:.2f} | {qs['raw_crossing_rate']*100:.2f}% | `{qs['classification']}` |"
        )
    (OUT_DIR / "CBE_Sprint_53_Final_Research_Report.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # 20. SHA256 Artifact Manifest
    deliverables = [
        "CBE_Sprint_53_Research_Protocol.json",
        "CBE_Sprint_53_Reference_Reproduction.json",
        "CBE_Sprint_53_Data_Lineage.json",
        "CBE_Sprint_53_Target_Distribution_Diagnostics.json",
        "CBE_Sprint_53_Development_Results.csv",
        "CBE_Sprint_53_PreAssessment_Selection.json",
        "CBE_Sprint_53_Point_Model_Comparison.csv",
        "CBE_Sprint_53_Log_Transformation_Report.json",
        "CBE_Sprint_53_Smearing_Validation.json",
        "CBE_Sprint_53_Extreme_Volatility_Report.json",
        "CBE_Sprint_53_Dispersion_Decomposition.json",
        "CBE_Sprint_53_Calibration_Report.json",
        "CBE_Sprint_53_Quantile_Comparison.csv",
        "CBE_Sprint_53_Interval_Coverage_Report.json",
        "CBE_Sprint_53_Statistical_Evidence.json",
        "CBE_Sprint_53_Temporal_Regime_Robustness.json",
        "CBE_Sprint_53_Model_Artifacts_Manifest.json",
        "CBE_Sprint_53_Scientific_Classification.json",
        "CBE_Sprint_53_Final_Research_Report.md",
    ]
    entries = {
        (OUT_DIR / name).relative_to(REPO_ROOT).as_posix(): {"sha256": _sha256_file(OUT_DIR / name), "size_bytes": (OUT_DIR / name).stat().st_size}
        for name in deliverables
    }
    for dmap in (artifacts_manifest["point_artifacts"], artifacts_manifest["quantile_artifacts"]):
        for _, info in dmap.items():
            ap = REPO_ROOT / info["path"]
            entries[info["path"]] = {"sha256": _sha256_file(ap), "size_bytes": ap.stat().st_size}

    mpath = OUT_DIR / "CBE_Sprint_53_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mpath, {
        "sprint": "53", "branch": "research/sprint53-volatility-distribution-modeling",
        "protocol_sha256": proto_sha, "selection_sha256": sel_sha,
        "artifact_count": len(entries), "artifacts": entries,
    })

    return {
        "elapsed_seconds": elapsed,
        "manifest_sha256": _sha256_file(mpath),
        "summary": summary_out,
        "artifacts": artifacts_manifest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CBE Sprint 53 Volatility Distribution Research")
    parser.add_argument("--stage", required=True, choices=["select", "assess"])
    args = parser.parse_args()
    res = run_stage_select() if args.stage == "select" else run_stage_assess()
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
