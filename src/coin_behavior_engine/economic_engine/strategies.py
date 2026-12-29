"""Causal Benchmark Strategy Interface & Fixed Research Baselines (Zero Future Data Access)."""

from __future__ import annotations

from collections import deque
from decimal import Decimal
import math
from typing import Any, Deque, Dict, Optional

from coin_behavior_engine.economic_engine.contracts import ClosedBar, StrategyDecision

ZERO = Decimal("0")
ONE = Decimal("1")


class CausalStrategy:
    """Base causal strategy interface: receives ONE closed bar at a time (zero future access)."""

    strategy_identity: str = "BASE"
    strategy_version: str = "1.0.0"
    warmup_bars: int = 1
    parameters: Dict[str, Any] = {}

    def reset(self) -> None:
        raise NotImplementedError

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        raise NotImplementedError

    def metadata(self) -> Dict[str, Any]:
        return {
            "strategy_identity": self.strategy_identity,
            "strategy_version": self.strategy_version,
            "strategy_parameters": dict(self.parameters),
            "warmup_requirements_bars": self.warmup_bars,
            "decision_frequency": "1h_closed_bar",
            "allowed_position_types": ["LONG_ONLY", "CASH_ONLY"],
        }


class B0CashStrategy(CausalStrategy):
    strategy_identity = "B0_CASH"
    strategy_version = "1.0.0"
    warmup_bars = 1
    parameters = {"interest_rate": 0.0, "stablecoin_disclaimer": "USDT is a stablecoin, not risk-free cash."}

    def reset(self) -> None:
        pass

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        return StrategyDecision(
            strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
            decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
            action="HOLD", target_exposure=ZERO, decision_reason="CASH_BENCHMARK_0_EXPOSURE", strategy_state={},
        )


class B1BuyAndHoldStrategy(CausalStrategy):
    strategy_identity = "B1_BUY_AND_HOLD"
    strategy_version = "1.0.0"
    warmup_bars = 1
    parameters = {"target_exposure": 1.0}

    def __init__(self) -> None:
        self._entered = False

    def reset(self) -> None:
        self._entered = False

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        if not self._entered and current_exposure < Decimal("0.98"):
            self._entered = True
            return StrategyDecision(
                strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
                decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
                action="BUY", target_exposure=ONE, decision_reason="INITIAL_BUY_AND_HOLD_ENTRY", strategy_state={"entered": True},
            )
        return StrategyDecision(
            strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
            decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
            action="HOLD", target_exposure=ONE, decision_reason="BUY_AND_HOLD_MAINTAIN", strategy_state={"entered": True},
        )


class B2SmaTrendStrategy(CausalStrategy):
    """Fixed causal SMA_24 > SMA_168 -> long, else cash (unoptimized)."""

    strategy_identity = "B2_SMA_TREND"
    strategy_version = "1.0.0"
    warmup_bars = 168
    parameters = {"fast_window_hours": 24, "slow_window_hours": 168}

    def __init__(self) -> None:
        self._closes: Deque[float] = deque(maxlen=168)

    def reset(self) -> None:
        self._closes.clear()

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        if len(self._closes) < 168:
            return StrategyDecision(
                strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
                decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
                action="NO_ACTION", target_exposure=ZERO, decision_reason="WARMUP_INCOMPLETE",
                strategy_state={"bars_seen": len(self._closes)},
            )
        arr = list(self._closes)
        sma24 = sum(arr[-24:]) / 24.0
        sma168 = sum(arr) / 168.0
        want_long = sma24 > sma168
        target = ONE if want_long else ZERO
        if want_long and current_exposure < Decimal("0.5"):
            act, rsn = "BUY", "SMA_24_ABOVE_SMA_168"
        elif (not want_long) and current_exposure > Decimal("0.01"):
            act, rsn = "SELL", "SMA_24_BELOW_OR_EQ_SMA_168"
        else:
            act, rsn = "HOLD", "SMA_REGIME_UNCHANGED"
        return StrategyDecision(
            strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
            decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
            action=act, target_exposure=target, decision_reason=rsn,
            strategy_state={"sma24": round(sma24, 2), "sma168": round(sma168, 2)},
        )


