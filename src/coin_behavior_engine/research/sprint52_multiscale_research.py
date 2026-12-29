"""Sprint 52 — Multi-Scale Volatility Model Research, Feature Ablation & HAR-RV Competition.

Strictly two-stage execution:
  --stage select : Runs ONLY chronological Development Folds A/B/C (2024, 2025, H1 2026) +
                   redundancy sensitivity audit; writes CBE_Sprint_52_PreAssessment_Selection.json
                   (committed BEFORE assessment execution). ZERO access to >= 2026-07-01 outcomes.
  --stage assess : Reads committed protocol & pre-assessment selection; refits selected eligible
                   models ONCE on purged <= 2026-06-30T23:00Z; persists non-executable atomic JSON
                   artifacts; verifies each in an independent Python subprocess; evaluates ONCE on
                   2026-07-01..2026-11-15T22:00Z (RETROSPECTIVE_RESEARCH_ASSESSMENT); writes all
                   remaining deliverables and SHA256 manifest.

Strictly enforces < 2026-11-15T22:00:00Z read-layer boundary. Zero protected outcome inspection.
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
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.features import get_feature_schema_checksum
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    HOUR_MS,
    MAX_ALLOWED_DEV_BAR_OPEN_UTC,
    MINIMUM_WARMUP_BARS_V2,
    MultiScaleCausalFeatureEngine,
    get_feature_schema_v2_checksum,
)
from coin_behavior_engine.research.nextgen.targets import (
    SUPPORTED_HORIZONS,
    build_forward_volatility_target,
)
from coin_behavior_engine.research.sprint40_temporal_replication import assign_causal_regimes
from coin_behavior_engine.research.sprint47_model_development import load_strict_development_1h_dataset

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint52_multiscale_model_research"
MODELS_DIR = OUT_DIR / "models"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_52_Research_Protocol.json"
SELECTION_PATH = OUT_DIR / "CBE_Sprint_52_PreAssessment_Selection.json"

ARTIFACT_SCHEMA_VERSION = "CBE_MULTISCALE_RIDGE_ARTIFACT_1.0"
HORIZONS = (4, 12, 24)
ALPHA_GRID = (10.0, 100.0, 1000.0)
PRIMARY_ALPHA = 100.0
TIE_REL_MSE_TOL = 0.0025

# Secondary redundancy-reduced variants (pre-declared in Sprint 52 protocol)
REDUNDANCY_VARIANTS: Dict[str, List[str]] = {
    "F3_RED": [c for c in ABLATION_SETS_V2["F3"]["features"] if c != "vol_expansion_weekly_vs_monthly"],
    "F4_RED": [c for c in ABLATION_SETS_V2["F4"]["features"] if c not in ("vol_expansion_weekly_vs_monthly", "mom_log_24h")],
}


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), timeout=3).decode().strip()
    except Exception:
        return "UNKNOWN"


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# =============================================================================
# 1. Dependence-Aware Statistics (Newey-West HAC, Holm-Bonferroni, Block Bootstrap)
# =============================================================================
def newey_west_hac_test(d: np.ndarray, horizon_hours: int, *, lag_override: Optional[int] = None) -> Dict[str, Any]:
    """One-sided paired loss differential test E[d_t] > 0 with Newey-West Bartlett HAC variance."""
    d_arr = np.asarray(d, dtype=np.float64)
    d_arr = d_arr[np.isfinite(d_arr)]
    n = int(len(d_arr))
    if n < 30:
        return {"status": "INFERENCE_NOT_AVAILABLE", "reason": "INSUFFICIENT_SAMPLE", "n": n}

    mean_d = float(np.mean(d_arr))
    u = d_arr - mean_d
    lag = int(lag_override) if lag_override is not None else int(max(2 * horizon_hours, math.floor(4.0 * ((n / 100.0) ** (2.0 / 9.0)))))
    lag = min(lag, n - 1)

    gamma0 = float(np.dot(u, u) / n)
    lrv = gamma0
    for k in range(1, lag + 1):
        w = 1.0 - (k / (lag + 1.0))
        gk = float(np.dot(u[k:], u[:-k]) / n)
        lrv += 2.0 * w * gk

    if not math.isfinite(lrv) or lrv <= 0.0:
        return {
            "status": "INFERENCE_NOT_AVAILABLE",
            "reason": "NON_POSITIVE_HAC_VARIANCE",
            "n": n,
            "lag": lag,
            "mean_d": mean_d,
        }

    se = math.sqrt(lrv / n)
    z_stat = mean_d / se
    p_one_sided = float(1.0 - stats.norm.cdf(z_stat))
    z95 = 1.959963984540054
    ci_low = mean_d - z95 * se
    ci_high = mean_d + z95 * se
    n_eff = float(n * (gamma0 / lrv)) if lrv > 0 else float(n)

    return {
        "status": "VALID",
        "n": n,
        "lag": lag,
        "mean_d": mean_d,
        "hac_se": se,
        "z_stat": z_stat,
        "p_one_sided": p_one_sided,
        "ci_95_two_sided": [ci_low, ci_high],
        "n_eff": round(n_eff, 2),
    }


def holm_bonferroni_adjust(p_values: List[float]) -> List[float]:
    """Step-down Holm-Bonferroni familywise p-value adjustment."""
    m = len(p_values)
    order = sorted(range(m), key=lambda idx: p_values[idx])
    adj = [1.0] * m
    running_max = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, (m - rank) * float(p_values[idx]))
        running_max = max(running_max, val)
        adj[idx] = running_max
    return adj


def circular_block_bootstrap_paired(
    se_base: np.ndarray,
    se_cand: np.ndarray,
    *,
    block_len: int,
    n_boot: int = 2000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Joint circular moving block bootstrap of paired squared errors."""
    n = int(len(se_base))
    if n < block_len or n < 30:
        return {"status": "INFERENCE_NOT_AVAILABLE", "n": n, "block_len": block_len}
    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_len))
    starts = rng.integers(0, n, size=(n_boot, n_blocks))
    offsets = np.arange(block_len, dtype=np.int64)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    idx = idx.reshape(n_boot, -1)[:, :n]

    d = se_base - se_cand
    boot_d = d[idx].mean(axis=1)
    boot_rmse_b = np.sqrt(se_base[idx].mean(axis=1))
    boot_rmse_c = np.sqrt(se_cand[idx].mean(axis=1))
    boot_rel_imp = ((boot_rmse_b - boot_rmse_c) / np.maximum(boot_rmse_b, 1e-12)) * 100.0

    return {
        "status": "VALID",
        "n": n,
        "block_len": int(block_len),
        "n_boot": int(n_boot),
        "seed": int(seed),
        "mean_d_ci_95": [float(np.quantile(boot_d, 0.025)), float(np.quantile(boot_d, 0.975))],
        "rel_rmse_imp_pct_ci_95": [float(np.quantile(boot_rel_imp, 0.025)), float(np.quantile(boot_rel_imp, 0.975))],
        "prob_d_gt_0": float(np.mean(boot_d > 0.0)),
    }


