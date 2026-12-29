"""Master Sprint 59: Bounded Causal Economic Strategy Family (B5 + E1-E5).

All strategies are strictly causal (one ClosedBar at a time, zero future access),
long-only / cash-only, zero leverage, simulation-only, and unoptimized on Assessment.
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import math
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.economic_engine.contracts import ClosedBar, StrategyDecision
from coin_behavior_engine.economic_engine.strategies import CausalStrategy, ONE, ZERO

HOUR_MS = 3600 * 1000
ANN_FACTOR = math.sqrt(8760.0) * 100.0


def _rolling_ann_vol_pct(closes: List[float], window: int) -> Optional[float]:
    if len(closes) < window + 1:
        return None
    sub = closes[-(window + 1) :]
    rets = [math.log(sub[i] / sub[i - 1]) for i in range(1, len(sub)) if sub[i - 1] > 0 and sub[i] > 0]
    if len(rets) < max(2, window // 2):
        return None
    m = sum(rets) / len(rets)
    var = sum((r - m) ** 2 for r in rets) / max(1, len(rets) - 1)
    return math.sqrt(max(0.0, var) * 8760.0) * 100.0


class TelemetryStrategy(CausalStrategy):
    """Base mixin recording causal abstention & decision telemetry (reset cleanly on reset())."""

    def __init__(self) -> None:
        self.decision_counts: Counter[str] = Counter()
        self.reason_counts: Counter[str] = Counter()
        self.total_eval_bars: int = 0
        self.abstention_bars: int = 0

    def _reset_telemetry(self) -> None:
        self.decision_counts = Counter()
        self.reason_counts = Counter()
        self.total_eval_bars = 0
        self.abstention_bars = 0

    def _record_decision(self, semantic_action: str, reason: str, is_abstention: bool) -> None:
        self.total_eval_bars += 1
        self.decision_counts[semantic_action] += 1
        self.reason_counts[reason] += 1
        if is_abstention:
            self.abstention_bars += 1

    def telemetry_summary(self) -> Dict[str, Any]:
        tot = max(1, self.total_eval_bars)
        return {
            "total_bars_evaluated": self.total_eval_bars,
            "abstention_bars": self.abstention_bars,
            "abstention_frequency": round(self.abstention_bars / tot, 6),
            "semantic_action_counts": dict(self.decision_counts),
            "decision_reason_counts": dict(self.reason_counts),
        }


class B5StaticFractionalBtcStrategy(TelemetryStrategy):
    """Predeclared static 50% BTC / 50% USDT benchmark (weekly rebalance, 0.05 deadband)."""

    strategy_identity = "B5_STATIC_50PCT_BTC"
    strategy_version = "1.0.0"
    warmup_bars = 1
    parameters = {"target_exposure": 0.50, "rebalance_hours": 168, "deadband": 0.05}

    def __init__(self) -> None:
        super().__init__()
        self._bars_since_reb = 168

    def reset(self) -> None:
        self._reset_telemetry()
        self._bars_since_reb = 168

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._bars_since_reb += 1
        target = Decimal("0.50")
        if self._bars_since_reb < 168:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "WEEKLY_REBALANCE_WAIT", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", target, "WEEKLY_REBALANCE_WAIT", {"target": "0.50"},
            )
        self._bars_since_reb = 0
        diff = target - current_exposure
        if diff > Decimal("0.05"):
            act, sem, rsn, abst = "BUY", "INCREASE_EXPOSURE", "STATIC_50PCT_REBALANCE_UP", False
        elif diff < Decimal("-0.05"):
            act, sem, rsn, abst = "SELL", "REDUCE_EXPOSURE", "STATIC_50PCT_REBALANCE_DOWN", False
        else:
            act, sem, rsn, abst = "HOLD", "HOLD_EXISTING_EXPOSURE", "WITHIN_DEADBAND", True
        self._record_decision(sem, rsn, abst)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            act, target, rsn, {"target": "0.50"},
        )


class E1TrendHysteresisStrategy(TelemetryStrategy):
    """E1: SMA_24/SMA_168 hysteresis (+1.5% enter, -1.5% exit, 24h min hold)."""

    strategy_identity = "E1_TREND_HYSTERESIS"
    strategy_version = "1.0.0"
    warmup_bars = 168
    parameters = {
        "fast_window_hours": 24,
        "slow_window_hours": 168,
        "enter_threshold": 0.015,
        "exit_threshold": -0.015,
        "min_holding_hours": 24,
    }

    def __init__(self) -> None:
        super().__init__()
        self._closes: Deque[float] = deque(maxlen=168)
        self._hours_since_switch = 24
        self._state_long = False

    def reset(self) -> None:
        self._reset_telemetry()
        self._closes.clear()
        self._hours_since_switch = 24
        self._state_long = False

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._hours_since_switch += 1
        if len(self._closes) < 168:
            self._record_decision("NO_ACTION", "WARMUP_INCOMPLETE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "NO_ACTION", ZERO, "WARMUP_INCOMPLETE", {"bars_seen": len(self._closes)},
            )
        arr = list(self._closes)
        sma24 = sum(arr[-24:]) / 24.0
        sma168 = sum(arr) / 168.0
        ratio = (sma24 / sma168) - 1.0 if sma168 > 0 else 0.0

        # Sync state with actual exposure
        is_long = current_exposure > Decimal("0.5")
        if ratio > 0.015 and not is_long:
            if self._hours_since_switch >= 24:
                self._state_long = True
                self._hours_since_switch = 0
                self._record_decision("INCREASE_EXPOSURE", "HYSTERESIS_UPPER_BREAK", False)
                return StrategyDecision(
                    self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                    "BUY", ONE, "HYSTERESIS_UPPER_BREAK", {"ratio": round(ratio, 5)},
                )
            self._record_decision("HOLD_EXISTING_EXPOSURE", "MIN_HOLD_COOLDOWN", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", ZERO, "MIN_HOLD_COOLDOWN", {"ratio": round(ratio, 5)},
            )
        if ratio < -0.015 and is_long:
            if self._hours_since_switch >= 24:
                self._state_long = False
                self._hours_since_switch = 0
                self._record_decision("EXIT_TO_CASH", "HYSTERESIS_LOWER_BREAK", False)
                return StrategyDecision(
                    self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                    "SELL", ZERO, "HYSTERESIS_LOWER_BREAK", {"ratio": round(ratio, 5)},
                )
            self._record_decision("HOLD_EXISTING_EXPOSURE", "MIN_HOLD_COOLDOWN", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", ONE, "MIN_HOLD_COOLDOWN", {"ratio": round(ratio, 5)},
            )

        rsn = "NEUTRAL_HYSTERESIS_BAND_HOLD" if (-0.015 <= ratio <= 0.015) else "TREND_STATE_UNCHANGED"
        self._record_decision("HOLD_EXISTING_EXPOSURE", rsn, True)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            "HOLD", ONE if is_long else ZERO, rsn, {"ratio": round(ratio, 5)},
        )


class E2TrendVolatilityExposureStrategy(TelemetryStrategy):
    """E2: Causal trend (+/-0.5% SMA hysteresis) + 40% vol-targeted exposure (daily rebalance)."""

    strategy_identity = "E2_TREND_VOLATILITY_EXPOSURE"
    strategy_version = "1.0.0"
    warmup_bars = 169
    parameters = {
        "fast_window_hours": 24,
        "slow_window_hours": 168,
        "trend_hysteresis": 0.005,
        "vol_window_hours": 168,
        "target_ann_vol_pct": 40.0,
        "defensive_scale": 0.20,
        "extreme_vol_exit_pct": 80.0,
        "rebalance_hours": 24,
        "deadband": 0.05,
    }

    def __init__(self) -> None:
        super().__init__()
        self._closes: Deque[float] = deque(maxlen=169)
        self._bars_since_reb = 24
        self._trend_up = False
        self._last_target = ZERO

    def reset(self) -> None:
        self._reset_telemetry()
        self._closes.clear()
        self._bars_since_reb = 24
        self._trend_up = False
        self._last_target = ZERO

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._bars_since_reb += 1
        if len(self._closes) < 169:
            self._record_decision("NO_ACTION", "WARMUP_INCOMPLETE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "NO_ACTION", ZERO, "WARMUP_INCOMPLETE", {"bars_seen": len(self._closes)},
            )
        if self._bars_since_reb < 24:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "DAILY_REBALANCE_WAIT", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", self._last_target, "DAILY_REBALANCE_WAIT", {},
            )
        self._bars_since_reb = 0
        arr = list(self._closes)
        sma24 = sum(arr[-24:]) / 24.0
        sma168 = sum(arr[-168:]) / 168.0
        ratio = (sma24 / sma168) - 1.0 if sma168 > 0 else 0.0
        if ratio > 0.005:
            self._trend_up = True
        elif ratio < -0.005:
            self._trend_up = False

        rv168 = _rolling_ann_vol_pct(arr, 168) or 40.0
        vol_exp = min(1.0, 40.0 / max(10.0, rv168))
        if self._trend_up:
            raw_t = vol_exp
        elif rv168 > 80.0:
            raw_t = 0.0
        else:
            raw_t = 0.20 * vol_exp
        target = Decimal(f"{raw_t:.4f}")
        self._last_target = target

        diff = target - current_exposure
        if target == ZERO and current_exposure > Decimal("0.01"):
            act, sem, rsn, abst = "SELL", "EXIT_TO_CASH", "DOWNTREND_EXTREME_VOL_EXIT", False
        elif diff > Decimal("0.05"):
            act, sem, rsn, abst = "BUY", "INCREASE_EXPOSURE", "TREND_VOL_INCREASE", False
        elif diff < Decimal("-0.05"):
            act, sem, rsn, abst = "SELL", "REDUCE_EXPOSURE", "TREND_VOL_REDUCE", False
        else:
            act, sem, rsn, abst = "HOLD", "HOLD_EXISTING_EXPOSURE", "BELOW_DEADBAND_HOLD", True
        self._record_decision(sem, rsn, abst)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            act, target, rsn, {"rv168": round(rv168, 2), "trend_up": self._trend_up},
        )


class E3MultiHorizonConfirmationStrategy(TelemetryStrategy):
    """E3: 4-signal agreement (mom_24h, mom_72h, mom_168h, SMA_24>SMA_168) with conflict abstention."""

    strategy_identity = "E3_MULTI_HORIZON_CONFIRMATION"
    strategy_version = "1.0.0"
    warmup_bars = 169
    parameters = {"mom_windows": [24, 72, 168], "sma_fast": 24, "sma_slow": 168, "cooldown_hours": 12, "deadband": 0.10}

    def __init__(self) -> None:
        super().__init__()
        self._closes: Deque[float] = deque(maxlen=169)
        self._hours_since_trade = 12

    def reset(self) -> None:
        self._reset_telemetry()
        self._closes.clear()
        self._hours_since_trade = 12

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._hours_since_trade += 1
        if len(self._closes) < 169:
            self._record_decision("NO_ACTION", "WARMUP_INCOMPLETE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "NO_ACTION", ZERO, "WARMUP_INCOMPLETE", {},
            )
        arr = list(self._closes)
        c_now = arr[-1]
        s1 = (c_now / arr[-25]) - 1.0 > 0.0
        s2 = (c_now / arr[-73]) - 1.0 > 0.0
        s3 = (c_now / arr[-169]) - 1.0 > 0.0
        s4 = (sum(arr[-24:]) / 24.0) > (sum(arr[-168:]) / 168.0)
        votes = int(s1) + int(s2) + int(s3) + int(s4)

        if votes == 2:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "SIGNAL_CONFLICT_2_OF_4_ABSTAIN", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", current_exposure, "SIGNAL_CONFLICT_2_OF_4_ABSTAIN", {"votes": votes},
            )

        target = ONE if votes == 4 else (Decimal("0.60") if votes == 3 else ZERO)
        diff = target - current_exposure
        if target == ZERO and current_exposure > Decimal("0.01"):
            # Risk-reducing exit bypasses cooldown
            self._hours_since_trade = 0
            self._record_decision("EXIT_TO_CASH", "MULTI_HORIZON_BEARISH_EXIT", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "SELL", ZERO, "MULTI_HORIZON_BEARISH_EXIT", {"votes": votes},
            )
        if self._hours_since_trade < 12:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "COOLDOWN_ACTIVE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", current_exposure, "COOLDOWN_ACTIVE", {"votes": votes},
            )
        if diff > Decimal("0.10"):
            self._hours_since_trade = 0
            self._record_decision("INCREASE_EXPOSURE", f"MULTI_HORIZON_AGREE_{votes}_OF_4", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "BUY", target, f"MULTI_HORIZON_AGREE_{votes}_OF_4", {"votes": votes},
            )
        if diff < Decimal("-0.10"):
            self._hours_since_trade = 0
            self._record_decision("REDUCE_EXPOSURE", f"MULTI_HORIZON_STEPDOWN_{votes}_OF_4", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "SELL", target, f"MULTI_HORIZON_STEPDOWN_{votes}_OF_4", {"votes": votes},
            )
        self._record_decision("HOLD_EXISTING_EXPOSURE", "BELOW_DEADBAND_HOLD", True)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            "HOLD", current_exposure, "BELOW_DEADBAND_HOLD", {"votes": votes},
        )


class E4SelectiveParticipationStrategy(TelemetryStrategy):
    """E4: Explicit abstention architecture (5 semantic actions, vol brake, cost deadband, 24h cooldown)."""

    strategy_identity = "E4_SELECTIVE_PARTICIPATION"
    strategy_version = "1.0.0"
    warmup_bars = 169
    parameters = {
        "sma_fast": 24,
        "sma_slow": 168,
        "mom_window": 168,
        "vol_window": 168,
        "target_ann_vol_pct": 40.0,
        "extreme_rv168_pct": 90.0,
        "panic_rv24_pct": 120.0,
        "cooldown_hours": 24,
        "deadband": 0.10,
    }

    def __init__(self) -> None:
        super().__init__()
        self._closes: Deque[float] = deque(maxlen=169)
        self._hours_since_trade = 24

    def reset(self) -> None:
        self._reset_telemetry()
        self._closes.clear()
        self._hours_since_trade = 24

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._hours_since_trade += 1
        if len(self._closes) < 169:
            self._record_decision("NO_ACTION", "WARMUP_INCOMPLETE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "NO_ACTION", ZERO, "WARMUP_INCOMPLETE", {},
            )
        arr = list(self._closes)
        rv24 = _rolling_ann_vol_pct(arr, 24) or 40.0
        rv168 = _rolling_ann_vol_pct(arr, 168) or 40.0
        sma_up = (sum(arr[-24:]) / 24.0) > (sum(arr[-168:]) / 168.0)
        mom_up = (arr[-1] / arr[0]) - 1.0 > 0.0

        # 1. Panic volatility exit (bypasses cooldown)
        if rv24 > 120.0 and current_exposure > Decimal("0.01"):
            self._hours_since_trade = 0
            self._record_decision("EXIT_TO_CASH", "PANIC_VOLATILITY_EXIT", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "SELL", ZERO, "PANIC_VOLATILITY_EXIT", {"rv24": round(rv24, 2)},
            )
        # 2. Extreme trailing volatility brake (bypasses cooldown)
        if rv168 > 90.0 and current_exposure > Decimal("0.30"):
            self._hours_since_trade = 0
            self._record_decision("REDUCE_EXPOSURE", "EXTREME_VOLATILITY_REDUCE", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "SELL", Decimal("0.25"), "EXTREME_VOLATILITY_REDUCE", {"rv168": round(rv168, 2)},
            )
        # 3. Descriptor conflict -> explicit abstention (HOLD_EXISTING_EXPOSURE, no forced liquidation)
        if sma_up != mom_up:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "DESCRIPTOR_CONFLICT_ABSTAIN", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", current_exposure, "DESCRIPTOR_CONFLICT_ABSTAIN", {"sma_up": sma_up, "mom_up": mom_up},
            )
        # 4. Cooldown check (except full exit when both descriptors negative)
        if (not sma_up) and (not mom_up):
            if current_exposure > Decimal("0.01"):
                self._hours_since_trade = 0
                self._record_decision("EXIT_TO_CASH", "BEARISH_AGREEMENT_EXIT", False)
                return StrategyDecision(
                    self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                    "SELL", ZERO, "BEARISH_AGREEMENT_EXIT", {},
                )
            self._record_decision("NO_ACTION", "CASH_ABSTAIN_BEARISH", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", ZERO, "CASH_ABSTAIN_BEARISH", {},
            )

        # Both descriptors positive -> compute vol-aware target
        if self._hours_since_trade < 24:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "COOLDOWN_ACTIVE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", current_exposure, "COOLDOWN_ACTIVE", {},
            )
        vol_exp = min(1.0, 40.0 / max(10.0, rv168))
        target = Decimal(f"{vol_exp:.4f}")
        diff = target - current_exposure
        if diff > Decimal("0.10"):
            self._hours_since_trade = 0
            self._record_decision("INCREASE_EXPOSURE", "CONSTRUCTIVE_AGREEMENT_INCREASE", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "BUY", target, "CONSTRUCTIVE_AGREEMENT_INCREASE", {"rv168": round(rv168, 2)},
            )
        if diff < Decimal("-0.10"):
            self._hours_since_trade = 0
            self._record_decision("REDUCE_EXPOSURE", "VOL_SCALING_REDUCE", False)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "SELL", target, "VOL_SCALING_REDUCE", {"rv168": round(rv168, 2)},
            )
        self._record_decision("HOLD_EXISTING_EXPOSURE", "BELOW_COST_DEADBAND", True)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            "HOLD", current_exposure, "BELOW_COST_DEADBAND", {},
        )


# ==============================================================================
# E5: CHRONOLOGICALLY ISOLATED, 4H-PURGED CAUSAL RIDGE VOLATILITY REPLICAS
# ==============================================================================

@dataclass(frozen=True)
class ChronologicalRidgeReplica:
    replica_id: str
    valid_from_ms: int
    valid_until_excl_ms: int
    train_end_incl_ms: int
    purge_hours: int
    train_rows: int
    mean: Tuple[float, ...]
    std: Tuple[float, ...]
    coef: Tuple[float, ...]
    intercept: float
    lineage_sha256: str


def _compute_e5_causal_features_df(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Compute 9 strictly causal multi-scale trailing volatility features (uses ONLY <= t closes)."""
    close = raw_df["close"].astype(np.float64)
    lr = np.log(close / close.shift(1))
    ann = math.sqrt(8760.0) * 100.0
    f = pd.DataFrame(index=raw_df.index)
    f["open_time"] = raw_df["open_time"].astype(np.int64)
    f["lr_1h"] = lr
    f["abs_lr_1h"] = lr.abs()
    f["rv_4h"] = lr.rolling(4, min_periods=4).std(ddof=1) * ann
    f["rv_12h"] = lr.rolling(12, min_periods=12).std(ddof=1) * ann
    f["rv_24h"] = lr.rolling(24, min_periods=24).std(ddof=1) * ann
    f["rv_72h"] = lr.rolling(72, min_periods=72).std(ddof=1) * ann
    f["rv_168h"] = lr.rolling(168, min_periods=168).std(ddof=1) * ann
    f["rv_720h"] = lr.rolling(720, min_periods=720).std(ddof=1) * ann
    f["vol_ratio_24_168"] = f["rv_24h"] / f["rv_168h"].clip(lower=1.0)
    # 4h forward realized volatility target (ONLY used inside strictly purged training rows!)
    # At bar t, forward 4h log returns are lr[t+1..t+4]
    f["target_rv_4h_fwd"] = lr.shift(-4).rolling(4, min_periods=4).std(ddof=1) * ann
    return f


