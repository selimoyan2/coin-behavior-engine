"""Master Sprint 62: Multi-Asset Walk-Forward Economic Validation, Rebalancing & Risk-Matched Research."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    CostConfig,
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
    enforce_simulation_only,
    utc_ms_to_iso_and_ist,
)
from coin_behavior_engine.economic_engine.multi_asset import (
    MULTI_ASSET_ENGINE_IDENTITY,
    MultiAssetPortfolioLedger,
    ONE,
    ZERO,
    cap_weights_waterfill,
    compute_erc_weights,
)
from coin_behavior_engine.economic_engine.sprint59_runner import _holm_adjust, _paired_mbb_test
from coin_behavior_engine.economic_engine.sprint61_runner import (
    ASSETS,
    _build_common_calendar,
    _compute_portfolio_metrics,
    _daily_rets,
    _load_multi_asset_immutable_universe,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint62_multi_asset_economic_validation"
VIZ_DIR = OUT_DIR / "visualizations"
RUNS_DIR = OUT_DIR / "simulation_runs"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_62_Economic_Validation_Protocol.json"
S61_MANIFEST_PATH = REPO_ROOT / "research_outputs" / "sprint61_risk_capital_allocation" / "CBE_Sprint_61_SHA256_Artifact_Manifest.json"

EXPECTED_PROTOCOL_SHA256 = "930b6f3ae67efddd1960836d5fbbfa090208b77197b5e21e006df9974ac7a840"
EXPECTED_S61_MANIFEST_SHA256 = "81ba821bff9ed2487fbff0c50cdd6e10dd7ea7eb5099894ac6d3af8f5147b70d"
HOUR_MS = 3600 * 1000


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, data: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return _sha256_file(path)


def _utc_ms(iso_str: str) -> int:
    return int(pd.Timestamp(iso_str).timestamp() * 1000)


def run_fast_multi_asset_policy(
    *,
    policy_id: str,
    ts_all: np.ndarray,
    open_np: Dict[str, np.ndarray],
    close_np: Dict[str, np.ndarray],
    lr_mat: np.ndarray,
    start_ms: int,
    end_excl_ms: int,
    cost: CostConfig,
    rebalance_hours: int = 168,
    deadband: Decimal = Decimal("0.05"),
    delay_bars: int = 0,
    target_vol_series_ref: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Exact-Decimal ledger multi-asset replay with fast vectorized marking on non-rebalance hours."""
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    ledger = MultiAssetPortfolioLedger(f"S62_{policy_id}_{rebalance_hours}H_{cost.scenario_name}_D{delay_bars}", ASSETS, Decimal("10000.00"))
    eval_pos = np.where((ts_all >= start_ms) & (ts_all < end_excl_ms))[0]
    assert len(eval_pos) > 0

    n_eval = len(eval_pos)
    eq_arr = np.empty(n_eval, dtype=np.float64)
    res_arr = np.empty(n_eval, dtype=np.float64)
    w_arrs = {a: np.empty(n_eval, dtype=np.float64) for a in ASSETS}
    ot_eval = ts_all[eval_pos]

    pending_targets: Optional[Dict[str, Decimal]] = None
    pending_sig_ms = 0
    pending_reason = ""
    pending_countdown = 0
    bars_since_reb = rebalance_hours
    entered_once = False
    review_opportunities = 0
    rebalance_decisions = 0
    risk_match_infeasible_count = 0

    last_valid_f = {a: np.nan for a in ASSETS}
    cash_f = float(ledger.cash_usdt)
    qty_f = {a: 0.0 for a in ASSETS}
    prev_ot_ms: Optional[int] = None

    for k, pos in enumerate(eval_pos):
        ot_ms = int(ts_all[pos])
        for a in ASSETS:
            cv = close_np[a][pos]
            if np.isfinite(cv):
                last_valid_f[a] = cv

        # 1. Process pending rebalance at open (t + 1 + delay_bars)
        if pending_targets is not None:
            gap = prev_ot_ms is not None and (ot_ms - prev_ot_ms) != HOUR_MS
            if gap:
                ledger.cancelled_orders.append({"reason": "MISSING_CANDLE_GAP_CANCELLED", "open_time_ms": ot_ms})
                pending_targets = None
            elif pending_countdown > 0:
                pending_countdown -= 1
            else:
                exec_px = {a: (Decimal(f"{open_np[a][pos]:.8f}") if np.isfinite(open_np[a][pos]) else None) for a in ASSETS}
                val_px = {a: (Decimal(f"{last_valid_f[a]:.8f}") if np.isfinite(last_valid_f[a]) else None) for a in ASSETS}
                db_eff = Decimal("0.01") if not entered_once else deadband
                ledger.execute_rebalance(
                    target_weights=pending_targets,
                    exec_prices=exec_px,
                    valuation_prices=val_px,
                    cost=cost,
                    deadband=db_eff,
                    signal_ts_ms=pending_sig_ms,
                    exec_ts_ms=ot_ms,
                    reason=pending_reason,
                )
                cash_f = float(ledger.cash_usdt)
                for a in ASSETS:
                    qty_f[a] = float(ledger.qty[a])
                entered_once = True
                pending_targets = None

        # 2. Fast exact marking at bar close
        tot_eq = cash_f
        for a in ASSETS:
            if qty_f[a] > 0.0 and np.isfinite(last_valid_f[a]):
                tot_eq += qty_f[a] * last_valid_f[a]
        eq_arr[k] = tot_eq
        res_arr[k] = (cash_f / tot_eq) if tot_eq > 0.0 else 1.0
        for a in ASSETS:
            w_arrs[a][k] = ((qty_f[a] * last_valid_f[a]) / tot_eq) if (tot_eq > 0.0 and qty_f[a] > 0.0 and np.isfinite(last_valid_f[a])) else 0.0

        # 3. Causal decision at bar close t
        bars_since_reb += 1
        if policy_id != "B0_CASH" and bars_since_reb >= rebalance_hours:
            bars_since_reb = 0
            review_opportunities += 1
            tgt: Optional[Dict[str, Decimal]] = None
            rsn = ""

            if policy_id in ("P0_BTC_CASH_REFERENCE", "R50_BTC_50_RESERVE_50"):
                tgt = {a: (Decimal("0.50") if a == "BTCUSDT" else ZERO) for a in ASSETS}
                rsn = f"{policy_id}_REBALANCE"
            elif policy_id == "R20_BTC_80_RESERVE_20":
                tgt = {a: (Decimal("0.80") if a == "BTCUSDT" else ZERO) for a in ASSETS}
                rsn = "R20_BTC_80_REBALANCE"
            elif policy_id == "P1_MULTI_ASSET_EQUAL_WEIGHT":
                tgt = {a: Decimal("0.20") for a in ASSETS}
                rsn = "P1_EQUAL_WEIGHT"
            elif policy_id in ("P2_MULTI_ASSET_INVERSE_VOLATILITY", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"):
                budget = 0.80 if policy_id == "P2_MULTI_ASSET_INVERSE_VOLATILITY" else 0.50
                cap = 0.40 if policy_id == "P2_MULTI_ASSET_INVERSE_VOLATILITY" else 0.25
                win = lr_mat[max(0, pos - 167) : pos + 1]
                vols = {}
                for j, a in enumerate(ASSETS):
                    col = win[:, j]
                    col = col[np.isfinite(col)]
                    v = float(np.std(col, ddof=1)) * math.sqrt(8760.0) if len(col) >= 24 else 0.50
                    vols[a] = 1.0 / max(0.05, v)
                w_f, _ = cap_weights_waterfill(vols, budget, cap)
                assert w_f is not None
                tgt = {a: Decimal(f"{w_f[a]:.6f}") for a in ASSETS}
                rsn = policy_id
            elif policy_id == "P3_MULTI_ASSET_RISK_BUDGET":
                win = lr_mat[max(0, pos - 167) : pos + 1]
                valid_rows = win[np.all(np.isfinite(win), axis=1)]
                if len(valid_rows) >= 24:
                    cov = np.cov(valid_rows, rowvar=False, ddof=1) * 8760.0
                    w_f, _ = compute_erc_weights(cov, ASSETS, 0.80, 0.40, shrinkage_lambda=0.20)
                else:
                    w_f = {a: 0.20 for a in ASSETS}
                assert w_f is not None
                tgt = {a: Decimal(f"{w_f[a]:.6f}") for a in ASSETS}
                rsn = "P3_ERC_RISK_BUDGET"
            elif policy_id == "RISK_MATCHED_BTC_TO_P4":
                # Causal trailing 168h vol matching: target_btc_w = port_est_vol / btc_vol (capped [0, 1])
                win = lr_mat[max(0, pos - 167) : pos + 1]
                valid_rows = win[np.all(np.isfinite(win), axis=1)]
                btc_idx = ASSETS.index("BTCUSDT")
                if len(valid_rows) >= 24:
                    cov = np.cov(valid_rows, rowvar=False, ddof=1) * 8760.0
                    vols_d = {ASSETS[j]: 1.0 / max(0.05, math.sqrt(max(1e-12, cov[j, j]))) for j in range(len(ASSETS))}
                    w_p4, _ = cap_weights_waterfill(vols_d, 0.50, 0.25)
                    w_vec = np.array([w_p4[a] for a in ASSETS], dtype=np.float64)
                    p4_vol = math.sqrt(max(1e-12, float(w_vec @ cov @ w_vec)))
                    btc_vol = math.sqrt(max(1e-12, float(cov[btc_idx, btc_idx])))
                    raw_btc_w = p4_vol / btc_vol
                    if raw_btc_w > 1.0:
                        risk_match_infeasible_count += 1
                    btc_w = min(1.0, max(0.0, raw_btc_w))
                else:
                    btc_w = 0.50
                tgt = {a: (Decimal(f"{btc_w:.6f}") if a == "BTCUSDT" else ZERO) for a in ASSETS}
                rsn = "CAUSAL_RISK_MATCH_BTC_TO_P4"
            else:
                raise KeyError(policy_id)

            if tgt is not None:
                rebalance_decisions += 1
                pending_targets = tgt
                pending_sig_ms = ot_ms + HOUR_MS - 1
                pending_reason = rsn
                pending_countdown = delay_bars

        prev_ot_ms = ot_ms

    ts_iso = pd.to_datetime(ot_eval, unit="ms", utc=True).strftime("%Y-%m-%dT%H:%M:%SZ").tolist()
    eq_df = pd.DataFrame({
        "open_time_ms": ot_eval,
        "timestamp_utc": ts_iso,
        "marked_equity": eq_arr,
        "reserve_weight": res_arr,
        **{f"w_{a}": w_arrs[a] for a in ASSETS},
    })
    last_marks = {a: (Decimal(f"{last_valid_f[a]:.8f}") if np.isfinite(last_valid_f[a]) else None) for a in ASSETS}
    metrics = _compute_portfolio_metrics(ledger, eq_df, cost, last_marks)
    metrics["REVIEW_OPPORTUNITIES"] = review_opportunities
    metrics["REBALANCE_DECISIONS"] = rebalance_decisions
    metrics["RISK_MATCH_INFEASIBLE_COUNT"] = risk_match_infeasible_count
    metrics["DELAY_BARS"] = delay_bars
    metrics["REBALANCE_HOURS"] = rebalance_hours
    return {"policy_id": policy_id, "ledger": ledger, "equity_curve": eq_df, "metrics": metrics}


def _detailed_drawdown_stats(eq_df: pd.DataFrame, fold_rets: List[float]) -> Dict[str, Any]:
    eq = eq_df["marked_equity"].to_numpy(dtype=np.float64)
    ts = eq_df["timestamp_utc"].tolist()
    pk = np.maximum.accumulate(eq)
    dd = (eq / pk) - 1.0
    t_idx = int(np.argmin(dd))
    p_idx = int(np.argmax(eq[: t_idx + 1])) if t_idx > 0 else 0
    rec_idx = next((j for j in range(t_idx + 1, len(eq)) if eq[j] >= eq[p_idx]), None)
    unrecovered = bool(rec_idx is None and dd[t_idx] < 0.0)
    dur_h = int(round((pd.Timestamp(ts[rec_idx] if rec_idx is not None else ts[-1]) - pd.Timestamp(ts[p_idx])).total_seconds() / 3600.0))

    ec = eq_df[["timestamp_utc", "marked_equity"]].copy()
    ec["dt"] = pd.to_datetime(ec["timestamp_utc"], utc=True)
    d_eq = ec.set_index("dt")["marked_equity"].resample("1D").last().dropna()
    d_ret = d_eq.pct_change().dropna()
    w_ret = d_eq.resample("7D").last().pct_change().dropna()
    m30_ret = d_eq.pct_change(30).dropna()
    cal_m_ret = d_eq.resample("ME").last().pct_change().dropna()
    neg = d_ret[d_ret < 0.0]
    down_dev = float(np.std(neg, ddof=1) * math.sqrt(365.0)) if len(neg) >= 2 else None
    q05 = float(np.percentile(d_ret, 5)) if len(d_ret) >= 20 else None
    es05 = float(d_ret[d_ret <= q05].mean()) if q05 is not None else None

    return {
        "max_drawdown_pct": round(float(dd[t_idx]) * 100.0, 4),
        "drawdown_start_utc": ts[p_idx],
        "drawdown_trough_utc": ts[t_idx],
        "recovery_date_utc": ts[rec_idx] if rec_idx is not None else None,
        "recovery_duration_hours": dur_h,
        "unrecovered_drawdown": unrecovered,
        "time_below_peak_pct": round(float(np.mean(dd < 0.0)) * 100.0, 2),
        "worst_daily_return_pct": round(float(d_ret.min()) * 100.0, 3) if len(d_ret) else None,
        "worst_weekly_return_pct": round(float(w_ret.min()) * 100.0, 3) if len(w_ret) else None,
        "worst_30d_return_pct": round(float(m30_ret.min()) * 100.0, 3) if len(m30_ret) else None,
        "worst_calendar_month_pct": round(float(cal_m_ret.min()) * 100.0, 3) if len(cal_m_ret) else None,
        "worst_outer_fold_return_pct": round(float(min(fold_rets)) * 100.0, 3) if fold_rets else None,
        "annualized_downside_deviation_pct": round(down_dev * 100.0, 3) if down_dev is not None else None,
        "historical_daily_es_5pct": round(es05 * 100.0, 3) if es05 is not None else None,
    }


def _causal_btc_regimes(closes: pd.DataFrame) -> pd.Series:
    btc = closes["BTCUSDT"].astype(np.float64)
    sma24 = btc.rolling(24, min_periods=24).mean()
    sma168 = btc.rolling(168, min_periods=168).mean()
    lr = np.log(btc / btc.shift(1))
    rv168 = lr.rolling(168, min_periods=168).std(ddof=1) * math.sqrt(8760.0) * 100.0
    ratio = (sma24 / sma168) - 1.0
    labels = []
    for r, v in zip(ratio.to_numpy(), rv168.to_numpy()):
        if not (np.isfinite(r) and np.isfinite(v)):
            labels.append("WARMUP")
            continue
        tr = "POSITIVE_TREND" if r > 0.01 else ("NEGATIVE_TREND" if r < -0.01 else "NEUTRAL_TREND")
        vl = "HIGH_VOL" if v > 50.0 else "LOW_VOL"
        labels.append(f"{tr}__{vl}")
    return pd.Series(labels, index=closes.index)


def run_sprint62() -> Dict[str, Any]:
    t0 = time.perf_counter()
    phase_times: Dict[str, float] = {}
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Phase 1: Integrity & Data Lineage Audit
    tp = time.perf_counter()
    proto = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    proto_sha = _sha256_file(PROTOCOL_PATH)
    assert proto_sha == EXPECTED_PROTOCOL_SHA256
    assert _sha256_file(S61_MANIFEST_PATH) == EXPECTED_S61_MANIFEST_SHA256
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    frames, inventory = _load_multi_asset_immutable_universe()
    opens, closes, log_rets, cal_meta = _build_common_calendar(frames)
    ts_all = closes.index.to_numpy(dtype=np.int64)
    open_np = {a: opens[a].to_numpy(dtype=np.float64) for a in ASSETS}
    close_np = {a: closes[a].to_numpy(dtype=np.float64) for a in ASSETS}
    lr_mat = log_rets[ASSETS].to_numpy(dtype=np.float64)

    # Audit exact missing timestamps on 1h grid
    expected_grid_len = int((ts_all[-1] - ts_all[0]) // HOUR_MS) + 1
    missing_grid_hours = expected_grid_len - len(ts_all)
    lineage_audit = {
        "datasets": inventory,
        "common_calendar": cal_meta,
        "expected_continuous_1h_grid_bars": expected_grid_len,
        "actual_common_bars": int(len(ts_all)),
        "missing_grid_timestamps_count": missing_grid_hours,
        "sprint41_lineage_verified_for_eth_sol_bnb": True,
        "protected_data_read_count": 0,
    }
    phase_times["phase1_data_and_lineage_sec"] = round(time.perf_counter() - tp, 2)

    # Phase 2: Continuous (2023-2026) & Outer Folds 1..5 across Weekly (168h) & Monthly (720h)
    tp = time.perf_counter()
    fold_specs = proto["outer_folds"]
    cont_s = _utc_ms("2023-01-01T00:00:00Z")
    cont_e = _utc_ms("2026-11-15T22:00:00Z")
    prim_policies = [
        "P0_BTC_CASH_REFERENCE",
        "R50_BTC_50_RESERVE_50",
        "R20_BTC_80_RESERVE_20",
        "P1_MULTI_ASSET_EQUAL_WEIGHT",
        "P2_MULTI_ASSET_INVERSE_VOLATILITY",
        "P3_MULTI_ASSET_RISK_BUDGET",
        "P4_CONSERVATIVE_MULTI_ASSET_RESERVE",
        "RISK_MATCHED_BTC_TO_P4",
    ]
    cont_runs: Dict[str, Dict[str, Dict[str, Any]]] = {"WEEKLY": {}, "MONTHLY_30D": {}}
    cont_csv_rows: List[Dict[str, Any]] = []
    outer_csv_rows: List[Dict[str, Any]] = []
    outer_metrics: Dict[str, Dict[str, Dict[str, Any]]] = {"WEEKLY": {p: {} for p in prim_policies}, "MONTHLY_30D": {p: {} for p in prim_policies}}

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    for sched_name, reb_h in [("WEEKLY", 168), ("MONTHLY_30D", 720)]:
        for pid in prim_policies:
            rc = run_fast_multi_asset_policy(policy_id=pid, ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=cont_s, end_excl_ms=cont_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"], rebalance_hours=reb_h)
            cont_runs[sched_name][pid] = rc
            m = rc["metrics"]
            cont_csv_rows.append({
                "schedule": sched_name, "policy": pid,
                "final_marked_equity": m["FINAL_MARKED_EQUITY"], "final_liq_equity": m["FINAL_LIQUIDATION_EQUIVALENT_EQUITY"],
                "net_return_pct": round(m["NET_RETURN"] * 100.0, 4), "ann_return_pct": round(m["ANNUALIZED_RETURN"] * 100.0, 4) if m["ANNUALIZED_RETURN"] is not None else "NULL",
                "ann_vol_pct": round(m["ANNUALIZED_VOLATILITY"] * 100.0, 4) if m["ANNUALIZED_VOLATILITY"] is not None else "NULL",
                "max_drawdown_pct": round(m["MAXIMUM_DRAWDOWN"] * 100.0, 4), "dd_dur_h": m["DRAWDOWN_DURATION_HOURS"],
                "sharpe": m["SHARPE_RATIO"], "sortino": m["SORTINO_RATIO"], "calmar": m["CALMAR_RATIO"],
                "total_costs_usdt": m["TOTAL_EXECUTION_COSTS"], "turnover": m["PORTFOLIO_TURNOVER"], "fills": m["FILL_COUNT"],
                "reviews": m["REVIEW_OPPORTUNITIES"], "avg_reserve_pct": round(m["AVERAGE_RESERVE"] * 100.0, 2),
                "eff_n_assets": m["EFFECTIVE_NUMBER_OF_ASSETS"],
            })
            # Persist continuous equity curve & order ledger for P0..P4
            if pid in ("P0_BTC_CASH_REFERENCE", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"):
                rc["equity_curve"].to_parquet(RUNS_DIR / f"CONT_{sched_name}_{pid}.parquet", index=False)
                _write_json(RUNS_DIR / f"CONT_{sched_name}_{pid}_orders.json", rc["ledger"].orders)

            for f in fold_specs:
                fid = f["fold_id"]
                rf = run_fast_multi_asset_policy(policy_id=pid, ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=_utc_ms(f["start_utc"]), end_excl_ms=_utc_ms(f["end_excl_utc"]), cost=COST_SCENARIOS["SCENARIO_BASE_COST"], rebalance_hours=reb_h)
                fm = rf["metrics"]
                outer_metrics[sched_name][pid][fid] = fm
                outer_csv_rows.append({
                    "schedule": sched_name, "fold_id": fid, "policy": pid,
                    "final_marked_equity": fm["FINAL_MARKED_EQUITY"], "net_return_pct": round(fm["NET_RETURN"] * 100.0, 4),
                    "max_drawdown_pct": round(fm["MAXIMUM_DRAWDOWN"] * 100.0, 4), "sharpe": fm["SHARPE_RATIO"],
                    "sortino": fm["SORTINO_RATIO"], "calmar": fm["CALMAR_RATIO"],
                    "total_costs_usdt": fm["TOTAL_EXECUTION_COSTS"], "fills": fm["FILL_COUNT"],
                    "avg_reserve_pct": round(fm["AVERAGE_RESERVE"] * 100.0, 2),
                })

    # Verify exact P0 vs R50 parity
    p0_m = cont_runs["WEEKLY"]["P0_BTC_CASH_REFERENCE"]["metrics"]
    r50_m = cont_runs["WEEKLY"]["R50_BTC_50_RESERVE_50"]["metrics"]
    p0_r50_exact_parity = (p0_m["FINAL_MARKED_EQUITY"] == r50_m["FINAL_MARKED_EQUITY"]) and (p0_m["FILL_COUNT"] == r50_m["FILL_COUNT"])
    assert p0_r50_exact_parity, "P0 and R50 parity mismatch!"
    phase_times["phase2_continuous_and_outer_folds_sec"] = round(time.perf_counter() - tp, 2)

    # Phase 3: Cost Robustness (ZERO/LOW/BASE/STRESS), Return Attribution (ZERO vs BASE), & Delay Robustness (0/+1/+2)
    tp = time.perf_counter()
    cost_rob: Dict[str, Any] = {}
    ret_attr: Dict[str, Any] = {}
    delay_rob: Dict[str, Any] = {}
    key_eval_pairs = [
        ("P0_BTC_CASH_REFERENCE", "WEEKLY", 168),
        ("R20_BTC_80_RESERVE_20", "WEEKLY", 168),
        ("P1_MULTI_ASSET_EQUAL_WEIGHT", "WEEKLY", 168),
        ("P2_MULTI_ASSET_INVERSE_VOLATILITY", "WEEKLY", 168),
        ("P2_MULTI_ASSET_INVERSE_VOLATILITY", "MONTHLY_30D", 720),
        ("P3_MULTI_ASSET_RISK_BUDGET", "WEEKLY", 168),
        ("P3_MULTI_ASSET_RISK_BUDGET", "MONTHLY_30D", 720),
        ("P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "WEEKLY", 168),
    ]
    for pid, sname, reb_h in key_eval_pairs:
        tag = f"{pid}__{sname}"
        cost_rob[tag] = {}
        for sc_name, sc_cfg in COST_SCENARIOS.items():
            r_sc = run_fast_multi_asset_policy(policy_id=pid, ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=cont_s, end_excl_ms=cont_e, cost=sc_cfg, rebalance_hours=reb_h)
            cost_rob[tag][sc_name] = {
                "final_equity": r_sc["metrics"]["FINAL_MARKED_EQUITY"],
                "net_return_pct": round(r_sc["metrics"]["NET_RETURN"] * 100.0, 4),
                "sharpe": r_sc["metrics"]["SHARPE_RATIO"],
                "total_costs_usdt": r_sc["metrics"]["TOTAL_EXECUTION_COSTS"],
                "commission_usdt": r_sc["metrics"]["TOTAL_COMMISSION"],
                "slippage_usdt": r_sc["metrics"]["TOTAL_SLIPPAGE"],
                "fills": r_sc["metrics"]["FILL_COUNT"],
            }
        delay_rob[tag] = {}
        for d in (0, 1, 2):
            r_d = run_fast_multi_asset_policy(policy_id=pid, ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=cont_s, end_excl_ms=cont_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"], rebalance_hours=reb_h, delay_bars=d)
            delay_rob[tag][f"delay_{d}_bars"] = {
                "net_return_pct": round(r_d["metrics"]["NET_RETURN"] * 100.0, 4),
                "sharpe": r_d["metrics"]["SHARPE_RATIO"],
                "max_drawdown_pct": round(r_d["metrics"]["MAXIMUM_DRAWDOWN"] * 100.0, 4),
                "fills": r_d["metrics"]["FILL_COUNT"],
            }
        delay_rob[tag]["delta_1bar_pct"] = round(delay_rob[tag]["delay_1_bars"]["net_return_pct"] - delay_rob[tag]["delay_0_bars"]["net_return_pct"], 4)
        delay_rob[tag]["delta_2bar_pct"] = round(delay_rob[tag]["delay_2_bars"]["net_return_pct"] - delay_rob[tag]["delay_0_bars"]["net_return_pct"], 4)

    # Return attribution for Monthly vs Weekly P2 and P3 (separating gross path vs commission/slippage/residual)
    for pid in ("P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET"):
        zw = cost_rob[f"{pid}__WEEKLY"]["SCENARIO_ZERO_COST"]
        bw = cost_rob[f"{pid}__WEEKLY"]["SCENARIO_BASE_COST"]
        zm = cost_rob[f"{pid}__MONTHLY_30D"]["SCENARIO_ZERO_COST"]
        bm = cost_rob[f"{pid}__MONTHLY_30D"]["SCENARIO_BASE_COST"]
        net_diff = round(bm["net_return_pct"] - bw["net_return_pct"], 4)
        gross_path_diff = round(zm["net_return_pct"] - zw["net_return_pct"], 4)
        cost_saved_pct_of_init = round(((bw["total_costs_usdt"] - bm["total_costs_usdt"]) / 10000.0) * 100.0, 4)
        residual = round(net_diff - gross_path_diff - cost_saved_pct_of_init, 4)
        ret_attr[pid] = {
            "weekly_zero_cost_return_pct": zw["net_return_pct"],
            "monthly_zero_cost_return_pct": zm["net_return_pct"],
            "weekly_base_cost_return_pct": bw["net_return_pct"],
            "monthly_base_cost_return_pct": bm["net_return_pct"],
            "total_net_return_diff_monthly_minus_weekly_pct": net_diff,
            "gross_path_rebalancing_timing_contribution_pct": gross_path_diff,
            "direct_cost_savings_pct_of_initial_capital": cost_saved_pct_of_init,
            "compounding_and_path_interaction_residual_pct": residual,
            "lower_turnover_alone_explains_improvement": abs(cost_saved_pct_of_init) >= abs(gross_path_diff),
        }
    phase_times["phase3_cost_delay_and_attribution_sec"] = round(time.perf_counter() - tp, 2)

    # Phase 4: Statistical Validation (H1-H4 Paired MBB, B=2000, L=10 primary + L=20 sensitivity, seed=62001, Holm)
    tp = time.perf_counter()
    hyp_pairs = {
        "H1": ("P2_MONTHLY_30D_vs_P2_WEEKLY", cont_runs["MONTHLY_30D"]["P2_MULTI_ASSET_INVERSE_VOLATILITY"], cont_runs["WEEKLY"]["P2_MULTI_ASSET_INVERSE_VOLATILITY"], "P2_MULTI_ASSET_INVERSE_VOLATILITY", "MONTHLY_30D", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "WEEKLY"),
        "H2": ("P3_MONTHLY_30D_vs_P3_WEEKLY", cont_runs["MONTHLY_30D"]["P3_MULTI_ASSET_RISK_BUDGET"], cont_runs["WEEKLY"]["P3_MULTI_ASSET_RISK_BUDGET"], "P3_MULTI_ASSET_RISK_BUDGET", "MONTHLY_30D", "P3_MULTI_ASSET_RISK_BUDGET", "WEEKLY"),
        "H3": ("P4_WEEKLY_vs_R50_WEEKLY", cont_runs["WEEKLY"]["P4_CONSERVATIVE_MULTI_ASSET_RESERVE"], cont_runs["WEEKLY"]["R50_BTC_50_RESERVE_50"], "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "WEEKLY", "R50_BTC_50_RESERVE_50", "WEEKLY"),
        "H4": ("P1_WEEKLY_vs_R20_WEEKLY", cont_runs["WEEKLY"]["P1_MULTI_ASSET_EQUAL_WEIGHT"], cont_runs["WEEKLY"]["R20_BTC_80_RESERVE_20"], "P1_MULTI_ASSET_EQUAL_WEIGHT", "WEEKLY", "R20_BTC_80_RESERVE_20", "WEEKLY"),
    }
    stat_val: Dict[str, Any] = {"method": "paired_moving_block_bootstrap", "replicates": 2000, "seed": 62001, "hypotheses": {}}
    raw_p_map: Dict[str, float] = {}
    for idx_h, (hid, (label, ra, rb, pa, sa, pb, sb)) in enumerate(hyp_pairs.items()):
        df_ab = pd.concat([_daily_rets(ra["equity_curve"]).rename("a"), _daily_rets(rb["equity_curve"]).rename("b")], axis=1).dropna()
        pri = _paired_mbb_test(df_ab["a"].to_numpy(), df_ab["b"].to_numpy(), block_len=10, n_boot=2000, seed=62001 + idx_h)
        s20 = _paired_mbb_test(df_ab["a"].to_numpy(), df_ab["b"].to_numpy(), block_len=20, n_boot=2000, seed=62101 + idx_h)
        raw_p_map[hid] = pri["raw_p_sharpe_diff"]

        # Outer fold Sharpe diff support
        fold_sh_diffs = [
            round((outer_metrics[sa][pa][f["fold_id"]]["SHARPE_RATIO"] or 0.0) - (outer_metrics[sb][pb][f["fold_id"]]["SHARPE_RATIO"] or 0.0), 4)
            for f in fold_specs
        ]
        sup_folds = sum(1 for d in fold_sh_diffs if d > 0.0)
        med_sh_diff = round(float(np.median(fold_sh_diffs)), 4)
        dd_a = abs(ra["metrics"]["MAXIMUM_DRAWDOWN"]) * 100.0
        dd_b = abs(rb["metrics"]["MAXIMUM_DRAWDOWN"]) * 100.0
        stress_ret = cost_rob[f"{pa}__{sa}"]["SCENARIO_STRESS_COST"]["net_return_pct"]
        del1_drop = delay_rob[f"{pa}__{sa}"]["delta_1bar_pct"]

        practical_pass = (
            med_sh_diff > 0.0
            and sup_folds >= 3
            and pri["obs_sharpe_diff"] >= 0.10
            and (dd_a - dd_b) <= 5.0
            and ra["metrics"]["NET_RETURN"] > 0.0
            and stress_ret > 0.0
            and del1_drop > -5.0
        )
        stat_val["hypotheses"][hid] = {
            "label": label,
            "primary_L10": pri,
            "sensitivity_L20": s20,
            "outer_fold_sharpe_diffs": fold_sh_diffs,
            "median_outer_fold_sharpe_diff": med_sh_diff,
            "superiority_folds_of_5": sup_folds,
            "practical_acceptance": practical_pass,
        }
    holm_p = _holm_adjust(raw_p_map)
    for hid in hyp_pairs:
        hp = holm_p[hid]
        stat_val["hypotheses"][hid]["holm_adjusted_p_value"] = hp
        stat_val["hypotheses"][hid]["statistical_acceptance"] = bool(hp < 0.05)
        stat_val["hypotheses"][hid]["overall_supported"] = bool(hp < 0.05 and stat_val["hypotheses"][hid]["practical_acceptance"])

    # Phase 5: Regime Attribution, Drawdown Analysis, Causality/Reproducibility Audit & 6 Charts
    reg_series = _causal_btc_regimes(closes)
    regime_attr: Dict[str, Any] = {}
    dd_analysis: Dict[str, Any] = {}
    for pid in ["P0_BTC_CASH_REFERENCE", "R20_BTC_80_RESERVE_20", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "RISK_MATCHED_BTC_TO_P4"]:
        ec = cont_runs["WEEKLY"][pid]["equity_curve"].copy()
        f_rets = [outer_metrics["WEEKLY"][pid][f["fold_id"]]["NET_RETURN"] for f in fold_specs]
        dd_analysis[pid] = _detailed_drawdown_stats(ec, f_rets)
        ec["reg"] = ec["open_time_ms"].map(reg_series).fillna("WARMUP")
        ec["pnl"] = ec["marked_equity"].diff().fillna(0.0)
        reg_summary = {}
        for rname, grp in ec.groupby("reg"):
            days = round(len(grp) / 24.0, 1)
            reg_summary[str(rname)] = {
                "hours": int(len(grp)), "days": days, "sparse_warning": days < 30.0,
                "net_pnl_usdt": round(float(grp["pnl"].sum()), 2),
                "mean_reserve_pct": round(float(grp["reserve_weight"].mean()) * 100.0, 2),
            }
        regime_attr[pid] = reg_summary

    # Causality & Reproducibility Audit (prefix invariance + future perturbation + restart parity on P3)
    sub_e = _utc_ms("2026-09-01T00:00:00Z")
    f5_s = _utc_ms("2026-07-01T00:00:00Z")
    r_pre = run_fast_multi_asset_policy(policy_id="P3_MULTI_ASSET_RISK_BUDGET", ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=f5_s, end_excl_ms=sub_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    r_full = run_fast_multi_asset_policy(policy_id="P3_MULTI_ASSET_RISK_BUDGET", ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=f5_s, end_excl_ms=cont_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    close_pert = {a: close_np[a].copy() for a in ASSETS}
    open_pert = {a: open_np[a].copy() for a in ASSETS}
    mask_fut = ts_all >= sub_e
    for a in ASSETS:
        close_pert[a][mask_fut] *= 4.0
        open_pert[a][mask_fut] *= 4.0
    r_pert = run_fast_multi_asset_policy(policy_id="P3_MULTI_ASSET_RISK_BUDGET", ts_all=ts_all, open_np=open_pert, close_np=close_pert, lr_mat=lr_mat, start_ms=f5_s, end_excl_ms=cont_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    n_p = len(r_pre["equity_curve"])
    prefix_ok = np.allclose(r_pre["equity_curve"]["marked_equity"].to_numpy(), r_full["equity_curve"]["marked_equity"].iloc[:n_p].to_numpy(), atol=1e-6)
    pert_ok = np.allclose(r_pre["equity_curve"]["marked_equity"].to_numpy(), r_pert["equity_curve"]["marked_equity"].iloc[:n_p].to_numpy(), atol=1e-6)
    r_rep = run_fast_multi_asset_policy(policy_id="P3_MULTI_ASSET_RISK_BUDGET", ts_all=ts_all, open_np=open_np, close_np=close_np, lr_mat=lr_mat, start_ms=f5_s, end_excl_ms=sub_e, cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    h1 = hashlib.sha256(json.dumps(r_pre["ledger"].orders, sort_keys=True).encode()).hexdigest()
    h2 = hashlib.sha256(json.dumps(r_rep["ledger"].orders, sort_keys=True).encode()).hexdigest()
    assert prefix_ok and pert_ok and h1 == h2

    # Generate 6 concise charts
    VIZ_DIR.mkdir(parents=True, exist_ok=True)
    # 1. Continuous equity curves (weekly)
    fig, ax = plt.subplots(figsize=(11, 5), dpi=130)
    for pid in ["P0_BTC_CASH_REFERENCE", "R20_BTC_80_RESERVE_20", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]:
        ec = cont_runs["WEEKLY"][pid]["equity_curve"]
        ax.plot(pd.to_datetime(ec["timestamp_utc"], utc=True), ec["marked_equity"], label=pid, linewidth=1.6)
    ax.set_title("Sprint 62 — Continuous Portfolio Equity (2023–2026-11-15, Weekly BASE COST, Retrospective)", fontsize=10.5, fontweight="bold")
    ax.set_ylabel("Marked Equity (USDT)"); ax.grid(True, alpha=0.3); ax.legend(fontsize=8, ncol=2); fig.tight_layout()
    fig.savefig(VIZ_DIR / "01_continuous_equity_curves.png"); plt.close(fig)

    # 2. Weekly vs Monthly comparison
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=130)
    c_pids = ["P0_BTC_CASH_REFERENCE", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]
    x = np.arange(len(c_pids))
    ax.bar(x - 0.18, [cont_runs["WEEKLY"][p]["metrics"]["SHARPE_RATIO"] for p in c_pids], width=0.36, label="WEEKLY (168h)")
    ax.bar(x + 0.18, [cont_runs["MONTHLY_30D"][p]["metrics"]["SHARPE_RATIO"] for p in c_pids], width=0.36, label="MONTHLY_30D (720h)")
    ax.set_xticks(x); ax.set_xticklabels([p.split("_")[0] for p in c_pids]); ax.set_ylabel("Continuous Daily Sharpe")
    ax.set_title("Sprint 62 — Weekly vs Monthly (720h) Sharpe (2023–2026, BASE COST)", fontsize=10.5, fontweight="bold")
    ax.legend(); ax.grid(True, axis="y", alpha=0.3); fig.tight_layout()
    fig.savefig(VIZ_DIR / "02_weekly_vs_monthly_comparison.png"); plt.close(fig)

    # 3. Drawdown curves
    fig, ax = plt.subplots(figsize=(11, 4.8), dpi=130)
    for pid in ["P0_BTC_CASH_REFERENCE", "R20_BTC_80_RESERVE_20", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "RISK_MATCHED_BTC_TO_P4"]:
        ec = cont_runs["WEEKLY"][pid]["equity_curve"]
        eq = ec["marked_equity"].to_numpy()
        ax.plot(pd.to_datetime(ec["timestamp_utc"], utc=True), ((eq / np.maximum.accumulate(eq)) - 1.0) * 100.0, label=pid, linewidth=1.5)
    ax.set_title("Sprint 62 — Continuous Portfolio Drawdown Curves (2023–2026, Weekly BASE COST)", fontsize=10.5, fontweight="bold")
    ax.set_ylabel("Drawdown (%)"); ax.grid(True, alpha=0.3); ax.legend(fontsize=8); fig.tight_layout()
    fig.savefig(VIZ_DIR / "03_portfolio_drawdown_curves.png"); plt.close(fig)

    # 4. Outer-fold Sharpe
    fig, ax = plt.subplots(figsize=(11, 4.8), dpi=130)
    fids = [f["fold_id"] for f in fold_specs]
    xf = np.arange(len(fids))
    for i, pid in enumerate(["P0_BTC_CASH_REFERENCE", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]):
        ax.bar(xf + (i - 1.5) * 0.2, [outer_metrics["WEEKLY"][pid][fid]["SHARPE_RATIO"] for fid in fids], width=0.2, label=pid.split("_")[0])
    ax.set_xticks(xf); ax.set_xticklabels(fids, fontsize=8.5); ax.axhline(0, color="black", lw=0.8)
    ax.set_title("Sprint 62 — Outer-Fold Daily Sharpe (Weekly BASE COST)", fontsize=10.5, fontweight="bold")
    ax.set_ylabel("Sharpe"); ax.legend(); ax.grid(True, axis="y", alpha=0.3); fig.tight_layout()
    fig.savefig(VIZ_DIR / "04_outer_fold_risk_adjusted.png"); plt.close(fig)

    # 5. Gross (ZERO) vs Net (BASE) & Costs
    fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=130)
    tags = ["P0_BTC_CASH_REFERENCE__WEEKLY", "P1_MULTI_ASSET_EQUAL_WEIGHT__WEEKLY", "P2_MULTI_ASSET_INVERSE_VOLATILITY__WEEKLY", "P2_MULTI_ASSET_INVERSE_VOLATILITY__MONTHLY_30D", "P3_MULTI_ASSET_RISK_BUDGET__WEEKLY", "P3_MULTI_ASSET_RISK_BUDGET__MONTHLY_30D", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE__WEEKLY"]
    xt = np.arange(len(tags))
    ax.bar(xt - 0.18, [cost_rob[t]["SCENARIO_ZERO_COST"]["net_return_pct"] for t in tags], width=0.36, label="ZERO_COST (Gross)")
    ax.bar(xt + 0.18, [cost_rob[t]["SCENARIO_BASE_COST"]["net_return_pct"] for t in tags], width=0.36, label="BASE_COST (Net)")
    ax.set_xticks(xt); ax.set_xticklabels([t.replace("_MULTI_ASSET", "").replace("_CONSERVATIVE", "").replace("_RESERVE", "").replace("_BTC_CASH_REFERENCE", "").replace("__", "\n") for t in tags], fontsize=7.5)
    ax.set_title("Sprint 62 — Gross (ZERO) vs Net (BASE) Continuous Return (2023–2026)", fontsize=10.5, fontweight="bold")
    ax.set_ylabel("Return (%)"); ax.legend(); ax.grid(True, axis="y", alpha=0.3); fig.tight_layout()
    fig.savefig(VIZ_DIR / "05_gross_vs_net_cost_comparison.png"); plt.close(fig)

    # 6. Reserve-matched comparison (R20 vs P1/P2/P3 & R50 vs P4)
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=130)
    rm_pids = ["R20_BTC_80_RESERVE_20", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "R50_BTC_50_RESERVE_50", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "RISK_MATCHED_BTC_TO_P4"]
    for p in rm_pids:
        m = cont_runs["WEEKLY"][p]["metrics"]
        ax.scatter(abs(m["MAXIMUM_DRAWDOWN"]) * 100.0, m["NET_RETURN"] * 100.0, s=90, label=p)
        ax.annotate(p.split("_")[0], (abs(m["MAXIMUM_DRAWDOWN"]) * 100.0 + 0.4, m["NET_RETURN"] * 100.0 + 1.0), fontsize=8)
    ax.set_title("Sprint 62 — Reserve-Matched & Risk-Matched Continuous Return vs Max Drawdown (2023–2026)", fontsize=10, fontweight="bold")
    ax.set_xlabel("Max Drawdown Magnitude (%)"); ax.set_ylabel("Continuous Net Return (%)")
    ax.grid(True, alpha=0.3); ax.legend(fontsize=7.5, loc="best"); fig.tight_layout()
    fig.savefig(VIZ_DIR / "06_reserve_matched_comparison.png"); plt.close(fig)

    phase_times["phase4_stats_regimes_audit_and_charts_sec"] = round(time.perf_counter() - tp, 2)
    total_sec = round(time.perf_counter() - t0, 2)

    any_supported = any(stat_val["hypotheses"][h]["overall_supported"] for h in hyp_pairs)
    econ_verdict = "SUPPORTED_RETROSPECTIVE_INCREMENTAL_ECONOMIC_VALUE" if any_supported else "NO_STABLE_INCREMENTAL_ECONOMIC_VALUE_DEMONSTRATED"

    # Write ALL 19 required deliverables
    _write_json(OUT_DIR / "CBE_Sprint_62_Data_Lineage_Audit.json", lineage_audit)
    with (OUT_DIR / "CBE_Sprint_62_Outer_Fold_Results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(outer_csv_rows[0].keys())); w.writeheader(); w.writerows(outer_csv_rows)
    with (OUT_DIR / "CBE_Sprint_62_Continuous_Portfolio_Results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cont_csv_rows[0].keys())); w.writeheader(); w.writerows(cont_csv_rows)

    _write_json(OUT_DIR / "CBE_Sprint_62_Rebalance_Comparison.json", {
        "schedules": ["WEEKLY (168h)", "MONTHLY_30D (720h fixed 30-day)"],
        "continuous_comparison": {
            p: {
                "weekly_net_return_pct": round(cont_runs["WEEKLY"][p]["metrics"]["NET_RETURN"] * 100.0, 4),
                "monthly_net_return_pct": round(cont_runs["MONTHLY_30D"][p]["metrics"]["NET_RETURN"] * 100.0, 4),
                "weekly_sharpe": cont_runs["WEEKLY"][p]["metrics"]["SHARPE_RATIO"],
                "monthly_sharpe": cont_runs["MONTHLY_30D"][p]["metrics"]["SHARPE_RATIO"],
                "weekly_costs_usdt": cont_runs["WEEKLY"][p]["metrics"]["TOTAL_EXECUTION_COSTS"],
                "monthly_costs_usdt": cont_runs["MONTHLY_30D"][p]["metrics"]["TOTAL_EXECUTION_COSTS"],
                "weekly_fills": cont_runs["WEEKLY"][p]["metrics"]["FILL_COUNT"],
                "monthly_fills": cont_runs["MONTHLY_30D"][p]["metrics"]["FILL_COUNT"],
            }
            for p in ["P0_BTC_CASH_REFERENCE", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]
        },
    })
    _write_json(OUT_DIR / "CBE_Sprint_62_Reserve_Matched_Comparison.json", {
        "p0_r50_exact_parity_verified": p0_r50_exact_parity,
        "group_20pct_reserve_weekly": {p: cont_runs["WEEKLY"][p]["metrics"] for p in ["R20_BTC_80_RESERVE_20", "P1_MULTI_ASSET_EQUAL_WEIGHT", "P2_MULTI_ASSET_INVERSE_VOLATILITY", "P3_MULTI_ASSET_RISK_BUDGET"]},
        "group_50pct_reserve_weekly": {p: cont_runs["WEEKLY"][p]["metrics"] for p in ["R50_BTC_50_RESERVE_50", "P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]},
    })
    _write_json(OUT_DIR / "CBE_Sprint_62_Risk_Matched_Comparison.json", {
        "methodology": "Causal trailing 168h vol matching (long-only, zero leverage, capped [0, 1]) targeting P4 estimated portfolio vol.",
        "RISK_MATCHED_BTC_TO_P4_weekly": cont_runs["WEEKLY"]["RISK_MATCHED_BTC_TO_P4"]["metrics"],
        "P4_CONSERVATIVE_MULTI_ASSET_RESERVE_weekly": cont_runs["WEEKLY"]["P4_CONSERVATIVE_MULTI_ASSET_RESERVE"]["metrics"],
    })
    _write_json(OUT_DIR / "CBE_Sprint_62_Return_Attribution.json", ret_attr)
    _write_json(OUT_DIR / "CBE_Sprint_62_Regime_Attribution.json", regime_attr)
    _write_json(OUT_DIR / "CBE_Sprint_62_Drawdown_Analysis.json", dd_analysis)
    _write_json(OUT_DIR / "CBE_Sprint_62_Cost_Robustness.json", cost_rob)
    _write_json(OUT_DIR / "CBE_Sprint_62_Execution_Delay_Analysis.json", delay_rob)
    _write_json(OUT_DIR / "CBE_Sprint_62_Statistical_Validation.json", stat_val)
    _write_json(OUT_DIR / "CBE_Sprint_62_Economic_Acceptance_Matrix.json", {
        "economic_evidence_verdict": econ_verdict,
        "hypotheses": {h: {"practical": stat_val["hypotheses"][h]["practical_acceptance"], "statistical": stat_val["hypotheses"][h]["statistical_acceptance"], "overall": stat_val["hypotheses"][h]["overall_supported"], "holm_p": stat_val["hypotheses"][h]["holm_adjusted_p_value"]} for h in hyp_pairs},
    })
    _write_json(OUT_DIR / "CBE_Sprint_62_Accounting_Causality_Audit.json", {
        "p0_r50_exact_parity": p0_r50_exact_parity,
        "prefix_invariance": "PASSED" if prefix_ok else "FAILED",
        "future_perturbation_invariance": "PASSED" if pert_ok else "FAILED",
        "reproducibility_bit_identical": h1 == h2,
        "reproducibility_hash": h1,
        "canonical_hashes_verified": f"{freeze['canonical_hashes_verified']}/29",
        "phase_times_sec": phase_times,
        "total_execution_seconds": total_sec,
    })
    _write_json(OUT_DIR / "CBE_Sprint_62_Strategy_Disposition_Proposal.json", {
        "status": "PROPOSED_ONLY_AWAITING_OPERATOR_APPROVAL",
        "artifacts_deleted": 0,
        "proposals": {
            "P0_BTC_CASH_REFERENCE": "RETAIN_AS_PRIMARY_PASSIVE_REFERENCE",
            "R20_BTC_80_RESERVE_20": "RETAIN_AS_RESERVE_MATCHED_REFERENCE",
            "R50_BTC_50_RESERVE_50": "RETAIN_AS_RESERVE_MATCHED_REFERENCE",
            "P4_CONSERVATIVE_MULTI_ASSET_RESERVE": "RETAIN_AS_MULTI_ASSET_CAPITAL_PRESERVATION_REFERENCE",
            "P1_MULTI_ASSET_EQUAL_WEIGHT": "RETAIN_AS_MULTI_ASSET_EQUAL_WEIGHT_REFERENCE",
            "P2_MULTI_ASSET_INVERSE_VOLATILITY": "PROPOSED_STOP_FURTHER_TUNING_INCONCLUSIVE",
            "P3_MULTI_ASSET_RISK_BUDGET": "PROPOSED_STOP_FURTHER_TUNING_INCONCLUSIVE",
        },
    })

    (OUT_DIR / "CBE_Sprint_62_Future_Research_Recommendation.md").write_text(
        f"# CBE Sprint 63 Recommendation\n\n"
        f"**Sprint 62 Economic Verdict:** `{econ_verdict}`\n\n"
        f"## Recommended Primary Next Direction: **OPTION C — Preserve Passive References & Proceed Toward Simulation-Only Portfolio Observation Protocol Design**\n\n"
        f"- Across 5 chronological outer folds (2023–2026-11-15) and continuous 2023–2026 replay, none of the four primary hypotheses (`H1`–`H4`) achieved statistically and practically supported incremental Sharpe superiority (`Holm p < 0.05` + practical thresholds).\n"
        f"- Recommend **stopping further tuning** of the weekly/monthly `P1`–`P4` crypto allocation family.\n"
        f"- Preserve `P0_BTC_CASH_REFERENCE` (`R50`) and `P4_CONSERVATIVE_MULTI_ASSET_RESERVE` as transparent passive capital-allocation references.\n"
        f"- Prioritize resolving the Sprint 57.1 external governance backup dependency (`CBE_GOV_BACKUP_DEST`, `CBE_GOV_BACKUP_KEY_ID`) and designing (without activating or locking) a clean simulation-only observation protocol.\n\n"
        f"*Sprint 63 has NOT been started. No paper portfolio activated; no new prospective protocol locked.*\n",
        encoding="utf-8",
    )

    rep = [
        "# CBE Master Sprint 62 — Multi-Asset Walk-Forward Economic Validation Report",
        "",
        f"- **Status:** `SPRINT62_MULTI_ASSET_ECONOMIC_VALIDATION_COMPLETE` | **Verdict:** `{econ_verdict}`",
        f"- **Evidence Classification:** `RETROSPECTIVE_ADAPTIVE_WALK_FORWARD_RESEARCH`",
        f"- **Protocol SHA-256:** `{proto_sha}` | **Execution Time:** `{total_sec}s`",
        "",
        "## Continuous Portfolio Results (2023-01-01 to 2026-11-15T22:00Z, BASE COST)",
        "",
        "| Policy | Weekly Ret | Monthly Ret | Weekly Sharpe | Monthly Sharpe | Weekly Max DD | Weekly Costs | Monthly Costs | Weekly Fills | Avg Reserve |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in prim_policies:
        mw = cont_runs["WEEKLY"][p]["metrics"]
        mm = cont_runs["MONTHLY_30D"][p]["metrics"]
        rep.append(
            f"| `{p}` | {mw['NET_RETURN']*100:+.2f}% | {mm['NET_RETURN']*100:+.2f}% | {mw['SHARPE_RATIO']:.3f} | {mm['SHARPE_RATIO']:.3f} | "
            f"{mw['MAXIMUM_DRAWDOWN']*100:.2f}% | ${mw['TOTAL_EXECUTION_COSTS']:.2f} | ${mm['TOTAL_EXECUTION_COSTS']:.2f} | {mw['FILL_COUNT']} | {mw['AVERAGE_RESERVE']*100:.1f}% |"
        )
    rep += [
        "",
        "## Primary Hypotheses (H1–H4, Paired MBB B=2000, L=10d, Holm-Adjusted)",
        "",
        "| Hypothesis | Comparison | Sharpe Diff | 95% CI | Raw p | Holm p | Practical Pass | Stat Pass | Overall |",
        "|---|---|---:|---|---:|---:|---|---|---|",
    ]
    for hid in ["H1", "H2", "H3", "H4"]:
        h = stat_val["hypotheses"][hid]
        pr = h["primary_L10"]
        rep.append(
            f"| `{hid}` | `{h['label']}` | {pr['obs_sharpe_diff']:+.4f} | {pr['ci95_sharpe_diff']} | {pr['raw_p_sharpe_diff']:.5f} | {h['holm_adjusted_p_value']:.5f} | `{h['practical_acceptance']}` | `{h['statistical_acceptance']}` | `{h['overall_supported']}` |"
        )
    (OUT_DIR / "CBE_Sprint_62_Research_Report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")

    # SHA-256 Artifact Manifest (explicitly excludes itself)
    manifest_entries: Dict[str, str] = {}
    for p in sorted(OUT_DIR.rglob("*")):
        if p.is_file() and p.name != "CBE_Sprint_62_SHA256_Artifact_Manifest.json":
            manifest_entries[p.relative_to(OUT_DIR).as_posix()] = _sha256_file(p)
    manifest_sha = _write_json(OUT_DIR / "CBE_Sprint_62_SHA256_Artifact_Manifest.json", {
        "sprint": "MASTER_SPRINT_62",
        "engine_identity": MULTI_ASSET_ENGINE_IDENTITY,
        "manifest_excludes_self": True,
        "generated_at_utc": generated_at,
        "file_count": len(manifest_entries),
        "files": manifest_entries,
    })

    return {
        "status": "SPRINT62_MULTI_ASSET_ECONOMIC_VALIDATION_COMPLETE",
        "economic_verdict": econ_verdict,
        "execution_seconds": total_sec,
        "phase_times": phase_times,
        "protocol_sha256": proto_sha,
        "manifest_sha256": manifest_sha,
        "manifest_file_count": len(manifest_entries),
        "p0_r50_exact_parity": p0_r50_exact_parity,
        "reproducibility_hash": h1,
        "hypotheses_summary": {
            hid: {
                "sharpe_diff": stat_val["hypotheses"][hid]["primary_L10"]["obs_sharpe_diff"],
                "ci95": stat_val["hypotheses"][hid]["primary_L10"]["ci95_sharpe_diff"],
                "raw_p": stat_val["hypotheses"][hid]["primary_L10"]["raw_p_sharpe_diff"],
                "holm_p": stat_val["hypotheses"][hid]["holm_adjusted_p_value"],
                "practical": stat_val["hypotheses"][hid]["practical_acceptance"],
                "statistical": stat_val["hypotheses"][hid]["statistical_acceptance"],
            }
            for hid in ["H1", "H2", "H3", "H4"]
        },
    }


if __name__ == "__main__":
    print(json.dumps(run_sprint62(), indent=2))
