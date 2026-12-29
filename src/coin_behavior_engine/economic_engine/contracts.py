"""CBE Economic Engine Contracts & Fail-Closed Simulation Safety Guards."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

ENGINE_IDENTITY = "CBE-ECONOMIC-ENGINE-0.1.0-RESEARCH"
ENGINE_VERSION = "0.1.0"
REAL_TRADING_ENABLED = False
SIMULATION_ONLY = True
LIVE_MODEL_INFERENCE_ENABLED = False
PRODUCTION_APPROVED = False
MODEL_BASED_TRADING_STRATEGY = "NOT_IMPLEMENTED"

ZONE_IST = ZoneInfo("Europe/Istanbul")
QTY_QUANT = Decimal("0.00000001")
PRICE_QUANT = Decimal("0.01")
USDT_QUANT = Decimal("0.00000001")
BPS_DIVISOR = Decimal("10000")


class RealExecutionProhibitedError(PermissionError):
    """Raised fail-closed whenever any caller attempts real-money execution."""


def enforce_simulation_only(is_simulated: bool = True, allow_real_order: bool = False) -> None:
    if (not is_simulated) or allow_real_order or REAL_TRADING_ENABLED or (not SIMULATION_ONLY):
        raise RealExecutionProhibitedError("REAL_TRADING_PERMANENTLY_PROHIBITED_SIMULATION_ONLY")


def quant_qty(val: Decimal) -> Decimal:
    return val.quantize(QTY_QUANT, rounding=ROUND_DOWN)


def quant_usdt(val: Decimal) -> Decimal:
    return val.quantize(USDT_QUANT, rounding=ROUND_HALF_UP)


def quant_price(val: Decimal) -> Decimal:
    return val.quantize(PRICE_QUANT, rounding=ROUND_HALF_UP)


def utc_ms_to_iso_and_ist(ms: int) -> tuple[str, str]:
    dt_utc = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    return (
        dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        dt_utc.astimezone(ZONE_IST).strftime("%d.%m.%Y %H:%M:%S TSİ"),
    )


@dataclass(frozen=True)
class CostConfig:
    scenario_name: str
    commission_bps: Decimal
    slippage_bps: Decimal
    min_notional_usdt: Decimal = Decimal("10.00")

    @property
    def commission_rate(self) -> Decimal:
        return self.commission_bps / BPS_DIVISOR

    @property
    def slippage_rate(self) -> Decimal:
        return self.slippage_bps / BPS_DIVISOR


COST_SCENARIOS: Dict[str, CostConfig] = {
    "SCENARIO_ZERO_COST": CostConfig("SCENARIO_ZERO_COST", Decimal("0"), Decimal("0")),
    "SCENARIO_LOW_COST": CostConfig("SCENARIO_LOW_COST", Decimal("5"), Decimal("2")),
    "SCENARIO_BASE_COST": CostConfig("SCENARIO_BASE_COST", Decimal("10"), Decimal("5")),
    "SCENARIO_STRESS_COST": CostConfig("SCENARIO_STRESS_COST", Decimal("20"), Decimal("20")),
}


@dataclass(frozen=True)
class ExecutionConfig:
    delay_bars: int = 0  # 0 = next-open (t+1 open); 1 = additional 1-bar delay (t+2 open)
    missing_candle_policy: str = "CANCEL_PENDING_ORDER_ON_GAP"
    bar_interval_ms: int = 3600 * 1000


@dataclass(frozen=True)
class RiskConfig:
    max_btc_exposure: Decimal = Decimal("1.0")
    min_cash_reserve_ratio: Decimal = Decimal("0.0")
    max_order_notional_usdt: Optional[Decimal] = None
    rebalance_deadband: Decimal = Decimal("0.02")  # Avoid tiny dust rebalances


@dataclass(frozen=True)
class SimulationConfig:
    simulation_id: str
    initial_capital_usdt: Decimal = Decimal("10000.00")
    asset: str = "BTC"
    quote_currency: str = "USDT"
    market_type: str = "BTCUSDT_SPOT"
    cost: CostConfig = field(default_factory=lambda: COST_SCENARIOS["SCENARIO_BASE_COST"])
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    is_simulated: bool = True
    allow_real_order: bool = False


@dataclass(frozen=True)
class ClosedBar:
    open_time_ms: int
    close_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class StrategyDecision:
    strategy_identity: str
    strategy_version: str
    decision_timestamp_ms: int
    data_availability_timestamp_ms: int
    action: str  # BUY, SELL, HOLD, NO_ACTION
    target_exposure: Decimal  # in [0.0, 1.0]
    decision_reason: str
    strategy_state: Dict[str, Any]
