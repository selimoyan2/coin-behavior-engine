"""Strict Target Generation Contract for CBE-NG-0.1.0-DEV.

Targets are strictly separated from inference features and NEVER enter feature matrices.
Implements 4h forward realized volatility (compatible with Sprint 40 definition)
with exact continuity checks and right-boundary censoring.
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.data_guard import (
    MAX_ALLOWED_BAR_OPEN_UTC,
    enforce_protected_data_boundary,
)

TARGET_4H_IDENTITY = "fwd_realized_vol_4h_ann_pct"
TARGET_12H_IDENTITY = "fwd_realized_vol_12h_ann_pct"
TARGET_24H_IDENTITY = "fwd_realized_vol_24h_ann_pct"
TARGET_4H_UNITS = "annualized_pct"
TARGET_4H_HORIZON_HOURS = 4
SUPPORTED_HORIZONS = {
    4: TARGET_4H_IDENTITY,
    12: TARGET_12H_IDENTITY,
    24: TARGET_24H_IDENTITY,
}


def build_forward_volatility_target(
    df_ohlcv: pd.DataFrame,
    *,
    horizon_hours: int,
    cutoff_end_exclusive_utc: Optional[str] = None,
    enforce_guard: bool = True,
    max_allowed_open_utc: str = MAX_ALLOWED_BAR_OPEN_UTC,
) -> pd.DataFrame:
    """Generate h-hour forward realized annualized volatility (%) with strict continuity and right-censoring.

    Uses the exact audited return & annualization convention established by the 4h target:
    simple 1h returns over strictly future closed bars {t+1h..t+h}, ddof=0 std * sqrt(8760) * 100.
    """
    if horizon_hours not in SUPPORTED_HORIZONS:
        raise ValueError(f"Unsupported forecast horizon_hours={horizon_hours}; supported={sorted(SUPPORTED_HORIZONS)}")
    target_col = SUPPORTED_HORIZONS[horizon_hours]

    if enforce_guard:
        enforce_protected_data_boundary(
            df_ohlcv,
            max_allowed_open_utc=max_allowed_open_utc,
            context=f"build_forward_volatility_target:h={horizon_hours}",
        )

    df = df_ohlcv.copy().sort_values("open_time").reset_index(drop=True)
    n = len(df)
    h = int(horizon_hours)
    hour_ms = 3600 * 1000
    ann = math.sqrt(24.0 * 365.0) * 100.0

    closes = pd.to_numeric(df["close"], errors="coerce").to_numpy(dtype=np.float64)
    open_ms = df["open_time"].to_numpy(dtype=np.int64)
    dt_open = pd.to_datetime(df["open_time"], unit="ms", utc=True)

    cutoff_ts = pd.Timestamp(cutoff_end_exclusive_utc) if cutoff_end_exclusive_utc else None

    target_vals = np.full(n, np.nan, dtype=np.float64)
    outcome_complete_utc = [None] * n
    target_available = np.zeros(n, dtype=bool)

    for i in range(n - h):
        # Exact continuity check across all h future bars
        if open_ms[i + h] - open_ms[i] != h * hour_ms:
            continue
        seq = closes[i : i + h + 1]
        if not np.all(np.isfinite(seq)) or np.any(seq <= 0.0):
            continue
        outcome_end_ts = dt_open.iloc[i + h] + pd.Timedelta(hours=1)
        if cutoff_ts is not None and outcome_end_ts > cutoff_ts:
            continue
        rets = np.diff(seq) / seq[:-1]
        target_vals[i] = float(np.std(rets) * ann)
        outcome_complete_utc[i] = outcome_end_ts.strftime("%Y-%m-%dT%H:%M:%SZ")
        target_available[i] = True

    return pd.DataFrame({
        "open_time": df["open_time"],
        "datetime": dt_open,
        "outcome_completion_utc": outcome_complete_utc,
        target_col: target_vals,
        "target_available": target_available,
    })


def build_forward_volatility_4h_target(
    df_ohlcv: pd.DataFrame,
    *,
    cutoff_end_exclusive_utc: Optional[str] = None,
    enforce_guard: bool = True,
    max_allowed_open_utc: str = MAX_ALLOWED_BAR_OPEN_UTC,
) -> pd.DataFrame:
    """Generate 4h forward realized annualized volatility (%) — preserved unchanged."""
    return build_forward_volatility_target(
        df_ohlcv,
        horizon_hours=TARGET_4H_HORIZON_HOURS,
        cutoff_end_exclusive_utc=cutoff_end_exclusive_utc,
        enforce_guard=enforce_guard,
        max_allowed_open_utc=max_allowed_open_utc,
    )
