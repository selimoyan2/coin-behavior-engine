"""Decimal Double-Entry-Style Virtual Spot Portfolio Accounting Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional

from coin_behavior_engine.economic_engine.contracts import (
    CostConfig,
    RiskConfig,
    enforce_simulation_only,
    quant_qty,
    quant_usdt,
    utc_ms_to_iso_and_ist,
)

ZERO = Decimal("0")
ONE = Decimal("1")


class VirtualPortfolioLedger:
    """Deterministic Decimal spot portfolio ledger (LONG_ONLY, CASH_ONLY, zero leverage).

    Cost basis convention:
      Weighted average acquisition cost including entry commission.
    Realized PnL:
      net_sale_proceeds - allocated_cost_basis (zero double-counting of entry or exit fees).
    """

    def __init__(self, simulation_id: str, initial_capital_usdt: Decimal, asset: str = "BTC") -> None:
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        self.simulation_id = simulation_id
        self.asset = asset
        self.initial_capital = quant_usdt(initial_capital_usdt)
        self.cash_usdt = self.initial_capital
        self.btc_qty = ZERO
        self.cost_basis_total_usdt = ZERO  # Total acquisition cost (incl. entry commissions) of currently held BTC
        self.realized_pnl_usdt = ZERO
        self.total_commission_usdt = ZERO
        self.total_slippage_impact_usdt = ZERO
        self.gross_buy_notional_usdt = ZERO
        self.gross_sell_notional_usdt = ZERO

        self.order_seq = 0
        self.orders: List[Dict[str, Any]] = []
        self.closed_positions: List[Dict[str, Any]] = []

        # Track active position episode for closed-position accounting
        self._ep_open = False
        self._ep_entry_ts_ms: Optional[int] = None
        self._ep_entry_cost_total = ZERO
        self._ep_exit_proceeds_total = ZERO
        self._ep_gross_buy_total = ZERO
        self._ep_gross_sell_total = ZERO
        self._ep_total_costs = ZERO

    def marked_equity(self, mark_price: Decimal) -> Decimal:
        return quant_usdt(self.cash_usdt + self.btc_qty * mark_price)

    def liquidation_equivalent_equity(self, mark_price: Decimal, cost: CostConfig) -> Decimal:
        if self.btc_qty <= ZERO:
            return self.cash_usdt
        liq_price = mark_price * (ONE - cost.slippage_rate)
        gross_proc = self.btc_qty * liq_price
        comm = gross_proc * cost.commission_rate
        return quant_usdt(self.cash_usdt + gross_proc - comm)

    def unrealized_pnl(self, mark_price: Decimal) -> Decimal:
        if self.btc_qty <= ZERO:
            return ZERO
        return quant_usdt(self.btc_qty * mark_price - self.cost_basis_total_usdt)

    def current_exposure(self, mark_price: Decimal) -> Decimal:
        eq = self.marked_equity(mark_price)
        if eq <= ZERO:
            return ZERO
        return (self.btc_qty * mark_price) / eq

    def _record_order(
        self,
        *,
        strategy_identity: str,
        strategy_version: str,
        side: str,
        signal_ts_ms: int,
        data_avail_ts_ms: int,
        exec_ts_ms: int,
        decision_reason: str,
        ref_price: Decimal,
        fill_price: Decimal,
        req_qty: Decimal,
        exec_qty: Decimal,
        gross_notional: Decimal,
        commission: Decimal,
        slippage_impact: Decimal,
        status: str,
        rejection_reason: Optional[str],
        cash_before: Decimal,
        btc_before: Decimal,
        eq_before: Decimal,
        eq_after: Decimal,
    ) -> Dict[str, Any]:
        self.order_seq += 1
        sig_utc, sig_ist = utc_ms_to_iso_and_ist(signal_ts_ms)
        avail_utc, _ = utc_ms_to_iso_and_ist(data_avail_ts_ms)
        exec_utc, _ = utc_ms_to_iso_and_ist(exec_ts_ms)
        rec = {
            "simulation_id": self.simulation_id,
            "order_id": f"{self.simulation_id}-ORD-{self.order_seq:06d}",
            "strategy_identity": strategy_identity,
            "strategy_version": strategy_version,
            "asset": self.asset,
            "side": side,
            "signal_timestamp_utc": sig_utc,
            "signal_timestamp_istanbul": sig_ist,
            "decision_reason": decision_reason,
            "data_availability_timestamp": avail_utc,
            "submission_timestamp": sig_utc,
            "execution_timestamp": exec_utc,
            "execution_reference_price": str(ref_price),
            "simulated_fill_price": str(fill_price),
            "requested_quantity": str(req_qty),
            "executed_quantity": str(exec_qty),
            "gross_notional": str(gross_notional),
            "commission": str(commission),
            "slippage_impact": str(slippage_impact),
            "order_status": status,
            "rejection_reason": rejection_reason,
            "cash_before": str(cash_before),
            "cash_after": str(self.cash_usdt),
            "asset_before": str(btc_before),
            "asset_after": str(self.btc_qty),
            "equity_before": str(eq_before),
            "equity_after": str(eq_after),
            "is_simulated": True,
            "is_real_order": False,
        }
        self.orders.append(rec)
        return rec

    def execute_target_exposure(
        self,
        *,
        strategy_identity: str,
        strategy_version: str,
        target_exposure: Decimal,
        decision_reason: str,
        signal_ts_ms: int,
        data_avail_ts_ms: int,
        exec_ts_ms: int,
        ref_price: Decimal,
        cost: CostConfig,
        risk: RiskConfig,
    ) -> Optional[Dict[str, Any]]:
        """Execute virtual BUY or SELL to reach target_exposure using ref_price (next bar open)."""
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        if ref_price <= ZERO:
            return None

        clamped_target = max(ZERO, min(risk.max_btc_exposure, ONE - risk.min_cash_reserve_ratio, target_exposure))
        cur_exp = self.current_exposure(ref_price)
        if abs(clamped_target - cur_exp) < risk.rebalance_deadband and not (clamped_target == ZERO and self.btc_qty > ZERO):
            return None

        cash_before = self.cash_usdt
        btc_before = self.btc_qty
        eq_before = self.marked_equity(ref_price)

        target_btc_value = eq_before * clamped_target
        cur_btc_value = self.btc_qty * ref_price
        delta_val = target_btc_value - cur_btc_value

        if delta_val > ZERO:
            # BUY
            side = "BUY"
            fill_price = ref_price * (ONE + cost.slippage_rate)
            # Include commission in max affordable cash: gross_notional * (1 + comm_rate) <= cash_usdt
            desired_spend = delta_val
            if risk.max_order_notional_usdt is not None:
                desired_spend = min(desired_spend, risk.max_order_notional_usdt)
            max_gross = self.cash_usdt / (ONE + cost.commission_rate)
            gross_notional_target = min(desired_spend / (ONE + cost.commission_rate), max_gross)
            req_qty = quant_qty(gross_notional_target / fill_price)
            gross_notional = quant_usdt(req_qty * fill_price)
            commission = quant_usdt(gross_notional * cost.commission_rate)

            # Ensure cash never goes negative due to rounding
            while req_qty > ZERO and (gross_notional + commission) > self.cash_usdt:
                req_qty = quant_qty(req_qty - Decimal("0.00000001"))
                gross_notional = quant_usdt(req_qty * fill_price)
                commission = quant_usdt(gross_notional * cost.commission_rate)

            if req_qty <= ZERO or gross_notional < cost.min_notional_usdt:
                return self._record_order(
                    strategy_identity=strategy_identity, strategy_version=strategy_version, side=side,
                    signal_ts_ms=signal_ts_ms, data_avail_ts_ms=data_avail_ts_ms, exec_ts_ms=exec_ts_ms,
                    decision_reason=decision_reason, ref_price=ref_price, fill_price=fill_price,
                    req_qty=req_qty, exec_qty=ZERO, gross_notional=gross_notional, commission=ZERO, slippage_impact=ZERO,
                    status="REJECTED", rejection_reason="INSUFFICIENT_CASH_OR_BELOW_MIN_NOTIONAL",
                    cash_before=cash_before, btc_before=btc_before, eq_before=eq_before, eq_after=eq_before,
                )

            slippage_impact = quant_usdt((fill_price - ref_price) * req_qty)
            total_outflow = quant_usdt(gross_notional + commission)
            assert total_outflow <= self.cash_usdt, "Negative cash prevented!"
            self.cash_usdt = quant_usdt(self.cash_usdt - total_outflow)
            self.btc_qty = quant_qty(self.btc_qty + req_qty)
            self.cost_basis_total_usdt = quant_usdt(self.cost_basis_total_usdt + total_outflow)
            self.total_commission_usdt = quant_usdt(self.total_commission_usdt + commission)
            self.total_slippage_impact_usdt = quant_usdt(self.total_slippage_impact_usdt + slippage_impact)
            self.gross_buy_notional_usdt = quant_usdt(self.gross_buy_notional_usdt + gross_notional)

            if not self._ep_open:
                self._ep_open = True
                self._ep_entry_ts_ms = exec_ts_ms
                self._ep_entry_cost_total = ZERO
                self._ep_exit_proceeds_total = ZERO
                self._ep_gross_buy_total = ZERO
                self._ep_gross_sell_total = ZERO
                self._ep_total_costs = ZERO
            self._ep_entry_cost_total = quant_usdt(self._ep_entry_cost_total + total_outflow)
            self._ep_gross_buy_total = quant_usdt(self._ep_gross_buy_total + gross_notional)
            self._ep_total_costs = quant_usdt(self._ep_total_costs + commission + slippage_impact)

            eq_after = self.marked_equity(ref_price)
            return self._record_order(
                strategy_identity=strategy_identity, strategy_version=strategy_version, side=side,
                signal_ts_ms=signal_ts_ms, data_avail_ts_ms=data_avail_ts_ms, exec_ts_ms=exec_ts_ms,
                decision_reason=decision_reason, ref_price=ref_price, fill_price=fill_price,
                req_qty=req_qty, exec_qty=req_qty, gross_notional=gross_notional, commission=commission, slippage_impact=slippage_impact,
                status="FILLED", rejection_reason=None,
                cash_before=cash_before, btc_before=btc_before, eq_before=eq_before, eq_after=eq_after,
            )

        else:
            # SELL
            side = "SELL"
            if self.btc_qty <= ZERO:
                return None
            fill_price = ref_price * (ONE - cost.slippage_rate)
            if clamped_target == ZERO:
                req_qty = self.btc_qty
            else:
                sell_val = abs(delta_val)
                if risk.max_order_notional_usdt is not None:
                    sell_val = min(sell_val, risk.max_order_notional_usdt)
                req_qty = min(self.btc_qty, quant_qty(sell_val / ref_price))

            gross_notional = quant_usdt(req_qty * fill_price)
            if req_qty <= ZERO or (gross_notional < cost.min_notional_usdt and clamped_target != ZERO):
                return self._record_order(
                    strategy_identity=strategy_identity, strategy_version=strategy_version, side=side,
                    signal_ts_ms=signal_ts_ms, data_avail_ts_ms=data_avail_ts_ms, exec_ts_ms=exec_ts_ms,
                    decision_reason=decision_reason, ref_price=ref_price, fill_price=fill_price,
                    req_qty=req_qty, exec_qty=ZERO, gross_notional=gross_notional, commission=ZERO, slippage_impact=ZERO,
                    status="REJECTED", rejection_reason="BELOW_MIN_NOTIONAL",
                    cash_before=cash_before, btc_before=btc_before, eq_before=eq_before, eq_after=eq_before,
                )

            commission = quant_usdt(gross_notional * cost.commission_rate)
            slippage_impact = quant_usdt((ref_price - fill_price) * req_qty)
            net_proceeds = quant_usdt(gross_notional - commission)

            # Allocated weighted-average cost basis
            sell_fraction = req_qty / self.btc_qty
            alloc_cost = self.cost_basis_total_usdt if req_qty == self.btc_qty else quant_usdt(self.cost_basis_total_usdt * sell_fraction)
            pnl = quant_usdt(net_proceeds - alloc_cost)

            self.cash_usdt = quant_usdt(self.cash_usdt + net_proceeds)
            self.btc_qty = quant_qty(self.btc_qty - req_qty)
            self.cost_basis_total_usdt = ZERO if self.btc_qty == ZERO else quant_usdt(self.cost_basis_total_usdt - alloc_cost)
            self.realized_pnl_usdt = quant_usdt(self.realized_pnl_usdt + pnl)
            self.total_commission_usdt = quant_usdt(self.total_commission_usdt + commission)
            self.total_slippage_impact_usdt = quant_usdt(self.total_slippage_impact_usdt + slippage_impact)
            self.gross_sell_notional_usdt = quant_usdt(self.gross_sell_notional_usdt + gross_notional)

            self._ep_exit_proceeds_total = quant_usdt(self._ep_exit_proceeds_total + net_proceeds)
            self._ep_gross_sell_total = quant_usdt(self._ep_gross_sell_total + gross_notional)
            self._ep_total_costs = quant_usdt(self._ep_total_costs + commission + slippage_impact)

            if self.btc_qty == ZERO and self._ep_open and self._ep_entry_ts_ms is not None:
                ent_utc, _ = utc_ms_to_iso_and_ist(self._ep_entry_ts_ms)
                ex_utc, _ = utc_ms_to_iso_and_ist(exec_ts_ms)
                net_ep_pnl = quant_usdt(self._ep_exit_proceeds_total - self._ep_entry_cost_total)
                gross_ep_pnl = quant_usdt(self._ep_gross_sell_total - self._ep_gross_buy_total)
                self.closed_positions.append({
                    "entry_timestamp": ent_utc,
                    "exit_timestamp": ex_utc,
                    "entry_cost_basis": str(self._ep_entry_cost_total),
                    "exit_proceeds": str(self._ep_exit_proceeds_total),
                    "holding_duration_hours": round((exec_ts_ms - self._ep_entry_ts_ms) / 3600000.0, 2),
                    "gross_pnl": str(gross_ep_pnl),
                    "net_pnl": str(net_ep_pnl),
                    "total_costs": str(self._ep_total_costs),
                    "exit_reason": decision_reason,
                    "is_simulated": True,
                })
                self._ep_open = False

            eq_after = self.marked_equity(ref_price)
            return self._record_order(
                strategy_identity=strategy_identity, strategy_version=strategy_version, side=side,
                signal_ts_ms=signal_ts_ms, data_avail_ts_ms=data_avail_ts_ms, exec_ts_ms=exec_ts_ms,
                decision_reason=decision_reason, ref_price=ref_price, fill_price=fill_price,
                req_qty=req_qty, exec_qty=req_qty, gross_notional=gross_notional, commission=commission, slippage_impact=slippage_impact,
                status="FILLED", rejection_reason=None,
                cash_before=cash_before, btc_before=btc_before, eq_before=eq_before, eq_after=eq_after,
            )

    def attempt_explicit_sell_qty(self, qty: Decimal, ref_price: Decimal, signal_ts_ms: int, exec_ts_ms: int) -> Dict[str, Any]:
        """Explicit oversell guard used in synthetic accounting validation (Scenario F)."""
        if qty > self.btc_qty:
            eq = self.marked_equity(ref_price)
            return self._record_order(
                strategy_identity="SYNTHETIC_TEST", strategy_version="1.0", side="SELL",
                signal_ts_ms=signal_ts_ms, data_avail_ts_ms=signal_ts_ms, exec_ts_ms=exec_ts_ms,
                decision_reason="OVERSELL_TEST", ref_price=ref_price, fill_price=ref_price,
                req_qty=qty, exec_qty=ZERO, gross_notional=ZERO, commission=ZERO, slippage_impact=ZERO,
                status="REJECTED", rejection_reason="INSUFFICIENT_ASSET_OVERSELL_PREVENTED",
                cash_before=self.cash_usdt, btc_before=self.btc_qty, eq_before=eq, eq_after=eq,
            )
        raise ValueError("Use execute_target_exposure for valid sells")
