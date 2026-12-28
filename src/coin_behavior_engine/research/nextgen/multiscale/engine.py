"""Strictly Causal Batch & Streaming Engine for NG-FEAT-2.0.0 (Sprint 51).

Guarantees:
- Protected read-layer boundary enforced BEFORE any computation (< 2026-11-15T22:00:00Z).
- Strict monotonic unique 1h open_time validation (rejects duplicates and out-of-order bars).
- Elapsed calendar-hour alignment: missing hours NEVER silently shorten 168h/720h windows
  and NEVER bridge a multi-hour gap as a 1h return.
- Safe denominator handling: denominator <= 1e-12 -> NaN + explicit ZERO_DENOMINATOR reason.
- Exact batch-vs-streaming and restart-vs-uninterrupted numerical parity (shared kernel).
- Zero target columns (`fwd_*`) exposed.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.data_guard import (
    ProtectedDataViolationError,
    enforce_protected_data_boundary,
)
from coin_behavior_engine.research.nextgen.multiscale.schema import (
    ANNUALIZATION_FACTOR,
    DENOMINATOR_EPSILON,
    FEATURE_COLUMNS_V2,
    HARD_READ_LAYER_BOUNDARY_UTC,
    HOUR_MS,
    MAX_ALLOWED_DEV_BAR_OPEN_UTC,
    MINIMUM_WARMUP_BARS_V2,
)

REQUIRED_OHLCV_COLS = ("open_time", "open", "high", "low", "close", "volume")
MAX_STATE_HISTORY = 760  # >= 744 warmup bars + margin


def _iso_utc_from_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_valid_ohlcv(o: float, h: float, l: float, c: float, v: float) -> bool:
    if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c) and math.isfinite(v)):
        return False
    if o <= 0.0 or h <= 0.0 or l <= 0.0 or c <= 0.0 or v < 0.0:
        return False
    if h < l or o > h or o < l or c > h or c < l:
        return False
    return True


def _sample_std_ddof1(vals: List[float]) -> float:
    n = len(vals)
    if n < 2:
        return math.nan
    arr = np.asarray(vals, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        return math.nan
    var = float(np.var(arr, ddof=1))
    return math.sqrt(max(var, 0.0))


def _safe_ratio(num: float, den: float) -> Tuple[float, bool]:
    if not (math.isfinite(num) and math.isfinite(den)):
        return math.nan, False
    if abs(den) <= DENOMINATOR_EPSILON:
        return math.nan, True  # zero_denominator flag
    val = num / den
    if not math.isfinite(val):
        return math.nan, True
    return val, False


@dataclass
class MultiScaleStreamingState:
    """Serializable causal streaming state for NG-FEAT-2.0.0 (exact restart parity)."""

    max_history: int = MAX_STATE_HISTORY
    bars: Deque[Dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_STATE_HISTORY))
    rv24_history: Deque[Tuple[int, float]] = field(default_factory=lambda: deque(maxlen=MAX_STATE_HISTORY))
    vol_change_24h_history: Deque[Tuple[int, float]] = field(default_factory=lambda: deque(maxlen=100))
    last_open_time_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": "NG-FEAT-2.0.0",
            "max_history": self.max_history,
            "last_open_time_ms": self.last_open_time_ms,
            "bars": list(self.bars),
            "rv24_history": [[int(t), None if math.isnan(v) else float(v)] for t, v in self.rv24_history],
            "vol_change_24h_history": [[int(t), None if math.isnan(v) else float(v)] for t, v in self.vol_change_24h_history],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "MultiScaleStreamingState":
        mh = int(payload.get("max_history", MAX_STATE_HISTORY))
        st = cls(
            max_history=mh,
            bars=deque(payload.get("bars", []), maxlen=mh),
            rv24_history=deque(
                [(int(t), math.nan if v is None else float(v)) for t, v in payload.get("rv24_history", [])],
                maxlen=mh,
            ),
            vol_change_24h_history=deque(
                [(int(t), math.nan if v is None else float(v)) for t, v in payload.get("vol_change_24h_history", [])],
                maxlen=100,
            ),
            last_open_time_ms=payload.get("last_open_time_ms"),
        )
        return st

    @classmethod
    def from_json(cls, raw: str) -> "MultiScaleStreamingState":
        return cls.from_dict(json.loads(raw))


class MultiScaleCausalFeatureEngine:
    """Unified strictly causal batch & streaming feature engine for NG-FEAT-2.0.0."""

    @staticmethod
    def _validate_boundary_single(open_time_ms: int, max_allowed_open_utc: str) -> None:
        hard_boundary_ms = int(pd.Timestamp(HARD_READ_LAYER_BOUNDARY_UTC).timestamp() * 1000)
        req_max_ms = int(pd.Timestamp(max_allowed_open_utc).timestamp() * 1000)
        eff_max_ms = min(hard_boundary_ms - HOUR_MS, req_max_ms)
        if open_time_ms >= hard_boundary_ms or open_time_ms > eff_max_ms:
            raise ProtectedDataViolationError(
                f"[NG-FEAT-2.0.0] PROTECTED_READ_LAYER_VIOLATION: bar open_time {_iso_utc_from_ms(open_time_ms)} "
                f"violates hard boundary < {HARD_READ_LAYER_BOUNDARY_UTC} (max allowed open {max_allowed_open_utc})."
            )

    @classmethod
    def step_stream(
        cls,
        state: MultiScaleStreamingState,
        bar: Dict[str, Any],
        *,
        enforce_guard: bool = True,
        max_allowed_open_utc: str = MAX_ALLOWED_DEV_BAR_OPEN_UTC,
    ) -> Dict[str, Any]:
        """Process one closed 1h candle strictly causally and return NG-FEAT-2.0.0 features."""
        for col in REQUIRED_OHLCV_COLS:
            if col not in bar:
                raise ValueError(f"Missing required OHLCV field '{col}' in streaming bar.")

        ot_ms = int(bar["open_time"])
        if enforce_guard:
            cls._validate_boundary_single(ot_ms, max_allowed_open_utc)

        if state.last_open_time_ms is not None:
            if ot_ms == state.last_open_time_ms:
                raise ValueError(f"DUPLICATE_TIMESTAMP: duplicate open_time_ms={ot_ms} ({_iso_utc_from_ms(ot_ms)}).")
            if ot_ms < state.last_open_time_ms:
                raise ValueError(
                    f"OUT_OF_ORDER_TIMESTAMP: open_time_ms={ot_ms} < previous={state.last_open_time_ms}."
                )

        o = float(bar["open"]) if bar["open"] is not None else math.nan
        h = float(bar["high"]) if bar["high"] is not None else math.nan
        l = float(bar["low"]) if bar["low"] is not None else math.nan
        c = float(bar["close"]) if bar["close"] is not None else math.nan
        v = float(bar["volume"]) if bar["volume"] is not None else math.nan
        valid_bar = _is_valid_ohlcv(o, h, l, c, v)

        # Compute 1h log return ONLY if exact 1h elapsed from previous valid bar
        log_ret_1h = math.nan
        if valid_bar and len(state.bars) > 0:
            prev = state.bars[-1]
            if prev["valid"] and (ot_ms - prev["open_time"]) == HOUR_MS:
                log_ret_1h = math.log(c / prev["close"])

        rec = {
            "open_time": ot_ms,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": v,
            "valid": valid_bar,
            "log_return_1h": log_ret_1h,
        }
        state.bars.append(rec)
        state.last_open_time_ms = ot_ms

        bars_list = list(state.bars)
        n_bars = len(bars_list)

        # Helper: retrieve trailing W contiguous 1h bars ending at current bar (elapsed = (W-1)*1h)
        def _get_contiguous_tail(window_bars: int) -> Optional[List[Dict[str, Any]]]:
            if n_bars < window_bars:
                return None
            sub = bars_list[-window_bars:]
            if (sub[-1]["open_time"] - sub[0]["open_time"]) != (window_bars - 1) * HOUR_MS:
                return None
            if not all(b["valid"] for b in sub):
                return None
            return sub

        # Helper: realized vol over W contiguous 1h log returns (requires W+1 contiguous valid bars)
        def _rv_window(hours: int) -> float:
            sub = _get_contiguous_tail(hours + 1)
            if sub is None:
                return math.nan
            rets = [b["log_return_1h"] for b in sub[1:]]
            return _sample_std_ddof1(rets) * ANNUALIZATION_FACTOR

        # Helper: exact elapsed-hour close ratio (t vs t - hours)
        def _close_at_lag(hours: int) -> Optional[float]:
            if n_bars <= hours:
                return None
            target_ot = ot_ms - hours * HOUR_MS
            # Because timestamps are strictly increasing with >= 1h spacing,
            # the bar at exact lag `hours` can only be at index >= n_bars - 1 - hours
            cand = bars_list[n_bars - 1 - hours]
            if cand["open_time"] == target_ot and cand["valid"]:
                return cand["close"]
            # If there were gaps earlier in buffer, scan backward from n_bars - 1
            for idx in range(n_bars - 2, -1, -1):
                b = bars_list[idx]
                if b["open_time"] == target_ot:
                    return b["close"] if b["valid"] else None
                if b["open_time"] < target_ot:
                    break
            return None

        # Multi-scale realized volatilities (all 6 scales + 6h from G0)
        rv_4h = _rv_window(4)
        rv_6h = _rv_window(6)
        rv_12h = _rv_window(12)
        rv_24h = _rv_window(24)
        rv_72h = _rv_window(72)
        rv_168h = _rv_window(168)
        rv_720h = _rv_window(720)

        # Parkinson 24h & Relative Volume 24h (G0)
        sub_24 = _get_contiguous_tail(24)
        park_24h = math.nan
        rel_vol_24h = math.nan
        zero_denom_hit = False
        if sub_24 is not None:
            hl_sq = [(math.log(b["high"] / b["low"])) ** 2 for b in sub_24]
            park_factor = 1.0 / (4.0 * math.log(2.0))
            park_24h = math.sqrt(max(park_factor * (sum(hl_sq) / 24.0), 0.0)) * ANNUALIZATION_FACTOR
            v_mean = sum(b["volume"] for b in sub_24) / 24.0
            rel_vol_24h, zd_v = _safe_ratio(v, v_mean)
            zero_denom_hit = zero_denom_hit or zd_v

        # Ratios & Term Structure (strict safe denominator)
        comp_6_24, zd1 = _safe_ratio(rv_6h, rv_24h)
        r_4_24, zd2 = _safe_ratio(rv_4h, rv_24h)
        r_12_24, zd3 = _safe_ratio(rv_12h, rv_24h)
        r_24_168, zd4 = _safe_ratio(rv_24h, rv_168h)
        r_168_720, zd5 = _safe_ratio(rv_168h, rv_720h)
        r_24_720, zd6 = _safe_ratio(rv_24h, rv_720h)
        exp_s_w, zd7 = _safe_ratio(rv_4h - rv_168h, rv_168h) if (math.isfinite(rv_4h) and math.isfinite(rv_168h)) else (math.nan, False)
        exp_w_m, zd8 = _safe_ratio(rv_168h - rv_720h, rv_720h) if (math.isfinite(rv_168h) and math.isfinite(rv_720h)) else (math.nan, False)
        zero_denom_hit = zero_denom_hit or any((zd1, zd2, zd3, zd4, zd5, zd6, zd7, zd8))

        # Track rv_24h history for causal vol_change_24h, vol_accel_24h, and vol_pct_rank_720h
        state.rv24_history.append((ot_ms, rv_24h))

        def _lookup_history(hist: Deque[Tuple[int, float]], target_ms: int) -> float:
            for t_ms, val in reversed(hist):
                if t_ms == target_ms:
                    return val
                if t_ms < target_ms:
                    break
            return math.nan

        rv24_lag24 = _lookup_history(state.rv24_history, ot_ms - 24 * HOUR_MS)
        vol_change_24h = (rv_24h - rv24_lag24) if (math.isfinite(rv_24h) and math.isfinite(rv24_lag24)) else math.nan
        state.vol_change_24h_history.append((ot_ms, vol_change_24h))

        vc_lag24 = _lookup_history(state.vol_change_24h_history, ot_ms - 24 * HOUR_MS)
        vol_accel_24h = (vol_change_24h - vc_lag24) if (math.isfinite(vol_change_24h) and math.isfinite(vc_lag24)) else math.nan

        # Causal 720h empirical percentile rank of rv_24h (requires 720 consecutive valid hourly rv_24h values)
        vol_pct_rank_720h = math.nan
        if math.isfinite(rv_24h) and len(state.rv24_history) >= 720:
            rv_tail = list(state.rv24_history)[-720:]
            if (rv_tail[-1][0] - rv_tail[0][0]) == 719 * HOUR_MS:
                vals_720 = [x[1] for x in rv_tail]
                if all(math.isfinite(x) for x in vals_720):
                    le_cnt = sum(1 for x in vals_720 if x <= rv_24h)
                    vol_pct_rank_720h = le_cnt / 720.0

        # Multi-scale momentum (exact elapsed calendar hours)
        c24 = _close_at_lag(24) if valid_bar else None
        c72 = _close_at_lag(72) if valid_bar else None
        c168 = _close_at_lag(168) if valid_bar else None
        c720 = _close_at_lag(720) if valid_bar else None

        mom_24h_pct = ((c / c24) - 1.0) * 100.0 if (valid_bar and c24 is not None) else math.nan
        mom_log_24h = math.log(c / c24) if (valid_bar and c24 is not None) else math.nan
        mom_log_72h = math.log(c / c72) if (valid_bar and c72 is not None) else math.nan
        mom_log_168h = math.log(c / c168) if (valid_bar and c168 is not None) else math.nan
        mom_log_720h = math.log(c / c720) if (valid_bar and c720 is not None) else math.nan

        feat_vals: Dict[str, float] = {
            # G0
            "log_return_1h": log_ret_1h,
            "realized_vol_6h_ann_pct": rv_6h,
            "realized_vol_24h_ann_pct": rv_24h,
            "vol_compression_6h_24h": comp_6_24,
            "parkinson_vol_24h_ann_pct": park_24h,
            "momentum_24h_pct": mom_24h_pct,
            "relative_volume_24h": rel_vol_24h,
            # G1 (HAR-RV)
            "har_rv_daily_24h": rv_24h,
            "har_rv_weekly_168h": rv_168h,
            "har_rv_monthly_720h": rv_720h,
            # G2
            "rv_4h_ann_pct": rv_4h,
            "rv_12h_ann_pct": rv_12h,
            "rv_72h_ann_pct": rv_72h,
            # G3
            "rv_ratio_4h_24h": r_4_24,
            "rv_ratio_12h_24h": r_12_24,
            "rv_ratio_24h_168h": r_24_168,
            "rv_ratio_168h_720h": r_168_720,
            "rv_ratio_24h_720h": r_24_720,
            "vol_expansion_short_vs_weekly": exp_s_w,
            "vol_expansion_weekly_vs_monthly": exp_w_m,
            "vol_change_24h": vol_change_24h,
            "vol_accel_24h": vol_accel_24h,
            "vol_pct_rank_720h": vol_pct_rank_720h,
            # G4
            "mom_log_24h": mom_log_24h,
            "mom_log_72h": mom_log_72h,
            "mom_log_168h": mom_log_168h,
            "mom_log_720h": mom_log_720h,
        }

        all_finite = all(math.isfinite(feat_vals[k]) for k in FEATURE_COLUMNS_V2)
        if all_finite:
            avail = True
            reason = "AVAILABLE"
        elif not valid_bar:
            avail = False
            reason = "INVALID_OHLCV_INPUT"
        elif n_bars < MINIMUM_WARMUP_BARS_V2:
            avail = False
            reason = "INSUFFICIENT_WARMUP"
        elif zero_denom_hit:
            avail = False
            reason = "ZERO_DENOMINATOR"
        else:
            avail = False
            reason = "MISSING_ELAPSED_HOURS_OR_GAP"

        out: Dict[str, Any] = {
            "open_time": ot_ms,
            "candle_open_utc": _iso_utc_from_ms(ot_ms),
            "candle_close_utc": _iso_utc_from_ms(ot_ms + HOUR_MS - 1),
            "feature_observation_utc": _iso_utc_from_ms(ot_ms + HOUR_MS),
            "forecast_origin_utc": _iso_utc_from_ms(ot_ms + HOUR_MS),
            "feature_available": avail,
            "unavailability_reason": reason,
        }
        out.update(feat_vals)
        return out

    @classmethod
    def compute_batch(
        cls,
        df_ohlcv: pd.DataFrame,
        *,
        enforce_guard: bool = True,
        max_allowed_open_utc: str = MAX_ALLOWED_DEV_BAR_OPEN_UTC,
    ) -> pd.DataFrame:
        """Compute strictly causal NG-FEAT-2.0.0 batch features using the exact streaming kernel."""
        missing = [c for c in REQUIRED_OHLCV_COLS if c not in df_ohlcv.columns]
        if missing:
            raise ValueError(f"Missing required OHLCV columns: {missing}")
        if len(df_ohlcv) == 0:
            raise ValueError("Empty OHLCV DataFrame.")

        if enforce_guard:
            hard_max = min(pd.Timestamp(MAX_ALLOWED_DEV_BAR_OPEN_UTC), pd.Timestamp(max_allowed_open_utc))
            enforce_protected_data_boundary(
                df_ohlcv,
                max_allowed_open_utc=hard_max.strftime("%Y-%m-%dT%H:%M:%SZ"),
                context="NG-FEAT-2.0.0:compute_batch",
            )

        # Reject duplicate or out-of-order timestamps explicitly (never silently sort/drop)
        ot_arr = pd.to_numeric(df_ohlcv["open_time"], errors="raise").to_numpy(dtype=np.int64)
        if len(ot_arr) > 1:
            diffs = np.diff(ot_arr)
            if np.any(diffs == 0):
                raise ValueError("DUPLICATE_TIMESTAMP: input DataFrame contains duplicate open_time values.")
            if np.any(diffs < 0):
                raise ValueError("OUT_OF_ORDER_TIMESTAMP: input DataFrame is not strictly chronologically ordered.")

        state = MultiScaleStreamingState()
        rows: List[Dict[str, Any]] = []
        for r in df_ohlcv.loc[:, list(REQUIRED_OHLCV_COLS)].itertuples(index=False):
            bar = {
                "open_time": int(r.open_time),
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "volume": r.volume,
            }
            rows.append(
                cls.step_stream(
                    state,
                    bar,
                    enforce_guard=enforce_guard,
                    max_allowed_open_utc=max_allowed_open_utc,
                )
            )
        return pd.DataFrame(rows)
