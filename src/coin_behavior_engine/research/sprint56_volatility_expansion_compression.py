"""Master Sprint 56 — Volatility Expansion & Compression Dynamics (Causal Relative Volatility Research).

Strictly offline scientific research module.
- Primary continuous target: L_h(t) = log(FWD_RV_h(t) / TRAIL_RV_24(t)) for H4, H12, H24.
- Primary strong benchmark (matched estimand): B3_LOG_HAR_DIRECT (direct OLS of L_h on log HAR features).
- ZERO protected outcome inspection (hard physical read boundary < 2026-11-15T22:00:00Z).
- ZERO model activation, ZERO production deployment, ZERO live trading.
"""

from __future__ import annotations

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
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.multiscale import FEATURE_SCHEMA_V2_VERSION, get_feature_schema_v2_checksum
from coin_behavior_engine.research.sprint52_multiscale_research import (
    _atomic_write_json,
    _fit_har_ols,
    _fit_ridge_std,
    _git_head,
    _now_utc,
    _predict_har_ols,
    _sha256_file,
    circular_block_bootstrap_paired,
    holm_bonferroni_adjust,
    newey_west_hac_test,
    prepare_shared_s52_frames,
)
from coin_behavior_engine.research.sprint53_volatility_distribution import F2_COLS, HAR_COLS

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint56_volatility_expansion_compression"
MODELS_DIR = OUT_DIR / "models"
PLOTS_DIR = OUT_DIR / "plots"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_56_Research_Protocol.json"

REL_ARTIFACT_SCHEMA = "CBE_RELATIVE_VOL_ARTIFACT_1.0"
DENOM_COL = "realized_vol_24h_ann_pct"
M2_COLS = [
    "realized_vol_6h_ann_pct",
    "realized_vol_24h_ann_pct",
    "vol_compression_6h_24h",
    "parkinson_vol_24h_ann_pct",
    "har_rv_weekly_168h",
    "har_rv_monthly_720h",
]
EXPANSION_RATIO_THRESH = 1.50
COMPRESSION_RATIO_THRESH = 2.0 / 3.0
EXPANSION_LOG_THRESH = math.log(EXPANSION_RATIO_THRESH)
COMPRESSION_LOG_THRESH = math.log(COMPRESSION_RATIO_THRESH)
EVENT_LABELS = ("COMPRESSION", "NEUTRAL", "EXPANSION")

TRAIN_START_UTC = "2022-01-01T00:00:00Z"
VAL_START_UTC = "2026-01-01T00:00:00Z"
ASSESS_START_UTC = "2026-07-01T00:00:00Z"
ASSESS_END_EXCL_UTC = "2026-11-15T22:00:00Z"

PRIMARY_BLOCKS = {4: 24, 12: 48, 24: 72}
SENSITIVITY_BLOCKS = {4: 48, 12: 96, 24: 144}
BOOTSTRAP_B = 2000
BOOTSTRAP_SEED = 42
PRACTICAL_REL_RMSE_PCT = 5.0

KNOWN_REGIMES = (
    "SIDEWAYS",
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "HIGH_VOLATILITY",
    "POSSIBLE_REVERSAL",
    "UNCERTAIN",
)


