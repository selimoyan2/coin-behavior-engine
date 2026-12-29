"""Master Sprint 54 — Extreme Volatility Probability Engine, Tail Calibration & Conformal Uncertainty.

Strictly offline scientific research module.
- ZERO protected outcome inspection (hard read-layer boundary <= 2026-11-15T22:00:00Z exclusive).
- ZERO model activation, ZERO production deployment, ZERO live trading.
- Reuses verified immutable dataset BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV,
  NG-FEAT-2.0.0 (F2), Sprint 52/53 utilities, and non-executable atomic JSON persistence.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression, QuantileRegressor, Ridge
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.preprocessing import StandardScaler

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.multiscale import (
    ABLATION_SETS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    get_feature_schema_v2_checksum,
)
from coin_behavior_engine.research.sprint52_multiscale_research import (
    HORIZONS,
    _atomic_write_json,
    _fit_ridge_std,
    _git_head,
    _now_utc,
    _sha256_file,
    circular_block_bootstrap_paired,
    holm_bonferroni_adjust,
    load_multiscale_artifact,
    newey_west_hac_test,
    predict_from_multiscale_artifact,
    prepare_shared_s52_frames,
)
from coin_behavior_engine.research.sprint53_volatility_distribution import (
    F2_COLS,
    HAR_COLS,
    winkler_interval_score,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint54_extreme_volatility_probability"
MODELS_DIR = OUT_DIR / "models"
PLOTS_DIR = OUT_DIR / "plots"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_54_Research_Protocol.json"
S52_MODELS_DIR = REPO_ROOT / "research_outputs" / "sprint52_multiscale_model_research" / "models"
S53_MODELS_DIR = REPO_ROOT / "research_outputs" / "sprint53_volatility_distribution" / "models"

PROB_ARTIFACT_SCHEMA = "CBE_EXTREME_VOL_PROB_ARTIFACT_1.0"
PROB_CLIP_LOW = 1e-6
PROB_CLIP_HIGH = 1.0 - 1e-6
RELIABILITY_BINS = [0.0, 0.02, 0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.0]
PRIMARY_BLOCKS = {4: 24, 12: 48, 24: 72}
SENSITIVITY_BLOCKS = {4: 48, 12: 96, 24: 144}
MIN_ISOTONIC_N = 1000
MIN_ISOTONIC_POS = 50
MIN_ASSESS_POS = 25
PRACTICAL_BSS_THRESHOLD = 0.05
BOOTSTRAP_B = 2000
BOOTSTRAP_SEED = 42

TRAIN_START_UTC = "2022-01-01T00:00:00Z"
CAL_START_UTC = "2026-01-01T00:00:00Z"
ASSESS_START_UTC = "2026-07-01T00:00:00Z"
ASSESS_END_EXCL_UTC = "2026-11-15T22:00:00Z"

KNOWN_REGIMES = (
    "SIDEWAYS",
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "HIGH_VOLATILITY",
    "POSSIBLE_REVERSAL",
    "UNCERTAIN",
)


# =============================================================================
# 1. Core Probabilistic Scoring, Calibration & Coherence Helpers
# =============================================================================
def clip_probabilities(p: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(p, dtype=np.float64), PROB_CLIP_LOW, PROB_CLIP_HIGH)


def safe_logit(p: np.ndarray) -> np.ndarray:
    pc = clip_probabilities(p)
    return np.log(pc / (1.0 - pc))


def safe_sigmoid(z: np.ndarray) -> np.ndarray:
    zc = np.clip(np.asarray(z, dtype=np.float64), -35.0, 35.0)
    return 1.0 / (1.0 + np.exp(-zc))


def brier_losses(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    return (np.asarray(p, dtype=np.float64) - np.asarray(y, dtype=np.float64)) ** 2


def log_losses(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    pc = clip_probabilities(p)
    yt = np.asarray(y, dtype=np.float64)
    return -(yt * np.log(pc) + (1.0 - yt) * np.log(1.0 - pc))


def enforce_probability_coherence(p90: np.ndarray, p95: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Enforce mandatory 0 <= P(E95) <= P(E90) <= 1 via deterministic midpoint pooling."""
    r90 = np.clip(np.asarray(p90, dtype=np.float64), 0.0, 1.0)
    r95 = np.clip(np.asarray(p95, dtype=np.float64), 0.0, 1.0)
    viol = r95 > r90
    raw_viol_count = int(np.sum(viol))
    max_viol = float(np.max(r95[viol] - r90[viol])) if raw_viol_count > 0 else 0.0

    c90 = r90.copy()
    c95 = r95.copy()
    if raw_viol_count > 0:
        mid = 0.5 * (r90[viol] + r95[viol])
        c90[viol] = mid
        c95[viol] = mid

    final_viol = int(np.sum(c95 > c90))
    return c90, c95, {
        "raw_violation_count": raw_viol_count,
        "raw_violation_rate": round(raw_viol_count / max(1, len(r90)), 6),
        "max_raw_violation": round(max_viol, 6),
        "final_violation_count": final_viol,
    }


def calibration_intercept_slope(y: np.ndarray, p: np.ndarray) -> Tuple[Optional[float], Optional[float]]:
    """Cox calibration intercept & slope: logit(P(Y=1)) = a + b * logit(p)."""
    yt = np.asarray(y, dtype=np.int64)
    if len(np.unique(yt)) < 2:
        return None, None
    logits = safe_logit(p).reshape(-1, 1)
    if float(np.std(logits)) < 1e-8:
        return None, None
    lr = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000)
    lr.fit(logits, yt)
    return round(float(lr.intercept_[0]), 6), round(float(lr.coef_[0, 0]), 6)


def reliability_diagnostics(y: np.ndarray, p: np.ndarray, bins: List[float] = RELIABILITY_BINS) -> Dict[str, Any]:
    yt = np.asarray(y, dtype=np.float64)
    pt = np.clip(np.asarray(p, dtype=np.float64), 0.0, 1.0)
    n = len(yt)
    ece = 0.0
    bin_rows = []
    for i in range(len(bins) - 1):
        lo, hi = bins[i], bins[i + 1]
        if i == len(bins) - 2:
            m = (pt >= lo) & (pt <= hi)
        else:
            m = (pt >= lo) & (pt < hi)
        cnt = int(np.sum(m))
        pos = int(np.sum(yt[m])) if cnt > 0 else 0
        mean_p = float(np.mean(pt[m])) if cnt > 0 else None
        obs_f = float(np.mean(yt[m])) if cnt > 0 else None
        if cnt > 0 and mean_p is not None and obs_f is not None:
            ece += (cnt / n) * abs(obs_f - mean_p)
        bin_rows.append({
            "bin_lower": lo,
            "bin_upper": hi,
            "count": cnt,
            "positive_count": pos,
            "mean_predicted_prob": round(mean_p, 6) if mean_p is not None else None,
            "observed_frequency": round(obs_f, 6) if obs_f is not None else None,
            "sparse_bin": cnt < 25,
        })
    return {
        "ece": round(float(ece), 6),
        "mean_predicted_prob": round(float(np.mean(pt)), 6),
        "observed_prevalence": round(float(np.mean(yt)), 6),
        "sharpness_std": round(float(np.std(pt)), 6),
        "bins": bin_rows,
    }


def evaluate_probability_metrics(y: np.ndarray, p: np.ndarray, bs_b0: float, bs_b1: float, bs_b2: float) -> Dict[str, Any]:
    yt = np.asarray(y, dtype=np.int64)
    pt = np.clip(np.asarray(p, dtype=np.float64), 0.0, 1.0)
    bs = float(np.mean(brier_losses(yt, pt)))
    ll = float(np.mean(log_losses(yt, pt)))
    has_both = len(np.unique(yt)) == 2
    roc = float(roc_auc_score(yt, pt)) if has_both else None
    pr = float(average_precision_score(yt, pt)) if has_both else None
    c_int, c_slp = calibration_intercept_slope(yt, pt)
    rel = reliability_diagnostics(yt, pt)
    return {
        "n": int(len(yt)),
        "positive_events": int(np.sum(yt)),
        "negative_events": int(len(yt) - np.sum(yt)),
        "prevalence": round(float(np.mean(yt)), 6),
        "brier_score": round(bs, 6),
        "log_loss": round(ll, 6),
        "bss_vs_b0": round(1.0 - bs / bs_b0, 6) if bs_b0 > 0 else None,
        "bss_vs_b1": round(1.0 - bs / bs_b1, 6) if bs_b1 > 0 else None,
        "bss_vs_b2_har": round(1.0 - bs / bs_b2, 6) if bs_b2 > 0 else None,
        "roc_auc": round(roc, 6) if roc is not None else None,
        "pr_auc": round(pr, 6) if pr is not None else None,
        "calibration_intercept": c_int,
        "calibration_slope": c_slp,
        "ece": rel["ece"],
        "sharpness_std": rel["sharpness_std"],
        "mean_predicted_prob": rel["mean_predicted_prob"],
    }


