"""CBE Economic Engine Foundation (CBE-ECONOMIC-ENGINE-0.1.0-RESEARCH — SIMULATION ONLY)."""

from coin_behavior_engine.economic_engine.accounting import VirtualPortfolioLedger
from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    ClosedBar,
    CostConfig,
    ENGINE_IDENTITY,
    ENGINE_VERSION,
    ExecutionConfig,
    LIVE_MODEL_INFERENCE_ENABLED,
    MODEL_BASED_TRADING_STRATEGY,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    RealExecutionProhibitedError,
    RiskConfig,
    SIMULATION_ONLY,
    SimulationConfig,
    StrategyDecision,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.metrics import compute_economic_metrics
from coin_behavior_engine.economic_engine.replay import (
    build_chronological_folds,
    df_to_closed_bars,
    run_historical_replay,
)
from coin_behavior_engine.economic_engine.strategies import (
    B0CashStrategy,
    B1BuyAndHoldStrategy,
    B2SmaTrendStrategy,
    B3MomentumStrategy,
    B4VolatilityControlStrategy,
    CausalStrategy,
    create_benchmark_strategies,
)

__all__ = [
    "ENGINE_IDENTITY",
    "ENGINE_VERSION",
    "REAL_TRADING_ENABLED",
    "SIMULATION_ONLY",
    "LIVE_MODEL_INFERENCE_ENABLED",
    "PRODUCTION_APPROVED",
    "MODEL_BASED_TRADING_STRATEGY",
    "RealExecutionProhibitedError",
    "enforce_simulation_only",
    "CostConfig",
    "COST_SCENARIOS",
    "ExecutionConfig",
    "RiskConfig",
    "SimulationConfig",
    "ClosedBar",
    "StrategyDecision",
    "VirtualPortfolioLedger",
    "CausalStrategy",
    "B0CashStrategy",
    "B1BuyAndHoldStrategy",
    "B2SmaTrendStrategy",
    "B3MomentumStrategy",
    "B4VolatilityControlStrategy",
    "create_benchmark_strategies",
    "compute_economic_metrics",
    "df_to_closed_bars",
    "run_historical_replay",
    "build_chronological_folds",
]