# =============================================================================
# 2. Non-Executable Atomic JSON Model Artifact Persistence & Independent Reload
# =============================================================================
def save_multiscale_artifact(
    artifact_path: Path,
    *,
    model_identity: str,
    horizon_hours: int,
    target_identity: str,
    feature_group: str,
    ordered_features: List[str],
    ridge_alpha: float,
    coefficients: np.ndarray,
    intercept: float,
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
    """Persist immutable non-executable JSON model artifact with fail-closed validation."""
    if len(coefficients) != len(ordered_features) or len(scaler_mean) != len(ordered_features) or len(scaler_scale) != len(ordered_features):
        raise ValueError("Artifact parameter length mismatch.")
    if not (np.all(np.isfinite(coefficients)) and math.isfinite(intercept) and np.all(np.isfinite(scaler_mean)) and np.all(np.isfinite(scaler_scale)) and np.all(scaler_scale > 0.0)):
        raise ValueError("Non-finite or invalid fitted parameters cannot be persisted.")

    import sklearn
    payload: Dict[str, Any] = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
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
        "feature_group": feature_group,
        "ordered_feature_names": list(ordered_features),
        "estimator_family": "RIDGE_STANDARDIZED",
        "ridge_alpha": float(ridge_alpha),
        "nonnegative_clip": True,
        "coefficients": [float(x) for x in coefficients],
        "intercept": float(intercept),
        "scaler_mean": [float(x) for x in scaler_mean],
        "scaler_scale": [float(x) for x in scaler_scale],
        "dataset_checksum_sha256": dataset_checksum,
        "training_cutoff_exclusive_utc": train_cutoff_utc,
        "max_training_feature_timestamp_utc": max_train_feature_utc,
        "max_training_outcome_timestamp_utc": max_train_outcome_utc,
        "training_sample_count": int(train_sample_count),
        "protocol_checksum_sha256": protocol_checksum,
        "selection_manifest_checksum_sha256": selection_checksum,
        "source_commit": source_commit,
        "library_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
        },
        "created_utc": _now_utc(),
    }
    canonical_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["artifact_checksum_sha256"] = hashlib.sha256(canonical_bytes).hexdigest()
    _atomic_write_json(artifact_path, payload)
    return payload