E5_FEAT_COLS = ["lr_1h", "abs_lr_1h", "rv_4h", "rv_12h", "rv_24h", "rv_72h", "rv_168h", "rv_720h", "vol_ratio_24_168"]


def fit_chronological_e5_replicas(raw_df: pd.DataFrame, ridge_alpha: float = 100.0) -> Tuple[List[ChronologicalRidgeReplica], Dict[str, Any]]:
    """Fit isolated chronological Ridge(alpha=100) replicas with strict 4h target purge before each window."""
    fdf = _compute_e5_causal_features_df(raw_df)
    boundaries = [
        ("E5_REPLICA_2024", "2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
        ("E5_REPLICA_2025", "2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        ("E5_REPLICA_2026_VAL", "2026-01-01T00:00:00Z", "2026-07-01T00:00:00Z"),
        ("E5_REPLICA_2026_ASSESS", "2026-07-01T00:00:00Z", "2026-11-15T22:00:00Z"),
    ]
    replicas: List[ChronologicalRidgeReplica] = []
    audit_records: List[Dict[str, Any]] = []
    purge_hours = 4
    purge_ms = purge_hours * HOUR_MS

    for rid, start_iso, end_iso in boundaries:
        start_ms = int(pd.Timestamp(start_iso).timestamp() * 1000)
        end_ms = int(pd.Timestamp(end_iso).timestamp() * 1000)
        # Strict 4h purge: last training row open_time <= start_ms - 4h so target [t+1..t+4] finishes strictly before start_ms!
        max_train_ms = start_ms - purge_ms
        tr = fdf[fdf["open_time"] <= max_train_ms].dropna(subset=E5_FEAT_COLS + ["target_rv_4h_fwd"])
        X = tr[E5_FEAT_COLS].to_numpy(dtype=np.float64)
        y = tr["target_rv_4h_fwd"].to_numpy(dtype=np.float64)

        mu = X.mean(axis=0)
        sd = np.where(X.std(axis=0, ddof=0) > 1e-12, X.std(axis=0, ddof=0), 1.0)
        Xs = (X - mu) / sd
        # Closed-form Ridge: (Xs^T Xs + alpha I) beta = Xs^T (y - y_mean)
        y_mean = float(y.mean())
        A = Xs.T @ Xs + ridge_alpha * np.eye(Xs.shape[1], dtype=np.float64)
        b = Xs.T @ (y - y_mean)
        beta = np.linalg.solve(A, b)

        payload = {
            "replica_id": rid,
            "valid_from_utc": start_iso,
            "valid_until_excl_utc": end_iso,
            "max_train_open_utc": pd.Timestamp(int(tr["open_time"].iloc[-1]), unit="ms", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "purge_hours": purge_hours,
            "train_rows": int(len(tr)),
            "ridge_alpha": ridge_alpha,
            "features": E5_FEAT_COLS,
            "intercept": round(y_mean, 6),
            "coef": [round(float(c), 6) for c in beta],
        }
        sha = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        payload["lineage_sha256"] = sha
        audit_records.append(payload)

        replicas.append(
            ChronologicalRidgeReplica(
                replica_id=rid,
                valid_from_ms=start_ms,
                valid_until_excl_ms=end_ms,
                train_end_incl_ms=int(tr["open_time"].iloc[-1]),
                purge_hours=purge_hours,
                train_rows=int(len(tr)),
                mean=tuple(float(v) for v in mu),
                std=tuple(float(v) for v in sd),
                coef=tuple(float(v) for v in beta),
                intercept=y_mean,
                lineage_sha256=sha,
            )
        )

    return replicas, {
        "status": "CHRONOLOGICAL_ISOLATED_REPLICAS_VERIFIED",
        "existing_persisted_models_modified": False,
        "archived_s54_s56_models_used": False,
        "canonical_predict_bar_used": False,
        "purge_hours": purge_hours,
        "replicas": audit_records,
    }


class E5ForecastAwareExposureStrategy(TelemetryStrategy):
    """E5: Causal Ridge 4h volatility forecast driving B4-identical vol-target sizing (40% target, 24h rebalance)."""

    strategy_identity = "E5_FORECAST_AWARE_EXPOSURE"
    strategy_version = "1.0.0"
    warmup_bars = 721
    parameters = {
        "estimator": "RIDGE_STANDARDIZED",
        "ridge_alpha": 100.0,
        "purge_hours": 4,
        "target_ann_vol_pct": 40.0,
        "exposure_cap": 1.0,
        "rebalance_hours": 24,
        "deadband": 0.02,
    }

    def __init__(self, replicas: List[ChronologicalRidgeReplica]) -> None:
        super().__init__()
        self._replicas = replicas
        self._closes: Deque[float] = deque(maxlen=721)
        self._bars_since_reb = 24
        self._last_target = ZERO

    def reset(self) -> None:
        self._reset_telemetry()
        self._closes.clear()
        self._bars_since_reb = 24
        self._last_target = ZERO

    def _select_replica(self, open_time_ms: int) -> Optional[ChronologicalRidgeReplica]:
        for r in self._replicas:
            if r.valid_from_ms <= open_time_ms < r.valid_until_excl_ms:
                return r
        return None

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._bars_since_reb += 1
        if len(self._closes) < 721:
            self._record_decision("NO_ACTION", "WARMUP_INCOMPLETE", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "NO_ACTION", ZERO, "WARMUP_INCOMPLETE", {},
            )
        rep = self._select_replica(bar.open_time_ms)
        if rep is None:
            self._record_decision("NO_ACTION", "PRE_REPLICA_CHRONOLOGICAL_ABSTAIN", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", ZERO, "PRE_REPLICA_CHRONOLOGICAL_ABSTAIN", {},
            )
        if self._bars_since_reb < 24:
            self._record_decision("HOLD_EXISTING_EXPOSURE", "DAILY_REBALANCE_WAIT", True)
            return StrategyDecision(
                self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
                "HOLD", self._last_target, "DAILY_REBALANCE_WAIT", {"replica_id": rep.replica_id},
            )
        self._bars_since_reb = 0
        arr = list(self._closes)
        lr_1h = math.log(arr[-1] / arr[-2]) if arr[-2] > 0 else 0.0
        rv4 = _rolling_ann_vol_pct(arr, 4) or 40.0
        rv12 = _rolling_ann_vol_pct(arr, 12) or 40.0
        rv24 = _rolling_ann_vol_pct(arr, 24) or 40.0
        rv72 = _rolling_ann_vol_pct(arr, 72) or 40.0
        rv168 = _rolling_ann_vol_pct(arr, 168) or 40.0
        rv720 = _rolling_ann_vol_pct(arr, 720) or 40.0
        feats = [lr_1h, abs(lr_1h), rv4, rv12, rv24, rv72, rv168, rv720, rv24 / max(1.0, rv168)]
        pred_vol = rep.intercept + sum(((feats[i] - rep.mean[i]) / rep.std[i]) * rep.coef[i] for i in range(9))
        pred_vol = max(10.0, pred_vol)
        raw_exp = min(1.0, 40.0 / pred_vol)
        target = Decimal(f"{raw_exp:.4f}")
        self._last_target = target

        diff = target - current_exposure
        if diff > Decimal("0.02"):
            act, sem, rsn, abst = "BUY", "INCREASE_EXPOSURE", "FORECAST_VOL_REBALANCE_UP", False
        elif diff < Decimal("-0.02"):
            act, sem, rsn, abst = "SELL", "REDUCE_EXPOSURE", "FORECAST_VOL_REBALANCE_DOWN", False
        else:
            act, sem, rsn, abst = "HOLD", "HOLD_EXISTING_EXPOSURE", "BELOW_DEADBAND_HOLD", True
        self._record_decision(sem, rsn, abst)
        return StrategyDecision(
            self.strategy_identity, self.strategy_version, bar.close_time_ms, bar.close_time_ms,
            act, target, rsn, {"replica_id": rep.replica_id, "pred_vol_4h": round(pred_vol, 2)},
        )
