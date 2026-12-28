"""Deterministic Causal Feature Engine for CBE-NG-0.1.0-DEV (BINANCE_SPOT_BTCUSDT_1H).

Strictly causal: no centered windows, no full-dataset normalization, no target columns.
Appending future rows never alters previously computed historical feature rows.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.contracts import SUPPORTED_MARKET
from coin_behavior_engine.research.nextgen.data_guard import (
    MAX_ALLOWED_BAR_OPEN_UTC,
    enforce_protected_data_boundary,
)

FEATURE_SCHEMA_VERSION = "NG-FEAT-1.0.0"
FEATURE_WARMUP_BARS = 24
REQUIRED_OHLCV_COLS = ("open_time", "open", "high", "low", "close", "volume")

FEATURE_COLUMNS: Tuple[str, ...] = (
    "log_return_1h",
    "realized_vol_6h_ann_pct",
    "realized_vol_24h_ann_pct",
    "vol_compression_6h_24h",
    "parkinson_vol_24h_ann_pct",
    "momentum_24h_pct",
    "relative_volume_24h",
)

FEATURE_SCHEMA_SPEC: Dict[str, object] = {
    "schema_version": FEATURE_SCHEMA_VERSION,
    "market": SUPPORTED_MARKET,
    "warmup_bars": FEATURE_WARMUP_BARS,
    "features": [
        {"name": "log_return_1h", "unit": "log_ratio", "window_hours": 1},
        {"name": "realized_vol_6h_ann_pct", "unit": "annualized_pct", "window_hours": 6},
        {"name": "realized_vol_24h_ann_pct", "unit": "annualized_pct", "window_hours": 24},
        {"name": "vol_compression_6h_24h", "unit": "dimensionless_ratio", "window_hours": 24},
        {"name": "parkinson_vol_24h_ann_pct", "unit": "annualized_pct", "window_hours": 24},
        {"name": "momentum_24h_pct", "unit": "pct", "window_hours": 24},
        {"name": "relative_volume_24h", "unit": "dimensionless_ratio", "window_hours": 24},
    ],
}


def get_feature_schema_checksum() -> str:
    payload = json.dumps(FEATURE_SCHEMA_SPEC, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_causal_features(
    df_ohlcv: pd.DataFrame,
    *,
    enforce_guard: bool = True,
    max_allowed_open_utc: str = MAX_ALLOWED_BAR_OPEN_UTC,
) -> pd.DataFrame:
    """Compute strictly causal 1h spot features with explicit warm-up and continuity flags."""
    missing = [c for c in REQUIRED_OHLCV_COLS if c not in df_ohlcv.columns]
    if missing:
        raise ValueError(f"Missing required OHLCV columns: {missing}")

    if enforce_guard:
        enforce_protected_data_boundary(
            df_ohlcv,
            max_allowed_open_utc=max_allowed_open_utc,
            context="compute_causal_features",
        )

    df = df_ohlcv.copy().sort_values("open_time").reset_index(drop=True)
    n = len(df)
    dt_open = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df["datetime"] = dt_open
    df["forecast_origin_utc"] = (dt_open + pd.Timedelta(hours=1)).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    df["observation_timestamp_utc"] = dt_open.dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    open_ms = df["open_time"].to_numpy(dtype=np.int64)
    hour_ms = 3600 * 1000
    contiguous_1h = np.ones(n, dtype=bool)
    if n > 1:
        contiguous_1h[1:] = (open_ms[1:] - open_ms[:-1]) == hour_ms

    # Require full 24h contiguous window for valid rolling features
    window_contiguous = pd.Series(contiguous_1h).rolling(FEATURE_WARMUP_BARS, min_periods=FEATURE_WARMUP_BARS).min() == 1.0

    close = pd.to_numeric(df["close"], errors="coerce").astype(np.float64)
    high = pd.to_numeric(df["high"], errors="coerce").astype(np.float64)
    low = pd.to_numeric(df["low"], errors="coerce").astype(np.float64)
    volume = pd.to_numeric(df["volume"], errors="coerce").astype(np.float64)

    valid_price = (close > 0.0) & (high >= low) & (low > 0.0) & np.isfinite(close) & np.isfinite(high) & np.isfinite(low)
    valid_vol_num = (volume >= 0.0) & np.isfinite(volume)

    close_clean = close.where(valid_price, np.nan)
    high_clean = high.where(valid_price, np.nan)
    low_clean = low.where(valid_price, np.nan)
    vol_clean = volume.where(valid_vol_num, np.nan)

    log_ret = np.log(close_clean / close_clean.shift(1))
    ann = math.sqrt(24.0 * 365.0) * 100.0

    vol_6h = log_ret.rolling(6, min_periods=6).std(ddof=1) * ann
    vol_24h = log_ret.rolling(24, min_periods=24).std(ddof=1) * ann

    comp_ratio = np.where(vol_24h > 1e-9, vol_6h / vol_24h, np.where(np.isfinite(vol_24h), 1.0, np.nan))

    hl_sq = np.log(high_clean / low_clean) ** 2
    park_factor = 1.0 / (4.0 * math.log(2.0))
    parkinson_24h = np.sqrt(park_factor * hl_sq.rolling(24, min_periods=24).mean()) * ann

    mom_24h = ((close_clean / close_clean.shift(24)) - 1.0) * 100.0

    vol_mean_24h = vol_clean.rolling(24, min_periods=24).mean()
    rel_vol_24h = np.where(vol_mean_24h > 1e-12, vol_clean / vol_mean_24h, np.where(np.isfinite(vol_mean_24h), 1.0, np.nan))

    out = pd.DataFrame({
        "open_time": df["open_time"],
        "datetime": df["datetime"],
        "observation_timestamp_utc": df["observation_timestamp_utc"],
        "forecast_origin_utc": df["forecast_origin_utc"],
        "close": close_clean,
        "log_return_1h": log_ret,
        "realized_vol_6h_ann_pct": vol_6h,
        "realized_vol_24h_ann_pct": vol_24h,
        "vol_compression_6h_24h": comp_ratio,
        "parkinson_vol_24h_ann_pct": parkinson_24h,
        "momentum_24h_pct": mom_24h,
        "relative_volume_24h": rel_vol_24h,
    })

    # Enforce strict warm-up & continuity mask
    all_finite = np.ones(n, dtype=bool)
    for col in FEATURE_COLUMNS:
        all_finite &= np.isfinite(out[col].to_numpy(dtype=np.float64))

    idx_ok = np.arange(n) >= FEATURE_WARMUP_BARS
    feature_available = idx_ok & window_contiguous.fillna(False).to_numpy(dtype=bool) & all_finite
    out["feature_available"] = feature_available

    # Mask unavailable feature rows to NaN so downstream cannot accidentally use partial warm-up values
    for col in FEATURE_COLUMNS:
        out.loc[~feature_available, col] = np.nan

    return out
