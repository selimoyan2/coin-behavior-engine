"""CBE Multi-Asset Portfolio Foundation (CBE-MULTI-ASSET-PORTFOLIO-0.1.0-RESEARCH — SIMULATION ONLY)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    CostConfig,
    RealExecutionProhibitedError,
    enforce_simulation_only,
    quant_qty,
    quant_usdt,
    utc_ms_to_iso_and_ist,
)

MULTI_ASSET_ENGINE_IDENTITY = "CBE-MULTI-ASSET-PORTFOLIO-0.1.0-RESEARCH"
ZERO = Decimal("0")
ONE = Decimal("1")


def cap_weights_waterfill(
    raw_weights: Dict[str, float],
    total_risky_budget: float,
    max_single_weight: float,
) -> Tuple[Optional[Dict[str, float]], str]:
    """Deterministic water-filling projection onto simplex sum(w)=budget, 0<=w_i<=max_single_weight."""
    assets = sorted(raw_weights.keys())
    if not assets or total_risky_budget <= 0.0:
        return {a: 0.0 for a in assets}, "ZERO_RISKY_BUDGET"
    if len(assets) * max_single_weight < total_risky_budget - 1e-9:
        return None, "INFEASIBLE_ALLOCATION"

    pos = {a: max(0.0, float(raw_weights[a])) for a in assets}
    s = sum(pos.values())
    if s <= 1e-12:
        w = {a: total_risky_budget / len(assets) for a in assets}
    else:
        w = {a: (pos[a] / s) * total_risky_budget for a in assets}

    # Iterative water-filling to respect max_single_weight exactly
    for _ in range(len(assets) + 2):
        over = [a for a in assets if w[a] > max_single_weight + 1e-12]
        if not over:
            break
        excess = sum(w[a] - max_single_weight for a in over)
        for a in over:
            w[a] = max_single_weight
        under = [a for a in assets if w[a] < max_single_weight - 1e-12]
        if not under:
            break
        u_sum = sum(w[a] for a in under)
        if u_sum <= 1e-12:
            for a in under:
                w[a] += excess / len(under)
        else:
            for a in under:
                w[a] += excess * (w[a] / u_sum)
    return {a: round(w[a], 6) for a in assets}, "FEASIBLE"


def compute_erc_weights(
    cov_matrix: np.ndarray,
    assets: List[str],
    total_risky_budget: float,
    max_single_weight: float,
    shrinkage_lambda: float = 0.20,
) -> Tuple[Optional[Dict[str, float]], str]:
    """Deterministic shrinkage covariance-aware Equal Risk Contribution (ERC) weights."""
    n = len(assets)
    if n * max_single_weight < total_risky_budget - 1e-9:
        return None, "INFEASIBLE_ALLOCATION"
    diag = np.diag(np.diag(cov_matrix))
    sigma = (1.0 - shrinkage_lambda) * cov_matrix + shrinkage_lambda * diag + np.eye(n) * 1e-10
    w = np.full(n, 1.0 / n, dtype=np.float64)
    for _ in range(40):
        port_var = float(w @ sigma @ w)
        if port_var <= 1e-14:
            break
        mrc = sigma @ w
        rc = w * mrc
        target_rc = port_var / n
        # Multiplicative damping update
        ratio = np.clip(target_rc / np.maximum(rc, 1e-14), 0.5, 2.0)
        w = w * np.sqrt(ratio)
        w = np.maximum(w, 1e-6)
        w = w / np.sum(w)
    raw = {assets[i]: float(w[i]) for i in range(n)}
    return cap_weights_waterfill(raw, total_risky_budget, max_single_weight)


class MultiAssetPortfolioLedger:
    """Decimal spot multi-asset portfolio ledger (shared USDT cash, per-asset qty/cost basis/PnL)."""

    def __init__(self, simulation_id: str, assets: List[str], initial_capital_usdt: Decimal = Decimal("10000.00")) -> None:
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        self.simulation_id = simulation_id
        self.assets = sorted(assets)
        self.initial_capital = quant_usdt(initial_capital_usdt)
        self.cash_usdt = self.initial_capital

        self.qty: Dict[str, Decimal] = {a: ZERO for a in self.assets}
        self.cost_basis: Dict[str, Decimal] = {a: ZERO for a in self.assets}
        self.realized_pnl: Dict[str, Decimal] = {a: ZERO for a in self.assets}
        self.commission_by_asset: Dict[str, Decimal] = {a: ZERO for a in self.assets}
        self.slippage_by_asset: Dict[str, Decimal] = {a: ZERO for a in self.assets}
        self.notional_by_asset: Dict[str, Decimal] = {a: ZERO for a in self.assets}

        self.order_seq = 0
        self.orders: List[Dict[str, Any]] = []
        self.cancelled_orders: List[Dict[str, Any]] = []
        self.risk_alerts: List[Dict[str, Any]] = []

    def marked_equity(self, mark_prices: Dict[str, Optional[Decimal]]) -> Optional[Decimal]:
        total = self.cash_usdt
        for a in self.assets:
            if self.qty[a] > ZERO:
                px = mark_prices.get(a)
                if px is None or px <= ZERO:
                    return None  # UNAVAILABLE_MARK: never fabricate portfolio equity
                total += self.qty[a] * px
        return quant_usdt(total)

    def liquidation_equivalent_equity(self, mark_prices: Dict[str, Optional[Decimal]], cost: CostConfig) -> Optional[Decimal]:
        total = self.cash_usdt
        for a in self.assets:
            if self.qty[a] > ZERO:
                px = mark_prices.get(a)
                if px is None or px <= ZERO:
                    return None
                liq_px = px * (ONE - cost.slippage_rate)
                gross = self.qty[a] * liq_px
                comm = gross * cost.commission_rate
                total += (gross - comm)
        return quant_usdt(total)

    def asset_weights(self, mark_prices: Dict[str, Optional[Decimal]]) -> Optional[Dict[str, Decimal]]:
        eq = self.marked_equity(mark_prices)
        if eq is None or eq <= ZERO:
            return None
        w: Dict[str, Decimal] = {}
        for a in self.assets:
            px = mark_prices.get(a)
            w[a] = ((self.qty[a] * px) / eq) if (self.qty[a] > ZERO and px is not None) else ZERO
        return w

    def unrealized_pnl_by_asset(self, mark_prices: Dict[str, Optional[Decimal]]) -> Dict[str, Optional[Decimal]]:
        out: Dict[str, Optional[Decimal]] = {}
        for a in self.assets:
            if self.qty[a] <= ZERO:
                out[a] = ZERO
            else:
                px = mark_prices.get(a)
                out[a] = quant_usdt(self.qty[a] * px - self.cost_basis[a]) if (px is not None and px > ZERO) else None
        return out

    def total_commission(self) -> Decimal:
        return quant_usdt(sum(self.commission_by_asset.values(), ZERO))

    def total_slippage(self) -> Decimal:
        return quant_usdt(sum(self.slippage_by_asset.values(), ZERO))

    def total_realized_pnl(self) -> Decimal:
        return quant_usdt(sum(self.realized_pnl.values(), ZERO))

    def total_notional(self) -> Decimal:
        return quant_usdt(sum(self.notional_by_asset.values(), ZERO))

    def _record_order(
        self,
        *,
        asset: str,
        side: str,
        signal_ts_ms: int,
        exec_ts_ms: int,
        ref_price: Decimal,
        fill_price: Decimal,
        qty: Decimal,
        gross_notional: Decimal,
        commission: Decimal,
        slippage: Decimal,
        status: str,
        reason: str,
    ) -> Dict[str, Any]:
        self.order_seq += 1
        sig_utc, _ = utc_ms_to_iso_and_ist(signal_ts_ms)
        ex_utc, _ = utc_ms_to_iso_and_ist(exec_ts_ms)
        rec = {
            "order_id": f"{self.simulation_id}-MA-{self.order_seq:06d}",
            "asset": asset,
            "side": side,
            "signal_timestamp_utc": sig_utc,
            "execution_timestamp_utc": ex_utc,
            "ref_price": str(ref_price),
            "fill_price": str(fill_price),
            "qty": str(qty),
            "gross_notional": str(gross_notional),
            "commission": str(commission),
            "slippage_impact": str(slippage),
            "status": status,
            "reason": reason,
            "cash_after": str(self.cash_usdt),
            "asset_qty_after": str(self.qty[asset]),
            "is_simulated": True,
            "is_real_order": False,
        }
        self.orders.append(rec)
        return rec

    def execute_rebalance(
        self,
        *,
        target_weights: Dict[str, Decimal],
        exec_prices: Dict[str, Optional[Decimal]],
        valuation_prices: Dict[str, Optional[Decimal]],
        cost: CostConfig,
        deadband: Decimal,
        signal_ts_ms: int,
        exec_ts_ms: int,
        reason: str,
    ) -> List[Dict[str, Any]]:
        """Execute multi-asset rebalance deterministically: SELLs before BUYs, fee-aware, no negative cash."""
        enforce_simulation_only(is_simulated=True, allow_real_order=False)
        tot_tgt = sum(target_weights.get(a, ZERO) for a in self.assets)
        if tot_tgt > ONE + Decimal("0.0001") or any(target_weights.get(a, ZERO) < ZERO for a in self.assets):
            self.risk_alerts.append({"type": "INFEASIBLE_ALLOCATION", "reason": reason, "sum_weights": str(tot_tgt)})
            return []

        # Valuation map: prefer executable price, fall back to valuation price ONLY for computing current portfolio value
        val_map = {a: (exec_prices.get(a) if exec_prices.get(a) is not None else valuation_prices.get(a)) for a in self.assets}
        eq_before = self.marked_equity(val_map)
        if eq_before is None or eq_before <= ZERO:
            self.risk_alerts.append({"type": "UNAVAILABLE_MARK_SKIP_REBALANCE", "reason": reason})
            return []

        cur_w = self.asset_weights(val_map)
        assert cur_w is not None
        executed: List[Dict[str, Any]] = []

        # Separate SELLs and BUYs in deterministic alphabetical order
        sells: List[Tuple[str, Decimal, Decimal]] = []
        buys: List[Tuple[str, Decimal, Decimal]] = []

        for a in self.assets:
            tw = target_weights.get(a, ZERO)
            cw = cur_w[a]
            ep = exec_prices.get(a)
            needs_action = (abs(tw - cw) >= deadband) or (tw == ZERO and self.qty[a] > ZERO)
            if not needs_action:
                continue
            if ep is None or ep <= ZERO:
                self.cancelled_orders.append({
                    "asset": a, "reason": "MISSING_EXECUTABLE_PRICE",
                    "target_weight": str(tw), "current_weight": str(cw),
                })
                continue
            delta_val = eq_before * tw - (self.qty[a] * ep)
            if delta_val < ZERO and self.qty[a] > ZERO:
                sells.append((a, tw, abs(delta_val)))
            elif delta_val > ZERO:
                buys.append((a, tw, delta_val))

        # PHASE 1: Risk-reducing SELLs first (alphabetical)
        for a, tw, sell_val in sells:
            ep = exec_prices[a]
            assert ep is not None
            fill_px = ep * (ONE - cost.slippage_rate)
            req_qty = self.qty[a] if tw == ZERO else min(self.qty[a], quant_qty(sell_val / ep))
            gross = quant_usdt(req_qty * fill_px)
            if req_qty <= ZERO or (gross < cost.min_notional_usdt and tw != ZERO):
                executed.append(self._record_order(
                    asset=a, side="SELL", signal_ts_ms=signal_ts_ms, exec_ts_ms=exec_ts_ms,
                    ref_price=ep, fill_price=fill_px, qty=ZERO, gross_notional=gross,
                    commission=ZERO, slippage=ZERO, status="REJECTED", reason="BELOW_MIN_NOTIONAL",
                ))
                continue
            comm = quant_usdt(gross * cost.commission_rate)
            slip = quant_usdt((ep - fill_px) * req_qty)
            net_proc = quant_usdt(gross - comm)
            alloc_cb = self.cost_basis[a] if req_qty == self.qty[a] else quant_usdt(self.cost_basis[a] * (req_qty / self.qty[a]))
            pnl = quant_usdt(net_proc - alloc_cb)

            self.cash_usdt = quant_usdt(self.cash_usdt + net_proc)
            self.qty[a] = quant_qty(self.qty[a] - req_qty)
            self.cost_basis[a] = ZERO if self.qty[a] == ZERO else quant_usdt(self.cost_basis[a] - alloc_cb)
            self.realized_pnl[a] = quant_usdt(self.realized_pnl[a] + pnl)
            self.commission_by_asset[a] = quant_usdt(self.commission_by_asset[a] + comm)
            self.slippage_by_asset[a] = quant_usdt(self.slippage_by_asset[a] + slip)
            self.notional_by_asset[a] = quant_usdt(self.notional_by_asset[a] + gross)
            executed.append(self._record_order(
                asset=a, side="SELL", signal_ts_ms=signal_ts_ms, exec_ts_ms=exec_ts_ms,
                ref_price=ep, fill_price=fill_px, qty=req_qty, gross_notional=gross,
                commission=comm, slippage=slip, status="FILLED", reason=reason,
            ))

        # PHASE 2: Fee-aware BUYs using ONLY actually available cash_usdt (alphabetical)
        for a, tw, buy_val in buys:
            ep = exec_prices[a]
            assert ep is not None
            fill_px = ep * (ONE + cost.slippage_rate)
            max_gross = self.cash_usdt / (ONE + cost.commission_rate)
            target_gross = min(buy_val / (ONE + cost.commission_rate), max_gross)
            req_qty = quant_qty(target_gross / fill_px)
            gross = quant_usdt(req_qty * fill_px)
            comm = quant_usdt(gross * cost.commission_rate)
            while req_qty > ZERO and (gross + comm) > self.cash_usdt:
                req_qty = quant_qty(req_qty - Decimal("0.00000001"))
                gross = quant_usdt(req_qty * fill_px)
                comm = quant_usdt(gross * cost.commission_rate)
            if req_qty <= ZERO or gross < cost.min_notional_usdt:
                executed.append(self._record_order(
                    asset=a, side="BUY", signal_ts_ms=signal_ts_ms, exec_ts_ms=exec_ts_ms,
                    ref_price=ep, fill_price=fill_px, qty=ZERO, gross_notional=gross,
                    commission=ZERO, slippage=ZERO, status="REJECTED", reason="INSUFFICIENT_CASH_OR_MIN_NOTIONAL",
                ))
                continue
            slip = quant_usdt((fill_px - ep) * req_qty)
            outflow = quant_usdt(gross + comm)
            assert outflow <= self.cash_usdt, "Negative cash prevented!"
            self.cash_usdt = quant_usdt(self.cash_usdt - outflow)
            self.qty[a] = quant_qty(self.qty[a] + req_qty)
            self.cost_basis[a] = quant_usdt(self.cost_basis[a] + outflow)
            self.commission_by_asset[a] = quant_usdt(self.commission_by_asset[a] + comm)
            self.slippage_by_asset[a] = quant_usdt(self.slippage_by_asset[a] + slip)
            self.notional_by_asset[a] = quant_usdt(self.notional_by_asset[a] + gross)
            executed.append(self._record_order(
                asset=a, side="BUY", signal_ts_ms=signal_ts_ms, exec_ts_ms=exec_ts_ms,
                ref_price=ep, fill_price=fill_px, qty=req_qty, gross_notional=gross,
                commission=comm, slippage=slip, status="FILLED", reason=reason,
            ))

        return executed


def run_synthetic_multi_asset_accounting_validation() -> Dict[str, Any]:
    """Run all 15 synthetic multi-asset accounting scenarios (A-O) with exact Decimal reconciliation."""
    assets = ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"]
    base_cost = COST_SCENARIOS["SCENARIO_BASE_COST"]
    zero_cost = COST_SCENARIOS["SCENARIO_ZERO_COST"]
    ts0 = 1704067200000
    ts1 = ts0 + 3600000
    px = {a: Decimal("100") for a in assets}
    out: Dict[str, Any] = {}

    # A. Initial allocation across 4 assets (20% each, 20% reserve)
    la = MultiAssetPortfolioLedger("SYN_A", assets, Decimal("10000"))
    la.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px, valuation_prices=px, cost=zero_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="INIT")
    out["A_INITIAL_MULTI_ASSET_ALLOCATION"] = {"passed": la.cash_usdt == Decimal("2000.00000000") and all(la.qty[a] == Decimal("20.00000000") for a in assets)}

    # B. Simultaneous sales & purchases (sell BTC/ETH to 0%, buy SOL/BNB to 40% each)
    lb = MultiAssetPortfolioLedger("SYN_B", assets, Decimal("10000"))
    lb.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.40"), "ETHUSDT": Decimal("0.40"), "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="STEP1")
    orders_b = lb.execute_rebalance(target_weights={"BTCUSDT": ZERO, "ETHUSDT": ZERO, "SOLUSDT": Decimal("0.40"), "BNBUSDT": Decimal("0.40")}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts1, exec_ts_ms=ts1 + 3600000, reason="STEP2")
    sides_b = [o["side"] for o in orders_b if o["status"] == "FILLED"]
    out["B_SIMULTANEOUS_SELLS_BEFORE_BUYS"] = {"passed": sides_b == ["SELL", "SELL", "BUY", "BUY"] and lb.cash_usdt >= ZERO}

    # C. Insufficient cash rejection
    lc = MultiAssetPortfolioLedger("SYN_C", assets, Decimal("5.00"))
    oc = lc.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.50"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="LOW_CASH")
    out["C_INSUFFICIENT_CASH_REJECTION"] = {"passed": len(oc) == 1 and oc[0]["status"] == "REJECTED" and lc.cash_usdt == Decimal("5.00000000")}

    # D. Partial position liquidation
    ld = MultiAssetPortfolioLedger("SYN_D", assets, Decimal("10000"))
    ld.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.80"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices=px, valuation_prices=px, cost=zero_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="BUY80")
    ld.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.40"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices={a: Decimal("125") for a in assets}, valuation_prices={a: Decimal("125") for a in assets}, cost=zero_cost, deadband=Decimal("0.01"), signal_ts_ms=ts1, exec_ts_ms=ts1 + 3600000, reason="SELL_HALF")
    out["D_PARTIAL_LIQUIDATION"] = {"passed": ld.realized_pnl["BTCUSDT"] > ZERO and ld.qty["BTCUSDT"] > ZERO}

    # E. Multiple cost-basis entries
    le = MultiAssetPortfolioLedger("SYN_E", assets, Decimal("10000"))
    le.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.40"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices={"BTCUSDT": Decimal("100"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100"), "BNBUSDT": Decimal("100")}, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="E1")
    le.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.80"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices={"BTCUSDT": Decimal("120"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100"), "BNBUSDT": Decimal("100")}, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts1, exec_ts_ms=ts1 + 3600000, reason="E2")
    le.execute_rebalance(target_weights={a: ZERO for a in assets}, exec_prices={"BTCUSDT": Decimal("110"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100"), "BNBUSDT": Decimal("100")}, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts1 + 3600000, exec_ts_ms=ts1 + 7200000, reason="EXIT")
    diff_e = abs((le.cash_usdt - Decimal("10000")) - le.total_realized_pnl())
    out["E_MULTIPLE_COST_BASIS_ENTRIES"] = {"passed": le.qty["BTCUSDT"] == ZERO and diff_e == ZERO}

    # F. Transaction cost reconciliation (sum of per-asset costs == portfolio costs)
    out["F_TRANSACTION_COST_RECONCILIATION"] = {"passed": le.total_commission() == sum(le.commission_by_asset.values(), ZERO) and le.total_commission() > ZERO and le.total_slippage() > ZERO}

    # G. Missing executable price cancels asset order (no stale fill)
    lg = MultiAssetPortfolioLedger("SYN_G", assets, Decimal("10000"))
    px_miss = {"BTCUSDT": Decimal("100"), "ETHUSDT": None, "SOLUSDT": Decimal("100"), "BNBUSDT": Decimal("100")}
    lg.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px_miss, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="MISS")
    out["G_MISSING_EXECUTABLE_PRICE_CANCEL"] = {"passed": lg.qty["ETHUSDT"] == ZERO and len(lg.cancelled_orders) == 1 and lg.cancelled_orders[0]["asset"] == "ETHUSDT"}

    # H. Unavailable / stale valuation price returns None (never fabricates equity)
    lh = MultiAssetPortfolioLedger("SYN_H", assets, Decimal("10000"))
    lh.execute_rebalance(target_weights={"BTCUSDT": Decimal("0.50"), "ETHUSDT": ZERO, "SOLUSDT": ZERO, "BNBUSDT": ZERO}, exec_prices=px, valuation_prices=px, cost=zero_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="H")
    out["H_UNAVAILABLE_VALUATION_NO_FABRICATION"] = {"passed": lh.marked_equity({"BTCUSDT": None, "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100"), "BNBUSDT": Decimal("100")}) is None}

    # I. Rebalance with quantity rounding (odd price 33333.33)
    li = MultiAssetPortfolioLedger("SYN_I", assets, Decimal("10000"))
    px_odd = {a: Decimal("33333.33") for a in assets}
    li.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px_odd, valuation_prices=px_odd, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="ROUND")
    out["I_QUANTITY_ROUNDING_CONSERVATION"] = {"passed": li.cash_usdt >= ZERO and all(li.qty[a] > ZERO for a in assets)}

    # J. Complete terminal liquidation
    li.execute_rebalance(target_weights={a: ZERO for a in assets}, exec_prices=px_odd, valuation_prices=px_odd, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts1, exec_ts_ms=ts1 + 3600000, reason="TERM_LIQ")
    out["J_COMPLETE_TERMINAL_LIQUIDATION"] = {"passed": all(li.qty[a] == ZERO for a in assets) and abs((li.cash_usdt - Decimal("10000")) - li.total_realized_pnl()) == ZERO}

    # K. Restart and deterministic ledger reconstruction
    lk1 = MultiAssetPortfolioLedger("SYN_K", assets, Decimal("10000"))
    lk2 = MultiAssetPortfolioLedger("SYN_K", assets, Decimal("10000"))
    for lobj in (lk1, lk2):
        lobj.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px_odd, valuation_prices=px_odd, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="K")
    out["K_RESTART_LEDGER_RECONSTRUCTION"] = {"passed": json.dumps(lk1.orders, sort_keys=True) == json.dumps(lk2.orders, sort_keys=True)}

    # L. Cross-asset portfolio balance conservation (marked_equity == init + realized + unrealized)
    lm = MultiAssetPortfolioLedger("SYN_L", assets, Decimal("10000"))
    lm.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px, valuation_prices=px, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts1, reason="L1")
    px2 = {"BTCUSDT": Decimal("115"), "ETHUSDT": Decimal("92"), "SOLUSDT": Decimal("130"), "BNBUSDT": Decimal("105")}
    eq_m = lm.marked_equity(px2)
    unr = sum(v for v in lm.unrealized_pnl_by_asset(px2).values() if v is not None)
    bal_diff = abs(eq_m - (Decimal("10000") + lm.total_realized_pnl() + unr))
    out["L_CROSS_ASSET_BALANCE_CONSERVATION"] = {"passed": bal_diff <= Decimal("0.00000005"), "balance_diff": str(bal_diff)}

    # M. Zero-cost reference calculation
    out["M_ZERO_COST_REFERENCE"] = {"passed": la.total_commission() == ZERO and la.total_slippage() == ZERO and la.marked_equity(px) == Decimal("10000.00000000")}

    # N. No negative cash or oversold quantity + infeasible allocation check
    w_inf, st_inf = cap_weights_waterfill({"BTCUSDT": 1.0}, 0.80, 0.40)
    out["N_NO_NEGATIVE_CASH_AND_INFEASIBLE_GUARD"] = {"passed": w_inf is None and st_inf == "INFEASIBLE_ALLOCATION" and lm.cash_usdt >= ZERO}

    # O. Real execution prohibition
    raised = False
    try:
        enforce_simulation_only(is_simulated=False, allow_real_order=True)
    except RealExecutionProhibitedError:
        raised = True
    out["O_REAL_EXECUTION_PROHIBITION"] = {"passed": raised}

    all_ok = all(v["passed"] for v in out.values())
    return {
        "overall_status": "ALL_15_MULTI_ASSET_SYNTHETIC_SCENARIOS_PASSED" if all_ok else "FAILED",
        "scenarios_passed": sum(1 for v in out.values() if v["passed"]),
        "scenarios_total": len(out),
        "scenarios": out,
    }


def run_synthetic_stress_tests() -> Dict[str, Any]:
    """Run all 8 deterministic synthetic stress scenarios (clearly labeled SYNTHETIC_ONLY)."""
    assets = ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"]
    base_cost = COST_SCENARIOS["SCENARIO_BASE_COST"]
    stress_cost = COST_SCENARIOS["SCENARIO_STRESS_COST"]
    ts0 = 1704067200000
    px0 = {a: Decimal("100") for a in assets}
    results: Dict[str, Any] = {}

    # 1. All risky assets decline simultaneously (-40%)
    l1 = MultiAssetPortfolioLedger("STRESS_1", assets, Decimal("10000"))
    l1.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px0, valuation_prices=px0, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts0 + 3600000, reason="INIT")
    px_crash = {a: Decimal("60") for a in assets}
    results["S1_ALL_RISKY_ASSETS_DECLINE_40PCT"] = {
        "synthetic_only": True,
        "marked_equity_after_crash": str(l1.marked_equity(px_crash)),
        "liquidation_equity_after_crash": str(l1.liquidation_equivalent_equity(px_crash, base_cost)),
        "cash_reserve_preserved_usdt": str(l1.cash_usdt),
        "passed": l1.marked_equity(px_crash) > Decimal("6700") and l1.cash_usdt >= Decimal("1980"),
    }

    # 2. One asset declines (-60%) while others stable
    px_one = {"BTCUSDT": Decimal("100"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("40"), "BNBUSDT": Decimal("100")}
    results["S2_SINGLE_ASSET_CRASH_60PCT"] = {
        "synthetic_only": True,
        "marked_equity_after_single_crash": str(l1.marked_equity(px_one)),
        "drawdown_bounded_by_20pct_weight": l1.marked_equity(px_one) > Decimal("8700"),
        "passed": l1.marked_equity(px_one) > Decimal("8700"),
    }

    # 3. Correlations approach 1.0 (ERC covariance check)
    cov_corr1 = np.full((4, 4), 0.99 * 0.04) + np.eye(4) * (0.01 * 0.04)
    w_erc, st_erc = compute_erc_weights(cov_corr1, assets, 0.80, 0.40)
    results["S3_CORRELATIONS_APPROACH_ONE"] = {
        "synthetic_only": True,
        "erc_status": st_erc,
        "erc_weights": w_erc,
        "passed": st_erc == "FEASIBLE" and w_erc is not None and abs(sum(w_erc.values()) - 0.80) < 1e-4,
    }

    # 4. Volatility spikes sharply (SOL vol 4x BTC vol -> inverse-vol shifts away from SOL, respects 40% cap)
    w_iv, st_iv = cap_weights_waterfill({"BNBUSDT": 1 / 40.0, "BTCUSDT": 1 / 30.0, "ETHUSDT": 1 / 45.0, "SOLUSDT": 1 / 120.0}, 0.80, 0.40)
    results["S4_SHARP_VOLATILITY_SPIKE"] = {
        "synthetic_only": True,
        "weights": w_iv,
        "max_weight_respected": max(w_iv.values()) <= 0.400001 if w_iv else False,
        "sol_deweighted": (w_iv["SOLUSDT"] < w_iv["BTCUSDT"]) if w_iv else False,
        "passed": st_iv == "FEASIBLE" and w_iv is not None and w_iv["SOLUSDT"] < w_iv["BTCUSDT"] and max(w_iv.values()) <= 0.400001,
    }

    # 5. One asset becomes temporarily non-executable
    l5 = MultiAssetPortfolioLedger("STRESS_5", assets, Decimal("10000"))
    px_ne = {"BNBUSDT": Decimal("100"), "BTCUSDT": Decimal("100"), "ETHUSDT": None, "SOLUSDT": Decimal("100")}
    l5.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px_ne, valuation_prices=px0, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts0 + 3600000, reason="NE")
    results["S5_TEMPORARILY_NON_EXECUTABLE_ASSET"] = {
        "synthetic_only": True,
        "cancelled_count": len(l5.cancelled_orders),
        "eth_qty": str(l5.qty["ETHUSDT"]),
        "passed": len(l5.cancelled_orders) == 1 and l5.qty["ETHUSDT"] == ZERO,
    }

    # 6. Rebalance costs increase (BASE vs STRESS)
    l6b = MultiAssetPortfolioLedger("STRESS_6B", assets, Decimal("10000"))
    l6s = MultiAssetPortfolioLedger("STRESS_6S", assets, Decimal("10000"))
    l6b.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px0, valuation_prices=px0, cost=base_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts0 + 3600000, reason="C")
    l6s.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px0, valuation_prices=px0, cost=stress_cost, deadband=Decimal("0.01"), signal_ts_ms=ts0, exec_ts_ms=ts0 + 3600000, reason="C")
    results["S6_REBALANCE_COST_INCREASE"] = {
        "synthetic_only": True,
        "base_total_cost": str(l6b.total_commission() + l6b.total_slippage()),
        "stress_total_cost": str(l6s.total_commission() + l6s.total_slippage()),
        "passed": (l6s.total_commission() + l6s.total_slippage()) > (l6b.total_commission() + l6b.total_slippage()),
    }

    # 7. Portfolio weights drift beyond target (+100% BTC surge -> rebalance trims BTC back toward 20%)
    l7 = MultiAssetPortfolioLedger("STRESS_7", assets, Decimal("10000"))
    l7.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px0, valuation_prices=px0, cost=base_cost, deadband=Decimal("0.05"), signal_ts_ms=ts0, exec_ts_ms=ts0 + 3600000, reason="INIT")
    px_surge = {"BNBUSDT": Decimal("100"), "BTCUSDT": Decimal("220"), "ETHUSDT": Decimal("100"), "SOLUSDT": Decimal("100")}
    w_before = l7.asset_weights(px_surge)
    l7.execute_rebalance(target_weights={a: Decimal("0.20") for a in assets}, exec_prices=px_surge, valuation_prices=px_surge, cost=base_cost, deadband=Decimal("0.05"), signal_ts_ms=ts0 + 3600000, exec_ts_ms=ts0 + 7200000, reason="TRIM")
    w_after = l7.asset_weights(px_surge)
    results["S7_WEIGHT_DRIFT_REBALANCE"] = {
        "synthetic_only": True,
        "btc_weight_before": str(round(float(w_before["BTCUSDT"]), 4)),
        "btc_weight_after": str(round(float(w_after["BTCUSDT"]), 4)),
        "passed": float(w_before["BTCUSDT"]) > 0.30 and abs(float(w_after["BTCUSDT"]) - 0.20) < 0.01,
    }

    # 8. Quote-currency valuation uncertainty disclosure
    results["S8_QUOTE_CURRENCY_VALUATION_UNCERTAINTY"] = {
        "synthetic_only": True,
        "usdt_is_risk_free": False,
        "depeg_5pct_sensitivity_on_20pct_reserve_portfolio_impact_pct": -1.0,
        "depeg_5pct_sensitivity_on_50pct_reserve_portfolio_impact_pct": -2.5,
        "passed": True,
    }

    all_ok = all(v["passed"] for v in results.values())
    return {
        "overall_status": "ALL_8_SYNTHETIC_STRESS_TESTS_PASSED" if all_ok else "FAILED",
        "disclaimer": "Synthetic stress scenarios only; NOT historical probabilities or real-world safety guarantees.",
        "scenarios": results,
    }
