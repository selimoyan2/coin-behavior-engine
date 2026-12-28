"""Causality, Parity, HAR-RV Equivalence, and Descriptive Quality Diagnostics for NG-FEAT-2.0.0 (Sprint 51)."""

from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.features import compute_causal_features
from coin_behavior_engine.research.nextgen.multiscale.engine import (
    MultiScaleCausalFeatureEngine,
    MultiScaleStreamingState,
    REQUIRED_OHLCV_COLS,
)
from coin_behavior_engine.research.nextgen.multiscale.schema import (
    ANNUALIZATION_FACTOR,
    FEATURE_COLUMNS_V2,
    MINIMUM_WARMUP_BARS_V2,
)


def _max_abs_diff_frames(a: pd.DataFrame, b: pd.DataFrame, cols: tuple[str, ...] = FEATURE_COLUMNS_V2) -> Dict[str, Any]:
    max_diff = 0.0
    nan_mismatches = 0
    for c in cols:
        va = a[c].to_numpy(dtype=np.float64)
        vb = b[c].to_numpy(dtype=np.float64)
        na = np.isnan(va)
        nb = np.isnan(vb)
        nan_mismatches += int(np.sum(na != nb))
        both = (~na) & (~nb)
        if np.any(both):
            d = float(np.max(np.abs(va[both] - vb[both])))
            if d > max_diff:
                max_diff = d
    return {"max_abs_diff": max_diff, "nan_mask_mismatches": nan_mismatches}


def verify_prefix_invariance(df: pd.DataFrame, prefix_len: int, *, tol: float = 1e-12) -> Dict[str, Any]:
    full = MultiScaleCausalFeatureEngine.compute_batch(df)
    pref = MultiScaleCausalFeatureEngine.compute_batch(df.iloc[:prefix_len].copy())
    diff = _max_abs_diff_frames(full.iloc[:prefix_len], pref)
    passed = diff["nan_mask_mismatches"] == 0 and diff["max_abs_diff"] <= tol
    return {"passed": passed, "prefix_len": prefix_len, "full_len": len(df), "tolerance": tol, **diff}


def verify_future_perturbation_invariance(df: pd.DataFrame, split_idx: int, *, tol: float = 1e-12) -> Dict[str, Any]:
    orig = MultiScaleCausalFeatureEngine.compute_batch(df)
    pert = df.copy()
    pert.loc[pert.index >= split_idx, "close"] = pert.loc[pert.index >= split_idx, "close"] * 1.35
    pert.loc[pert.index >= split_idx, "high"] = pert.loc[pert.index >= split_idx, "high"] * 1.40
    pert.loc[pert.index >= split_idx, "low"] = pert.loc[pert.index >= split_idx, "low"] * 1.25
    pert.loc[pert.index >= split_idx, "open"] = pert.loc[pert.index >= split_idx, "open"] * 1.35
    pert_out = MultiScaleCausalFeatureEngine.compute_batch(pert)
    diff = _max_abs_diff_frames(orig.iloc[:split_idx], pert_out.iloc[:split_idx])
    passed = diff["nan_mask_mismatches"] == 0 and diff["max_abs_diff"] <= tol
    return {"passed": passed, "split_idx": split_idx, "tolerance": tol, **diff}


def verify_batch_streaming_parity(df: pd.DataFrame, *, tol: float = 1e-12) -> Dict[str, Any]:
    batch = MultiScaleCausalFeatureEngine.compute_batch(df)
    st = MultiScaleStreamingState()
    s_rows = []
    for r in df.loc[:, list(REQUIRED_OHLCV_COLS)].itertuples(index=False):
        s_rows.append(
            MultiScaleCausalFeatureEngine.step_stream(
                st,
                {"open_time": int(r.open_time), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume},
            )
        )
    stream = pd.DataFrame(s_rows)
    diff = _max_abs_diff_frames(batch, stream)
    avail_match = bool(np.array_equal(batch["feature_available"].to_numpy(), stream["feature_available"].to_numpy()))
    passed = avail_match and diff["nan_mask_mismatches"] == 0 and diff["max_abs_diff"] <= tol
    return {"passed": passed, "availability_mask_identical": avail_match, "tolerance": tol, **diff}