# =============================================================================
# 2. Logistic Base Models & Calibration Wrappers (Serializable Parameters)
# =============================================================================
def fit_std_logistic(X: np.ndarray, y: np.ndarray, C: float = 0.1) -> Dict[str, Any]:
    sc = StandardScaler()
    Xs = sc.fit_transform(X)
    lr = LogisticRegression(C=float(C), solver="lbfgs", max_iter=1000)
    lr.fit(Xs, y.astype(np.int64))
    return {
        "C": float(C),
        "scaler_mean": [float(v) for v in sc.mean_],
        "scaler_scale": [float(v) for v in sc.scale_],
        "coefficients": [float(v) for v in lr.coef_[0]],
        "intercept": float(lr.intercept_[0]),
    }


def predict_std_logistic(params: Dict[str, Any], X: np.ndarray) -> np.ndarray:
    mean = np.asarray(params["scaler_mean"], dtype=np.float64)
    scale = np.asarray(params["scaler_scale"], dtype=np.float64)
    coef = np.asarray(params["coefficients"], dtype=np.float64)
    intercept = float(params["intercept"])
    Xs = (np.asarray(X, dtype=np.float64) - mean) / scale
    return safe_sigmoid(Xs @ coef + intercept)


def fit_calibrators(p_cal: np.ndarray, y_cal: np.ndarray) -> Dict[str, Dict[str, Any]]:
    """Fit C0 (identity), C1 (Platt sigmoid), and C2 (isotonic if support >= threshold) strictly on calibration set."""
    n_cal = int(len(y_cal))
    n_pos = int(np.sum(y_cal))
    cals: Dict[str, Dict[str, Any]] = {
        "C0_UNCALIBRATED": {"method": "C0_UNCALIBRATED", "eligible": True},
    }
    # C1 Sigmoid / Platt on logit(p)
    logits = safe_logit(p_cal).reshape(-1, 1)
    if len(np.unique(y_cal)) == 2 and float(np.std(logits)) > 1e-8:
        platt = LogisticRegression(C=1e4, solver="lbfgs", max_iter=1000)
        platt.fit(logits, y_cal.astype(np.int64))
        cals["C1_SIGMOID_PLATT"] = {
            "method": "C1_SIGMOID_PLATT",
            "eligible": True,
            "slope": float(platt.coef_[0, 0]),
            "intercept": float(platt.intercept_[0]),
        }
    else:
        cals["C1_SIGMOID_PLATT"] = {"method": "C1_SIGMOID_PLATT", "eligible": False, "reason": "DEGENERATE_CALIBRATION_INPUT"}

    # C2 Isotonic ONLY when minimum support is met
    if n_cal >= MIN_ISOTONIC_N and n_pos >= MIN_ISOTONIC_POS:
        iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
        iso.fit(np.clip(p_cal, 0.0, 1.0), y_cal.astype(np.float64))
        cals["C2_ISOTONIC"] = {
            "method": "C2_ISOTONIC",
            "eligible": True,
            "x_thresholds": [float(v) for v in iso.X_thresholds_],
            "y_thresholds": [float(v) for v in iso.y_thresholds_],
        }
    else:
        cals["C2_ISOTONIC"] = {
            "method": "C2_ISOTONIC",
            "eligible": False,
            "status": "INSUFFICIENT_CALIBRATION_SUPPORT",
            "n_cal": n_cal,
            "n_pos_cal": n_pos,
            "min_n": MIN_ISOTONIC_N,
            "min_pos": MIN_ISOTONIC_POS,
        }
    return cals


def apply_calibrator(cal: Dict[str, Any], p_raw: np.ndarray) -> np.ndarray:
    m = cal["method"]
    pr = np.clip(np.asarray(p_raw, dtype=np.float64), 0.0, 1.0)
    if m == "C0_UNCALIBRATED" or not cal.get("eligible", False):
        return pr
    if m == "C1_SIGMOID_PLATT":
        z = float(cal["slope"]) * safe_logit(pr) + float(cal["intercept"])
        return safe_sigmoid(z)
    if m == "C2_ISOTONIC":
        xt = np.asarray(cal["x_thresholds"], dtype=np.float64)
        yt = np.asarray(cal["y_thresholds"], dtype=np.float64)
        return np.clip(np.interp(pr, xt, yt), 0.0, 1.0)
    raise ValueError(f"Unsupported calibrator method: {m}")


# =============================================================================
# 3. Conformalized Quantile Regression (Split + Dependence-Aware Strided Block)
# =============================================================================
def fit_quantile_replica(X_tr: np.ndarray, y_tr: np.ndarray, quantiles: Tuple[float, ...] = (0.10, 0.50, 0.90)) -> Dict[str, Any]:
    sc = StandardScaler()
    Xs = sc.fit_transform(X_tr)
    q_models: Dict[str, Dict[str, Any]] = {}
    for q in quantiles:
        qr = QuantileRegressor(quantile=q, alpha=0.001, solver="highs")
        qr.fit(Xs, y_tr)
        q_models[f"q{int(round(q * 100)):02d}"] = {
            "quantile": q,
            "coefficients": [float(v) for v in qr.coef_],
            "intercept": float(qr.intercept_),
        }
    return {
        "scaler_mean": [float(v) for v in sc.mean_],
        "scaler_scale": [float(v) for v in sc.scale_],
        "quantiles": q_models,
    }


