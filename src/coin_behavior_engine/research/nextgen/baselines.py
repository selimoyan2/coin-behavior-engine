"""Evaluation-Compatible Reference Baselines for CBE-NG-0.1.0-DEV.

Implements consistent-unit (annualized %) causal reference baselines:
1. Historical unconditional mean (fit strictly on pre-cutoff training targets).
2. Trailing 24h realized volatility persistence (labeled REALIZED_HISTORICAL_STATISTIC).
3. Causal EWMA lambda=0.94 (exact Sprint 40/45 specification).
"""

from __future__ import annotations

import math
from typing import Dict

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.contracts import OutputProvenance
from coin_behavior_engine.research.nextgen.targets import TARGET_4H_IDENTITY


def compute_reference_baselines(
    feature_df: pd.DataFrame,
    train_target_df: pd.DataFrame,
    *,
    ewma_lambda: float = 0.94,
) -> pd.DataFrame:
    """Compute aligned causal baseline forecasts in annualized % with explicit provenance metadata."""
    valid_train_y = train_target_df.loc[train_target_df["target_available"], TARGET_4H_IDENTITY].dropna()
    if len(valid_train_y) == 0:
        raise ValueError("Cannot compute unconditional mean baseline without valid training targets.")
    uncond_mean = float(valid_train_y.mean())

    closes = feature_df["close"].to_numpy(dtype=np.float64)
    n = len(closes)
    rets = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        if np.isfinite(closes[i]) and np.isfinite(closes[i - 1]) and closes[i - 1] > 0.0:
            rets[i] = (closes[i] - closes[i - 1]) / closes[i - 1]

    ewma_var = np.empty(n, dtype=np.float64)
    ewma_var[0] = float(np.var(rets[:24])) if n >= 24 else 1e-4
    for i in range(1, n):
        ewma_var[i] = ewma_lambda * ewma_var[i - 1] + (1.0 - ewma_lambda) * (rets[i] ** 2)
    ann = math.sqrt(24.0 * 365.0) * 100.0
    ewma_vol_pct = np.sqrt(np.maximum(ewma_var, 0.0)) * ann

    avail = feature_df["feature_available"].to_numpy(dtype=bool)
    out = pd.DataFrame({
        "open_time": feature_df["open_time"],
        "forecast_origin_utc": feature_df["forecast_origin_utc"],
        "baseline_unconditional_mean_pct": np.where(avail, uncond_mean, np.nan),
        "baseline_trailing_24h_vol_pct": np.where(
            avail, feature_df["realized_vol_24h_ann_pct"].to_numpy(dtype=np.float64), np.nan
        ),
        "baseline_causal_ewma_pct": np.where(avail, ewma_vol_pct, np.nan),
        "baseline_available": avail,
    })
    out.attrs["provenance"] = {
        "baseline_unconditional_mean_pct": OutputProvenance.BASELINE_FORECAST.value,
        "baseline_trailing_24h_vol_pct": OutputProvenance.REALIZED_HISTORICAL_STATISTIC.value,
        "baseline_causal_ewma_pct": OutputProvenance.BASELINE_FORECAST.value,
    }
    return out