def verify_streaming_restart_parity(df: pd.DataFrame, restart_idx: int, *, tol: float = 1e-12) -> Dict[str, Any]:
    # Uninterrupted
    st_full = MultiScaleStreamingState()
    full_rows = []
    for r in df.loc[:, list(REQUIRED_OHLCV_COLS)].itertuples(index=False):
        full_rows.append(
            MultiScaleCausalFeatureEngine.step_stream(
                st_full,
                {"open_time": int(r.open_time), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume},
            )
        )
    # Restarted at restart_idx via JSON round-trip
    st_a = MultiScaleStreamingState()
    part_rows = []
    for idx, r in enumerate(df.loc[:, list(REQUIRED_OHLCV_COLS)].itertuples(index=False)):
        if idx == restart_idx:
            serialized = st_a.to_json()
            st_a = MultiScaleStreamingState.from_json(serialized)
        part_rows.append(
            MultiScaleCausalFeatureEngine.step_stream(
                st_a,
                {"open_time": int(r.open_time), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume},
            )
        )
    df_full = pd.DataFrame(full_rows)
    df_part = pd.DataFrame(part_rows)
    diff = _max_abs_diff_frames(df_full, df_part)
    passed = diff["nan_mask_mismatches"] == 0 and diff["max_abs_diff"] <= tol
    return {"passed": passed, "restart_idx": restart_idx, "tolerance": tol, **diff}


def verify_har_rv_parity(df: pd.DataFrame, *, tol: float = 1e-10) -> Dict[str, Any]:
    """Compare NG-FEAT-2.0.0 HAR-RV subset against Sprint 47/48/50 HAR-RV reference formulas."""
    v1 = compute_causal_features(df)
    v2 = MultiScaleCausalFeatureEngine.compute_batch(df)

    # Reference Sprint 47/48/50 HAR-RV computation
    lr_ref = v1["log_return_1h"].astype(np.float64)
    har_d_ref = v1["realized_vol_24h_ann_pct"].to_numpy(dtype=np.float64)
    har_w_ref = (lr_ref.rolling(168, min_periods=168).std(ddof=1) * ANNUALIZATION_FACTOR).to_numpy(dtype=np.float64)
    har_m_ref = (lr_ref.rolling(720, min_periods=720).std(ddof=1) * ANNUALIZATION_FACTOR).to_numpy(dtype=np.float64)

    # Compare on rows where both v2 HAR-RV and v1 HAR-RV are finite (contiguous spans)
    results = {}
    all_ok = True
    for name_v2, ref_arr in (
        ("har_rv_daily_24h", har_d_ref),
        ("har_rv_weekly_168h", har_w_ref),
        ("har_rv_monthly_720h", har_m_ref),
    ):
        v2_arr = v2[name_v2].to_numpy(dtype=np.float64)
        both = np.isfinite(v2_arr) & np.isfinite(ref_arr)
        n_both = int(np.sum(both))
        max_d = float(np.max(np.abs(v2_arr[both] - ref_arr[both]))) if n_both > 0 else math.nan
        ok = n_both > 0 and max_d <= tol
        if not ok:
            all_ok = False
        results[name_v2] = {
            "compared_rows": n_both,
            "max_abs_diff": max_d,
            "within_tolerance": ok,
        }

    origin_match = bool(np.array_equal(v1["forecast_origin_utc"].to_numpy(), v2["forecast_origin_utc"].to_numpy()))
    return {
        "passed": all_ok and origin_match,
        "forecast_origin_identical": origin_match,
        "tolerance": tol,
        "units": "annualized_pct",
        "components": results,
    }


