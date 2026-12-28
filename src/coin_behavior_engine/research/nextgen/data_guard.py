"""Protected Future Holdout Data Guard for CBE-NG-0.1.0-DEV.

Rejects any timestamp at or beyond the protected BTCUSDT holdout boundary
(2026-12-14T20:00:00Z open / 2026-12-14T19:59:59.999Z close) BEFORE feature
computation, target generation, or model training can execute.
"""

from __future__ import annotations

import pandas as pd

PROTECTED_HOLDOUT_START_UTC = "2026-12-14T20:00:00Z"
MAX_ALLOWED_BAR_OPEN_UTC = "2026-12-14T19:00:00Z"
MAX_ALLOWED_BAR_CLOSE_UTC = "2026-12-14T19:59:59.999Z"
DEVELOPMENT_RECOMMENDED_CUTOFF_UTC = "2026-11-15T21:00:00Z"


class ProtectedDataViolationError(ValueError):
    """Raised immediately when protected future holdout timestamps are detected."""


def _extract_utc_timestamps(df: pd.DataFrame) -> pd.Series:
    if "datetime" in df.columns:
        return pd.to_datetime(df["datetime"], utc=True)
    if "open_time" in df.columns:
        return pd.to_datetime(df["open_time"], unit="ms", utc=True)
    if "timestamp_open_utc" in df.columns:
        return pd.to_datetime(df["timestamp_open_utc"], utc=True)
    raise ProtectedDataViolationError("DataFrame lacks recognizable UTC timestamp column (datetime/open_time).")


def enforce_protected_data_boundary(
    df: pd.DataFrame,
    max_allowed_open_utc: str = MAX_ALLOWED_BAR_OPEN_UTC,
    context: str = "unspecified",
) -> pd.Timestamp:
    """Fail closed if any row violates the protected future holdout boundary."""
    if df is None or len(df) == 0:
        raise ProtectedDataViolationError(f"[{context}] Empty DataFrame cannot pass protected data guard.")

    ts = _extract_utc_timestamps(df)
    if ts.isna().any():
        raise ProtectedDataViolationError(f"[{context}] NaT timestamp encountered in input data.")

    hard_ceiling = pd.Timestamp(MAX_ALLOWED_BAR_OPEN_UTC)
    req_ceiling = pd.Timestamp(max_allowed_open_utc)
    effective_ceiling = min(hard_ceiling, req_ceiling)

    max_ts = ts.max()
    if max_ts > effective_ceiling:
        raise ProtectedDataViolationError(
            f"[{context}] PROTECTED_HOLDOUT_VIOLATION: max bar open timestamp {max_ts.isoformat()} "
            f"exceeds allowed ceiling {effective_ceiling.isoformat()} "
            f"(protected holdout starts {PROTECTED_HOLDOUT_START_UTC})."
        )

    if "close_time" in df.columns:
        close_ts = pd.to_datetime(df["close_time"], unit="ms", utc=True)
        max_close = close_ts.max()
        if max_close > pd.Timestamp(MAX_ALLOWED_BAR_CLOSE_UTC):
            raise ProtectedDataViolationError(
                f"[{context}] PROTECTED_HOLDOUT_VIOLATION: max bar close timestamp {max_close.isoformat()} "
                f"exceeds allowed close ceiling {MAX_ALLOWED_BAR_CLOSE_UTC}."
            )

    return max_ts