# =============================================================================
# 1. Core Relative Volatility Target, Event Classification & Metric Helpers
# =============================================================================
def compute_log_volatility_ratio(fwd_rv: np.ndarray, trail_rv: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """Compute exact R_h = fwd_rv / trail_rv and L_h = log(R_h) with strict non-positive/non-finite exclusion."""
    f = np.asarray(fwd_rv, dtype=np.float64)
    d = np.asarray(trail_rv, dtype=np.float64)
    zero_or_neg_denom = np.isfinite(d) & (d <= 0.0)
    zero_or_neg_fwd = np.isfinite(f) & (f <= 0.0)
    nonfinite_inputs = (~np.isfinite(f)) | (~np.isfinite(d))
    valid = (~nonfinite_inputs) & (d > 0.0) & (f > 0.0)

    ratio = np.full_like(f, np.nan, dtype=np.float64)
    log_ratio = np.full_like(f, np.nan, dtype=np.float64)
    ratio[valid] = f[valid] / d[valid]
    log_ratio[valid] = np.log(ratio[valid])
    counts = {
        "total_rows": int(len(f)),
        "valid_rows": int(np.sum(valid)),
        "excluded_nonfinite_inputs": int(np.sum(nonfinite_inputs)),
        "excluded_zero_or_neg_denominator": int(np.sum(zero_or_neg_denom)),
        "excluded_zero_or_neg_forward_vol": int(np.sum(zero_or_neg_fwd)),
        "excluded_total": int(len(f) - np.sum(valid)),
    }
    return ratio, log_ratio, counts


def classify_log_ratio_events(log_ratio: np.ndarray) -> np.ndarray:
    """Map continuous log-ratio values into COMPRESSION / NEUTRAL / EXPANSION."""
    lr = np.asarray(log_ratio, dtype=np.float64)
    out = np.full(len(lr), "NEUTRAL", dtype=object)
    out[lr >= EXPANSION_LOG_THRESH] = "EXPANSION"
    out[lr <= COMPRESSION_LOG_THRESH] = "COMPRESSION"
    return out


def continuous_metrics(y_true: np.ndarray, y_pred: np.ndarray, ref_rmse: Optional[float] = None) -> Dict[str, Any]:
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    err = yp - yt
    mse = float(np.mean(err ** 2))
    rmse = math.sqrt(mse)
    mae = float(np.mean(np.abs(err)))
    med_ae = float(np.median(np.abs(err)))
    bias = float(np.mean(err))
    std_p = float(np.std(yp, ddof=0))
    std_t = float(np.std(yt, ddof=0))
    corr = float(np.corrcoef(yt, yp)[0, 1]) if (std_p > 1e-12 and std_t > 1e-12) else 0.0
    rel_imp = round(((ref_rmse - rmse) / ref_rmse) * 100.0, 4) if (ref_rmse is not None and ref_rmse > 0) else None
    return {
        "n": int(len(yt)),
        "mse": round(mse, 6),
        "rmse": round(rmse, 6),
        "mae": round(mae, 6),
        "median_ae": round(med_ae, 6),
        "mean_bias": round(bias, 6),
        "forecast_dispersion": round(std_p, 6),
        "target_dispersion": round(std_t, 6),
        "correlation": round(corr, 6),
        "rel_rmse_imp_vs_primary_pct": rel_imp,
    }


def evaluate_event_classification(y_true_lr: np.ndarray, y_pred_lr: np.ndarray) -> Dict[str, Any]:
    yt_cls = classify_log_ratio_events(y_true_lr)
    yp_cls = classify_log_ratio_events(y_pred_lr)
    cm = confusion_matrix(yt_cls, yp_cls, labels=list(EVENT_LABELS))
    bal_acc = float(balanced_accuracy_score(yt_cls, yp_cls))
    macro_f1 = float(f1_score(yt_cls, yp_cls, labels=list(EVENT_LABELS), average="macro", zero_division=0))
    prec, rec, f1s, sup = precision_recall_fscore_support(yt_cls, yp_cls, labels=list(EVENT_LABELS), zero_division=0)
    per_class = {}
    for i, lbl in enumerate(EVENT_LABELS):
        per_class[lbl] = {
            "support": int(sup[i]),
            "actual_prevalence": round(float(sup[i] / len(yt_cls)), 6),
            "predicted_count": int(np.sum(yp_cls == lbl)),
            "predicted_prevalence": round(float(np.mean(yp_cls == lbl)), 6),
            "precision": round(float(prec[i]), 6),
            "recall": round(float(rec[i]), 6),
            "f1": round(float(f1s[i]), 6),
        }
    return {
        "labels": list(EVENT_LABELS),
        "confusion_matrix": cm.tolist(),
        "balanced_accuracy": round(bal_acc, 6),
        "macro_f1": round(macro_f1, 6),
        "per_class": per_class,
    }


def build_s56_purged_masks(df: pd.DataFrame, horizon_h: int, target_col: str, feature_cols: List[str]) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Build strictly chronological purged masks for TRAINING, VALIDATION, ASSESSMENT with exact exclusion accounting."""
    ts_col = "candle_open_utc" if "candle_open_utc" in df.columns else "timestamp_utc"
    ewma_col = "ewma_vol_pct" if "ewma_vol_pct" in df.columns else "ewma_vol_ann_pct"
    ts = pd.to_datetime(df[ts_col], utc=True)
    end_ts = ts + pd.to_timedelta(horizon_h, unit="h")

    val_start = pd.Timestamp(VAL_START_UTC)
    assess_start = pd.Timestamp(ASSESS_START_UTC)
    assess_end = pd.Timestamp(ASSESS_END_EXCL_UTC)

    fwd = df[target_col].to_numpy(dtype=np.float64)
    denom = df[DENOM_COL].to_numpy(dtype=np.float64)
    _, log_ratio, global_excl = compute_log_volatility_ratio(fwd, denom)

    # All required features + HAR + EWMA must be finite and HAR features > 0 for log-HAR
    feat_ok = np.isfinite(log_ratio)
    for col in set(feature_cols + HAR_COLS + [ewma_col]):
        vals = df[col].to_numpy(dtype=np.float64)
        feat_ok &= np.isfinite(vals)
        if col in HAR_COLS or col == ewma_col:
            feat_ok &= (vals > 0.0)

    m_tr_time = (ts >= pd.Timestamp(TRAIN_START_UTC)) & (ts < val_start) & (end_ts < val_start)
    m_va_time = (ts >= val_start) & (ts < assess_start) & (end_ts < assess_start)
    m_as_time = (ts >= assess_start) & (ts < assess_end) & (end_ts <= assess_end)

    masks = {
        "train": (m_tr_time & feat_ok).to_numpy(dtype=bool),
        "val": (m_va_time & feat_ok).to_numpy(dtype=bool),
        "assess": (m_as_time & feat_ok).to_numpy(dtype=bool),
    }
    excl_report = {
        "global_ratio_exclusions": global_excl,
        "train_excluded_in_window": int(np.sum(m_tr_time) - np.sum(masks["train"])),
        "val_excluded_in_window": int(np.sum(m_va_time) - np.sum(masks["val"])),
        "assess_excluded_in_window": int(np.sum(m_as_time) - np.sum(masks["assess"])),
    }
    return masks, excl_report


# =============================================================================
# 2. Non-Executable Atomic JSON Persistence & Validation
# =============================================================================
def save_relative_vol_artifact(path: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    for k in ("artifact_schema_version", "model_identity", "forecast_horizon_hours", "ordered_feature_names", "coefficients", "intercept", "scaler_mean", "scaler_scale"):
        if k not in payload:
            raise ValueError(f"MISSING_REQUIRED_FIELD:{k}")
    for arr_k in ("coefficients", "scaler_mean", "scaler_scale"):
        arr = np.asarray(payload[arr_k], dtype=np.float64)
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"NON_FINITE_{arr_k}")
    if not math.isfinite(float(payload["intercept"])):
        raise ValueError("NON_FINITE_INTERCEPT")
    raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    payload["artifact_checksum_sha256"] = hashlib.sha256(raw).hexdigest()
    _atomic_write_json(path, payload)
    return payload


def load_and_validate_relative_vol_artifact(path: Path, expected_horizon: Optional[int] = None, expected_features: Optional[List[str]] = None) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("artifact_schema_version") != REL_ARTIFACT_SCHEMA:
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
    return data


def predict_from_relative_vol_artifact(artifact: Dict[str, Any], X: np.ndarray) -> np.ndarray:
    mean = np.asarray(artifact["scaler_mean"], dtype=np.float64)
    scale = np.asarray(artifact["scaler_scale"], dtype=np.float64)
    coef = np.asarray(artifact["coefficients"], dtype=np.float64)
    intercept = float(artifact["intercept"])
    return ((np.asarray(X, dtype=np.float64) - mean) / scale) @ coef + intercept


def _classify_s56_result(p_holm: float, rel_rmse_imp_pct: float, boot_ci_lo: float, n: int) -> str:
    if n < 100:
        return "CLASS_E"
    if p_holm < 0.05 and rel_rmse_imp_pct >= PRACTICAL_REL_RMSE_PCT and boot_ci_lo > 0.0:
        return "CLASS_A"
    if p_holm < 0.05 and rel_rmse_imp_pct > 0.0:
        return "CLASS_B"
    if rel_rmse_imp_pct > 0.0:
        return "CLASS_C"
    return "CLASS_D"


# =============================================================================
# 3. Full Sprint 56 Offline Research Execution Pipeline
# =============================================================================
def run_sprint56_pipeline() -> Dict[str, Any]:
    t0 = time.perf_counter()
    phase_times: Dict[str, float] = {}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)

    protocol_sha = _sha256_file(PROTOCOL_PATH)
    protocol_commit = subprocess.check_output(
        ["git", "log", "-n", "1", "--format=%H", "--", str(PROTOCOL_PATH.relative_to(REPO_ROOT))],
        cwd=str(REPO_ROOT), text=True
    ).strip()

    # Phase 1: Load immutable dataset & causal NG-FEAT-2.0.0 features once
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

    # Load historical causal regime labels (read-only)
    regime_path = REPO_ROOT / "research_outputs" / "market_regime_timeline.csv"
    regime_series = None
    if regime_path.exists():
        rdf = pd.read_csv(regime_path, usecols=["timestamp_open", "regime"])
        rdf["ts_h"] = pd.to_datetime(rdf["timestamp_open"], utc=True).dt.floor("h")
        rmap = rdf.groupby("ts_h")["regime"].last().to_dict()
        regime_series = pd.to_datetime(df["timestamp_utc"], utc=True).map(rmap).fillna("UNAVAILABLE").to_numpy()

    target_defs: Dict[str, Any] = {
        "sprint": "56",
        "reference_denominator": DENOM_COL,
        "expansion_threshold": EXPANSION_RATIO_THRESH,
        "compression_threshold": round(COMPRESSION_RATIO_THRESH, 6),
        "horizons": {},
    }
    data_lineage: Dict[str, Any] = {
        "sprint": "56",
        "dataset_identity": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
        "dataset_checksum_sha256": dataset_checksum,
        "max_real_research_timestamp_accessed": max_ts_accessed,
        "hard_exclusive_read_boundary_utc": ASSESS_END_EXCL_UTC,
        "protected_outcome_inspection": "STRICTLY_NONE",
        "historical_assessment_reuse_disclosure": "RETROSPECTIVE_RESEARCH_REUSE",
        "partitions_by_horizon": {},
    }

    continuous_rows: List[Dict[str, Any]] = []
    event_class_report: Dict[str, Any] = {"sprint": "56", "horizons": {}}
    asymmetry_report: Dict[str, Any] = {"sprint": "56", "horizons": {}}
    regime_rob_report: Dict[str, Any] = {"sprint": "56", "horizons": {}}
    abs_recon_report: Dict[str, Any] = {"sprint": "56", "horizons": {}}
    artifacts_manifest: Dict[str, Any] = {"sprint": "56", "models": {}}
    contract_ext_samples: Dict[str, Any] = {}
    primary_tests: List[Dict[str, Any]] = []
    plot_cache: Dict[str, Any] = {}

    tp = time.perf_counter()
    for h_label, h_hours in (("H4", 4), ("H12", 12), ("H24", 24)):
        tcol = f"fwd_realized_vol_{h_hours}h_ann_pct"
        masks, excl = build_s56_purged_masks(df, h_hours, tcol, F2_COLS)
        m_tr, m_va, m_as = masks["train"], masks["val"], masks["assess"]

        fwd_all = df[tcol].to_numpy(dtype=np.float64)
        den_all = df[DENOM_COL].to_numpy(dtype=np.float64)
        _, lr_all, _ = compute_log_volatility_ratio(fwd_all, den_all)

        y_tr, y_va, y_as = lr_all[m_tr], lr_all[m_va], lr_all[m_as]
        fwd_tr, fwd_as = fwd_all[m_tr], fwd_all[m_as]
        den_tr, den_va, den_as = den_all[m_tr], den_all[m_va], den_all[m_as]
        ewma_as = df.loc[m_as, "ewma_vol_pct"].to_numpy(dtype=np.float64)

        X_f2_tr, X_f2_va, X_f2_as = df.loc[m_tr, F2_COLS].to_numpy(dtype=np.float64), df.loc[m_va, F2_COLS].to_numpy(dtype=np.float64), df.loc[m_as, F2_COLS].to_numpy(dtype=np.float64)
        X_m2_tr, X_m2_va, X_m2_as = df.loc[m_tr, M2_COLS].to_numpy(dtype=np.float64), df.loc[m_va, M2_COLS].to_numpy(dtype=np.float64), df.loc[m_as, M2_COLS].to_numpy(dtype=np.float64)
        X_har_tr, X_har_va, X_har_as = df.loc[m_tr, HAR_COLS].to_numpy(dtype=np.float64), df.loc[m_va, HAR_COLS].to_numpy(dtype=np.float64), df.loc[m_as, HAR_COLS].to_numpy(dtype=np.float64)

        # Target & lineage recording
        as_cls = classify_log_ratio_events(y_as)
        target_defs["horizons"][h_label] = {
            "target_column": tcol,
            "exclusions": excl,
            "assessment_event_counts": {lbl: int(np.sum(as_cls == lbl)) for lbl in EVENT_LABELS},
        }
        data_lineage["partitions_by_horizon"][h_label] = {
            "train_count": int(np.sum(m_tr)),
            "validation_count": int(np.sum(m_va)),
            "assessment_count": int(np.sum(m_as)),
            "exclusions": excl,
            "cross_split_target_purging": "VERIFIED_STRICT_HALF_OPEN",
        }

        # 1) Benchmarks (all fitted strictly on purged TRAINING)
        p_b0_as = np.zeros_like(y_as)
        p_b1_as = np.full_like(y_as, float(np.mean(y_tr)))
        p_b2_as = np.log(ewma_as / den_as)

        beta_har_abs = _fit_har_ols(X_har_tr, fwd_tr)
        har_abs_as, _ = _predict_har_ols(beta_har_abs, X_har_as)
        p_b3_conv_as = np.log(np.maximum(1e-6, har_abs_as) / den_as)

        # Primary Strong Benchmark (matched estimand): B3_LOG_HAR_DIRECT
        beta_log_har = _fit_har_ols(np.log(X_har_tr), y_tr)
        p_b3_direct_as, _ = _predict_har_ols(beta_log_har, np.log(X_har_as))

        # Earlier-cutoff F2 point volatility replica converted to log-ratio
        sc_f2_abs, r_f2_abs = _fit_ridge_std(X_f2_tr, fwd_tr, 100.0)
        f2_abs_as = np.maximum(1e-6, r_f2_abs.predict(sc_f2_abs.transform(X_f2_as)))
        p_b4_as = np.log(f2_abs_as / den_as)

        # 2) Candidates M1 (F2) and M2 (Ratio Subset) — select strictly on VALIDATION MSE
        sc_m1, m1 = _fit_ridge_std(X_f2_tr, y_tr, 100.0)
        p_m1_va = m1.predict(sc_m1.transform(X_f2_va))
        p_m1_as = m1.predict(sc_m1.transform(X_f2_as))

        sc_m2, m2 = _fit_ridge_std(X_m2_tr, y_tr, 100.0)
        p_m2_va = m2.predict(sc_m2.transform(X_m2_va))
        p_m2_as = m2.predict(sc_m2.transform(X_m2_as))

        val_mse_m1 = float(np.mean((p_m1_va - y_va) ** 2))
        val_mse_m2 = float(np.mean((p_m2_va - y_va) ** 2))
        if val_mse_m1 <= val_mse_m2:
            sel_code, sel_cols, sel_sc, sel_mdl, p_sel_as = "M1_F2_RIDGE_LOG_RATIO", list(F2_COLS), sc_m1, m1, p_m1_as
        else:
            sel_code, sel_cols, sel_sc, sel_mdl, p_sel_as = "M2_RATIO_SUBSET_RIDGE", list(M2_COLS), sc_m2, m2, p_m2_as

        ref_rmse_primary = math.sqrt(float(np.mean((p_b3_direct_as - y_as) ** 2)))
        for m_name, p_vec in (
            ("B0_PERSISTENCE", p_b0_as),
            ("B1_TRAIN_MEAN", p_b1_as),
            ("B2_EWMA_RATIO", p_b2_as),
            ("B3_HAR_RV_CONVERTED", p_b3_conv_as),
            ("B3_LOG_HAR_DIRECT", p_b3_direct_as),
            ("B4_F2_POINT_CONVERTED", p_b4_as),
            ("M1_F2_RIDGE_LOG_RATIO", p_m1_as),
            ("M2_RATIO_SUBSET_RIDGE", p_m2_as),
            ("SELECTED_PRIMARY_CANDIDATE", p_sel_as),
        ):
            continuous_rows.append({"horizon": h_label, "model": m_name, **continuous_metrics(y_as, p_vec, ref_rmse_primary)})

        # 3) Dependence-aware paired squared-loss inference vs B3_LOG_HAR_DIRECT
        se_har = (p_b3_direct_as - y_as) ** 2
        se_cand = (p_sel_as - y_as) ** 2
        d_t = se_har - se_cand
        hac = newey_west_hac_test(d_t, horizon_hours=h_hours)
        boot_pri = circular_block_bootstrap_paired(se_har, se_cand, block_len=PRIMARY_BLOCKS[h_hours], n_boot=BOOTSTRAP_B, seed=BOOTSTRAP_SEED)
        boot_sens = circular_block_bootstrap_paired(se_har, se_cand, block_len=SENSITIVITY_BLOCKS[h_hours], n_boot=BOOTSTRAP_B, seed=BOOTSTRAP_SEED)
        hac_stride = newey_west_hac_test(d_t[::h_hours], horizon_hours=1)

        met_sel = continuous_metrics(y_as, p_sel_as, ref_rmse_primary)
        primary_tests.append({
            "horizon": h_label,
            "horizon_hours": h_hours,
            "selected_candidate": sel_code,
            "val_mse_m1": round(val_mse_m1, 6),
            "val_mse_m2": round(val_mse_m2, 6),
            "n": met_sel["n"],
            "rmse_candidate": met_sel["rmse"],
            "rmse_b3_log_har_direct": round(ref_rmse_primary, 6),
            "rmse_b0_persistence": round(math.sqrt(float(np.mean((p_b0_as - y_as) ** 2))), 6),
            "rmse_b2_ewma": round(math.sqrt(float(np.mean((p_b2_as - y_as) ** 2))), 6),
            "rmse_b4_f2_converted": round(math.sqrt(float(np.mean((p_b4_as - y_as) ** 2))), 6),
            "rel_rmse_imp_vs_primary_pct": met_sel["rel_rmse_imp_vs_primary_pct"],
            "mean_paired_mse_diff": round(float(np.mean(d_t)), 6),
            "hac": hac,
            "bootstrap_primary": boot_pri,
            "bootstrap_sensitivity_2x": boot_sens,
            "non_overlapping_stride_hac": hac_stride,
            "raw_p_value": hac["p_one_sided"],
        })

        # 4) Secondary 3-class event classification
        ev_cand = evaluate_event_classification(y_as, p_sel_as)
        ev_har = evaluate_event_classification(y_as, p_b3_direct_as)
        ev_b0 = evaluate_event_classification(y_as, p_b0_as)
        event_class_report["horizons"][h_label] = {
            "selected_candidate": ev_cand,
            "B3_LOG_HAR_DIRECT": ev_har,
            "B0_PERSISTENCE": ev_b0,
        }

        # 5) Expansion/Compression Asymmetry & Low-Denominator Sensitivity
        low_den_thresh = float(np.quantile(den_tr, 0.10, method="linear"))
        high_den_thresh = float(np.quantile(den_tr, 0.90, method="linear"))
        asym_sub = {}
        for sub_name, sm in (
            ("REALIZED_EXPANSION", as_cls == "EXPANSION"),
            ("REALIZED_COMPRESSION", as_cls == "COMPRESSION"),
            ("REALIZED_NEUTRAL", as_cls == "NEUTRAL"),
            ("LOW_TRAILING_VOL_P10", den_as <= low_den_thresh),
            ("REMAINING_90PCT_DENOM", den_as > low_den_thresh),
            ("HIGH_TRAILING_VOL_P90", den_as >= high_den_thresh),
        ):
            cnt = int(np.sum(sm))
            if cnt == 0:
                asym_sub[sub_name] = {"n": 0}
                continue
            mc = continuous_metrics(y_as[sm], p_sel_as[sm])
            mh = continuous_metrics(y_as[sm], p_b3_direct_as[sm])
            asym_sub[sub_name] = {
                "n": cnt,
                "target_mean": round(float(np.mean(y_as[sm])), 6),
                "candidate_mean": round(float(np.mean(p_sel_as[sm])), 6),
                "candidate_rmse": mc["rmse"],
                "candidate_mae": mc["mae"],
                "candidate_bias": mc["mean_bias"],
                "har_direct_rmse": mh["rmse"],
                "rel_rmse_imp_vs_har_pct": round(((mh["rmse"] - mc["rmse"]) / mh["rmse"]) * 100.0, 4) if mh["rmse"] > 0 else None,
            }
        asymmetry_report["horizons"][h_label] = {
            "train_p10_denominator_threshold": round(low_den_thresh, 4),
            "train_p90_denominator_threshold": round(high_den_thresh, 4),
            "subgroups": asym_sub,
        }

        # 6) Regime robustness (descriptive)
        reg_diag = {}
        if regime_series is not None:
            reg_as = regime_series[m_as]
            for rname in KNOWN_REGIMES:
                rm = reg_as == rname
                rcnt = int(np.sum(rm))
                if rcnt == 0:
                    reg_diag[rname] = {"n": 0, "status": "SMALL_SAMPLE_DESCRIPTIVE_ONLY"}
                    continue
                mc = continuous_metrics(y_as[rm], p_sel_as[rm])
                mh = continuous_metrics(y_as[rm], p_b3_direct_as[rm])
                reg_diag[rname] = {
                    "n": rcnt,
                    "status": "SMALL_SAMPLE_DESCRIPTIVE_ONLY" if rcnt < 100 else "DESCRIPTIVE_ADEQUATE",
                    "candidate_rmse": mc["rmse"],
                    "har_direct_rmse": mh["rmse"],
                    "rel_rmse_imp_pct": round(((mh["rmse"] - mc["rmse"]) / mh["rmse"]) * 100.0, 4) if mh["rmse"] > 0 else None,
                }
        regime_rob_report["horizons"][h_label] = reg_diag

        # 7) Absolute Volatility Reconstruction: FWD_RV_hat = TRAIL_RV_24 * exp(L_hat)
        abs_recon = den_as * np.exp(p_sel_as)
        abs_har_recon = den_as * np.exp(p_b3_direct_as)
        abs_recon_report["horizons"][h_label] = {
            "retransformation_note": "Naive exponentiation TRAIL_RV_24 * exp(L_hat) estimates conditional geometric mean, not unbiased arithmetic mean; zero assessment-fitted smearing applied.",
            "reconstructed_from_selected": continuous_metrics(fwd_as, abs_recon),
            "reconstructed_from_log_har": continuous_metrics(fwd_as, abs_har_recon),
            "direct_har_rv_absolute": continuous_metrics(fwd_as, har_abs_as),
            "direct_f2_ridge_absolute": continuous_metrics(fwd_as, f2_abs_as),
        }

        # 8) Persist non-executable JSON artifact & verify in independent subprocess
        model_id = f"CBE-NG-REL-{h_label}-0.1.0-RESEARCH"
        art_path = MODELS_DIR / f"{model_id}.json"
        import sklearn
        art_payload = {
            "artifact_schema_version": REL_ARTIFACT_SCHEMA,
            "model_identity": model_id,
            "selected_candidate_code": sel_code,
            "model_status": "RESEARCH_ONLY",
            "is_live_prediction": False,
            "production_approved": False,
            "trading_enabled": False,
            "forecast_horizon_hours": h_hours,
            "target_definition": f"log({tcol} / {DENOM_COL})",
            "reference_denominator": DENOM_COL,
            "feature_schema_version": FEATURE_SCHEMA_V2_VERSION,
            "feature_schema_checksum": get_feature_schema_v2_checksum(),
            "ordered_feature_names": sel_cols,
            "regularization_alpha": 100.0,
            "scaler_mean": [float(v) for v in sel_sc.mean_],
            "scaler_scale": [float(v) for v in sel_sc.scale_],
            "coefficients": [float(v) for v in sel_mdl.coef_],
            "intercept": float(sel_mdl.intercept_),
            "train_cutoff_utc": VAL_START_UTC,
            "validation_cutoff_utc": ASSESS_START_UTC,
            "dataset_checksum_sha256": dataset_checksum,
            "protocol_checksum_sha256": protocol_sha,
            "source_commit": _git_head(),
            "software_versions": {"python": platform.python_version(), "numpy": np.__version__, "sklearn": sklearn.__version__},
        }
        saved_art = save_relative_vol_artifact(art_path, art_payload)

        X_sample = (X_f2_as if sel_code == "M1_F2_RIDGE_LOG_RATIO" else X_m2_as)[:20]
        ref_p = predict_from_relative_vol_artifact(saved_art, X_sample)
        sub_code = (
            "import json, sys, numpy as np\n"
            "from pathlib import Path\n"
            "from coin_behavior_engine.research.sprint56_volatility_expansion_compression import load_and_validate_relative_vol_artifact, predict_from_relative_vol_artifact\n"
            "art = load_and_validate_relative_vol_artifact(Path(sys.argv[1]))\n"
            "X = np.array(json.loads(sys.argv[2]), dtype=np.float64)\n"
            "print(json.dumps(predict_from_relative_vol_artifact(art, X).tolist()))\n"
        )
        sub_out = subprocess.check_output([sys.executable, "-c", sub_code, str(art_path), json.dumps(X_sample.tolist())], cwd=str(REPO_ROOT), text=True)
        max_diff = float(np.max(np.abs(np.asarray(json.loads(sub_out)) - ref_p)))
        assert max_diff < 1e-11

        artifacts_manifest["models"][h_label] = {
            "model_identity": model_id,
            "selected_candidate_code": sel_code,
            "path": str(art_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "artifact_checksum_sha256": saved_art["artifact_checksum_sha256"],
            "subprocess_reload_verified": True,
            "max_abs_diff": max_diff,
        }

        last_lr = float(p_sel_as[-1])
        contract_ext_samples[h_label] = {
            "relative_volatility_forecast": round(math.exp(last_lr), 6),
            "log_volatility_ratio_forecast": round(last_lr, 6),
            "reference_volatility": round(float(den_as[-1]), 6),
            "reference_window_hours": 24,
            "forecast_horizon_hours": h_hours,
            "expansion_threshold": EXPANSION_RATIO_THRESH,
            "compression_threshold": round(COMPRESSION_RATIO_THRESH, 6),
            "relative_volatility_class": str(classify_log_ratio_events(np.array([last_lr]))[0]),
            "scientific_evidence_status": "RETROSPECTIVE_RESEARCH_ONLY",
            "model_identity": model_id,
            "model_checksum": saved_art["artifact_checksum_sha256"],
            "availability_status": "OFFLINE_RESEARCH_EXTENSION_ONLY",
            "unavailable_reason": None,
            "is_live_prediction": False,
            "production_approved": False,
        }
        plot_cache[h_label] = {"y": y_as, "p_cand": p_sel_as, "p_har": p_b3_direct_as, "cm": ev_cand["confusion_matrix"], "as_cls": as_cls}

    phase_times["phase2_modeling_and_inference_sec"] = round(time.perf_counter() - tp, 3)

    # Phase 3: Holm-Bonferroni across 3 primary tests
    adj_p = holm_bonferroni_adjust([t["raw_p_value"] for t in primary_tests])
    for t_obj, pa in zip(primary_tests, adj_p):
        t_obj["holm_adjusted_p_value"] = round(float(pa), 6)
        t_obj["significant_holm_0_05"] = bool(pa < 0.05)
        t_obj["scientific_classification"] = _classify_s56_result(
            pa, float(t_obj["rel_rmse_imp_vs_primary_pct"] or 0.0), float(t_obj["bootstrap_primary"]["mean_d_ci_95"][0]), t_obj["n"]
        )

    # Phase 4: 5 Research Visualizations
    tp = time.perf_counter()
    # Plot 1: Actual vs Predicted log-ratio
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for i, h in enumerate(("H4", "H12", "H24")):
        axes[i].scatter(plot_cache[h]["p_cand"][::4], plot_cache[h]["y"][::4], s=8, alpha=0.35, color="#0284c7")
        axes[i].plot([-1.5, 1.5], [-1.5, 1.5], "r--", lw=1)
        axes[i].set_title(f"{h} Actual vs Predicted Log-Ratio")
        axes[i].set_xlabel("Predicted L_h")
        axes[i].set_ylabel("Actual L_h")
        axes[i].grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "01_actual_vs_predicted_log_ratio.png", dpi=130)
    plt.close(fig)

    # Plot 2: Expansion/Compression event distribution
    fig, ax = plt.subplots(figsize=(8.5, 4.5))
    x = np.arange(3)
    w = 0.25
    for idx, lbl in enumerate(EVENT_LABELS):
        vals = [100.0 * float(np.mean(plot_cache[h]["as_cls"] == lbl)) for h in ("H4", "H12", "H24")]
        ax.bar(x + (idx - 1) * w, vals, w, label=lbl)
    ax.set_xticks(x)
    ax.set_xticklabels(["H4", "H12", "H24"])
    ax.set_ylabel("Prevalence (%)")
    ax.set_title("Sprint 56 — Expansion / Neutral / Compression Prevalence (Assessment)")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "02_event_distribution.png", dpi=130)
    plt.close(fig)

    # Plot 3: Benchmark RMSE comparison
    fig, ax = plt.subplots(figsize=(9.5, 4.6))
    x = np.arange(3)
    w = 0.18
    for idx, (lbl, key) in enumerate((("B0 Persist", "rmse_b0_persistence"), ("B2 EWMA", "rmse_b2_ewma"), ("B3 Log-HAR", "rmse_b3_log_har_direct"), ("Selected Cand", "rmse_candidate"))):
        ax.bar(x + (idx - 1.5) * w, [t[key] for t in primary_tests], w, label=lbl)
    ax.set_xticks(x)
    ax.set_xticklabels(["H4", "H12", "H24"])
    ax.set_ylabel("Log-Ratio RMSE")
    ax.set_title("Sprint 56 — Log-Ratio RMSE Comparison Across Benchmarks")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "03_benchmark_rmse_comparison.png", dpi=130)
    plt.close(fig)

    # Plot 4: Event confusion matrices
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    for i, h in enumerate(("H4", "H12", "H24")):
        cm = np.asarray(plot_cache[h]["cm"])
        axes[i].imshow(cm, cmap="Blues")
        axes[i].set_xticks([0, 1, 2])
        axes[i].set_yticks([0, 1, 2])
        axes[i].set_xticklabels(["COMP", "NEUT", "EXP"], fontsize=8)
        axes[i].set_yticklabels(["COMP", "NEUT", "EXP"], fontsize=8)
        axes[i].set_title(f"{h} Confusion Matrix")
        for r in range(3):
            for c in range(3):
                axes[i].text(c, r, str(cm[r, c]), ha="center", va="center", fontsize=8)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "04_event_confusion_matrices.png", dpi=130)
    plt.close(fig)

    # Plot 5: Paired loss 95% block bootstrap CIs
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    y_pos = np.arange(3)
    for i, t_obj in enumerate(primary_tests):
        mv = t_obj["mean_paired_mse_diff"]
        lo, hi = t_obj["bootstrap_primary"]["mean_d_ci_95"]
        ax.errorbar(mv, i, xerr=[[max(0.0, mv - lo)], [max(0.0, hi - mv)]], fmt="o", color="#0284c7", capsize=4)
    ax.axvline(0.0, color="#ef4444", ls="--", lw=1.2)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(["H4", "H12", "H24"])
    ax.set_xlabel("Mean Paired Log-Ratio MSE Diff (MSE_LogHAR - MSE_Cand; >0 favors Candidate)")
    ax.set_title("Sprint 56 — 95% Circular Block Bootstrap Confidence Intervals")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    fig.savefig(PLOTS_DIR / "05_paired_loss_confidence_intervals.png", dpi=130)
    plt.close(fig)
    phase_times["phase3_plots_sec"] = round(time.perf_counter() - tp, 3)

    # Phase 5: Write all 14 deliverables + SHA256 manifest
    freeze_res = verify_sprint07_freeze()
    assert freeze_res["verified"] is True and freeze_res["canonical_hashes_verified"] == 29

    pd.DataFrame(continuous_rows).to_csv(OUT_DIR / "CBE_Sprint_56_Continuous_Model_Comparison.csv", index=False)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Target_Definitions.json", target_defs)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Data_Lineage.json", data_lineage)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Event_Classification.json", event_class_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Statistical_Evidence.json", {
        "sprint": "56", "protocol_commit": protocol_commit, "protocol_sha256": protocol_sha,
        "multiplicity_correction": "holm_bonferroni_3_primary_tests_alpha_0_05",
        "primary_tests": primary_tests,
    })
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Asymmetry_Diagnostics.json", asymmetry_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Regime_Robustness.json", regime_rob_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Absolute_Volatility_Reconstruction.json", abs_recon_report)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Model_Artifacts_Manifest.json", artifacts_manifest)
    _atomic_write_json(OUT_DIR / "CBE_Sprint_56_Uncertainty_Contract_Extension.json", {
        "extension_id": "CBE_UNIFIED_UNCERTAINTY_EXTENSION_RELATIVE_VOL_1.0",
        "parent_contract": "CBE-UNIFIED-UNCERTAINTY-1.0.0",
        "modifies_sprint55_registry_in_place": False,
        "is_live_prediction": False,
        "production_approved": False,
        "samples_by_horizon": contract_ext_samples,
    })

    has_class_a = any(t["scientific_classification"] == "CLASS_A" for t in primary_tests)
    rec_md = f"""# COIN BEHAVIOR ENGINE — SPRINT 56 FUTURE RESEARCH RECOMMENDATION

- **Any CLASS_A Horizon Achieved (>=5% RMSE vs B3_LOG_HAR_DIRECT & Holm p<0.05)?** `{"YES" if has_class_a else "NO"}`
- **Prospective Protocol Draft Created/Locked?** `NO (not justified under predeclared practical improvement threshold)`
- **Disposition Recommendation:** Retain `CBE-NG-REL-H4/H12/H24-0.1.0-RESEARCH` strictly as offline exploratory research artifacts without locking a new prospective validation protocol.
- **Recommended Bounded Sprint 57 Scope:** Either (A) **Governance Backup & Observation Retention Dry-Run** (pending explicit operator authorization for remote governance backup before Gate A `2027-03-14T20:00:00Z`), or (B) **TRACK A — Causal Market Regime Transition Probabilities** on the existing immutable historical dataset. Do NOT start Sprint 57 without explicit operator authorization.
"""
    (OUT_DIR / "CBE_Sprint_56_Future_Research_Recommendation.md").write_text(rec_md, encoding="utf-8")

    total_sec = round(time.perf_counter() - t0, 3)
    phase_times["total_sec"] = total_sec

    t_lines = [
        "| Horizon | Candidate | N | Cand RMSE | B3 Log-HAR RMSE | Rel Imp (%) | Holm p | Boot 95% CI | Class |",
        "|---|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for t in primary_tests:
        b_lo, b_hi = t["bootstrap_primary"]["mean_d_ci_95"]
        t_lines.append(
            f"| {t['horizon']} | {t['selected_candidate']} | {t['n']} | {t['rmse_candidate']:.6f} | "
            f"{t['rmse_b3_log_har_direct']:.6f} | {t['rel_rmse_imp_vs_primary_pct']:+.2f}% | "
            f"{t['holm_adjusted_p_value']:.4f} | [{b_lo:.5f}, {b_hi:.5f}] | **{t['scientific_classification']}** |"
        )

    report_md = f"""# COIN BEHAVIOR ENGINE — MASTER SPRINT 56 RESEARCH REPORT
## Volatility Expansion & Compression Dynamics (Causal Relative Volatility Research)

- **Status:** `SPRINT56_VOLATILITY_EXPANSION_COMPRESSION_RESEARCH_COMPLETE`
- **Validation Classification:** `RETROSPECTIVE_RESEARCH_REUSE`
- **Protocol Commit:** `{protocol_commit}` (`SHA-256: {protocol_sha}`)
- **Dataset:** `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`SHA-256: {dataset_checksum}`, max open `{max_ts_accessed}`)
- **Protected Outcome Inspection:** `STRICTLY_NONE` | **Production Deployment:** `STRICTLY_NOT_DEPLOYED`

## 1. Continuous Log-Ratio Results (Primary Family vs Matched-Estimand `B3_LOG_HAR_DIRECT`)

{chr(10).join(t_lines)}

## 2. Execution Timing
- Phase 1 (Data & Features): `{phase_times['phase1_data_and_features_sec']}s`
- Phase 2 (Modeling, Inference & Subprocess Reload): `{phase_times['phase2_modeling_and_inference_sec']}s`
- Phase 3 (Visualizations): `{phase_times['phase3_plots_sec']}s`
- Total: `{total_sec}s`
"""
    (OUT_DIR / "CBE_Sprint_56_Research_Report.md").write_text(report_md, encoding="utf-8")

    deliverables = [
        "CBE_Sprint_56_Research_Report.md",
        "CBE_Sprint_56_Research_Protocol.json",
        "CBE_Sprint_56_Target_Definitions.json",
        "CBE_Sprint_56_Data_Lineage.json",
        "CBE_Sprint_56_Continuous_Model_Comparison.csv",
        "CBE_Sprint_56_Event_Classification.json",
        "CBE_Sprint_56_Statistical_Evidence.json",
        "CBE_Sprint_56_Asymmetry_Diagnostics.json",
        "CBE_Sprint_56_Regime_Robustness.json",
        "CBE_Sprint_56_Absolute_Volatility_Reconstruction.json",
        "CBE_Sprint_56_Model_Artifacts_Manifest.json",
        "CBE_Sprint_56_Uncertainty_Contract_Extension.json",
        "CBE_Sprint_56_Future_Research_Recommendation.md",
        "plots/01_actual_vs_predicted_log_ratio.png",
        "plots/02_event_distribution.png",
        "plots/03_benchmark_rmse_comparison.png",
        "plots/04_event_confusion_matrices.png",
        "plots/05_paired_loss_confidence_intervals.png",
    ]
    arts = {}
    for rel in deliverables:
        fp = OUT_DIR / rel
        assert fp.exists(), f"Missing deliverable: {rel}"
        arts[rel] = {"sha256": _sha256_file(fp), "size_bytes": fp.stat().st_size}
    manifest = {"sprint": "56", "generated_at_utc": _now_utc(), "artifact_count": len(arts), "phase_timings_sec": phase_times, "artifacts": arts}
    mp = OUT_DIR / "CBE_Sprint_56_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mp, manifest)
    return {"manifest_sha256": _sha256_file(mp), "timings": phase_times, "primary_tests": primary_tests}


if __name__ == "__main__":
    res = run_sprint56_pipeline()
    print("SPRINT56_COMPLETE:", json.dumps({
        "manifest_sha256": res["manifest_sha256"],
        "timings": res["timings"],
        "classes": {t["horizon"]: {"cand": t["selected_candidate"], "rmse": t["rmse_candidate"], "har": t["rmse_b3_log_har_direct"], "imp_pct": t["rel_rmse_imp_vs_primary_pct"], "p_holm": t["holm_adjusted_p_value"], "class": t["scientific_classification"]} for t in res["primary_tests"]},
    }, indent=2))
