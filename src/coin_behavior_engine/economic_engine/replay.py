"""Causal Event-Driven Historical Market Replay & Walk-Forward Fold Infrastructure."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional

import pandas as pd

from coin_behavior_engine.economic_engine.accounting import VirtualPortfolioLedger, ZERO
from coin_behavior_engine.economic_engine.contracts import (
    ClosedBar,
    SimulationConfig,
    StrategyDecision,
    enforce_simulation_only,
    utc_ms_to_iso_and_ist,
)
from coin_behavior_engine.economic_engine.metrics import compute_economic_metrics
from coin_behavior_engine.economic_engine.strategies import CausalStrategy


def df_to_closed_bars(df: pd.DataFrame) -> List[ClosedBar]:
    """Convert canonical 1h OHLCV DataFrame into immutable ClosedBar list (strictly chronological)."""
    bars: List[ClosedBar] = []
    # Vectorized numpy extraction for fast conversion (~42k bars in <0.25s)
    ot = df["open_time"].to_numpy()
    ct = df["close_time"].to_numpy() if "close_time" in df.columns else (ot + 3599999)
    op = df["open"].to_numpy()
    hi = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    cl = df["close"].to_numpy()
    vo = df["volume"].to_numpy()
    for i in range(len(ot)):
        bars.append(
            ClosedBar(
                open_time_ms=int(ot[i]),
                close_time_ms=int(ct[i]),
                open=Decimal(f"{float(op[i]):.8f}"),
                high=Decimal(f"{float(hi[i]):.8f}"),
                low=Decimal(f"{float(lo[i]):.8f}"),
                close=Decimal(f"{float(cl[i]):.8f}"),
                volume=Decimal(f"{float(vo[i]):.8f}"),
            )
        )
    return bars


@dataclass
class _PendingOrder:
    decision: StrategyDecision
    countdown: int


def run_historical_replay(
    *,
    bars: List[ClosedBar],
    strategy: CausalStrategy,
    config: SimulationConfig,
    eval_start_ms: int,
    eval_end_excl_ms: int,
    benchmark_net_return: Optional[float] = None,
) -> Dict[str, Any]:
    """Run strictly causal chronological replay on closed 1h bars.

    Guarantees:
      - Fail-closed simulation-only enforcement.
      - Decision on closed bar t uses ONLY bars <= t.
      - Execution occurs at bar t+1 open (delay_bars=0) or t+1+delay_bars open.
      - Missing candle gaps strictly cancel pending orders (no synthetic fill).
      - Warmup bars (< eval_start_ms) warm up indicator state for strategies with
        warmup_bars > 1 without placing any orders.
    """
    enforce_simulation_only(config.is_simulated, config.allow_real_order)
    strategy.reset()
    ledger = VirtualPortfolioLedger(
        simulation_id=config.simulation_id,
        initial_capital_usdt=config.initial_capital_usdt,
        asset=config.asset,
    )

    # Split warmup vs evaluation bars strictly by timestamp
    eval_indices = [i for i, b in enumerate(bars) if eval_start_ms <= b.open_time_ms < eval_end_excl_ms]
    if not eval_indices:
        raise ValueError(f"No bars found in [{eval_start_ms}, {eval_end_excl_ms})")

    first_eval_idx = eval_indices[0]
    if strategy.warmup_bars > 1 and first_eval_idx > 0:
        warmup_start = max(0, first_eval_idx - strategy.warmup_bars)
        for idx in range(warmup_start, first_eval_idx):
            strategy.on_bar(bars[idx], ZERO)

    pending: Optional[_PendingOrder] = None
    prev_open_ms: Optional[int] = bars[first_eval_idx - 1].open_time_ms if first_eval_idx > 0 else None
    cancelled_gap_orders: List[Dict[str, Any]] = []
    eq_rows: List[Dict[str, Any]] = []
    bar_interval_ms = config.execution.bar_interval_ms

    for idx in eval_indices:
        bar = bars[idx]

        # 1. Process pending order from earlier closed bar at THIS bar's open
        if pending is not None:
            gap_detected = prev_open_ms is not None and (bar.open_time_ms - prev_open_ms) != bar_interval_ms
            if gap_detected:
                sig_utc, _ = utc_ms_to_iso_and_ist(pending.decision.decision_timestamp_ms)
                bar_utc, _ = utc_ms_to_iso_and_ist(bar.open_time_ms)
                cancelled_gap_orders.append({
                    "signal_timestamp_utc": sig_utc,
                    "detected_at_bar_open_utc": bar_utc,
                    "gap_ms": bar.open_time_ms - prev_open_ms,
                    "expected_interval_ms": bar_interval_ms,
                    "action": pending.decision.action,
                    "target_exposure": str(pending.decision.target_exposure),
                    "status": "CANCELLED_MISSING_CANDLE_GAP",
                })
                pending = None
            elif pending.countdown > 0:
                pending.countdown -= 1
            else:
                dec = pending.decision
                ledger.execute_target_exposure(
                    strategy_identity=dec.strategy_identity,
                    strategy_version=dec.strategy_version,
                    target_exposure=dec.target_exposure,
                    decision_reason=dec.decision_reason,
                    signal_ts_ms=dec.decision_timestamp_ms,
                    data_avail_ts_ms=dec.data_availability_timestamp_ms,
                    exec_ts_ms=bar.open_time_ms,
                    ref_price=bar.open,
                    cost=config.cost,
                    risk=config.risk,
                )
                pending = None

        # 2. Mark portfolio at bar close
        ts_utc, ts_ist = utc_ms_to_iso_and_ist(bar.open_time_ms)
        m_eq = ledger.marked_equity(bar.close)
        cur_exp = ledger.current_exposure(bar.close)
        eq_rows.append({
            "open_time_ms": bar.open_time_ms,
            "timestamp_utc": ts_utc,
            "timestamp_istanbul": ts_ist,
            "close": float(bar.close),
            "cash_usdt": float(ledger.cash_usdt),
            "btc_qty": float(ledger.btc_qty),
            "marked_equity": float(m_eq),
            "exposure": float(cur_exp),
        })

        # 3. Query strategy on closed bar t (decision can only execute at >= t+1 open)
        decision = strategy.on_bar(bar, cur_exp)
        if decision.action in ("BUY", "SELL"):
            pending = _PendingOrder(decision=decision, countdown=config.execution.delay_bars)

        prev_open_ms = bar.open_time_ms

    eq_df = pd.DataFrame(eq_rows)
    metrics = compute_economic_metrics(
        ledger=ledger,
        equity_curve=eq_df,
        cost=config.cost,
        benchmark_net_return=benchmark_net_return,
    )
    metrics["cancelled_gap_orders_count"] = len(cancelled_gap_orders)
    metrics["execution_delay_bars"] = config.execution.delay_bars
    metrics["cost_scenario"] = config.cost.scenario_name
    metrics["strategy_identity"] = strategy.strategy_identity
    metrics["strategy_version"] = strategy.strategy_version
    metrics["simulation_id"] = config.simulation_id

    return {
        "simulation_id": config.simulation_id,
        "ledger": ledger,
        "equity_curve": eq_df,
        "metrics": metrics,
        "cancelled_gap_orders": cancelled_gap_orders,
    }


def _utc_ms(iso_str: str) -> int:
    return int(pd.Timestamp(iso_str).timestamp() * 1000)


def build_chronological_folds() -> Dict[str, Dict[str, Any]]:
    """Predeclared chronological partitions & walk-forward folds (strictly <= 2026-11-15T22:00Z)."""
    return {
        "DEVELOPMENT": {
            "role": "Historical development partition",
            "start_utc": "2022-01-01T00:00:00Z",
            "end_excl_utc": "2026-01-01T00:00:00Z",
            "start_ms": _utc_ms("2022-01-01T00:00:00Z"),
            "end_excl_ms": _utc_ms("2026-01-01T00:00:00Z"),
        },
        "VALIDATION": {
            "role": "Historical validation partition",
            "start_utc": "2026-01-01T00:00:00Z",
            "end_excl_utc": "2026-07-01T00:00:00Z",
            "start_ms": _utc_ms("2026-01-01T00:00:00Z"),
            "end_excl_ms": _utc_ms("2026-07-01T00:00:00Z"),
        },
        "ASSESSMENT": {
            "role": "Final historical assessment partition (pre-cutoff)",
            "start_utc": "2026-07-01T00:00:00Z",
            "end_excl_utc": "2026-11-15T22:00:00Z",
            "start_ms": _utc_ms("2026-07-01T00:00:00Z"),
            "end_excl_ms": _utc_ms("2026-11-15T22:00:00Z"),
        },
        "CONTINUOUS_FULL_HISTORY": {
            "role": "Full immutable historical baseline (2022-01-01 to 2026-11-15T21:00Z)",
            "start_utc": "2022-01-01T00:00:00Z",
            "end_excl_utc": "2026-11-15T22:00:00Z",
            "start_ms": _utc_ms("2022-01-01T00:00:00Z"),
            "end_excl_ms": _utc_ms("2026-11-15T22:00:00Z"),
        },
        "WALK_FORWARD_FOLDS": {
            "expanding_and_rolling_definitions": [
                {"fold_id": "WF_FOLD_1_2024", "type": "EXPANDING_TEST", "start_utc": "2024-01-01T00:00:00Z", "end_excl_utc": "2025-01-01T00:00:00Z"},
                {"fold_id": "WF_FOLD_2_2025", "type": "EXPANDING_TEST", "start_utc": "2025-01-01T00:00:00Z", "end_excl_utc": "2026-01-01T00:00:00Z"},
                {"fold_id": "WF_FOLD_3_2026H1", "type": "VALIDATION_TEST", "start_utc": "2026-01-01T00:00:00Z", "end_excl_utc": "2026-07-01T00:00:00Z"},
                {"fold_id": "WF_FOLD_4_ASSESS", "type": "FINAL_ASSESSMENT", "start_utc": "2026-07-01T00:00:00Z", "end_excl_utc": "2026-11-15T22:00:00Z"},
            ],
            "recalibration_allowed": False,
            "model_training_in_sprint58": False,
        },
    }