class B3MomentumStrategy(CausalStrategy):
    """Fixed causal 168h price momentum > 0 -> long, else cash (unoptimized)."""

    strategy_identity = "B3_MOMENTUM"
    strategy_version = "1.0.0"
    warmup_bars = 169
    parameters = {"lookback_hours": 168}

    def __init__(self) -> None:
        self._closes: Deque[float] = deque(maxlen=169)

    def reset(self) -> None:
        self._closes.clear()

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        if len(self._closes) < 169:
            return StrategyDecision(
                strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
                decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
                action="NO_ACTION", target_exposure=ZERO, decision_reason="WARMUP_INCOMPLETE",
                strategy_state={"bars_seen": len(self._closes)},
            )
        mom = (self._closes[-1] / self._closes[0]) - 1.0
        want_long = mom > 0.0
        target = ONE if want_long else ZERO
        if want_long and current_exposure < Decimal("0.5"):
            act, rsn = "BUY", "MOMENTUM_168H_POSITIVE"
        elif (not want_long) and current_exposure > Decimal("0.01"):
            act, rsn = "SELL", "MOMENTUM_168H_NON_POSITIVE"
        else:
            act, rsn = "HOLD", "MOMENTUM_STATE_UNCHANGED"
        return StrategyDecision(
            strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
            decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
            action=act, target_exposure=target, decision_reason=rsn,
            strategy_state={"mom_168h": round(mom, 6)},
        )


class B4VolatilityControlStrategy(CausalStrategy):
    """Fixed causal volatility-targeting baseline (40% ann vol target, cap 1.0, daily rebalance, zero leverage)."""

    strategy_identity = "B4_VOLATILITY_CONTROL"
    strategy_version = "1.0.0"
    warmup_bars = 169
    parameters = {"vol_window_hours": 168, "target_ann_vol_pct": 40.0, "exposure_cap": 1.0, "rebalance_hours": 24}

    def __init__(self) -> None:
        self._closes: Deque[float] = deque(maxlen=169)
        self._bars_since_reb = 24
        self._last_target = ZERO

    def reset(self) -> None:
        self._closes.clear()
        self._bars_since_reb = 24
        self._last_target = ZERO

    def on_bar(self, bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision:
        self._closes.append(float(bar.close))
        self._bars_since_reb += 1
        if len(self._closes) < 169:
            return StrategyDecision(
                strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
                decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
                action="NO_ACTION", target_exposure=ZERO, decision_reason="WARMUP_INCOMPLETE",
                strategy_state={"bars_seen": len(self._closes)},
            )
        if self._bars_since_reb < 24:
            return StrategyDecision(
                strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
                decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
                action="HOLD", target_exposure=self._last_target, decision_reason="DAILY_REBALANCE_HOLD",
                strategy_state={"target": str(self._last_target)},
            )
        self._bars_since_reb = 0
        arr = list(self._closes)
        rets = [math.log(arr[i] / arr[i - 1]) for i in range(1, len(arr)) if arr[i - 1] > 0 and arr[i] > 0]
        mean_r = sum(rets) / len(rets)
        var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
        ann_vol_pct = math.sqrt(var_r * 8760.0) * 100.0
        raw_exp = min(1.0, 40.0 / max(10.0, ann_vol_pct))
        target = Decimal(f"{raw_exp:.4f}")
        self._last_target = target
        act = "BUY" if target > current_exposure + Decimal("0.02") else ("SELL" if target < current_exposure - Decimal("0.02") else "HOLD")
        return StrategyDecision(
            strategy_identity=self.strategy_identity, strategy_version=self.strategy_version,
            decision_timestamp_ms=bar.close_time_ms, data_availability_timestamp_ms=bar.close_time_ms,
            action=act, target_exposure=target, decision_reason="VOL_TARGET_DAILY_REBALANCE",
            strategy_state={"rv_168h_ann_pct": round(ann_vol_pct, 4), "target_exposure": str(target)},
        )


def create_benchmark_strategies() -> Dict[str, CausalStrategy]:
    return {
        "B0_CASH": B0CashStrategy(),
        "B1_BUY_AND_HOLD": B1BuyAndHoldStrategy(),
        "B2_SMA_TREND": B2SmaTrendStrategy(),
        "B3_MOMENTUM": B3MomentumStrategy(),
        "B4_VOLATILITY_CONTROL": B4VolatilityControlStrategy(),
    }