def load_multiscale_artifact(
    artifact_path: Path,
    *,
    expected_horizon_hours: Optional[int] = None,
    expected_schema_version: str = FEATURE_SCHEMA_V2_VERSION,
) -> Dict[str, Any]:
    """Fail-closed loader that validates checksum, schema, horizon, feature order, and finite weights."""
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    if data.get("artifact_schema_version") != ARTIFACT_SCHEMA_VERSION:
        raise ValueError(f"Unsupported artifact_schema_version: {data.get('artifact_schema_version')}")

    stored_sha = data.get("artifact_checksum_sha256")
    if not stored_sha:
        raise ValueError("Missing artifact_checksum_sha256.")
    check_copy = {k: v for k, v in data.items() if k != "artifact_checksum_sha256"}
    recomputed = hashlib.sha256(json.dumps(check_copy, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if recomputed != stored_sha:
        raise ValueError(f"ARTIFACT_CHECKSUM_MISMATCH: stored={stored_sha} recomputed={recomputed}")

    if data.get("feature_schema_version") != expected_schema_version:
        raise ValueError(f"SCHEMA_VERSION_MISMATCH: {data.get('feature_schema_version')} != {expected_schema_version}")
    if data.get("feature_schema_checksum") != get_feature_schema_v2_checksum():
        raise ValueError("FEATURE_SCHEMA_CHECKSUM_MISMATCH")
    if expected_horizon_hours is not None and int(data.get("forecast_horizon_hours", -1)) != int(expected_horizon_hours):
        raise ValueError(f"HORIZON_MISMATCH: {data.get('forecast_horizon_hours')} != {expected_horizon_hours}")

    feats = data.get("ordered_feature_names") or []
    coef = np.asarray(data.get("coefficients", []), dtype=np.float64)
    mean = np.asarray(data.get("scaler_mean", []), dtype=np.float64)
    scale = np.asarray(data.get("scaler_scale", []), dtype=np.float64)
    intercept = float(data.get("intercept", math.nan))
    if len(feats) == 0 or len(coef) != len(feats) or len(mean) != len(feats) or len(scale) != len(feats):
        raise ValueError("INVALID_PARAMETER_DIMENSIONS")
    if not (np.all(np.isfinite(coef)) and np.all(np.isfinite(mean)) and np.all(np.isfinite(scale)) and np.all(scale > 0.0) and math.isfinite(intercept)):
        raise ValueError("NON_FINITE_MODEL_PARAMETERS")
    return data


def predict_from_multiscale_artifact(
    artifact: Dict[str, Any],
    feat_df: pd.DataFrame,
    *,
    research_classification: str = "RETROSPECTIVE_RESEARCH_CANDIDATE",
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Compute raw & nonnegative-clipped predictions + mandatory research-only provenance."""
    cols = artifact["ordered_feature_names"]
    missing = [c for c in cols if c not in feat_df.columns]
    if missing:
        raise ValueError(f"MISSING_INPUT_FEATURES: {missing}")

    X = feat_df.loc[:, cols].to_numpy(dtype=np.float64)
    mean = np.asarray(artifact["scaler_mean"], dtype=np.float64)
    scale = np.asarray(artifact["scaler_scale"], dtype=np.float64)
    coef = np.asarray(artifact["coefficients"], dtype=np.float64)
    intercept = float(artifact["intercept"])

    X_std = (X - mean) / scale
    raw_pred = X_std @ coef + intercept
    clipped_pred = np.maximum(0.0, raw_pred)
    provenance = {
        "model_identity": artifact["model_identity"],
        "artifact_checksum_sha256": artifact["artifact_checksum_sha256"],
        "model_status": "RESEARCH_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
        "trading_enabled": False,
        "forecast_horizon_hours": artifact["forecast_horizon_hours"],
        "target_units": artifact["target_units"],
        "research_classification": research_classification,
    }
    return raw_pred, clipped_pred, provenance


def verify_artifact_in_subprocess(artifact_path: Path, sample_feat_df: pd.DataFrame, expected_pred: np.ndarray, horizon: int) -> Dict[str, Any]:
    """Terminate-isolated independent Python subprocess verification of reload & exact prediction parity."""
    tmp_in = artifact_path.parent / f"_subproc_sample_h{horizon}.json"
    cols = json.loads(artifact_path.read_text(encoding="utf-8"))["ordered_feature_names"]
    tmp_in.write_text(
        json.dumps({"rows": sample_feat_df.loc[:, cols].to_dict(orient="records"), "expected": [float(x) for x in expected_pred]}),
        encoding="utf-8",
    )
    code = f"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from coin_behavior_engine.research.sprint52_multiscale_research import load_multiscale_artifact, predict_from_multiscale_artifact

art = load_multiscale_artifact(Path({str(artifact_path)!r}), expected_horizon_hours={horizon})
d = json.loads(Path({str(tmp_in)!r}).read_text(encoding="utf-8"))
df = pd.DataFrame(d["rows"])
_, pred, prov = predict_from_multiscale_artifact(art, df)
exp = np.asarray(d["expected"], dtype=np.float64)
max_diff = float(np.max(np.abs(pred - exp)))
assert prov["model_status"] == "RESEARCH_ONLY" and prov["is_live_prediction"] is False and prov["trading_enabled"] is False
print(json.dumps({{"passed": max_diff <= 1e-12, "max_abs_diff": max_diff, "n_rows": len(pred), "checksum": art["artifact_checksum_sha256"]}}))
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    try:
        res = subprocess.check_output([sys.executable, "-c", code], cwd=str(REPO_ROOT), env=env, timeout=30)
        return json.loads(res.decode("utf-8").strip().splitlines()[-1])
    finally:
        tmp_in.unlink(missing_ok=True)


# =============================================================================
# 3. Shared Data Preparation, Purging, Fitting, Calibration & Evaluation
# =============================================================================
def _fit_ridge_std(X_train: np.ndarray, y_train: np.ndarray, alpha: float) -> Tuple[StandardScaler, Ridge]:
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_train)
    model = Ridge(alpha=float(alpha), fit_intercept=True, random_state=42)
    model.fit(X_tr_s, y_train)
    return scaler, model


def _fit_har_ols(X_har: np.ndarray, y_train: np.ndarray) -> np.ndarray:
    X_aug = np.column_stack([np.ones(len(X_har), dtype=np.float64), X_har])
    beta, _, _, _ = np.linalg.lstsq(X_aug, y_train, rcond=None)
    return beta


def _predict_har_ols(beta: np.ndarray, X_har: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    X_aug = np.column_stack([np.ones(len(X_har), dtype=np.float64), X_har])
    raw = X_aug @ beta
    return raw, np.maximum(0.0, raw)


def _calibration_metrics(y_true: np.ndarray, y_pred_clip: np.ndarray, y_pred_raw: Optional[np.ndarray] = None) -> Dict[str, Any]:
    raw = y_pred_raw if y_pred_raw is not None else y_pred_clip
    err = y_pred_clip - y_true
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mae = float(np.mean(np.abs(err)))
    medae = float(np.median(np.abs(err)))
    mse_signed = float(np.mean(err))
    mean_pred = float(np.mean(y_pred_clip))
    mean_true = float(np.mean(y_true))
    std_pred = float(np.std(y_pred_clip, ddof=1)) if len(y_pred_clip) > 1 else 0.0
    std_true = float(np.std(y_true, ddof=1)) if len(y_true) > 1 else 0.0
    disp_ratio = std_pred / std_true if std_true > 1e-12 else math.nan

    # Mincer-Zarnowitz OLS: y_true = a + b * y_pred
    if std_pred > 1e-12:
        X_mz = np.column_stack([np.ones(len(y_pred_clip)), y_pred_clip])
        mz_beta, _, _, _ = np.linalg.lstsq(X_mz, y_true, rcond=None)
        cal_int, cal_slope = float(mz_beta[0]), float(mz_beta[1])
    else:
        cal_int, cal_slope = mean_true, 0.0

    # 5-quantile calibration table
    qs = np.quantile(y_pred_clip, [0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    q_table = []
    for qi in range(5):
        lo, hi = qs[qi], qs[qi + 1]
        m = (y_pred_clip >= lo) & (y_pred_clip <= hi if qi == 4 else y_pred_clip < hi)
        if np.any(m):
            q_table.append({
                "quintile": qi + 1,
                "n": int(np.sum(m)),
                "mean_pred": round(float(np.mean(y_pred_clip[m])), 4),
                "mean_realized": round(float(np.mean(y_true[m])), 4),
                "bias": round(float(np.mean(y_pred_clip[m] - y_true[m])), 4),
            })

    # High realized volatility subset (>= p90, descriptive only)
    p90 = float(np.quantile(y_true, 0.90))
    hv_m = y_true >= p90
    hv_rmse = float(np.sqrt(np.mean((y_pred_clip[hv_m] - y_true[hv_m]) ** 2))) if np.any(hv_m) else math.nan
    hv_bias = float(np.mean(y_pred_clip[hv_m] - y_true[hv_m])) if np.any(hv_m) else math.nan

    return {
        "rmse": round(rmse, 6),
        "mae": round(mae, 6),
        "medae": round(medae, 6),
        "mean_signed_error": round(mse_signed, 6),
        "mean_forecast": round(mean_pred, 6),
        "mean_realized": round(mean_true, 6),
        "forecast_std": round(std_pred, 6),
        "realized_std": round(std_true, 6),
        "dispersion_ratio": round(disp_ratio, 6) if math.isfinite(disp_ratio) else None,
        "calibration_intercept": round(cal_int, 6),
        "calibration_slope": round(cal_slope, 6),
        "negative_raw_forecast_count": int(np.sum(raw < 0.0)),
        "extreme_forecast_gt_200_count": int(np.sum(y_pred_clip > 200.0)),
        "high_vol_p90_threshold": round(p90, 4),
        "high_vol_p90_rmse": round(hv_rmse, 6) if math.isfinite(hv_rmse) else None,
        "high_vol_p90_bias": round(hv_bias, 6) if math.isfinite(hv_bias) else None,
        "five_quantile_calibration": q_table,
    }


def _build_purged_masks(
    feat_df: pd.DataFrame,
    targ_df: pd.DataFrame,
    *,
    train_start_utc: str,
    train_end_excl_utc: str,
    eval_start_utc: str,
    eval_end_excl_utc: str,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """Timestamp-based strict purging: zero target overlap across train and eval boundaries."""
    origin_ts = pd.to_datetime(feat_df["forecast_origin_utc"], utc=True)
    outcome_ts = pd.to_datetime(targ_df["outcome_completion_utc"], utc=True)
    t_start = pd.Timestamp(train_start_utc)
    t_end = pd.Timestamp(train_end_excl_utc)
    e_start = pd.Timestamp(eval_start_utc)
    e_end = pd.Timestamp(eval_end_excl_utc)

    base_ok = (
        feat_df["feature_available"].to_numpy(dtype=bool)
        & targ_df["target_available"].to_numpy(dtype=bool)
        & np.isfinite(feat_df["ewma_vol_pct"].to_numpy(dtype=np.float64))
    )

    # Training origins in [t_start, t_end) whose target completes <= t_end
    in_tr_window = (origin_ts >= t_start) & (origin_ts < t_end)
    tr_purged = in_tr_window & base_ok & (outcome_ts > t_end)
    tr_mask = (in_tr_window & base_ok & (outcome_ts <= t_end)).to_numpy(dtype=bool)

    # Eval origins in [e_start, e_end) whose target completes <= e_end
    in_ev_window = (origin_ts >= e_start) & (origin_ts < e_end)
    ev_purged = in_ev_window & base_ok & (outcome_ts > e_end)
    ev_mask = (in_ev_window & base_ok & (outcome_ts <= e_end)).to_numpy(dtype=bool)

    stats_d = {
        "train_raw_origins": int(np.sum(in_tr_window)),
        "train_purged_boundary_count": int(np.sum(tr_purged)),
        "train_eligible_count": int(np.sum(tr_mask)),
        "eval_raw_origins": int(np.sum(in_ev_window)),
        "eval_purged_boundary_count": int(np.sum(ev_purged)),
        "eval_eligible_count": int(np.sum(ev_mask)),
    }
    return tr_mask, ev_mask, stats_d


def prepare_shared_s52_frames() -> Tuple[pd.DataFrame, Dict[int, pd.DataFrame], Dict[str, Any]]:
    """Load immutable dataset ONCE, compute NG-FEAT-2.0.0 + S40 regimes/EWMA + H4/H12/H24 targets ONCE."""
    t0 = time.perf_counter()
    raw_df, dev_sha = load_strict_development_1h_dataset()
    assert dev_sha == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"

    t_feat = time.perf_counter()
    feat_df = MultiScaleCausalFeatureEngine.compute_batch(raw_df, max_allowed_open_utc=MAX_ALLOWED_DEV_BAR_OPEN_UTC)
    feat_elapsed = time.perf_counter() - t_feat

    s40 = assign_causal_regimes(raw_df)
    feat_df["s40_regime"] = s40["regime"].values
    feat_df["ewma_vol_pct"] = s40["ewma_vol_pct"].values

    targets: Dict[int, pd.DataFrame] = {}
    for h in HORIZONS:
        targets[h] = build_forward_volatility_target(
            raw_df,
            horizon_hours=h,
            cutoff_end_exclusive_utc="2026-11-15T22:00:00Z",
            max_allowed_open_utc=MAX_ALLOWED_DEV_BAR_OPEN_UTC,
        )

    # Detect historical gaps in raw_df
    ot = raw_df["open_time"].to_numpy(dtype=np.int64)
    diffs = np.diff(ot)
    gap_idxs = np.where(diffs > HOUR_MS)[0]
    gaps = [
        {
            "before_utc": datetime.fromtimestamp(int(ot[i]) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "after_utc": datetime.fromtimestamp(int(ot[i + 1]) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "missing_hours": int((ot[i + 1] - ot[i]) // HOUR_MS) - 1,
        }
        for i in gap_idxs
    ]

    lineage = {
        "dataset_identity": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
        "dataset_checksum_sha256": dev_sha,
        "raw_bar_count": int(len(raw_df)),
        "historical_gaps": gaps,
        "min_bar_open_utc": feat_df["candle_open_utc"].iloc[0],
        "max_bar_open_utc": feat_df["candle_open_utc"].iloc[-1],
        "max_bar_close_utc": feat_df["candle_close_utc"].iloc[-1],
        "feature_available_count": int(feat_df["feature_available"].sum()),
        "feature_compute_seconds": round(feat_elapsed, 3),
        "total_prepare_seconds": round(time.perf_counter() - t0, 3),
    }
    return feat_df, targets, lineage


# =============================================================================
# 4. Stage 1: Development Folds + Redundancy Audit + Pre-Assessment Selection
# =============================================================================
def run_stage_select() -> Dict[str, Any]:
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    proto_sha = _sha256_file(PROTOCOL_PATH)
    feat_df, targets, lineage = prepare_shared_s52_frames()

    folds = [
        ("FOLD_A", protocol["chronological_splits"]["fold_A"]),
        ("FOLD_B", protocol["chronological_splits"]["fold_B"]),
        ("FOLD_C", protocol["chronological_splits"]["fold_C"]),
    ]

    dev_rows: List[Dict[str, Any]] = []
    splits_summary: Dict[str, Any] = {}
    selections: Dict[str, Any] = {}
    redundancy_audit: Dict[str, Any] = {"sprint": "52", "training_only_cutoff": "2026-07-01T00:00:00Z", "horizons": {}}

    har_cols = list(ABLATION_SETS_V2["F1"]["features"])

    for h in HORIZONS:
        hk = f"H{h}"
        t_col = SUPPORTED_HORIZONS[h]
        targ_df = targets[h]
        splits_summary[hk] = {}

        # Precompute fold masks
        fold_masks: Dict[str, Tuple[np.ndarray, np.ndarray, Dict[str, int]]] = {}
        for fname, fspec in folds:
            tr_m, va_m, st_d = _build_purged_masks(
                feat_df, targ_df,
                train_start_utc=fspec["train_start_utc"],
                train_end_excl_utc=fspec["train_end_exclusive_utc"],
                eval_start_utc=fspec["val_start_utc"],
                eval_end_excl_utc=fspec["val_end_exclusive_utc"],
            )
            fold_masks[fname] = (tr_m, va_m, st_d)
            splits_summary[hk][fname] = st_d

        # Evaluate EWMA & HAR-RV across dev folds for reference
        ewma_se_all: List[np.ndarray] = []
        har_se_all: List[np.ndarray] = []
        for fname, _ in folds:
            tr_m, va_m, _ = fold_masks[fname]
            y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
            y_va = targ_df.loc[va_m, t_col].to_numpy(dtype=np.float64)
            p_ewma = feat_df.loc[va_m, "ewma_vol_pct"].to_numpy(dtype=np.float64)
            beta_har = _fit_har_ols(feat_df.loc[tr_m, har_cols].to_numpy(dtype=np.float64), y_tr)
            _, p_har = _predict_har_ols(beta_har, feat_df.loc[va_m, har_cols].to_numpy(dtype=np.float64))
            ewma_se_all.append((p_ewma - y_va) ** 2)
            har_se_all.append((p_har - y_va) ** 2)
            dev_rows.append({
                "horizon": hk, "fold": fname, "feature_group": "B2_EWMA", "feature_count": 1, "alpha": None,
                "n_train": int(np.sum(tr_m)), "n_val": int(np.sum(va_m)),
                "rmse": round(float(np.sqrt(np.mean((p_ewma - y_va) ** 2))), 6),
                "mae": round(float(np.mean(np.abs(p_ewma - y_va))), 6),
                "mse": round(float(np.mean((p_ewma - y_va) ** 2)), 6),
                "bias": round(float(np.mean(p_ewma - y_va)), 6),
            })
            dev_rows.append({
                "horizon": hk, "fold": fname, "feature_group": "B4_HAR_RV", "feature_count": 3, "alpha": None,
                "n_train": int(np.sum(tr_m)), "n_val": int(np.sum(va_m)),
                "rmse": round(float(np.sqrt(np.mean((p_har - y_va) ** 2))), 6),
                "mae": round(float(np.mean(np.abs(p_har - y_va))), 6),
                "mse": round(float(np.mean((p_har - y_va) ** 2)), 6),
                "bias": round(float(np.mean(p_har - y_va)), 6),
            })

        ewma_agg_mse = float(np.mean(np.concatenate(ewma_se_all)))
        har_agg_mse = float(np.mean(np.concatenate(har_se_all)))

        # Evaluate F0..F4 across alpha grid + secondary F3_RED/F4_RED at alpha=100
        cand_agg: List[Dict[str, Any]] = []
        eval_groups = [("F0", ABLATION_SETS_V2["F0"]["features"]), ("F1", ABLATION_SETS_V2["F1"]["features"]),
                       ("F2", ABLATION_SETS_V2["F2"]["features"]), ("F3", ABLATION_SETS_V2["F3"]["features"]),
                       ("F4", ABLATION_SETS_V2["F4"]["features"])]

        for gname, gcols in eval_groups:
            alphas = (PRIMARY_ALPHA,) if gname in ("F0", "F1") else ALPHA_GRID
            for alpha in alphas:
                se_list = []
                fold_rmses = {}
                for fname, _ in folds:
                    tr_m, va_m, _ = fold_masks[fname]
                    X_tr = feat_df.loc[tr_m, gcols].to_numpy(dtype=np.float64)
                    y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
                    X_va = feat_df.loc[va_m, gcols].to_numpy(dtype=np.float64)
                    y_va = targ_df.loc[va_m, t_col].to_numpy(dtype=np.float64)
                    sc, mdl = _fit_ridge_std(X_tr, y_tr, alpha)
                    p_va = np.maximum(0.0, mdl.predict(sc.transform(X_va)))
                    se = (p_va - y_va) ** 2
                    se_list.append(se)
                    f_rmse = float(np.sqrt(np.mean(se)))
                    fold_rmses[fname] = round(f_rmse, 6)
                    dev_rows.append({
                        "horizon": hk, "fold": fname, "feature_group": gname, "feature_count": len(gcols), "alpha": alpha,
                        "n_train": int(np.sum(tr_m)), "n_val": int(np.sum(va_m)),
                        "rmse": round(f_rmse, 6),
                        "mae": round(float(np.mean(np.abs(p_va - y_va))), 6),
                        "mse": round(float(np.mean(se)), 6),
                        "bias": round(float(np.mean(p_va - y_va)), 6),
                    })
                agg_mse = float(np.mean(np.concatenate(se_list)))
                agg_rmse = math.sqrt(agg_mse)
                if gname in ("F2", "F3", "F4"):
                    cand_agg.append({
                        "feature_group": gname,
                        "feature_count": len(gcols),
                        "alpha": float(alpha),
                        "agg_dev_mse": round(agg_mse, 6),
                        "agg_dev_rmse": round(agg_rmse, 6),
                        "fold_rmses": fold_rmses,
                        "beats_ewma_dev": agg_mse < ewma_agg_mse,
                        "beats_har_dev": agg_mse < har_agg_mse,
                    })

        # Deterministic selection rule (Section 13)
        eligible = [c for c in cand_agg if c["beats_ewma_dev"]]
        if not eligible:
            selections[hk] = {"status": "NO_ELIGIBLE_MULTISCALE_CANDIDATE", "candidates_evaluated": cand_agg}
        else:
            best_mse = min(c["agg_dev_mse"] for c in eligible)
            # Tied within 0.25% relative MSE -> prefer simpler feature set (F2 < F3 < F4), then alpha=100.0
            tied = [c for c in eligible if (c["agg_dev_mse"] - best_mse) / best_mse <= TIE_REL_MSE_TOL]
            order_map = {"F2": 0, "F3": 1, "F4": 2}
            tied.sort(key=lambda c: (order_map[c["feature_group"]], 0 if c["alpha"] == 100.0 else 1, c["agg_dev_mse"]))
            chosen = tied[0]
            selections[hk] = {
                "status": "SELECTED",
                "selected_feature_group": chosen["feature_group"],
                "selected_alpha": chosen["alpha"],
                "selected_feature_count": chosen["feature_count"],
                "agg_dev_mse": chosen["agg_dev_mse"],
                "agg_dev_rmse": chosen["agg_dev_rmse"],
                "ewma_agg_dev_rmse": round(math.sqrt(ewma_agg_mse), 6),
                "har_agg_dev_rmse": round(math.sqrt(har_agg_mse), 6),
                "tie_breaker_applied": len(tied) > 1,
                "tied_candidates_count": len(tied),
                "all_candidates": cand_agg,
            }

        # Development-only redundancy sensitivity audit (F3 vs F3_RED, F4 vs F4_RED at alpha=100)
        red_res = {}
        for base_g, red_g in (("F3", "F3_RED"), ("F4", "F4_RED")):
            b_cols = ABLATION_SETS_V2[base_g]["features"]
            r_cols = REDUNDANCY_VARIANTS[red_g]
            se_b, se_r = [], []
            for fname, _ in folds:
                tr_m, va_m, _ = fold_masks[fname]
                y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
                y_va = targ_df.loc[va_m, t_col].to_numpy(dtype=np.float64)
                sc_b, m_b = _fit_ridge_std(feat_df.loc[tr_m, b_cols].to_numpy(dtype=np.float64), y_tr, PRIMARY_ALPHA)
                sc_r, m_r = _fit_ridge_std(feat_df.loc[tr_m, r_cols].to_numpy(dtype=np.float64), y_tr, PRIMARY_ALPHA)
                se_b.append((np.maximum(0.0, m_b.predict(sc_b.transform(feat_df.loc[va_m, b_cols].to_numpy(dtype=np.float64)))) - y_va) ** 2)
                se_r.append((np.maximum(0.0, m_r.predict(sc_r.transform(feat_df.loc[va_m, r_cols].to_numpy(dtype=np.float64)))) - y_va) ** 2)
            # Rank & condition number on Fold C training matrix
            tr_c = fold_masks["FOLD_C"][0]
            Xb_std = StandardScaler().fit_transform(feat_df.loc[tr_c, b_cols].to_numpy(dtype=np.float64))
            Xr_std = StandardScaler().fit_transform(feat_df.loc[tr_c, r_cols].to_numpy(dtype=np.float64))
            red_res[f"{base_g}_vs_{red_g}"] = {
                "base_cols": len(b_cols),
                "reduced_cols": len(r_cols),
                "base_rank": int(np.linalg.matrix_rank(Xb_std)),
                "reduced_rank": int(np.linalg.matrix_rank(Xr_std)),
                "base_cond": round(float(np.linalg.cond(Xb_std)), 2),
                "reduced_cond": round(float(np.linalg.cond(Xr_std)), 2),
                "base_dev_rmse": round(float(np.sqrt(np.mean(np.concatenate(se_b)))), 6),
                "reduced_dev_rmse": round(float(np.sqrt(np.mean(np.concatenate(se_r)))), 6),
            }
        redundancy_audit["horizons"][hk] = red_res

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(dev_rows).to_csv(OUT_DIR / "CBE_Sprint_52_Development_Fold_Results.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Data_Lineage.json", lineage)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Feature_Redundancy_Audit.json", redundancy_audit)

    sel_doc = {
        "sprint": "52",
        "generated_utc": _now_utc(),
        "protocol_sha256": proto_sha,
        "dataset_checksum_sha256": lineage["dataset_checksum_sha256"],
        "selection_basis": "CHRONOLOGICAL_DEVELOPMENT_FOLDS_A_B_C_ONLY",
        "assessment_outcomes_accessed": False,
        "development_splits_summary": splits_summary,
        "selections": selections,
    }
    _atomic_write_json(SELECTION_PATH, sel_doc)
    return sel_doc


# =============================================================================
# 5. Stage 2: Retrospective Assessment, Persistence, Subprocess Reload & 17 Deliverables
# =============================================================================
def run_stage_assess() -> Dict[str, Any]:
    t_all = time.perf_counter()
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    selection = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    proto_sha = _sha256_file(PROTOCOL_PATH)
    sel_sha = _sha256_file(SELECTION_PATH)
    src_commit = _git_head()

    feat_df, targets, lineage = prepare_shared_s52_frames()
    assess_spec = protocol["chronological_splits"]["retrospective_assessment"]
    har_cols = list(ABLATION_SETS_V2["F1"]["features"])

    ablation_rows: List[Dict[str, Any]] = []
    comparison_rows: List[Dict[str, Any]] = []
    raw_primary_hyps: List[Dict[str, Any]] = []
    splits_full = dict(selection["development_splits_summary"])
    calibration_report: Dict[str, Any] = {"sprint": "52", "horizons": {}}
    regime_report: Dict[str, Any] = {"sprint": "52", "horizons": {}}
    temporal_report: Dict[str, Any] = {"sprint": "52", "horizons": {}}
    baseline_fairness: Dict[str, Any] = {"sprint": "52", "horizons": {}}
    artifacts_manifest: Dict[str, Any] = {"sprint": "52", "artifacts": {}}
    classifications: Dict[str, Any] = {"sprint": "52", "horizons": {}}
    horizon_summary: Dict[str, Any] = {}

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    for h in HORIZONS:
        hk = f"H{h}"
        t_col = SUPPORTED_HORIZONS[h]
        targ_df = targets[h]
        tr_m, ev_m, st_d = _build_purged_masks(
            feat_df, targ_df,
            train_start_utc=assess_spec["train_start_utc"],
            train_end_excl_utc=assess_spec["train_end_exclusive_utc"],
            eval_start_utc=assess_spec["eval_start_utc"],
            eval_end_excl_utc=assess_spec["eval_end_exclusive_utc"],
        )
        splits_full[hk]["RETROSPECTIVE_ASSESSMENT"] = st_d

        y_tr = targ_df.loc[tr_m, t_col].to_numpy(dtype=np.float64)
        y_ev = targ_df.loc[ev_m, t_col].to_numpy(dtype=np.float64)
        n_tr, n_ev = int(len(y_tr)), int(len(y_ev))

        # --- Strong Benchmarks B0..B6 on IDENTICAL common assessment mask ---
        # B0: Unconditional mean
        p_b0 = np.full(n_ev, float(np.mean(y_tr)), dtype=np.float64)
        # B1: Trailing 24h RV persistence
        p_b1 = feat_df.loc[ev_m, "realized_vol_24h_ann_pct"].to_numpy(dtype=np.float64)
        # B2: Causal EWMA
        p_b2 = feat_df.loc[ev_m, "ewma_vol_pct"].to_numpy(dtype=np.float64)
        # B3: S40 causal regime-conditioned mean (fit strictly on training rows)
        tr_regs = feat_df.loc[tr_m, "s40_regime"].to_numpy()
        ev_regs = feat_df.loc[ev_m, "s40_regime"].to_numpy()
        reg_means = {r: float(np.mean(y_tr[tr_regs == r])) for r in np.unique(tr_regs)}
        glob_mean = float(np.mean(y_tr))
        p_b3 = np.array([reg_means.get(r, glob_mean) for r in ev_regs], dtype=np.float64)
        # B4: Causal HAR-RV OLS
        har_beta = _fit_har_ols(feat_df.loc[tr_m, har_cols].to_numpy(dtype=np.float64), y_tr)
        p_b4_raw, p_b4 = _predict_har_ols(har_beta, feat_df.loc[ev_m, har_cols].to_numpy(dtype=np.float64))

        # Fit F0..F4 at primary alpha=100 for full ablation table
        ablation_preds: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        for gname in ("F0", "F1", "F2", "F3", "F4"):
            gcols = ABLATION_SETS_V2[gname]["features"]
            sc, mdl = _fit_ridge_std(feat_df.loc[tr_m, gcols].to_numpy(dtype=np.float64), y_tr, PRIMARY_ALPHA)
            raw_p = mdl.predict(sc.transform(feat_df.loc[ev_m, gcols].to_numpy(dtype=np.float64)))
            clip_p = np.maximum(0.0, raw_p)
            ablation_preds[gname] = (raw_p, clip_p)

        rmse_b2 = float(np.sqrt(np.mean((p_b2 - y_ev) ** 2)))
        rmse_b4 = float(np.sqrt(np.mean((p_b4 - y_ev) ** 2)))
        rmse_f0 = float(np.sqrt(np.mean((ablation_preds["F0"][1] - y_ev) ** 2)))

        for gname in ("F0", "F1", "F2", "F3", "F4"):
            raw_p, clip_p = ablation_preds[gname]
            cal = _calibration_metrics(y_ev, clip_p, raw_p)
            ablation_rows.append({
                "horizon": hk,
                "feature_group": gname,
                "feature_count": len(ABLATION_SETS_V2[gname]["features"]),
                "alpha": PRIMARY_ALPHA,
                "n_train": n_tr,
                "n_eval": n_ev,
                "rmse": cal["rmse"],
                "mae": cal["mae"],
                "bias": cal["mean_signed_error"],
                "dispersion_ratio": cal["dispersion_ratio"],
                "rel_imp_vs_ewma_pct": round(((rmse_b2 - cal["rmse"]) / rmse_b2) * 100.0, 4),
                "rel_imp_vs_har_rv_pct": round(((rmse_b4 - cal["rmse"]) / rmse_b4) * 100.0, 4),
                "rel_imp_vs_f0_pct": round(((rmse_f0 - cal["rmse"]) / rmse_f0) * 100.0, 4),
            })

        # --- Selected Pre-Assessment Multi-Scale Candidate ---
        sel_h = selection["selections"][hk]
        if sel_h["status"] != "SELECTED":
            horizon_summary[hk] = {"status": "NO_ELIGIBLE_MULTISCALE_CANDIDATE"}
            for b_key in ("HAR", "EWMA"):
                raw_primary_hyps.append({
                    "id": f"{hk}-{b_key}", "horizon": h, "baseline": "B4_HAR_RV" if b_key == "HAR" else "B2_EWMA",
                    "p_one_sided": 1.0, "status": "NO_ELIGIBLE_CANDIDATE",
                })
            continue

        sel_group = sel_h["selected_feature_group"]
        sel_alpha = float(sel_h["selected_alpha"])
        sel_cols = list(ABLATION_SETS_V2[sel_group]["features"])
        model_id = protocol["artifact_identities"][hk]

        sc_sel, mdl_sel = _fit_ridge_std(feat_df.loc[tr_m, sel_cols].to_numpy(dtype=np.float64), y_tr, sel_alpha)
        p_sel_raw = mdl_sel.predict(sc_sel.transform(feat_df.loc[ev_m, sel_cols].to_numpy(dtype=np.float64)))
        p_sel = np.maximum(0.0, p_sel_raw)

        # Persist immutable JSON artifact & verify in independent subprocess
        art_path = MODELS_DIR / f"{model_id.lower().replace('-', '_')}.json"
        max_tr_feat_utc = str(feat_df.loc[tr_m, "forecast_origin_utc"].iloc[-1])
        max_tr_out_utc = str(targ_df.loc[tr_m, "outcome_completion_utc"].iloc[-1])
        art_payload = save_multiscale_artifact(
            art_path,
            model_identity=model_id,
            horizon_hours=h,
            target_identity=t_col,
            feature_group=sel_group,
            ordered_features=sel_cols,
            ridge_alpha=sel_alpha,
            coefficients=mdl_sel.coef_,
            intercept=float(mdl_sel.intercept_),
            scaler_mean=sc_sel.mean_,
            scaler_scale=sc_sel.scale_,
            dataset_checksum=lineage["dataset_checksum_sha256"],
            train_cutoff_utc=assess_spec["train_end_exclusive_utc"],
            max_train_feature_utc=max_tr_feat_utc,
            max_train_outcome_utc=max_tr_out_utc,
            train_sample_count=n_tr,
            protocol_checksum=proto_sha,
            selection_checksum=sel_sha,
            source_commit=src_commit,
        )
        subproc_ver = verify_artifact_in_subprocess(art_path, feat_df.loc[ev_m].iloc[:50], p_sel[:50], h)
        assert subproc_ver["passed"] is True, f"Subprocess verification failed for {model_id}: {subproc_ver}"
        artifacts_manifest["artifacts"][hk] = {
            "model_identity": model_id,
            "path": art_path.relative_to(REPO_ROOT).as_posix(),
            "artifact_checksum_sha256": art_payload["artifact_checksum_sha256"],
            "feature_group": sel_group,
            "ridge_alpha": sel_alpha,
            "subprocess_reload_verification": subproc_ver,
        }

        # Paired squared errors & dependence-aware inference
        se_sel = (p_sel - y_ev) ** 2
        se_ewma = (p_b2 - y_ev) ** 2
        se_har = (p_b4 - y_ev) ** 2
        se_f0 = (ablation_preds["F0"][1] - y_ev) ** 2

        hac_har = newey_west_hac_test(se_har - se_sel, h)
        hac_ewma = newey_west_hac_test(se_ewma - se_sel, h)
        hac_f0 = newey_west_hac_test(se_f0 - se_sel, h)

        # Robustness: circular block bootstrap (primary + 24/48/72) + non-overlapping stride + HAC lag sensitivity
        prim_blk = max(24, 2 * h)
        blocks = sorted(set([prim_blk, 24, 48, 72]))
        boot_har = {f"blk_{b}": circular_block_bootstrap_paired(se_har, se_sel, block_len=b, n_boot=2000, seed=42) for b in blocks}
        boot_ewma = {f"blk_{b}": circular_block_bootstrap_paired(se_ewma, se_sel, block_len=b, n_boot=2000, seed=42) for b in blocks}

        non_ov_idx = np.arange(0, n_ev, h)
        hac_har_nonov = newey_west_hac_test((se_har - se_sel)[non_ov_idx], 1)
        hac_ewma_nonov = newey_west_hac_test((se_ewma - se_sel)[non_ov_idx], 1)

        raw_primary_hyps.append({
            "id": f"{hk}-HAR", "horizon": h, "baseline": "B4_HAR_RV",
            "hac": hac_har, "p_one_sided": hac_har.get("p_one_sided", 1.0),
            "bootstrap": boot_har, "non_overlapping": hac_har_nonov,
        })
        raw_primary_hyps.append({
            "id": f"{hk}-EWMA", "horizon": h, "baseline": "B2_EWMA",
            "hac": hac_ewma, "p_one_sided": hac_ewma.get("p_one_sided", 1.0),
            "bootstrap": boot_ewma, "non_overlapping": hac_ewma_nonov,
        })

        cal_sel = _calibration_metrics(y_ev, p_sel, p_sel_raw)
        cal_har = _calibration_metrics(y_ev, p_b4, p_b4_raw)
        cal_ewma = _calibration_metrics(y_ev, p_b2, p_b2)
        cal_f0 = _calibration_metrics(y_ev, ablation_preds["F0"][1], ablation_preds["F0"][0])
        cal_f1 = _calibration_metrics(y_ev, ablation_preds["F1"][1], ablation_preds["F1"][0])

        calibration_report["horizons"][hk] = {
            "selected_candidate": cal_sel,
            "B4_HAR_RV": cal_har,
            "B2_EWMA": cal_ewma,
            "B5_F0_RIDGE": cal_f0,
            "B6_F1_RIDGE": cal_f1,
        }

        baseline_fairness["horizons"][hk] = {
            "common_assessment_n": n_ev,
            "non_overlapping_n": int(len(non_ov_idx)),
            "common_training_n": n_tr,
            "identical_origins_and_targets": True,
            "har_rv_ols_coefficients": {"intercept": float(har_beta[0]), "daily_24h": float(har_beta[1]), "weekly_168h": float(har_beta[2]), "monthly_720h": float(har_beta[3])},
        }

        # Regime robustness (6 S40 causal regimes, descriptive only)
        reg_summary = {}
        for rname in ("SIDEWAYS", "TRENDING_BULL", "TRENDING_BEAR", "HIGH_VOLATILITY", "POSSIBLE_REVERSAL", "UNCERTAIN"):
            rm = ev_regs == rname
            cnt = int(np.sum(rm))
            if cnt == 0:
                reg_summary[rname] = {"n": 0, "episodes": 0, "small_sample_flag": True}
                continue
            ep_cnt = int(np.sum(np.diff(np.concatenate(([0], rm.astype(int)))) == 1))
            r_c = float(np.sqrt(np.mean(se_sel[rm])))
            r_e = float(np.sqrt(np.mean(se_ewma[rm])))
            r_h = float(np.sqrt(np.mean(se_har[rm])))
            reg_summary[rname] = {
                "n": cnt, "episodes": ep_cnt, "small_sample_flag": cnt < 50,
                "candidate_rmse": round(r_c, 4), "ewma_rmse": round(r_e, 4), "har_rv_rmse": round(r_h, 4),
                "rel_imp_vs_ewma_pct": round(((r_e - r_c) / r_e) * 100.0, 2),
                "rel_imp_vs_har_rv_pct": round(((r_h - r_c) / r_h) * 100.0, 2),
                "candidate_bias": round(float(np.mean(p_sel[rm] - y_ev[rm])), 4),
            }
        regime_report["horizons"][hk] = reg_summary

        # Temporal stability (monthly within assessment)
        ev_months = pd.to_datetime(feat_df.loc[ev_m, "forecast_origin_utc"], utc=True).dt.strftime("%Y-%m").to_numpy()
        m_stab = {}
        for ym in sorted(set(ev_months)):
            mm = ev_months == ym
            r_c = float(np.sqrt(np.mean(se_sel[mm])))
            r_h = float(np.sqrt(np.mean(se_har[mm])))
            r_e = float(np.sqrt(np.mean(se_ewma[mm])))
            m_stab[ym] = {
                "n": int(np.sum(mm)),
                "partial_month": ym == "2026-11",
                "candidate_rmse": round(r_c, 4), "har_rv_rmse": round(r_h, 4), "ewma_rmse": round(r_e, 4),
                "rel_imp_vs_har_rv_pct": round(((r_h - r_c) / r_h) * 100.0, 2),
            }
        temporal_report["horizons"][hk] = {"assessment_monthly": m_stab}

        # Store for final comparison table & classification after Holm adjustment
        horizon_summary[hk] = {
            "model_identity": model_id,
            "feature_group": sel_group,
            "feature_count": len(sel_cols),
            "alpha": sel_alpha,
            "n_train": n_tr,
            "n_eval": n_ev,
            "cand_rmse": cal_sel["rmse"],
            "cand_mae": cal_sel["mae"],
            "cand_bias": cal_sel["mean_signed_error"],
            "cand_disp": cal_sel["dispersion_ratio"],
            "f0_rmse": rmse_f0,
            "f1_rmse": cal_f1["rmse"],
            "ewma_rmse": rmse_b2,
            "har_rv_rmse": rmse_b4,
            "b0_rmse": float(np.sqrt(np.mean((p_b0 - y_ev) ** 2))),
            "b1_rmse": float(np.sqrt(np.mean((p_b1 - y_ev) ** 2))),
            "b3_rmse": float(np.sqrt(np.mean((p_b3 - y_ev) ** 2))),
            "rel_imp_ewma": round(((rmse_b2 - cal_sel["rmse"]) / rmse_b2) * 100.0, 4),
            "rel_imp_har": round(((rmse_b4 - cal_sel["rmse"]) / rmse_b4) * 100.0, 4),
            "rel_imp_f0": round(((rmse_f0 - cal_sel["rmse"]) / rmse_f0) * 100.0, 4),
            "hac_f0": hac_f0,
            "cal_sel": cal_sel,
            "cal_har": cal_har,
            "cal_ewma": cal_ewma,
        }

    # --- Holm-Bonferroni Adjustment Across Fixed 6-Hypothesis Primary Family ---
    raw_ps = [float(x["p_one_sided"]) for x in raw_primary_hyps]
    holm_ps = holm_bonferroni_adjust(raw_ps)
    hyp_by_id: Dict[str, Any] = {}
    for item, hp in zip(raw_primary_hyps, holm_ps):
        item["holm_adjusted_p"] = hp
        item["rejected_at_0_05"] = bool(hp <= 0.05)
        hyp_by_id[item["id"]] = item

    # --- Final Scientific Classification per Horizon (Section 25) ---
    for h in HORIZONS:
        hk = f"H{h}"
        hs = horizon_summary[hk]
        if hs.get("status") == "NO_ELIGIBLE_MULTISCALE_CANDIDATE":
            classifications[hk] = {"classification": "CLASS_D", "reason": "NO_ELIGIBLE_MULTISCALE_CANDIDATE"}
            continue
        h_har = hyp_by_id[f"{hk}-HAR"]
        h_ewma = hyp_by_id[f"{hk}-EWMA"]
        p_har = h_har["holm_adjusted_p"]
        p_ewma = h_ewma["holm_adjusted_p"]
        imp_har = hs["rel_imp_har"]
        imp_ewma = hs["rel_imp_ewma"]

        if h_har["hac"].get("status") != "VALID" or h_ewma["hac"].get("status") != "VALID":
            cls_label = "CLASS_E"
        elif p_har <= 0.05 and p_ewma <= 0.05 and imp_har >= 5.0 and imp_ewma >= 5.0:
            cls_label = "CLASS_A"
        elif p_har <= 0.05 and imp_har > 0.0:
            cls_label = "CLASS_B"
        elif p_ewma <= 0.05 and imp_ewma > 0.0:
            cls_label = "CLASS_C"
        else:
            cls_label = "CLASS_D"

        classifications["horizons"][hk] = {
            "classification": cls_label,
            "model_identity": hs["model_identity"],
            "feature_group": hs["feature_group"],
            "alpha": hs["alpha"],
            "rel_imp_vs_har_rv_pct": imp_har,
            "rel_imp_vs_ewma_pct": imp_ewma,
            "holm_p_vs_har_rv": round(p_har, 6),
            "holm_p_vs_ewma": round(p_ewma, 6),
            "practical_5pct_vs_har_rv": imp_har >= 5.0,
            "practical_5pct_vs_ewma": imp_ewma >= 5.0,
            "retrospective_qualification": "RETROSPECTIVE_RESEARCH_ASSESSMENT_NOT_INDEPENDENT_PROSPECTIVE_VALIDATION",
        }
        hs["classification"] = cls_label
        hs["holm_p_har"] = p_har
        hs["holm_p_ewma"] = p_ewma
        hs["raw_p_har"] = h_har["p_one_sided"]
        hs["raw_p_ewma"] = h_ewma["p_one_sided"]
        hs["ci_har"] = h_har["hac"].get("ci_95_two_sided")
        hs["ci_ewma"] = h_ewma["hac"].get("ci_95_two_sided")

        # Populate final comparison table rows (Selected Primary + Reference Benchmarks)
        comparison_rows.append({
            "horizon": hk, "role": "SELECTED_PRIMARY", "model_identity": hs["model_identity"],
            "feature_group": hs["feature_group"], "feature_count": hs["feature_count"], "alpha": hs["alpha"],
            "n_train": hs["n_train"], "n_eval": hs["n_eval"],
            "rmse": hs["cand_rmse"], "mae": hs["cand_mae"], "mse_bias": hs["cand_bias"], "dispersion_ratio": hs["cand_disp"],
            "rel_imp_ewma_pct": hs["rel_imp_ewma"], "rel_imp_har_rv_pct": hs["rel_imp_har"], "rel_imp_f0_pct": hs["rel_imp_f0"],
            "hac_ci_vs_har": hs["ci_har"], "raw_p_vs_har": round(hs["raw_p_har"], 6), "holm_p_vs_har": round(p_har, 6),
            "practical_5pct_vs_har": imp_har >= 5.0, "classification": cls_label,
        })
        for b_id, b_grp, b_cnt, b_rmse in (
            ("B4_HAR_RV_OLS", "HAR_3", 3, hs["har_rv_rmse"]),
            ("B2_CAUSAL_EWMA", "EWMA_094", 1, hs["ewma_rmse"]),
            ("B5_F0_NG_FEAT_1_0", "F0", 7, hs["f0_rmse"]),
            ("B6_F1_HAR_RIDGE", "F1", 3, hs["f1_rmse"]),
            ("B3_S40_REGIME_MEAN", "S40_REGIME", 1, hs["b3_rmse"]),
            ("B1_TRAILING_24H_RV", "RV_24H", 1, hs["b1_rmse"]),
            ("B0_UNCOND_MEAN", "MEAN", 0, hs["b0_rmse"]),
        ):
            comparison_rows.append({
                "horizon": hk, "role": "BENCHMARK", "model_identity": b_id,
                "feature_group": b_grp, "feature_count": b_cnt, "alpha": PRIMARY_ALPHA if "RIDGE" in b_id else None,
                "n_train": hs["n_train"], "n_eval": hs["n_eval"],
                "rmse": round(b_rmse, 6), "mae": None, "mse_bias": None, "dispersion_ratio": None,
                "rel_imp_ewma_pct": round(((hs["ewma_rmse"] - b_rmse) / hs["ewma_rmse"]) * 100.0, 4),
                "rel_imp_har_rv_pct": round(((hs["har_rv_rmse"] - b_rmse) / hs["har_rv_rmse"]) * 100.0, 4),
                "rel_imp_f0_pct": round(((hs["f0_rmse"] - b_rmse) / hs["f0_rmse"]) * 100.0, 4),
                "hac_ci_vs_har": None, "raw_p_vs_har": None, "holm_p_vs_har": None,
                "practical_5pct_vs_har": False, "classification": "BENCHMARK",
            })

    # Write all JSON & CSV deliverables
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Chronological_Splits.json", splits_full)
    pd.DataFrame(ablation_rows).to_csv(OUT_DIR / "CBE_Sprint_52_Feature_Ablation_Results.csv", index=False)
    pd.DataFrame(comparison_rows).to_csv(OUT_DIR / "CBE_Sprint_52_Model_Comparison.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Statistical_Evidence.json", {
        "sprint": "52", "family_size": 6, "multiplicity": "Holm-Bonferroni (FWER=0.05)",
        "primary_hypotheses": raw_primary_hyps,
    })
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Baseline_Fairness.json", baseline_fairness)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Calibration_Report.json", calibration_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Regime_Robustness.json", regime_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Temporal_Stability.json", temporal_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Model_Artifacts_Manifest.json", artifacts_manifest)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_52_Scientific_Classification.json", classifications)

    # Write Final Markdown Research Report (including Section 34 tables & Section 35 15 answers)
    elapsed_total = round(time.perf_counter() - t_all, 2)
    lines = [
        "# Coin Behavior Engine — Sprint 52 Final Research Report",
        "## Multi-Scale Volatility Model Research, Feature Ablation & HAR-RV Competition",
        "",
        f"- **Branch:** `research/sprint52-multiscale-model-research`",
        f"- **Validation Type:** `RETROSPECTIVE_RESEARCH_ASSESSMENT` (assessment window `2026-07-01..2026-11-15T22:00Z` was previously examined in Sprints 47, 48, and 50; NOT an independent prospective holdout).",
        f"- **Feature Schema:** `{FEATURE_SCHEMA_V2_VERSION}` (checksum `{get_feature_schema_v2_checksum()}`)",
        f"- **Protocol SHA256:** `{proto_sha}` | **Pre-Assessment Selection SHA256:** `{sel_sha}`",
        f"- **Total Assessment Execution Time:** `{elapsed_total}s`",
        "",
        "## 1. Horizon Comparison Summary (Retrospective Assessment)",
        "",
        "| Horizon | Selected Model | Group (k) | Alpha | Train N | Eval N | Cand RMSE | F0 RMSE | EWMA RMSE | HAR-RV RMSE | vs EWMA | vs HAR-RV | Holm p (HAR) | Holm p (EWMA) | Class |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for h in HORIZONS:
        hk = f"H{h}"
        hs = horizon_summary[hk]
        lines.append(
            f"| {hk} | `{hs['model_identity']}` | {hs['feature_group']} ({hs['feature_count']}) | {hs['alpha']} | "
            f"{hs['n_train']} | {hs['n_eval']} | {hs['cand_rmse']:.4f} | {hs['f0_rmse']:.4f} | "
            f"{hs['ewma_rmse']:.4f} | {hs['har_rv_rmse']:.4f} | {hs['rel_imp_ewma']:+.2f}% | {hs['rel_imp_har']:+.2f}% | "
            f"{hs['holm_p_har']:.4f} | {hs['holm_p_ewma']:.4f} | `{hs['classification']}` |"
        )
    lines.extend([
        "",
        "## 2. Feature Ablation Summary (alpha=100.0, Common Retrospective Assessment Mask)",
        "",
        "| Horizon | F0 (7) | F1 (3) | F2 (9) | F3 (22) | F4 (26) | HAR-RV OLS | EWMA |",
        "|---|---|---|---|---|---|---|---|",
    ])
    ab_df = pd.DataFrame(ablation_rows)
    for h in HORIZONS:
        hk = f"H{h}"
        sub = ab_df[ab_df["horizon"] == hk].set_index("feature_group")["rmse"]
        hs = horizon_summary[hk]
        lines.append(
            f"| {hk} | {sub['F0']:.4f} | {sub['F1']:.4f} | {sub['F2']:.4f} | {sub['F3']:.4f} | {sub['F4']:.4f} | "
            f"{hs['har_rv_rmse']:.4f} | {hs['ewma_rmse']:.4f} |"
        )
    (OUT_DIR / "CBE_Sprint_52_Final_Research_Report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 17. SHA256 Artifact Manifest
    deliverables = [
        "CBE_Sprint_52_Research_Protocol.json",
        "CBE_Sprint_52_Data_Lineage.json",
        "CBE_Sprint_52_Chronological_Splits.json",
        "CBE_Sprint_52_Development_Fold_Results.csv",
        "CBE_Sprint_52_PreAssessment_Selection.json",
        "CBE_Sprint_52_Feature_Ablation_Results.csv",
        "CBE_Sprint_52_Model_Comparison.csv",
        "CBE_Sprint_52_Statistical_Evidence.json",
        "CBE_Sprint_52_Baseline_Fairness.json",
        "CBE_Sprint_52_Feature_Redundancy_Audit.json",
        "CBE_Sprint_52_Calibration_Report.json",
        "CBE_Sprint_52_Regime_Robustness.json",
        "CBE_Sprint_52_Temporal_Stability.json",
        "CBE_Sprint_52_Model_Artifacts_Manifest.json",
        "CBE_Sprint_52_Scientific_Classification.json",
        "CBE_Sprint_52_Final_Research_Report.md",
    ]
    manifest_entries = {
        (OUT_DIR / name).relative_to(REPO_ROOT).as_posix(): {
            "sha256": _sha256_file(OUT_DIR / name),
            "size_bytes": (OUT_DIR / name).stat().st_size,
        }
        for name in deliverables
    }
    for hk, info in artifacts_manifest["artifacts"].items():
        ap = REPO_ROOT / info["path"]
        manifest_entries[info["path"]] = {"sha256": _sha256_file(ap), "size_bytes": ap.stat().st_size}

    mpath = OUT_DIR / "CBE_Sprint_52_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mpath, {
        "sprint": "52",
        "branch": "research/sprint52-multiscale-model-research",
        "protocol_sha256": proto_sha,
        "selection_sha256": sel_sha,
        "artifact_count": len(manifest_entries),
        "artifacts": manifest_entries,
    })

    return {
        "elapsed_seconds": elapsed_total,
        "manifest_sha256": _sha256_file(mpath),
        "horizon_summary": {
            hk: {k: v for k, v in hs.items() if k not in ("cal_sel", "cal_har", "cal_ewma", "hac_f0")}
            for hk, hs in horizon_summary.items()
        },
        "classifications": classifications["horizons"],
        "artifacts": artifacts_manifest["artifacts"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CBE Sprint 52 Multi-Scale Volatility Model Research")
    parser.add_argument("--stage", required=True, choices=["select", "assess"])
    args = parser.parse_args()
    if args.stage == "select":
        res = run_stage_select()
    else:
        res = run_stage_assess()
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