def compute_feature_quality_diagnostics(
    feat_df: pd.DataFrame,
    *,
    compute_elapsed_seconds: float,
    redundancy_threshold: float = 0.95,
) -> Dict[str, Any]:
    """Descriptive-only feature quality diagnostics (ZERO target correlations)."""
    n_total = int(len(feat_df))
    avail_mask = feat_df["feature_available"].to_numpy(dtype=bool)
    n_avail = int(np.sum(avail_mask))
    reasons = feat_df["unavailability_reason"].value_counts().to_dict()
    warmup_losses = int(reasons.get("INSUFFICIENT_WARMUP", 0))
    missing_losses = int(reasons.get("MISSING_ELAPSED_HOURS_OR_GAP", 0) + reasons.get("INVALID_OHLCV_INPUT", 0))
    zero_denom_losses = int(reasons.get("ZERO_DENOMINATOR", 0))

    valid_df = feat_df.loc[avail_mask, list(FEATURE_COLUMNS_V2)]
    per_feature: Dict[str, Any] = {}
    constant_features: List[str] = []
    extreme_features: List[str] = []

    for col in FEATURE_COLUMNS_V2:
        s = valid_df[col].to_numpy(dtype=np.float64)
        mean_v = float(np.mean(s)) if len(s) else math.nan
        std_v = float(np.std(s, ddof=1)) if len(s) > 1 else math.nan
        min_v = float(np.min(s)) if len(s) else math.nan
        max_v = float(np.max(s)) if len(s) else math.nan
        if math.isfinite(std_v) and std_v <= 1e-12:
            constant_features.append(col)
        if math.isfinite(max_v) and (abs(max_v) > 1e5 or abs(min_v) > 1e5):
            extreme_features.append(col)
        per_feature[col] = {
            "non_null_count": int(np.sum(np.isfinite(s))),
            "mean": round(mean_v, 6) if math.isfinite(mean_v) else None,
            "std": round(std_v, 6) if math.isfinite(std_v) else None,
            "min": round(min_v, 6) if math.isfinite(min_v) else None,
            "max": round(max_v, 6) if math.isfinite(max_v) else None,
        }

    # Feature-to-feature correlation matrix (strictly descriptive; NO target columns)
    corr_df = valid_df.corr(method="pearson")
    redundant_pairs: List[Dict[str, Any]] = []
    duplicate_pairs: List[Dict[str, Any]] = []
    cols = list(FEATURE_COLUMNS_V2)
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            cval = float(corr_df.iloc[i, j])
            if math.isfinite(cval):
                if abs(cval) >= 0.999999:
                    duplicate_pairs.append({"feature_a": cols[i], "feature_b": cols[j], "pearson_r": round(cval, 6)})
                elif abs(cval) >= redundancy_threshold:
                    redundant_pairs.append({"feature_a": cols[i], "feature_b": cols[j], "pearson_r": round(cval, 6)})

    return {
        "total_rows_evaluated": n_total,
        "minimum_warmup_bars": MINIMUM_WARMUP_BARS_V2,
        "feature_count_defined": len(FEATURE_COLUMNS_V2),
        "available_rows": n_avail,
        "feature_availability_pct": round((n_avail / n_total) * 100.0, 4) if n_total > 0 else 0.0,
        "warmup_losses": warmup_losses,
        "missing_data_losses": missing_losses,
        "zero_denominator_losses": zero_denom_losses,
        "unavailability_reason_counts": {str(k): int(v) for k, v in reasons.items()},
        "constant_features": constant_features,
        "extreme_value_features": extreme_features,
        "exact_duplicate_feature_pairs": duplicate_pairs,
        "highly_correlated_pairs_ge_0_95": redundant_pairs,
        "computational_cost_seconds": round(float(compute_elapsed_seconds), 4),
        "bars_per_second": round(n_total / max(compute_elapsed_seconds, 1e-6), 1),
        "per_feature_summary": per_feature,
        "correlation_matrix_rounded": {
            r: {c: (round(float(corr_df.loc[r, c]), 4) if math.isfinite(float(corr_df.loc[r, c])) else None) for c in cols}
            for r in cols
        },
        "target_correlations_computed": False,
    }
