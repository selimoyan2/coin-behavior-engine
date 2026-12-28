"""Context-Aware Causal Regime Engine for CBE-NG-0.1.0-DEV (Fixes Defect A by Design).

Separates:
  A. Historical context preparation
  B. Threshold calibration (frozen calibrated OR causal expanding with min_context)
  C. Regime classification
  D. Single-observation streaming inference with guaranteed batch/streaming parity.

NEVER computes population percentiles from a single incoming bar.
Returns NOT_AVAILABLE_INSUFFICIENT_CONTEXT when warm-up context is insufficient.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.contracts import OutputProvenance, RegimeStatus

DEFAULT_MIN_CONTEXT_BARS = 100


@dataclass(frozen=True)
class FrozenRegimeThresholds:
    """Immutable pre-calibrated volatility & momentum thresholds (annualized % / %)."""
    vol_24h_p25_pct: float
    vol_24h_p75_pct: float
    hv_multiplier: float = 1.3
    trend_mom_pct: float = 3.5
    reversal_mom_pct: float = 2.0
    calibration_mode: str = "FROZEN_CALIBRATED"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RegimeDecision:
    regime_label: Optional[str]
    regime_status: str
    provenance: str
    threshold_mode: str
    vol_24h_pct: Optional[float]
    vol_p75_pct: Optional[float]
    reason_code: Optional[str] = None


def calibrate_frozen_thresholds(feature_df: pd.DataFrame) -> FrozenRegimeThresholds:
    """Calibrate frozen p25/p75 volatility thresholds strictly on a pre-cutoff training DataFrame."""
    valid = feature_df.loc[feature_df["feature_available"], "realized_vol_24h_ann_pct"].dropna()
    if len(valid) < DEFAULT_MIN_CONTEXT_BARS:
        raise ValueError(
            f"Insufficient valid feature rows ({len(valid)}) to calibrate thresholds; "
            f"need at least {DEFAULT_MIN_CONTEXT_BARS}."
        )
    p25 = float(np.percentile(valid.to_numpy(dtype=np.float64), 25))
    p75 = float(np.percentile(valid.to_numpy(dtype=np.float64), 75))
    return FrozenRegimeThresholds(vol_24h_p25_pct=p25, vol_24h_p75_pct=p75)


def _classify_point(
    vol_24h: float,
    mom_24h: float,
    vol_p25: float,
    vol_p75: float,
    hv_mult: float = 1.3,
    trend_mom: float = 3.5,
    rev_mom: float = 2.0,
) -> str:
    """Pure deterministic point-in-time rule matching Sprint 40 derived taxonomy."""
    if vol_24h >= vol_p75 * hv_mult and vol_p75 > 0.0:
        return "HIGH_VOLATILITY"
    if mom_24h >= trend_mom:
        return "TRENDING_BULL"
    if mom_24h <= -trend_mom:
        return "TRENDING_BEAR"
    if vol_24h <= vol_p25:
        return "UNCERTAIN"
    if abs(mom_24h) >= rev_mom and vol_24h >= vol_p75 and vol_p75 > 0.0:
        return "POSSIBLE_REVERSAL"
    return "SIDEWAYS"


def classify_regimes_batch(
    feature_df: pd.DataFrame,
    frozen_thresholds: Optional[FrozenRegimeThresholds] = None,
    min_context_bars: int = DEFAULT_MIN_CONTEXT_BARS,
) -> pd.DataFrame:
    """Classify regimes across a feature DataFrame causally (batch mode)."""
    n = len(feature_df)
    labels: List[Optional[str]] = []
    statuses: List[str] = []
    p75_used: List[Optional[float]] = []

    vols = feature_df["realized_vol_24h_ann_pct"].to_numpy(dtype=np.float64)
    moms = feature_df["momentum_24h_pct"].to_numpy(dtype=np.float64)
    avail = feature_df["feature_available"].to_numpy(dtype=bool)

    if frozen_thresholds is not None:
        for i in range(n):
            if not avail[i] or not np.isfinite(vols[i]) or not np.isfinite(moms[i]):
                labels.append(None)
                statuses.append(RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value)
                p75_used.append(None)
                continue
            lbl = _classify_point(
                vols[i],
                moms[i],
                frozen_thresholds.vol_24h_p25_pct,
                frozen_thresholds.vol_24h_p75_pct,
                hv_mult=frozen_thresholds.hv_multiplier,
                trend_mom=frozen_thresholds.trend_mom_pct,
                rev_mom=frozen_thresholds.reversal_mom_pct,
            )
            labels.append(lbl)
            statuses.append(RegimeStatus.AVAILABLE.value)
            p75_used.append(frozen_thresholds.vol_24h_p75_pct)
    else:
        # Causal expanding thresholds requiring >= min_context_bars valid observations
        history_vols: List[float] = []
        for i in range(n):
            if not avail[i] or not np.isfinite(vols[i]) or not np.isfinite(moms[i]):
                labels.append(None)
                statuses.append(RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value)
                p75_used.append(None)
                continue
            history_vols.append(float(vols[i]))
            if len(history_vols) < min_context_bars:
                labels.append(None)
                statuses.append(RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value)
                p75_used.append(None)
                continue
            arr = np.asarray(history_vols, dtype=np.float64)
            vp25 = float(np.percentile(arr, 25))
            vp75 = float(np.percentile(arr, 75))
            lbl = _classify_point(vols[i], moms[i], vp25, vp75)
            labels.append(lbl)
            statuses.append(RegimeStatus.AVAILABLE.value)
            p75_used.append(vp75)

    out = feature_df.copy()
    out["regime_label"] = labels
    out["regime_status"] = statuses
    out["regime_vol_p75_pct"] = p75_used
    return out


class StreamingRegimeClassifier:
    """Stateful streaming regime classifier with 100% parity to classify_regimes_batch()."""

    def __init__(
        self,
        frozen_thresholds: Optional[FrozenRegimeThresholds] = None,
        min_context_bars: int = DEFAULT_MIN_CONTEXT_BARS,
    ) -> None:
        self.frozen_thresholds = frozen_thresholds
        self.min_context_bars = min_context_bars
        self._history_vols: List[float] = []

    def classify_observation(
        self,
        *,
        vol_24h_pct: Optional[float],
        mom_24h_pct: Optional[float],
        feature_available: bool,
    ) -> RegimeDecision:
        if (
            not feature_available
            or vol_24h_pct is None
            or mom_24h_pct is None
            or not np.isfinite(vol_24h_pct)
            or not np.isfinite(mom_24h_pct)
        ):
            return RegimeDecision(
                regime_label=None,
                regime_status=RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value,
                provenance=OutputProvenance.NOT_AVAILABLE.value,
                threshold_mode="FROZEN_CALIBRATED" if self.frozen_thresholds else "CAUSAL_EXPANDING",
                vol_24h_pct=None,
                vol_p75_pct=None,
                reason_code="FEATURE_OR_CONTEXT_UNAVAILABLE",
            )

        if self.frozen_thresholds is not None:
            lbl = _classify_point(
                float(vol_24h_pct),
                float(mom_24h_pct),
                self.frozen_thresholds.vol_24h_p25_pct,
                self.frozen_thresholds.vol_24h_p75_pct,
                hv_mult=self.frozen_thresholds.hv_multiplier,
                trend_mom=self.frozen_thresholds.trend_mom_pct,
                rev_mom=self.frozen_thresholds.reversal_mom_pct,
            )
            return RegimeDecision(
                regime_label=lbl,
                regime_status=RegimeStatus.AVAILABLE.value,
                provenance=OutputProvenance.RULE_BASED_RESEARCH_OUTPUT.value,
                threshold_mode="FROZEN_CALIBRATED",
                vol_24h_pct=float(vol_24h_pct),
                vol_p75_pct=self.frozen_thresholds.vol_24h_p75_pct,
            )

        self._history_vols.append(float(vol_24h_pct))
        if len(self._history_vols) < self.min_context_bars:
            return RegimeDecision(
                regime_label=None,
                regime_status=RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value,
                provenance=OutputProvenance.NOT_AVAILABLE.value,
                threshold_mode="CAUSAL_EXPANDING",
                vol_24h_pct=float(vol_24h_pct),
                vol_p75_pct=None,
                reason_code=f"INSUFFICIENT_CONTEXT_{len(self._history_vols)}_OF_{self.min_context_bars}",
            )

        arr = np.asarray(self._history_vols, dtype=np.float64)
        vp25 = float(np.percentile(arr, 25))
        vp75 = float(np.percentile(arr, 75))
        lbl = _classify_point(float(vol_24h_pct), float(mom_24h_pct), vp25, vp75)
        return RegimeDecision(
            regime_label=lbl,
            regime_status=RegimeStatus.AVAILABLE.value,
            provenance=OutputProvenance.RULE_BASED_RESEARCH_OUTPUT.value,
            threshold_mode="CAUSAL_EXPANDING",
            vol_24h_pct=float(vol_24h_pct),
            vol_p75_pct=vp75,
        )
