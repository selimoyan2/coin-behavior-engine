"""Verified Economic & Risk Performance Metrics (365-day Crypto Calendar, rf=0, Explicit Nulls)."""

from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from coin_behavior_engine.economic_engine.accounting import VirtualPortfolioLedger
from coin_behavior_engine.economic_engine.contracts import CostConfig


def compute_economic_metrics(
    *,
    ledger: VirtualPortfolioLedger,
    equity_curve: pd.DataFrame,
    cost: CostConfig,
    benchmark_net_return: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute all 30+ verified economic & risk metrics with explicit null reasons for undefined metrics."""
    init_cap = float(ledger.initial_capital)
    if len(equity_curve) == 0:
        return {"error": "EMPTY_EQUITY_CURVE"}

    last_price = Decimal(str(equity_curve["close"].iloc[-1]))
    final_marked = float(ledger.marked_equity(last_price))
    final_liq = float(ledger.liquidation_equivalent_equity(last_price, cost))
    net_ret = (final_marked / init_cap) - 1.0
    total_comm = float(ledger.total_commission_usdt)
    total_slip = float(ledger.total_slippage_impact_usdt)
    total_cost = total_comm + total_slip
    gross_ret = ((final_marked + total_cost) / init_cap) - 1.0

    # Drawdown & High-Water Mark
    eq_vals = equity_curve["marked_equity"].to_numpy(dtype=np.float64)
    ts_vals = equity_curve["timestamp_utc"].tolist()
    running_peak = np.maximum.accumulate(eq_vals)
    dd = (eq_vals / running_peak) - 1.0
    trough_idx = int(np.argmin(dd))
    max_dd = float(dd[trough_idx])
    peak_idx = int(np.argmax(eq_vals[: trough_idx + 1])) if trough_idx > 0 else 0
    peak_ts = ts_vals[peak_idx]
    trough_ts = ts_vals[trough_idx]

    rec_idx = None
    for j in range(trough_idx + 1, len(eq_vals)):
        if eq_vals[j] >= eq_vals[peak_idx]:
            rec_idx = j
            break
    recovery_ts = ts_vals[rec_idx] if rec_idx is not None else None
    dd_duration_hours = (
        int(round((pd.Timestamp(recovery_ts) - pd.Timestamp(peak_ts)).total_seconds() / 3600.0))
        if recovery_ts is not None
        else int(round((pd.Timestamp(ts_vals[-1]) - pd.Timestamp(peak_ts)).total_seconds() / 3600.0))
    )
    time_below_peak_pct = float(np.mean(dd < 0.0))

    # Daily equity returns (365-day crypto calendar, rf=0)
    ec = equity_curve.copy()
    ec["dt"] = pd.to_datetime(ec["timestamp_utc"], utc=True)
    daily_eq = ec.set_index("dt")["marked_equity"].resample("1D").last().dropna()
    daily_rets = daily_eq.pct_change().dropna().to_numpy(dtype=np.float64)

    elapsed_days = max(1.0 / 24.0, (ec["dt"].iloc[-1] - ec["dt"].iloc[0]).total_seconds() / 86400.0)
    ann_ret = ((final_marked / init_cap) ** (365.0 / elapsed_days) - 1.0) if (final_marked > 0 and elapsed_days >= 1.0) else None
    worst_daily_ret = float(np.min(daily_rets)) if len(daily_rets) > 0 else None

    undefined_reasons: Dict[str, str] = {}
    if len(daily_rets) < 2:
        ann_vol = None
        sharpe = None
        sortino = None
        undefined_reasons["annualized_volatility"] = "INSUFFICIENT_DAILY_OBSERVATIONS"
        undefined_reasons["sharpe_ratio"] = "INSUFFICIENT_DAILY_OBSERVATIONS"
        undefined_reasons["sortino_ratio"] = "INSUFFICIENT_DAILY_OBSERVATIONS"
    else:
        std_d = float(np.std(daily_rets, ddof=1))
        mean_d = float(np.mean(daily_rets))
        ann_vol = std_d * math.sqrt(365.0)
        if std_d <= 1e-12:
            sharpe = None
            undefined_reasons["sharpe_ratio"] = "ZERO_RETURN_VARIANCE"
        else:
            sharpe = (mean_d / std_d) * math.sqrt(365.0)
        down = daily_rets[daily_rets < 0.0]
        if len(down) < 2 or float(np.std(down, ddof=1)) <= 1e-12:
            sortino = None
            undefined_reasons["sortino_ratio"] = "INSUFFICIENT_DOWNSIDE_VARIANCE"
        else:
            sortino = (mean_d / float(np.std(down, ddof=1))) * math.sqrt(365.0)

    if ann_ret is None or abs(max_dd) <= 1e-12:
        calmar = None
        undefined_reasons["calmar_ratio"] = "ZERO_DRAWDOWN_OR_SHORT_WINDOW"
    else:
        calmar = ann_ret / abs(max_dd)

    # Closed position statistics
    closed = ledger.closed_positions
    n_closed = len(closed)
    net_pnls = [float(Decimal(c["net_pnl"])) for c in closed]
    wins = [x for x in net_pnls if x > 0.0]
    losses = [x for x in net_pnls if x < 0.0]
    if n_closed == 0:
        win_rate = None
        avg_win = None
        avg_loss = None
        expectancy = None
        profit_factor = None
        avg_hold_h = None
        worst_ep = None
        undefined_reasons["closed_position_win_rate"] = "NO_CLOSED_POSITIONS"
        undefined_reasons["profit_factor"] = "NO_CLOSED_POSITIONS"
    else:
        win_rate = len(wins) / n_closed
        avg_win = float(np.mean(wins)) if wins else None
        avg_loss = float(np.mean(losses)) if losses else None
        expectancy = float(np.mean(net_pnls))
        avg_hold_h = float(np.mean([c["holding_duration_hours"] for c in closed]))
        worst_ep = float(np.min(net_pnls))
        sum_loss = abs(sum(losses))
        if sum_loss <= 1e-12:
            profit_factor = None
            undefined_reasons["profit_factor"] = "NO_LOSING_POSITIONS"
        else:
            profit_factor = sum(wins) / sum_loss

    filled_orders = [o for o in ledger.orders if o["order_status"] == "FILLED"]
    total_traded = float(ledger.gross_buy_notional_usdt + ledger.gross_sell_notional_usdt)
    mean_eq = float(np.mean(eq_vals))
    turnover = total_traded / mean_eq if mean_eq > 0 else 0.0
    time_in_mkt = float(np.mean(equity_curve["exposure"].to_numpy(dtype=np.float64) > 0.01))

    return {
        "INITIAL_CAPITAL": round(init_cap, 2),
        "FINAL_MARKED_EQUITY": round(final_marked, 2),
        "FINAL_LIQUIDATION_EQUIVALENT_EQUITY": round(final_liq, 2),
        "TOTAL_RETURN": round(net_ret, 6),
        "NET_RETURN": round(net_ret, 6),
        "GROSS_RETURN": round(gross_ret, 6),
        "REALIZED_PNL": round(float(ledger.realized_pnl_usdt), 2),
        "UNREALIZED_PNL": round(float(ledger.unrealized_pnl(last_price)), 2),
        "TOTAL_COMMISSION": round(total_comm, 2),
        "TOTAL_SLIPPAGE_IMPACT": round(total_slip, 2),
        "TOTAL_EXECUTION_COST": round(total_cost, 2),
        "MAXIMUM_DRAWDOWN": round(max_dd, 6),
        "DRAWDOWN_PEAK_UTC": peak_ts,
        "DRAWDOWN_TROUGH_UTC": trough_ts,
        "DRAWDOWN_RECOVERY_UTC": recovery_ts,
        "DRAWDOWN_DURATION_HOURS": dd_duration_hours,
        "TIME_BELOW_PEAK_PCT": round(time_below_peak_pct, 6),
        "WORST_DAILY_RETURN": round(worst_daily_ret, 6) if worst_daily_ret is not None else None,
        "WORST_CLOSED_POSITION_PNL": round(worst_ep, 2) if worst_ep is not None else None,
        "ANNUALIZED_RETURN": round(ann_ret, 6) if ann_ret is not None else None,
        "ANNUALIZED_VOLATILITY": round(ann_vol, 6) if ann_vol is not None else None,
        "SHARPE_RATIO": round(sharpe, 4) if sharpe is not None else None,
        "SORTINO_RATIO": round(sortino, 4) if sortino is not None else None,
        "CALMAR_RATIO": round(calmar, 4) if calmar is not None else None,
        "PROFIT_FACTOR": round(profit_factor, 4) if profit_factor is not None else None,
        "CLOSED_POSITION_WIN_RATE": round(win_rate, 4) if win_rate is not None else None,
        "AVERAGE_WIN": round(avg_win, 2) if avg_win is not None else None,
        "AVERAGE_LOSS": round(avg_loss, 2) if avg_loss is not None else None,
        "EXPECTANCY_PER_CLOSED_POSITION": round(expectancy, 2) if expectancy is not None else None,
        "ORDER_COUNT": len(ledger.orders),
        "FILL_COUNT": len(filled_orders),
        "CLOSED_POSITION_COUNT": n_closed,
        "PORTFOLIO_TURNOVER": round(turnover, 4),
        "TIME_IN_MARKET": round(time_in_mkt, 4),
        "AVERAGE_HOLDING_DURATION_HOURS": round(avg_hold_h, 2) if avg_hold_h is not None else None,
        "BENCHMARK_EXCESS_RETURN": round(net_ret - benchmark_net_return, 6) if benchmark_net_return is not None else None,
        "RISK_FREE_RATE_ASSUMPTION": 0.0,
        "ANNUALIZATION_CALENDAR_DAYS": 365,
        "undefined_metric_reasons": undefined_reasons,
    }