def predict_quantile_replica(params: Dict[str, Any], X: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    mean = np.asarray(params["scaler_mean"], dtype=np.float64)
    scale = np.asarray(params["scaler_scale"], dtype=np.float64)
    Xs = (np.asarray(X, dtype=np.float64) - mean) / scale
    raw_preds = {}
    for key in ("q10", "q50", "q90"):
        qm = params["quantiles"][key]
        raw_preds[key] = np.maximum(0.0, Xs @ np.asarray(qm["coefficients"], dtype=np.float64) + float(qm["intercept"]))
    stacked = np.vstack([raw_preds["q10"], raw_preds["q50"], raw_preds["q90"]])
    crossings = int(np.sum((raw_preds["q10"] > raw_preds["q50"]) | (raw_preds["q50"] > raw_preds["q90"])))
    sorted_q = np.sort(stacked, axis=0)
    return sorted_q[0], sorted_q[1], sorted_q[2], crossings


def compute_conformal_corrections(y_cal: np.ndarray, q_low_cal: np.ndarray, q_high_cal: np.ndarray, horizon_h: int, alpha: float = 0.20) -> Dict[str, Any]:
    """Compute both standard chronological split conformal and dependence-aware stride-h block conformal."""
    scores = np.maximum(q_low_cal - y_cal, y_cal - q_high_cal)
    n_cal = len(scores)
    level_split = min(1.0, math.ceil((n_cal + 1) * (1.0 - alpha)) / n_cal)
    q_hat_split = float(np.quantile(scores, level_split, method="higher"))

    # Dependence-aware non-overlapping stride-h block calibration heuristic
    strided_scores = scores[::horizon_h]
    n_blocks = len(strided_scores)
    level_block = min(1.0, math.ceil((n_blocks + 1) * (1.0 - alpha)) / n_blocks)
    q_hat_block = float(np.quantile(strided_scores, level_block, method="higher"))

    return {
        "alpha": alpha,
        "nominal_coverage": round(1.0 - alpha, 4),
        "n_cal": n_cal,
        "n_non_overlapping_blocks": n_blocks,
        "split_conformal_level": round(level_split, 6),
        "q_hat_split": round(q_hat_split, 6),
        "block_strided_level": round(level_block, 6),
        "q_hat_block_strided": round(q_hat_block, 6),
        "method_classification": "STANDARD_SPLIT_REFERENCE_AND_HEURISTIC_BLOCK_STRIDED_NO_FINITE_SAMPLE_GUARANTEE_UNDER_NONSTATIONARITY",
    }


def evaluate_interval_metrics(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float = 0.20) -> Dict[str, Any]:
    lo_c = np.maximum(0.0, np.asarray(lo, dtype=np.float64))
    hi_c = np.asarray(hi, dtype=np.float64)
    yt = np.asarray(y, dtype=np.float64)
    invalid = int(np.sum((~np.isfinite(lo_c)) | (~np.isfinite(hi_c)) | (lo_c > hi_c)))
    cov = float(np.mean((yt >= lo_c) & (yt <= hi_c)))
    lo_miss = float(np.mean(yt < lo_c))
    hi_miss = float(np.mean(yt > hi_c))
    widths = hi_c - lo_c
    winkler = winkler_interval_score(yt, lo_c, hi_c, alpha=alpha)
    return {
        "n": int(len(yt)),
        "empirical_coverage": round(cov, 6),
        "lower_tail_miss_rate": round(lo_miss, 6),
        "upper_tail_miss_rate": round(hi_miss, 6),
        "mean_width": round(float(np.mean(widths)), 6),
        "median_width": round(float(np.median(widths)), 6),
        "winkler_score": round(float(np.mean(winkler)), 6),
        "invalid_interval_count": invalid,
    }


# =============================================================================
# 4. Non-Executable Atomic JSON Persistence & Independent Subprocess Reload
# =============================================================================
def save_probability_artifact(path: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and atomically persist a non-executable JSON probability+conformal artifact."""
    required_top = ("artifact_schema_version", "model_identity", "forecast_horizon_hours", "ordered_feature_names", "thresholds", "events", "conformal")
    for k in required_top:
        if k not in payload:
            raise ValueError(f"MISSING_REQUIRED_FIELD:{k}")
    # Verify finite parameters
    for ev_key in ("E90", "E95"):
        ev = payload["events"][ev_key]
        mp = ev["base_model_params"]
        for arr_key in ("coefficients", "scaler_mean", "scaler_scale"):
            arr = np.asarray(mp[arr_key], dtype=np.float64)
            if not np.all(np.isfinite(arr)):
                raise ValueError(f"NON_FINITE_{arr_key}_{ev_key}")
        if not math.isfinite(float(mp["intercept"])):
            raise ValueError(f"NON_FINITE_INTERCEPT_{ev_key}")

    raw_bytes = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    payload["artifact_checksum_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
    _atomic_write_json(path, payload)
    return payload


def load_and_validate_probability_artifact(path: Path, expected_horizon: Optional[int] = None, expected_features: Optional[List[str]] = None) -> Dict[str, Any]:
    """Load, checksum-verify, and structurally validate a persisted Sprint 54 JSON artifact."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("artifact_schema_version") != PROB_ARTIFACT_SCHEMA:
        raise ValueError(f"UNSUPPORTED_SCHEMA:{data.get('artifact_schema_version')}")
    stored_sha = data.pop("artifact_checksum_sha256", None)
    if not stored_sha:
        raise ValueError("MISSING_ARTIFACT_CHECKSUM")
    recomputed = hashlib.sha256(json.dumps(data, indent=2, sort_keys=True).encode("utf-8")).hexdigest()
    if stored_sha != recomputed:
        raise ValueError(f"CORRUPTED_ARTIFACT_CHECKSUM:expected={stored_sha},actual={recomputed}")
    data["artifact_checksum_sha256"] = stored_sha
    if expected_horizon is not None and int(data.get("forecast_horizon_hours", -1)) != int(expected_horizon):
        raise ValueError("HORIZON_MISMATCH")
    if expected_features is not None and list(data.get("ordered_feature_names", [])) != list(expected_features):
        raise ValueError("FEATURE_ORDER_MISMATCH")
    t90 = float(data["thresholds"]["T90"])
    t95 = float(data["thresholds"]["T95"])
    if not (math.isfinite(t90) and math.isfinite(t95) and t95 >= t90 > 0.0):
        raise ValueError("INVALID_THRESHOLDS")
    return data


def predict_from_probability_artifact(artifact: Dict[str, Any], X_f2: np.ndarray, X_extra_by_event: Optional[Dict[str, np.ndarray]] = None) -> Dict[str, np.ndarray]:
    """Deterministic inference from persisted Sprint 54 probability artifact with coherence enforcement."""
    raw_probs: Dict[str, np.ndarray] = {}
    cal_probs: Dict[str, np.ndarray] = {}
    for ev_key in ("E90", "E95"):
        ev = artifact["events"][ev_key]
        X_in = X_f2
        if ev.get("uses_stacked_inputs") and X_extra_by_event and ev_key in X_extra_by_event:
            X_in = np.column_stack([X_f2, X_extra_by_event[ev_key]])
        p_raw = predict_std_logistic(ev["base_model_params"], X_in)
        p_cal = apply_calibrator(ev["calibrator"], p_raw)
        raw_probs[ev_key] = p_raw
        cal_probs[ev_key] = p_cal
    p90_coh, p95_coh, _ = enforce_probability_coherence(cal_probs["E90"], cal_probs["E95"])
    return {"p90": p90_coh, "p95": p95_coh, "p90_raw_cal": cal_probs["E90"], "p95_raw_cal": cal_probs["E95"]}


# =============================================================================
# 5. Partitioning & Purging Helper
# =============================================================================
def build_s54_purged_masks(df: pd.DataFrame, horizon_h: int, target_col: str, feature_cols: List[str]) -> Dict[str, np.ndarray]:
    """Build strictly chronological, target-purged boolean masks for TRAIN, CALIBRATION, ASSESSMENT."""
    ts_col = "candle_open_utc" if "candle_open_utc" in df.columns else "timestamp_utc"
    ewma_col = "ewma_vol_pct" if "ewma_vol_pct" in df.columns else "ewma_vol_ann_pct"
    ts = pd.to_datetime(df[ts_col], utc=True)
    end_ts = ts + pd.to_timedelta(horizon_h, unit="h")

    cal_start = pd.Timestamp(CAL_START_UTC)
    assess_start = pd.Timestamp(ASSESS_START_UTC)
    assess_end = pd.Timestamp(ASSESS_END_EXCL_UTC)

    # Common eligibility: all features finite + target finite + EWMA finite
    valid = np.isfinite(df[target_col].to_numpy(dtype=np.float64))
    for col in set(feature_cols + HAR_COLS + [ewma_col]):
        valid &= np.isfinite(df[col].to_numpy(dtype=np.float64))

    m_train = valid & (ts >= pd.Timestamp(TRAIN_START_UTC)) & (ts < cal_start) & (end_ts < cal_start)
    m_cal = valid & (ts >= cal_start) & (ts < assess_start) & (end_ts < assess_start)
    m_assess = valid & (ts >= assess_start) & (ts < assess_end) & (end_ts <= assess_end)
    return {
        "train": m_train.to_numpy(dtype=bool),
        "cal": m_cal.to_numpy(dtype=bool),
        "assess": m_assess.to_numpy(dtype=bool),
    }


def _classify_scientific_result(p_holm: float, bss_har: float, n_pos: int, final_viol: int) -> str:
    if n_pos < MIN_ASSESS_POS or final_viol > 0:
        return "CLASS_E"
    if p_holm < 0.05 and bss_har >= PRACTICAL_BSS_THRESHOLD:
        return "CLASS_A"
    if p_holm < 0.05 and bss_har > 0.0:
        return "CLASS_B"
    if bss_har > 0.0:
        return "CLASS_C"
    return "CLASS_D"


# =============================================================================
# 6. Full Sprint 54 Offline Research Execution Pipeline
# =============================================================================
def run_sprint54_pipeline() -> Dict[str, Any]:
    t0 = time.perf_counter()
    phase_times: Dict[str, float] = {}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)

    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    protocol_sha = _sha256_file(PROTOCOL_PATH)
    protocol_commit = subprocess.check_output(
        ["git", "log", "-n", "1", "--format=%H", "--", str(PROTOCOL_PATH.relative_to(REPO_ROOT))],
        cwd=str(REPO_ROOT), text=True
    ).strip()

    # Phase 1: Load immutable dataset & features (enforces hard read-layer boundary <= 2026-11-15T22:00:00Z)
    tp = time.perf_counter()
    feat_df, targets_by_h, lineage = prepare_shared_s52_frames()
    df = feat_df.copy()
    df["timestamp_utc"] = df["candle_open_utc"]
    for h_hours in (4, 12, 24):
        tcol = f"fwd_realized_vol_{h_hours}h_ann_pct"
        tdf = targets_by_h[h_hours]
        val_col = "target_vol_ann_pct" if "target_vol_ann_pct" in tdf.columns else tcol
        vals = tdf[val_col].to_numpy(dtype=np.float64)
        if "target_available" in tdf.columns:
            vals = np.where(tdf["target_available"].to_numpy(dtype=bool), vals, np.nan)
        df[tcol] = vals
    dataset_checksum = lineage["dataset_checksum_sha256"]
    max_ts_accessed = str(lineage["max_bar_open_utc"])
    assert dataset_checksum == "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
    assert max_ts_accessed <= "2026-11-15T21:00:00Z"
    phase_times["phase1_data_and_features_sec"] = round(time.perf_counter() - tp, 3)

    # Load historical causal regime labels (read-only, zero fabrication)
    regime_path = REPO_ROOT / "research_outputs" / "market_regime_timeline.csv"
    regime_series = None
    if regime_path.exists():
        rdf = pd.read_csv(regime_path, usecols=["timestamp_open", "regime"])
        rdf["ts_h"] = pd.to_datetime(rdf["timestamp_open"], utc=True).dt.floor("h")
        rmap = rdf.groupby("ts_h")["regime"].last().to_dict()
        regime_series = pd.to_datetime(df["timestamp_utc"], utc=True).map(rmap).fillna("UNAVAILABLE").to_numpy()

    X_f2_all = df[F2_COLS].to_numpy(dtype=np.float64)
    X_har_all = df[HAR_COLS].to_numpy(dtype=np.float64)
    X_ewma_all = df[["ewma_vol_pct"]].to_numpy(dtype=np.float64)

    event_definitions: Dict[str, Any] = {
        "sprint": "54",
        "quantile_interpolation_method": "linear",
        "threshold_estimation_scope": "PURGED_TRAINING_2022_01_01_TO_2026_01_01_EXCL",
        "horizons": {},
    }
    data_lineage: Dict[str, Any] = {
        "sprint": "54",
        "dataset_identity": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
        "dataset_checksum_sha256": dataset_checksum,
        "raw_bar_count": int(len(df)),
        "max_real_research_timestamp_accessed": max_ts_accessed,
        "hard_exclusive_read_boundary_utc": ASSESS_END_EXCL_UTC,
        "protected_outcome_inspection": "STRICTLY_NONE",
        "historical_assessment_reuse_disclosure": "RETROSPECTIVE_RESEARCH_REUSE",
        "partitions_by_horizon": {},
    }

    prob_comparison_rows: List[Dict[str, Any]] = []
    calibration_report: Dict[str, Any] = {"sprint": "54", "horizons": {}}
    reliability_report: Dict[str, Any] = {"sprint": "54", "horizons": {}}
    conformal_rows: List[Dict[str, Any]] = []
    conformal_report: Dict[str, Any] = {"sprint": "54", "horizons": {}}
    regime_robustness: Dict[str, Any] = {"sprint": "54", "horizons": {}}
    artifacts_manifest: Dict[str, Any] = {"sprint": "54", "models": {}}

    # Store primary hypothesis test items for 6-test Holm-Bonferroni
    primary_tests: List[Dict[str, Any]] = []
    plot_cache: Dict[str, Any] = {}
    unified_contract_samples: Dict[str, Any] = {}

    tp = time.perf_counter()
    for h_label, h_hours in (("H4", 4), ("H12", 12), ("H24", 24)):
        target_col = f"fwd_realized_vol_{h_hours}h_ann_pct"
        y_all = df[target_col].to_numpy(dtype=np.float64)
        masks = build_s54_purged_masks(df, h_hours, target_col, F2_COLS)
        m_tr, m_cal, m_as = masks["train"], masks["cal"], masks["assess"]

        y_tr, y_cal, y_as = y_all[m_tr], y_all[m_cal], y_all[m_as]
        X_f2_tr, X_f2_cal, X_f2_as = X_f2_all[m_tr], X_f2_all[m_cal], X_f2_all[m_as]
        X_har_tr, X_har_cal, X_har_as = X_har_all[m_tr], X_har_all[m_cal], X_har_all[m_as]
        X_ewma_tr, X_ewma_cal, X_ewma_as = X_ewma_all[m_tr], X_ewma_all[m_cal], X_ewma_all[m_as]

        data_lineage["partitions_by_horizon"][h_label] = {
            "train_count": int(np.sum(m_tr)),
            "calibration_count": int(np.sum(m_cal)),
            "assessment_count": int(np.sum(m_as)),
            "train_max_origin_utc": str(df.loc[m_tr, "timestamp_utc"].max()),
            "cal_max_origin_utc": str(df.loc[m_cal, "timestamp_utc"].max()),
            "assess_min_origin_utc": str(df.loc[m_as, "timestamp_utc"].min()),
            "assess_max_origin_utc": str(df.loc[m_as, "timestamp_utc"].max()),
            "cross_split_target_purging": "VERIFIED_STRICT_HALF_OPEN",
        }

        # 1) Freeze training-only thresholds T90, T95
        t90 = float(np.quantile(y_tr, 0.90, method="linear"))
        t95 = float(np.quantile(y_tr, 0.95, method="linear"))
        e90_tr, e95_tr = (y_tr >= t90).astype(np.int64), (y_tr >= t95).astype(np.int64)
        e90_cal, e95_cal = (y_cal >= t90).astype(np.int64), (y_cal >= t95).astype(np.int64)
        e90_as, e95_as = (y_as >= t90).astype(np.int64), (y_as >= t95).astype(np.int64)

        event_definitions["horizons"][h_label] = {
            "target_column": target_col,
            "horizon_hours": h_hours,
            "units": "annualized_pct",
            "T90": round(t90, 6),
            "T95": round(t95, 6),
            "train_events": {"E90": int(np.sum(e90_tr)), "E95": int(np.sum(e95_tr)), "n": int(len(y_tr))},
            "calibration_events": {"E90": int(np.sum(e90_cal)), "E95": int(np.sum(e95_cal)), "n": int(len(y_cal))},
            "assessment_events": {"E90": int(np.sum(e90_as)), "E95": int(np.sum(e95_as)), "n": int(len(y_as))},
        }

        # 2) Train earlier-cutoff research-only quantile replica (TRAIN ONLY) for leakage-free conformal calibration
        q_replica = fit_quantile_replica(X_f2_tr, y_tr, quantiles=(0.10, 0.50, 0.90))
        q10_cal, q50_cal, q90_cal, _ = predict_quantile_replica(q_replica, X_f2_cal)
        q10_as, q50_as, q90_as, q_cross_as = predict_quantile_replica(q_replica, X_f2_as)
        conf_info = compute_conformal_corrections(y_cal, q10_cal, q90_cal, horizon_h=h_hours, alpha=0.20)

        # Conformalized intervals on ASSESSMENT
        lo_split = np.maximum(0.0, q10_as - conf_info["q_hat_split"])
        hi_split = q90_as + conf_info["q_hat_split"]
        lo_block = np.maximum(0.0, q10_as - conf_info["q_hat_block_strided"])
        hi_block = q90_as + conf_info["q_hat_block_strided"]

        m_uncal_iv = evaluate_interval_metrics(y_as, q10_as, q90_as, alpha=0.20)
        m_split_iv = evaluate_interval_metrics(y_as, lo_split, hi_split, alpha=0.20)
        m_block_iv = evaluate_interval_metrics(y_as, lo_block, hi_block, alpha=0.20)

        # Paired Winkler comparison: Uncalibrated Replica vs Split Conformal & Block Conformal
        w_uncal = winkler_interval_score(y_as, q10_as, q90_as, alpha=0.20)
        w_split = winkler_interval_score(y_as, lo_split, hi_split, alpha=0.20)
        w_block = winkler_interval_score(y_as, lo_block, hi_block, alpha=0.20)
        hac_w_split = newey_west_hac_test(w_uncal - w_split, horizon_hours=h_hours)
        hac_w_block = newey_west_hac_test(w_uncal - w_block, horizon_hours=h_hours)

        for label_iv, met_iv in (
            ("Q_REPLICA_UNCALIBRATED", m_uncal_iv),
            ("Q_CONFORMAL_SPLIT", m_split_iv),
            ("Q_CONFORMAL_BLOCK_STRIDED_HEURISTIC", m_block_iv),
        ):
            conformal_rows.append({"horizon": h_label, "method": label_iv, **met_iv, "crossing_count": q_cross_as})

        conformal_report["horizons"][h_label] = {
            "calibration_parameters": conf_info,
            "uncalibrated_replica": m_uncal_iv,
            "split_conformal": m_split_iv,
            "block_strided_conformal_heuristic": m_block_iv,
            "paired_winkler_uncal_minus_split_hac": hac_w_split,
            "paired_winkler_uncal_minus_block_hac": hac_w_block,
            "crossing_count": q_cross_as,
        }

        # 2b) Precompute horizon-level leakage-safe OOF stacked features (point Ridge + quantile width) ONCE per horizon
        ts_tr = pd.to_datetime(df.loc[m_tr, "timestamp_utc"], utc=True)
        m_22_23 = (ts_tr < pd.Timestamp("2024-01-01T00:00:00Z")).to_numpy(dtype=bool)
        m_24 = ((ts_tr >= pd.Timestamp("2024-01-01T00:00:00Z")) & (ts_tr < pd.Timestamp("2025-01-01T00:00:00Z"))).to_numpy(dtype=bool)
        m_22_24 = (ts_tr < pd.Timestamp("2025-01-01T00:00:00Z")).to_numpy(dtype=bool)
        m_25 = (ts_tr >= pd.Timestamp("2025-01-01T00:00:00Z")).to_numpy(dtype=bool)

        sc_r1, r1 = _fit_ridge_std(X_f2_tr[m_22_23], y_tr[m_22_23], 100.0)
        q_r1 = fit_quantile_replica(X_f2_tr[m_22_23], y_tr[m_22_23], (0.10, 0.50, 0.90))
        pt_24 = np.maximum(0.0, r1.predict(sc_r1.transform(X_f2_tr[m_24])))
        q10_24, _, q90_24, _ = predict_quantile_replica(q_r1, X_f2_tr[m_24])

        sc_r2, r2 = _fit_ridge_std(X_f2_tr[m_22_24], y_tr[m_22_24], 100.0)
        q_r2 = fit_quantile_replica(X_f2_tr[m_22_24], y_tr[m_22_24], (0.10, 0.50, 0.90))
        pt_25 = np.maximum(0.0, r2.predict(sc_r2.transform(X_f2_tr[m_25])))
        q10_25, _, q90_25, _ = predict_quantile_replica(q_r2, X_f2_tr[m_25])

        X_p2_tr_oof = np.vstack([
            np.column_stack([X_f2_tr[m_24], pt_24, q90_24 - q10_24]),
            np.column_stack([X_f2_tr[m_25], pt_25, q90_25 - q10_25]),
        ])
        sc_rfull, rfull = _fit_ridge_std(X_f2_tr, y_tr, 100.0)
        pt_cal = np.maximum(0.0, rfull.predict(sc_rfull.transform(X_f2_cal)))
        pt_as = np.maximum(0.0, rfull.predict(sc_rfull.transform(X_f2_as)))
        X_p2_cal = np.column_stack([X_f2_cal, pt_cal, q90_cal - q10_cal])
        X_p2_as = np.column_stack([X_f2_as, pt_as, q90_as - q10_as])

        # 3) Fit probability models (B0, B1_EWMA, B2_HAR_RV, P1_F2_LOGIT) strictly on TRAIN; calibrate strictly on CAL
        horizon_cal_report: Dict[str, Any] = {}
        horizon_rel_report: Dict[str, Any] = {}
        selected_models_for_artifact: Dict[str, Any] = {}
        raw_cal_selected_assess: Dict[str, np.ndarray] = {}
        har_cal_assess: Dict[str, np.ndarray] = {}
        b0_assess: Dict[str, np.ndarray] = {}
        b1_cal_assess: Dict[str, np.ndarray] = {}

        for ev_key, y_e_tr, y_e_cal, y_e_as in (("E90", e90_tr, e90_cal, e90_as), ("E95", e95_tr, e95_cal, e95_as)):
            prev_tr = float(np.mean(y_e_tr))
            p_b0_as = np.full(len(y_e_as), prev_tr, dtype=np.float64)
            bs_b0_as = float(np.mean(brier_losses(y_e_as, p_b0_as)))

            # Fit base models on TRAIN
            b1_params = fit_std_logistic(X_ewma_tr, y_e_tr, C=1.0)
            b2_params = fit_std_logistic(X_har_tr, y_e_tr, C=0.5)
            p1_params = fit_std_logistic(X_f2_tr, y_e_tr, C=0.1)

            # Equivalent calibration selection strictly on CALIBRATION for B1, B2, and P1
            def _calibrate_and_select(name: str, params: Dict[str, Any], X_c: np.ndarray, X_a: np.ndarray) -> Tuple[Dict[str, Any], np.ndarray, Dict[str, Any]]:
                p_c_raw = predict_std_logistic(params, X_c)
                p_a_raw = predict_std_logistic(params, X_a)
                cals = fit_calibrators(p_c_raw, y_e_cal)
                cal_scores = {}
                best_key = "C0_UNCALIBRATED"
                best_bs = float("inf")
                for ck, cobj in cals.items():
                    if not cobj.get("eligible", False):
                        cal_scores[ck] = {"eligible": False, "status": cobj.get("status", "INELIGIBLE")}
                        continue
                    pc = apply_calibrator(cobj, p_c_raw)
                    bs_c = float(np.mean(brier_losses(y_e_cal, pc)))
                    cal_scores[ck] = {"eligible": True, "calibration_brier": round(bs_c, 6)}
                    if bs_c < best_bs:
                        best_bs = bs_c
                        best_key = ck
                chosen = cals[best_key]
                p_a_cal = apply_calibrator(chosen, p_a_raw)
                return chosen, p_a_cal, {"selected": best_key, "calibration_scores": cal_scores, "raw_assess_brier": round(float(np.mean(brier_losses(y_e_as, p_a_raw))), 6)}

            b1_cal_obj, p_b1_as, b1_cal_diag = _calibrate_and_select("B1_EWMA_PROB", b1_params, X_ewma_cal, X_ewma_as)
            b2_cal_obj, p_b2_as, b2_cal_diag = _calibrate_and_select("B2_HAR_RV_PROB", b2_params, X_har_cal, X_har_as)
            p1_cal_obj, p_p1_as, p1_cal_diag = _calibrate_and_select("P1_F2_LOGIT", p1_params, X_f2_cal, X_f2_as)

            # P2: Leakage-safe stacked F2 + chronological OOF point & quantile width (precomputed once per horizon)
            y_p2_tr_oof = np.concatenate([y_e_tr[m_24], y_e_tr[m_25]])
            p2_params = fit_std_logistic(X_p2_tr_oof, y_p2_tr_oof, C=0.1)
            p2_cal_obj, p_p2_as, p2_cal_diag = _calibrate_and_select("P2_F2_STACKED_LOGIT", p2_params, X_p2_cal, X_p2_as)

            # Pre-assessment selection between P1 and P2 strictly on CALIBRATION Brier Score
            p1_cal_bs = p1_cal_diag["calibration_scores"][p1_cal_diag["selected"]]["calibration_brier"]
            p2_cal_bs = p2_cal_diag["calibration_scores"][p2_cal_diag["selected"]]["calibration_brier"]
            if p1_cal_bs <= p2_cal_bs:
                sel_name = f"P1_F2_LOGIT+{p1_cal_diag['selected']}"
                sel_params = p1_params
                sel_cal = p1_cal_obj
                sel_p_as = p_p1_as
                uses_stacked = False
            else:
                sel_name = f"P2_F2_STACKED_LOGIT+{p2_cal_diag['selected']}"
                sel_params = p2_params
                sel_cal = p2_cal_obj
                sel_p_as = p_p2_as
                uses_stacked = True

            b0_assess[ev_key] = p_b0_as
            b1_cal_assess[ev_key] = p_b1_as
            har_cal_assess[ev_key] = p_b2_as
            raw_cal_selected_assess[ev_key] = sel_p_as

            horizon_cal_report[ev_key] = {
                "B1_EWMA_PROB": b1_cal_diag,
                "B2_HAR_RV_PROB": b2_cal_diag,
                "P1_F2_LOGIT": p1_cal_diag,
                "P2_F2_STACKED_LOGIT": p2_cal_diag,
                "pre_assessment_selected_candidate": sel_name,
                "selection_basis": "CALIBRATION_PARTITION_BRIER_SCORE_ONLY",
            }
            selected_models_for_artifact[ev_key] = {
                "selected_candidate": sel_name,
                "uses_stacked_inputs": uses_stacked,
                "base_model_params": sel_params,
                "calibrator": sel_cal,
                "stacked_point_ridge_params": (
                    {"scaler_mean": [float(v) for v in sc_rfull.mean_], "scaler_scale": [float(v) for v in sc_rfull.scale_], "coefficients": [float(v) for v in rfull.coef_], "intercept": float(rfull.intercept_)}
                    if uses_stacked else None
                ),
            }

            # Store uncalibrated P1 & P2 rows as secondary diagnostics
            bs_b1_as = float(np.mean(brier_losses(y_e_as, p_b1_as)))
            bs_b2_as = float(np.mean(brier_losses(y_e_as, p_b2_as)))
            for m_label, p_vec in (
                ("B0_PREVALENCE", p_b0_as),
                ("B1_EWMA_PROB_CAL", p_b1_as),
                ("B2_HAR_RV_PROB_CAL", p_b2_as),
                ("P1_F2_LOGIT_RAW", predict_std_logistic(p1_params, X_f2_as)),
                ("P1_F2_LOGIT_CAL", p_p1_as),
                ("P2_F2_STACKED_CAL", p_p2_as),
            ):
                met = evaluate_probability_metrics(y_e_as, p_vec, bs_b0_as, bs_b1_as, bs_b2_as)
                prob_comparison_rows.append({"horizon": h_label, "event": ev_key, "model": m_label, **met})

        # 4) Enforce probability coherence (0 <= P(E95) <= P(E90) <= 1) on selected primary candidate & HAR-RV
        p90_sel, p95_sel, coh_sel = enforce_probability_coherence(raw_cal_selected_assess["E90"], raw_cal_selected_assess["E95"])
        p90_har, p95_har, coh_har = enforce_probability_coherence(har_cal_assess["E90"], har_cal_assess["E95"])

        horizon_cal_report["coherence_selected"] = coh_sel
        horizon_cal_report["coherence_har_rv"] = coh_har
        calibration_report["horizons"][h_label] = horizon_cal_report

        # 5) Primary evaluation & dependence-aware inference (Selected Coherent vs HAR-RV Coherent)
        for ev_key, y_e_as, p_cand, p_har, p_b0, p_b1 in (
            ("E90", e90_as, p90_sel, p90_har, b0_assess["E90"], b1_cal_assess["E90"]),
            ("E95", e95_as, p95_sel, p95_har, b0_assess["E95"], b1_cal_assess["E95"]),
        ):
            bs_b0 = float(np.mean(brier_losses(y_e_as, p_b0)))
            bs_b1 = float(np.mean(brier_losses(y_e_as, p_b1)))
            bs_har = float(np.mean(brier_losses(y_e_as, p_har)))
            met_sel = evaluate_probability_metrics(y_e_as, p_cand, bs_b0, bs_b1, bs_har)
            prob_comparison_rows.append({"horizon": h_label, "event": ev_key, "model": "SELECTED_COHERENT_PRIMARY", **met_sel})

            horizon_rel_report[ev_key] = reliability_diagnostics(y_e_as, p_cand)
            plot_cache[f"{h_label}_{ev_key}"] = {
                "y": y_e_as, "p_cand": p_cand, "p_har": p_har, "p_b1": p_b1, "p_b0": p_b0, "rel": horizon_rel_report[ev_key],
            }

            # Dependence-aware paired Brier loss inference (d_t = BS_har - BS_cand)
            bs_har_vec = brier_losses(y_e_as, p_har)
            bs_cand_vec = brier_losses(y_e_as, p_cand)
            d_t = bs_har_vec - bs_cand_vec
            hac = newey_west_hac_test(d_t, horizon_hours=h_hours)
            boot_pri = circular_block_bootstrap_paired(bs_har_vec, bs_cand_vec, block_len=PRIMARY_BLOCKS[h_hours], n_boot=BOOTSTRAP_B, seed=BOOTSTRAP_SEED)
            boot_sens = circular_block_bootstrap_paired(bs_har_vec, bs_cand_vec, block_len=SENSITIVITY_BLOCKS[h_hours], n_boot=BOOTSTRAP_B, seed=BOOTSTRAP_SEED)
            d_stride = d_t[::h_hours]
            hac_stride = newey_west_hac_test(d_stride, horizon_hours=1)

            primary_tests.append({
                "hypothesis_id": f"{h_label}_{ev_key}",
                "horizon": h_label,
                "horizon_hours": h_hours,
                "event": ev_key,
                "selected_model": selected_models_for_artifact[ev_key]["selected_candidate"],
                "n": int(len(y_e_as)),
                "positive_events": int(np.sum(y_e_as)),
                "brier_candidate": met_sel["brier_score"],
                "brier_har_rv": round(bs_har, 6),
                "brier_ewma": round(bs_b1, 6),
                "brier_prevalence": round(bs_b0, 6),
                "bss_vs_har_rv": met_sel["bss_vs_b2_har"],
                "bss_vs_ewma": met_sel["bss_vs_b1"],
                "bss_vs_prevalence": met_sel["bss_vs_b0"],
                "log_loss": met_sel["log_loss"],
                "roc_auc": met_sel["roc_auc"],
                "pr_auc": met_sel["pr_auc"],
                "calibration_intercept": met_sel["calibration_intercept"],
                "calibration_slope": met_sel["calibration_slope"],
                "ece": met_sel["ece"],
                "mean_paired_brier_diff": round(float(np.mean(d_t)), 6),
                "hac": hac,
                "bootstrap_primary": boot_pri,
                "bootstrap_sensitivity_2x": boot_sens,
                "non_overlapping_stride_hac": hac_stride,
                "raw_p_value": hac["p_one_sided"],
                "coherence_final_violations": coh_sel["final_violation_count"],
            })

        reliability_report["horizons"][h_label] = horizon_rel_report

        # 6) Regime-specific descriptive diagnostics
        reg_diag: Dict[str, Any] = {}
        if regime_series is not None:
            reg_as = regime_series[m_as]
            for rname in KNOWN_REGIMES:
                rm = reg_as == rname
                rcnt = int(np.sum(rm))
                if rcnt == 0:
                    reg_diag[rname] = {"n": 0, "status": "SMALL_SAMPLE_DESCRIPTIVE_ONLY"}
                    continue
                pos90 = int(np.sum(e90_as[rm]))
                pos95 = int(np.sum(e95_as[rm]))
                iv_reg = evaluate_interval_metrics(y_as[rm], lo_split[rm], hi_split[rm], alpha=0.20)
                reg_diag[rname] = {
                    "n": rcnt,
                    "status": "SMALL_SAMPLE_DESCRIPTIVE_ONLY" if (rcnt < 100 or pos95 < 10) else "DESCRIPTIVE_ADEQUATE",
                    "E90": {
                        "positive_events": pos90,
                        "prevalence": round(float(np.mean(e90_as[rm])), 6),
                        "mean_predicted_prob": round(float(np.mean(p90_sel[rm])), 6),
                        "brier_score": round(float(np.mean(brier_losses(e90_as[rm], p90_sel[rm]))), 6),
                        "log_loss": round(float(np.mean(log_losses(e90_as[rm], p90_sel[rm]))), 6),
                    },
                    "E95": {
                        "positive_events": pos95,
                        "prevalence": round(float(np.mean(e95_as[rm])), 6),
                        "mean_predicted_prob": round(float(np.mean(p95_sel[rm])), 6),
                        "brier_score": round(float(np.mean(brier_losses(e95_as[rm], p95_sel[rm]))), 6),
                        "log_loss": round(float(np.mean(log_losses(e95_as[rm], p95_sel[rm]))), 6),
                    },
                    "conformal_split_interval": {
                        "coverage": iv_reg["empirical_coverage"],
                        "mean_width": iv_reg["mean_width"],
                    },
                }
        regime_robustness["horizons"][h_label] = reg_diag

        # 7) Persist non-executable JSON probability+conformal artifact & verify in independent subprocess
        model_id = f"CBE-NG-PROB-{h_label}-0.1.0-RESEARCH"
        art_path = MODELS_DIR / f"{model_id}.json"
        import sklearn
        art_payload = {
            "artifact_schema_version": PROB_ARTIFACT_SCHEMA,
            "model_identity": model_id,
            "model_status": "RESEARCH_ONLY",
            "is_live_prediction": False,
            "production_approved": False,
            "trading_enabled": False,
            "forecast_horizon_hours": h_hours,
            "target_definition": target_col,
            "target_units": "annualized_pct",
            "feature_schema_version": FEATURE_SCHEMA_V2_VERSION,
            "feature_schema_checksum": get_feature_schema_v2_checksum(),
            "feature_group": "F2",
            "ordered_feature_names": list(F2_COLS),
            "dataset_identity": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
            "dataset_checksum_sha256": dataset_checksum,
            "train_cutoff_utc": CAL_START_UTC,
            "calibration_cutoff_utc": ASSESS_START_UTC,
            "thresholds": {"T90": round(t90, 6), "T95": round(t95, 6), "method": "linear"},
            "events": selected_models_for_artifact,
            "conformal": {"quantile_replica": q_replica, "calibration": conf_info},
            "protocol_checksum_sha256": protocol_sha,
            "source_commit": _git_head(),
            "random_seed": BOOTSTRAP_SEED,
            "software_versions": {"python": platform.python_version(), "numpy": np.__version__, "sklearn": sklearn.__version__},
        }
        saved_art = save_probability_artifact(art_path, art_payload)

        # Independent subprocess reload verification on first 20 assessment rows
        sample_X = X_f2_as[:20]
        extra_map = {}
        for ev_key in ("E90", "E95"):
            if selected_models_for_artifact[ev_key]["uses_stacked_inputs"]:
                sp = selected_models_for_artifact[ev_key]["stacked_point_ridge_params"]
                pt_s = np.maximum(0.0, ((sample_X - np.asarray(sp["scaler_mean"])) / np.asarray(sp["scaler_scale"])) @ np.asarray(sp["coefficients"]) + float(sp["intercept"]))
                q10_s, _, q90_s, _ = predict_quantile_replica(q_replica, sample_X)
                extra_map[ev_key] = np.column_stack([pt_s, q90_s - q10_s])
        ref_preds = predict_from_probability_artifact(saved_art, sample_X, extra_map)

        sub_code = (
            "import json, sys, numpy as np\n"
            "from pathlib import Path\n"
            "from coin_behavior_engine.research.sprint54_extreme_volatility_probability import load_and_validate_probability_artifact, predict_from_probability_artifact, predict_quantile_replica\n"
            "art = load_and_validate_probability_artifact(Path(sys.argv[1]))\n"
            "X = np.array(json.loads(sys.argv[2]), dtype=np.float64)\n"
            "extra = {}\n"
            "for ek in ('E90', 'E95'):\n"
            "    ev = art['events'][ek]\n"
            "    if ev.get('uses_stacked_inputs'):\n"
            "        sp = ev['stacked_point_ridge_params']\n"
            "        pt = np.maximum(0.0, ((X - np.asarray(sp['scaler_mean'])) / np.asarray(sp['scaler_scale'])) @ np.asarray(sp['coefficients']) + float(sp['intercept']))\n"
            "        q10, _, q90, _ = predict_quantile_replica(art['conformal']['quantile_replica'], X)\n"
            "        extra[ek] = np.column_stack([pt, q90 - q10])\n"
            "out = predict_from_probability_artifact(art, X, extra)\n"
            "print(json.dumps({'p90': out['p90'].tolist(), 'p95': out['p95'].tolist()}))\n"
        )
        sub_out = subprocess.check_output(
            [sys.executable, "-c", sub_code, str(art_path), json.dumps(sample_X.tolist())],
            cwd=str(REPO_ROOT), text=True
        )
        sub_preds = json.loads(sub_out)
        diff90 = float(np.max(np.abs(np.asarray(sub_preds["p90"]) - ref_preds["p90"])))
        diff95 = float(np.max(np.abs(np.asarray(sub_preds["p95"]) - ref_preds["p95"])))
        assert diff90 < 1e-11 and diff95 < 1e-11

        artifacts_manifest["models"][h_label] = {
            "model_identity": model_id,
            "path": str(art_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "artifact_checksum_sha256": saved_art["artifact_checksum_sha256"],
            "subprocess_reload_verified": True,
            "max_abs_diff_p90": diff90,
            "max_abs_diff_p95": diff95,
        }

        # 8) Unified Offline Research Contract sample (latest eligible assessment origin — offline only!)
        s52_art_path = S52_MODELS_DIR / f"CBE-NG-MS-{h_label}-0.1.0-RESEARCH.json"
        pt_forecast_val = None
        if s52_art_path.exists():
            s52_art = load_multiscale_artifact(s52_art_path)
            pt_forecast_val = round(float(predict_from_multiscale_artifact(s52_art, X_f2_as[-1:])[0]), 6)
        unified_contract_samples[h_label] = {
            "model_identity": model_id,
            "model_checksum": saved_art["artifact_checksum_sha256"],
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "forecast_horizon_hours": h_hours,
            "forecast_origin_utc": str(df.loc[m_as, "timestamp_utc"].iloc[-1]),
            "target_definition": target_col,
            "point_volatility_forecast": pt_forecast_val,
            "quantile_lower": round(float(q10_as[-1]), 6),
            "quantile_upper": round(float(q90_as[-1]), 6),
            "conformal_lower": round(float(lo_split[-1]), 6),
            "conformal_upper": round(float(hi_split[-1]), 6),
            "nominal_interval_coverage": 0.80,
            "extreme_threshold_90": round(t90, 6),
            "extreme_threshold_95": round(t95, 6),
            "probability_exceedance_90": round(float(p90_sel[-1]), 6),
            "probability_exceedance_95": round(float(p95_sel[-1]), 6),
            "calibration_identity": {
                "E90": selected_models_for_artifact["E90"]["calibrator"]["method"],
                "E95": selected_models_for_artifact["E95"]["calibrator"]["method"],
                "conformal": "SPLIT_CONFORMAL_CALIBRATION_2026_01_TO_06",
            },
            "scientific_evidence_status": "RETROSPECTIVE_RESEARCH_ONLY",
            "availability_status": "OFFLINE_RESEARCH_CONTRACT_ONLY",
            "unavailable_reason": None,
            "is_live_prediction": False,
            "production_approved": False,
        }

    phase_times["phase2_modeling_calibration_conformal_sec"] = round(time.perf_counter() - tp, 3)

    # Phase 3: Multiplicity control (Holm-Bonferroni across the 6 primary tests)
    raw_pvals = [t["raw_p_value"] for t in primary_tests]
    adj_pvals = holm_bonferroni_adjust(raw_pvals)
    for t_obj, p_adj in zip(primary_tests, adj_pvals):
        t_obj["holm_adjusted_p_value"] = round(float(p_adj), 6)
        t_obj["significant_holm_0_05"] = bool(p_adj < 0.05)
        t_obj["scientific_classification"] = _classify_scientific_result(
            p_adj, float(t_obj["bss_vs_har_rv"] or 0.0), t_obj["positive_events"], t_obj["coherence_final_violations"]
        )

    # Phase 4: Generate concise research visualizations
    tp = time.perf_counter()
    # Plot 1: Reliability curves (6 panels)
    fig, axes = plt.subplots(2, 3, figsize=(13, 7.5))
    for idx, key in enumerate(("H4_E90", "H12_E90", "H24_E90", "H4_E95", "H12_E95", "H24_E95")):
        ax = axes[idx // 3][idx % 3]
        bins_r = plot_cache[key]["rel"]["bins"]
        xs = [b["mean_predicted_prob"] for b in bins_r if b["count"] > 0]
        ys = [b["observed_frequency"] for b in bins_r if b["count"] > 0]
        ax.plot([0, 1], [0, 1], "k--", lw=1, alpha=0.6)
        ax.plot(xs, ys, "o-", color="#0284c7", lw=2)
        ax.set_title(f"{key} (ECE={plot_cache[key]['rel']['ece']:.4f})", fontsize=10)
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.grid(alpha=0.25)
    fig.suptitle("Sprint 54 — Extreme Volatility Reliability Curves (Retrospective Assessment)", fontsize=12)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "01_reliability_curves.png", dpi=130)
    plt.close(fig)

    # Plot 2: Brier Skill Score comparison vs HAR-RV and EWMA
    fig, ax = plt.subplots(figsize=(10, 4.8))
    labels = [t["hypothesis_id"] for t in primary_tests]
    x = np.arange(len(labels))
    w = 0.35
    ax.bar(x - w / 2, [100.0 * (t["bss_vs_har_rv"] or 0.0) for t in primary_tests], w, label="BSS vs HAR-RV (%)", color="#0284c7")
    ax.bar(x + w / 2, [100.0 * (t["bss_vs_ewma"] or 0.0) for t in primary_tests], w, label="BSS vs EWMA (%)", color="#10b981")
    ax.axhline(0.0, color="#0f172a", lw=1)
    ax.axhline(5.0, color="#ef4444", ls="--", lw=1, label="5% Practical Threshold")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Brier Skill Score (%)")
    ax.set_title("Sprint 54 — Brier Skill Score vs HAR-RV and EWMA Benchmarks")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "02_bss_comparison.png", dpi=130)
    plt.close(fig)

    # Plot 3: Probability distribution diagnostics (H4/H12/H24 E90)
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    for i, key in enumerate(("H4_E90", "H12_E90", "H24_E90")):
        axes[i].hist(plot_cache[key]["p_cand"], bins=25, color="#38bdf8", edgecolor="#0f172a", alpha=0.8)
        axes[i].set_title(f"{key} Predicted Probabilities")
        axes[i].set_xlabel("P(Exceedance)")
        axes[i].grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "03_probability_distributions.png", dpi=130)
    plt.close(fig)

    # Plot 4: Interval coverage vs width (Before vs Split Conformal vs Block Conformal)
    fig, ax = plt.subplots(figsize=(9, 4.6))
    for h_label, col in (("H4", "#0284c7"), ("H12", "#f59e0b"), ("H24", "#10b981")):
        cr = conformal_report["horizons"][h_label]
        pts = [
            ("Uncal", cr["uncalibrated_replica"]),
            ("Split", cr["split_conformal"]),
            ("Block", cr["block_strided_conformal_heuristic"]),
        ]
        ax.plot([p[1]["mean_width"] for p in pts], [100.0 * p[1]["empirical_coverage"] for p in pts], "o-", label=h_label, color=col)
        for nm, m in pts:
            ax.annotate(f"{h_label}-{nm}", (m["mean_width"], 100.0 * m["empirical_coverage"]), fontsize=8)
    ax.axhline(80.0, color="#ef4444", ls="--", lw=1, label="Nominal 80%")
    ax.set_xlabel("Mean Interval Width (Annualized Vol %)")
    ax.set_ylabel("Empirical Coverage (%)")
    ax.set_title("Sprint 54 — Conformalized Quantile Intervals: Coverage vs Width")
    ax.legend()
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "04_interval_coverage_vs_width.png", dpi=130)
    plt.close(fig)

    # Plot 5: Paired Brier loss difference 95% HAC & Bootstrap CIs
    fig, ax = plt.subplots(figsize=(10, 4.8))
    y_pos = np.arange(len(primary_tests))
    for i, t_obj in enumerate(primary_tests):
        m_val = t_obj["mean_paired_brier_diff"]
        b_lo, b_hi = t_obj["bootstrap_primary"]["mean_d_ci_95"]
        ax.errorbar(m_val, i, xerr=[[max(0.0, m_val - b_lo)], [max(0.0, b_hi - m_val)]], fmt="o", color="#0284c7", capsize=4)
    ax.axvline(0.0, color="#ef4444", ls="--", lw=1.2)
    ax.set_yticks(y_pos)
    ax.set_yticklabels([t["hypothesis_id"] for t in primary_tests])
    ax.set_xlabel("Mean Paired Brier Loss Diff (BS_HAR - BS_Candidate; >0 favors Candidate)")
    ax.set_title("Sprint 54 — Dependence-Aware 95% Block Bootstrap Confidence Intervals")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "05_paired_loss_confidence_intervals.png", dpi=130)
    plt.close(fig)
    phase_times["phase3_plots_sec"] = round(time.perf_counter() - tp, 3)

    # Phase 5: Write all 16 deliverables + Governance Durability Review + Prospective Protocol Draft
    freeze_res = verify_sprint07_freeze()
    assert freeze_res["verified"] is True and freeze_res["canonical_hashes_verified"] == 29

    gov_sha = subprocess.check_output(["git", "rev-parse", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    gov_remote = subprocess.check_output(["git", "ls-remote", "--heads", "origin", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    s45_lock_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_lock_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()

    gov_review = {
        "sprint": "54",
        "reviewed_at_utc": _now_utc(),
        "governance_branch": "research/sprint53-1-formal-protocol-lock",
        "governance_commit": gov_sha,
        "sprint45_effective_protocol_checksum": s45_lock_sha,
        "sprint45_checksum_verified": s45_lock_sha == "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2",
        "nextgen_effective_protocol_lock_checksum": ng_lock_sha,
        "nextgen_checksum_verified": ng_lock_sha == "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678",
        "remote_persistence_status": "REMOTE_BACKED_UP" if gov_remote else "LOCAL_ONLY_NOT_PUSHED",
        "durable_backup_recommendation": "With explicit operator authorization, push research/sprint53-1-formal-protocol-lock to an access-controlled private remote mirror and archive signed SHA256 lock manifests offline before Gate A (2027-03-14T20:00:00Z).",
        "immutable_observation_retention_review": {
            "gate_a_utc": "2027-03-14T20:00:00Z",
            "gate_b_utc": "2027-06-12T20:00:00Z",
            "nextgen_start_utc": "2027-01-01T00:00:00Z",
            "gate_c_utc": "2027-07-01T00:00:00Z",
            "recommendation": "Preserve immutable read-only monthly Parquet archives with SHA256 manifests at Gate A/B/C close without modifying the mutable operational archive scheduler.",
        },
        "protected_observation_inspected": False,
    }

    prospective_draft = {
        "draft_id": "CBE_SPRINT_54_EXTREME_VOL_PROBABILITY_PROSPECTIVE_DRAFT_V1",
        "status": "DRAFT_NOT_LOCKED_NOT_AUTHORIZED",
        "locked": False,
        "requires_separate_operator_authorization": True,
        "candidate_identities": [f"CBE-NG-PROB-{h}-0.1.0-RESEARCH" for h in ("H4", "H12", "H24")],
        "frozen_thresholds": {h: event_definitions["horizons"][h] for h in ("H4", "H12", "H24")},
        "primary_proper_scoring_rule": "brier_score",
        "strong_benchmarks": ["B0_PREVALENCE", "B1_EWMA_PROB", "B2_HAR_RV_PROB"],
        "primary_family": ["H4_E90", "H4_E95", "H12_E90", "H12_E95", "H24_E90", "H24_E95"],
        "multiplicity_policy": "Holm-Bonferroni FWER alpha=0.05",
        "minimum_event_support": 25,
        "dependence_aware_inference": "Newey-West HAC + circular block bootstrap (B=2000, seed=42, blocks 24h/48h/72h)",
        "required_observation_duration_days": 180,
        "interim_looks": 0,
        "proposed_start_rule": "MUST_START_STRICTLY_AFTER_FORMAL_OPERATOR_LOCK_ZERO_RETROSPECTIVE_START",
        "calendar_overlap_disclosure": "Any prospective start prior to 2027-07-01T00:00:00Z will overlap with the locked Sprint 45 and NextGen 0.2.0 BTCUSDT validation windows; overlapping windows share BTCUSDT volatility shocks and cannot be treated as independent validations.",
    }

    statistical_evidence = {
        "sprint": "54",
        "generated_at_utc": _now_utc(),
        "protocol_commit": protocol_commit,
        "protocol_sha256": protocol_sha,
        "multiplicity_correction": "holm_bonferroni_6_primary_tests_alpha_0_05",
        "practical_bss_threshold": PRACTICAL_BSS_THRESHOLD,
        "primary_tests": primary_tests,
    }

    unified_contract = {
        "contract_schema_version": "CBE_UNIFIED_PROBABILISTIC_RESEARCH_CONTRACT_1.0",
        "scope": "OFFLINE_RESEARCH_ONLY_NOT_EXPOSED_IN_PRODUCTION_API_OR_DASHBOARD",
        "is_live_prediction": False,
        "production_approved": False,
        "scientific_evidence_status": "RETROSPECTIVE_RESEARCH_ONLY",
        "samples_by_horizon": unified_contract_samples,
    }

    # Write CSV & JSON deliverables
    pd.DataFrame(prob_comparison_rows).to_csv(OUT_DIR / "CBE_Sprint_54_Probability_Model_Comparison.csv", index=False)
    pd.DataFrame(conformal_rows).to_csv(OUT_DIR / "CBE_Sprint_54_Conformal_Interval_Comparison.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Event_Definitions.json", event_definitions)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Data_Lineage.json", data_lineage)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Probability_Calibration.json", calibration_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Reliability_Diagnostics.json", reliability_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Statistical_Evidence.json", statistical_evidence)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Conformal_Calibration_Report.json", conformal_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Regime_Robustness.json", regime_robustness)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Model_Artifacts_Manifest.json", artifacts_manifest)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Unified_Research_Contract.json", unified_contract)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Prospective_Protocol_Draft.json", prospective_draft)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_54_Governance_Durability_Review.json", gov_review)

    # Write Research Report Markdown
    table_lines = [
        "| Hypothesis | Pos Events | Brier (Cand) | Brier (HAR-RV) | BSS vs HAR-RV | LogLoss | ROC-AUC | PR-AUC | Holm p | Class |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for t_obj in primary_tests:
        table_lines.append(
            f"| {t_obj['hypothesis_id']} | {t_obj['positive_events']} | {t_obj['brier_candidate']:.6f} | "
            f"{t_obj['brier_har_rv']:.6f} | {100.0*(t_obj['bss_vs_har_rv'] or 0.0):+.2f}% | "
            f"{t_obj['log_loss']:.4f} | {t_obj['roc_auc']:.4f} | {t_obj['pr_auc']:.4f} | "
            f"{t_obj['holm_adjusted_p_value']:.4f} | **{t_obj['scientific_classification']}** |"
        )

    conf_lines = [
        "| Horizon | Uncal Cov | Split Conf Cov | Block Conf Cov | Uncal Width | Split Width | Uncal Winkler | Split Winkler |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for h_label in ("H4", "H12", "H24"):
        cr = conformal_report["horizons"][h_label]
        u, s, b = cr["uncalibrated_replica"], cr["split_conformal"], cr["block_strided_conformal_heuristic"]
        conf_lines.append(
            f"| {h_label} | {100*u['empirical_coverage']:.2f}% | {100*s['empirical_coverage']:.2f}% | "
            f"{100*b['empirical_coverage']:.2f}% | {u['mean_width']:.2f} | {s['mean_width']:.2f} | "
            f"{u['winkler_score']:.2f} | {s['winkler_score']:.2f} |"
        )

    total_elapsed = round(time.perf_counter() - t0, 3)
    phase_times["total_sec"] = total_elapsed

    report_md = f"""# COIN BEHAVIOR ENGINE — MASTER SPRINT 54 RESEARCH REPORT
## Extreme Volatility Probability Engine, Tail Calibration & Conformal Uncertainty

- **Status:** `SPRINT54_EXTREME_VOLATILITY_PROBABILITY_RESEARCH_COMPLETE`
- **Validation Classification:** `RETROSPECTIVE_RESEARCH_REUSE` (NOT an untouched independent holdout or prospective confirmation)
- **Protocol Commit:** `{protocol_commit}` (`SHA-256: {protocol_sha}`)
- **Dataset:** `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`SHA-256: {dataset_checksum}`, max open `{max_ts_accessed}`)
- **Protected Outcome Inspection:** `STRICTLY_NONE`
- **Canonical Model:** `{FROZEN_MODEL_VERSION}` (`STRICTLY_FROZEN`, `29/29` verified)
- **Production Deployment:** `STRICTLY_NOT_DEPLOYED` | **Live Trading:** `PERMANENTLY_PROHIBITED`

## 1. Extreme Volatility Event Probability Results (vs HAR-RV Probability Benchmark)

{chr(10).join(table_lines)}

## 2. Conformalized Conditional Quantile Intervals (Nominal 80%, Leakage-Free Earlier-Cutoff Replicas)

{chr(10).join(conf_lines)}

> **Dependence Limitation:** Both standard split conformal and the non-overlapping stride-`h` block heuristic are evaluated empirically under financial time-series dependence; neither provides a distribution-free finite-sample coverage guarantee under nonstationarity.

## 3. Execution Timing
- Phase 1 (Data & Features): `{phase_times['phase1_data_and_features_sec']}s`
- Phase 2 (Modeling, Calibration, Conformal & Subprocess Reload): `{phase_times['phase2_modeling_calibration_conformal_sec']}s`
- Phase 3 (Visualizations): `{phase_times['phase3_plots_sec']}s`
- Total: `{total_elapsed}s`
"""
    (OUT_DIR / "CBE_Sprint_54_Research_Report.md").write_text(report_md, encoding="utf-8")

    # 16. SHA256 Artifact Manifest
    deliverable_files = [
        "CBE_Sprint_54_Research_Report.md",
        "CBE_Sprint_54_Research_Protocol.json",
        "CBE_Sprint_54_Event_Definitions.json",
        "CBE_Sprint_54_Data_Lineage.json",
        "CBE_Sprint_54_Probability_Model_Comparison.csv",
        "CBE_Sprint_54_Probability_Calibration.json",
        "CBE_Sprint_54_Reliability_Diagnostics.json",
        "CBE_Sprint_54_Statistical_Evidence.json",
        "CBE_Sprint_54_Conformal_Interval_Comparison.csv",
        "CBE_Sprint_54_Conformal_Calibration_Report.json",
        "CBE_Sprint_54_Regime_Robustness.json",
        "CBE_Sprint_54_Model_Artifacts_Manifest.json",
        "CBE_Sprint_54_Unified_Research_Contract.json",
        "CBE_Sprint_54_Prospective_Protocol_Draft.json",
        "CBE_Sprint_54_Governance_Durability_Review.json",
        "plots/01_reliability_curves.png",
        "plots/02_bss_comparison.png",
        "plots/03_probability_distributions.png",
        "plots/04_interval_coverage_vs_width.png",
        "plots/05_paired_loss_confidence_intervals.png",
    ]
    manifest_entries = {}
    for rel in deliverable_files:
        fp = OUT_DIR / rel
        assert fp.exists(), f"Missing deliverable: {rel}"
        manifest_entries[rel] = {"sha256": _sha256_file(fp), "size_bytes": fp.stat().st_size}
    manifest = {
        "sprint": "54",
        "generated_at_utc": _now_utc(),
        "artifact_count": len(manifest_entries),
        "phase_timings_sec": phase_times,
        "artifacts": manifest_entries,
    }
    mp = OUT_DIR / "CBE_Sprint_54_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mp, manifest)
    return {
        "manifest_sha256": _sha256_file(mp),
        "phase_timings_sec": phase_times,
        "primary_tests": primary_tests,
        "conformal": conformal_report["horizons"],
        "events": event_definitions["horizons"],
    }


if __name__ == "__main__":
    summary = run_sprint54_pipeline()
    print("SPRINT54_COMPLETE:", json.dumps({
        "manifest_sha256": summary["manifest_sha256"],
        "timings": summary["phase_timings_sec"],
        "classes": {t["hypothesis_id"]: {"class": t["scientific_classification"], "bss_har": t["bss_vs_har_rv"], "p_holm": t["holm_adjusted_p_value"], "pos": t["positive_events"]} for t in summary["primary_tests"]},
    }, indent=2))
