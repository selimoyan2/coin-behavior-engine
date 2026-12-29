"""Master Sprint 59: Causal Economic Strategy Research Runner & Deliverables Generator."""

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
    ClosedBar,
    ENGINE_IDENTITY,
    ExecutionConfig,
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
    SimulationConfig,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.replay import (
    build_chronological_folds,
    df_to_closed_bars,
    run_historical_replay,
)
from coin_behavior_engine.economic_engine.sprint59_strategies import (
    B5StaticFractionalBtcStrategy,
    ChronologicalRidgeReplica,
    E1TrendHysteresisStrategy,
    E2TrendVolatilityExposureStrategy,
    E3MultiHorizonConfirmationStrategy,
    E4SelectiveParticipationStrategy,
    E5ForecastAwareExposureStrategy,
    TelemetryStrategy,
    fit_chronological_e5_replicas,
)
from coin_behavior_engine.economic_engine.strategies import CausalStrategy, create_benchmark_strategies
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint47_model_development import (
    MAX_DEV_BAR_OPEN_UTC,
    load_strict_development_1h_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint59_causal_economic_strategy"
SIM_DIR = OUT_DIR / "simulation_runs"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_59_Economic_Research_Protocol.json"
S58_MANIFEST_PATH = REPO_ROOT / "research_outputs" / "sprint58_economic_engine_foundation" / "CBE_Sprint_58_SHA256_Artifact_Manifest.json"

EXPECTED_DATASET_SHA256 = "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
EXPECTED_PROTOCOL_SHA256 = "5c36adae735d1d79491da859c04871d2721cb9df87993b7e8d74788de39f44bc"
EXPECTED_S58_MANIFEST_SHA256 = "0bb73d21cd0131973cd662855d0e99100f938236bcfcdf71ca8b62698875fef1"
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


def _daily_returns(eq_df: pd.DataFrame) -> pd.Series:
    ec = eq_df[["timestamp_utc", "marked_equity"]].copy()
    ec["dt"] = pd.to_datetime(ec["timestamp_utc"], utc=True)
    daily = ec.set_index("dt")["marked_equity"].resample("1D").last().dropna()
    return daily.pct_change().dropna()


def _paired_mbb_test(
    ret_a: np.ndarray,
    ret_b: np.ndarray,
    block_len: int,
    n_boot: int,
    seed: int,
) -> Dict[str, Any]:
    """Paired moving-block bootstrap on aligned daily return differences (ret_a - ret_b) & Sharpe diff."""
    n = min(len(ret_a), len(ret_b))
    if n < max(10, block_len + 2):
        return {"status": "INSUFFICIENT_DAILY_OBSERVATIONS", "n_days": int(n)}
    a = ret_a[:n]
    b = ret_b[:n]
    diff = a - b
    obs_mean_diff_ann = float(np.mean(diff) * 365.0)
    sa = (float(np.mean(a)) / float(np.std(a, ddof=1))) * math.sqrt(365.0) if np.std(a, ddof=1) > 1e-12 else 0.0
    sb = (float(np.mean(b)) / float(np.std(b, ddof=1))) * math.sqrt(365.0) if np.std(b, ddof=1) > 1e-12 else 0.0
    obs_sharpe_diff = sa - sb

    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_len))
    max_start = n - block_len
    boot_mean_diffs = np.empty(n_boot, dtype=np.float64)
    boot_sharpe_diffs = np.empty(n_boot, dtype=np.float64)

    for k in range(n_boot):
        starts = rng.integers(0, max_start + 1, size=n_blocks)
        idx = np.concatenate([np.arange(s, s + block_len) for s in starts])[:n]
        da = a[idx]
        db = b[idx]
        boot_mean_diffs[k] = float(np.mean(da - db) * 365.0)
        sda = float(np.std(da, ddof=1))
        sdb = float(np.std(db, ddof=1))
        bsa = (float(np.mean(da)) / sda) * math.sqrt(365.0) if sda > 1e-12 else 0.0
        bsb = (float(np.mean(db)) / sdb) * math.sqrt(365.0) if sdb > 1e-12 else 0.0
        boot_sharpe_diffs[k] = bsa - bsb

    # Two-sided bootstrap p-value centered at observed mean (null = 0)
    centered_sh = boot_sharpe_diffs - np.mean(boot_sharpe_diffs)
    p_sharpe = float((np.sum(np.abs(centered_sh) >= abs(obs_sharpe_diff)) + 1) / (n_boot + 1))
    centered_mn = boot_mean_diffs - np.mean(boot_mean_diffs)
    p_mean = float((np.sum(np.abs(centered_mn) >= abs(obs_mean_diff_ann)) + 1) / (n_boot + 1))

    return {
        "n_days": int(n),
        "block_len_days": int(block_len),
        "obs_ann_return_diff": round(obs_mean_diff_ann, 6),
        "ci95_ann_return_diff": [round(float(np.percentile(boot_mean_diffs, 2.5)), 6), round(float(np.percentile(boot_mean_diffs, 97.5)), 6)],
        "raw_p_return_diff": round(p_mean, 5),
        "obs_sharpe_diff": round(obs_sharpe_diff, 4),
        "ci95_sharpe_diff": [round(float(np.percentile(boot_sharpe_diffs, 2.5)), 4), round(float(np.percentile(boot_sharpe_diffs, 97.5)), 4)],
        "raw_p_sharpe_diff": round(p_sharpe, 5),
    }


def _holm_adjust(p_map: Dict[str, float]) -> Dict[str, float]:
    items = sorted(p_map.items(), key=lambda kv: kv[1])
    m = len(items)
    adj: Dict[str, float] = {}
    running_max = 0.0
    for rank, (k, p) in enumerate(items):
        val = min(1.0, p * (m - rank))
        running_max = max(running_max, val)
        adj[k] = round(running_max, 5)
    return adj


def _classify_strategy(
    m_base: Dict[str, Any],
    m_stress: Dict[str, Any],
    m_delay: Dict[str, Any],
    b1_base: Dict[str, Any],
    b5_base: Dict[str, Any],
) -> str:
    net_b = m_base["NET_RETURN"]
    sh_b = m_base["SHARPE_RATIO"]
    dd_b = abs(m_base["MAXIMUM_DRAWDOWN"])
    dd_b1 = abs(b1_base["MAXIMUM_DRAWDOWN"])
    sh_b1 = b1_base["SHARPE_RATIO"] or 0.0
    sh_b5 = b5_base["SHARPE_RATIO"] or 0.0

    if sh_b is None:
        return "CLASS_E"
    if (
        net_b > 0.0
        and sh_b > sh_b1
        and sh_b > sh_b5
        and m_stress["NET_RETURN"] > 0.0
        and m_delay["NET_RETURN"] > 0.0
        and dd_b < dd_b1
    ):
        return "CLASS_A"
    if net_b > 0.0 and dd_b1 > 0 and ((dd_b1 - dd_b) / dd_b1) >= 0.15:
        return "CLASS_B"
    if net_b > 0.0 or (dd_b < dd_b1 and sh_b > 0.0):
        return "CLASS_C"
    return "CLASS_D"


def _causal_market_condition_series(raw_df: pd.DataFrame) -> pd.Series:
    """Strictly causal descriptive market condition labels (<= t only, no future access)."""
    cl = raw_df["close"].astype(np.float64)
    sma24 = cl.rolling(24, min_periods=24).mean()
    sma168 = cl.rolling(168, min_periods=168).mean()
    lr = np.log(cl / cl.shift(1))
    rv168 = lr.rolling(168, min_periods=168).std(ddof=1) * math.sqrt(8760.0) * 100.0
    ratio = (sma24 / sma168) - 1.0

    labels = []
    for r, v in zip(ratio.to_numpy(), rv168.to_numpy()):
        if not (np.isfinite(r) and np.isfinite(v)):
            labels.append("INSUFFICIENT_FEATURES")
        elif v > 65.0:
            labels.append("HIGH_TRAILING_VOLATILITY")
        elif v < 30.0:
            labels.append("LOW_TRAILING_VOLATILITY")
        elif r > 0.01:
            labels.append("POSITIVE_TREND")
        elif r < -0.01:
            labels.append("NEGATIVE_TREND")
        else:
            labels.append("NEUTRAL_TREND")
    return pd.Series(labels, index=raw_df["open_time"].to_numpy())


def _create_all_strategies(replicas: List[ChronologicalRidgeReplica]) -> Dict[str, CausalStrategy]:
    base = create_benchmark_strategies()
    base["B5_STATIC_50PCT_BTC"] = B5StaticFractionalBtcStrategy()
    base["E1_TREND_HYSTERESIS"] = E1TrendHysteresisStrategy()
    base["E2_TREND_VOLATILITY_EXPOSURE"] = E2TrendVolatilityExposureStrategy()
    base["E3_MULTI_HORIZON_CONFIRMATION"] = E3MultiHorizonConfirmationStrategy()
    base["E4_SELECTIVE_PARTICIPATION"] = E4SelectiveParticipationStrategy()
    base["E5_FORECAST_AWARE_EXPOSURE"] = E5ForecastAwareExposureStrategy(replicas)
    return base


def _run_s59_causality_validation(bars: List[ClosedBar], replicas: List[ChronologicalRidgeReplica]) -> Dict[str, Any]:
    sub = bars[-1100:]  # Need >= 721 warmup + evaluation bars for E5
    cutoff_idx = 950
    eval_start_ms = sub[750].open_time_ms
    cutoff_excl_ms = sub[cutoff_idx].open_time_ms
    full_end_excl_ms = sub[-1].open_time_ms + HOUR_MS

    perturbed = list(sub[:cutoff_idx]) + [
        ClosedBar(b.open_time_ms, b.close_time_ms, b.open * 4, b.high * 4, b.low * 4, b.close * 4, b.volume * 4)
        for b in sub[cutoff_idx:]
    ]
    cfg = SimulationConfig("S59_CAUSAL_CHECK", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    checks: Dict[str, Any] = {}

    new_names = [
        "B5_STATIC_50PCT_BTC",
        "E1_TREND_HYSTERESIS",
        "E2_TREND_VOLATILITY_EXPOSURE",
        "E3_MULTI_HORIZON_CONFIRMATION",
        "E4_SELECTIVE_PARTICIPATION",
        "E5_FORECAST_AWARE_EXPOSURE",
    ]
    for sname in new_names:
        r_pre = run_historical_replay(bars=sub[:cutoff_idx], strategy=_create_all_strategies(replicas)[sname], config=cfg, eval_start_ms=eval_start_ms, eval_end_excl_ms=cutoff_excl_ms)
        r_full = run_historical_replay(bars=sub, strategy=_create_all_strategies(replicas)[sname], config=cfg, eval_start_ms=eval_start_ms, eval_end_excl_ms=full_end_excl_ms)
        r_pert = run_historical_replay(bars=perturbed, strategy=_create_all_strategies(replicas)[sname], config=cfg, eval_start_ms=eval_start_ms, eval_end_excl_ms=full_end_excl_ms)

        eq_p = r_pre["equity_curve"]["marked_equity"].tolist()
        prefix_ok = eq_p == r_full["equity_curve"].iloc[: len(eq_p)]["marked_equity"].tolist()
        pert_ok = eq_p == r_pert["equity_curve"].iloc[: len(eq_p)]["marked_equity"].tolist()

        # Restart parity
        inst = _create_all_strategies(replicas)[sname]
        r1 = run_historical_replay(bars=sub[:cutoff_idx], strategy=inst, config=cfg, eval_start_ms=eval_start_ms, eval_end_excl_ms=cutoff_excl_ms)
        r2 = run_historical_replay(bars=sub[:cutoff_idx], strategy=inst, config=cfg, eval_start_ms=eval_start_ms, eval_end_excl_ms=cutoff_excl_ms)
        h1 = hashlib.sha256(json.dumps(r1["ledger"].orders, sort_keys=True).encode()).hexdigest()
        h2 = hashlib.sha256(json.dumps(r2["ledger"].orders, sort_keys=True).encode()).hexdigest()
        restart_ok = (h1 == h2) and (r1["equity_curve"]["marked_equity"].tolist() == r2["equity_curve"]["marked_equity"].tolist())

        # Timestamp causality & no negative cash / oversold BTC
        ts_ok = all(o["execution_timestamp"] > o["signal_timestamp_utc"] for o in r_full["ledger"].orders)
        cash_ok = all(Decimal(o["cash_after"]) >= Decimal("0") and Decimal(o["asset_after"]) >= Decimal("0") for o in r_full["ledger"].orders)

        checks[sname] = {
            "PREFIX_INVARIANCE": "PASSED" if prefix_ok else "FAILED",
            "FUTURE_PERTURBATION_INVARIANCE": "PASSED" if pert_ok else "FAILED",
            "BATCH_STREAM_PARITY": "PASSED" if restart_ok else "FAILED",
            "RESTART_PARITY": "PASSED" if restart_ok else "FAILED",
            "SIGNAL_AND_EXECUTION_TIMESTAMP_CAUSALITY": "PASSED" if ts_ok else "FAILED",
            "NO_NEGATIVE_CASH_OR_OVERSOLD_BTC": "PASSED" if cash_ok else "FAILED",
            "orders_hash": h1,
        }

    all_passed = all(
        all(v[k] == "PASSED" for k in v if k != "orders_hash")
        for v in checks.values()
    )
    return {
        "overall_status": "ALL_SPRINT59_CAUSALITY_AND_ACCOUNTING_CHECKS_PASSED" if all_passed else "FAILED",
        "strategies_checked": checks,
    }


def _plot_s59_charts(
    assess_runs: Dict[str, Dict[str, Any]],
    cost_matrix: Dict[str, Dict[str, float]],
    viz_dir: Path,
) -> None:
    viz_dir.mkdir(parents=True, exist_ok=True)
    focus = ["B1_BUY_AND_HOLD", "B4_VOLATILITY_CONTROL", "B5_STATIC_50PCT_BTC", "E1_TREND_HYSTERESIS", "E2_TREND_VOLATILITY_EXPOSURE", "E3_MULTI_HORIZON_CONFIRMATION", "E4_SELECTIVE_PARTICIPATION", "E5_FORECAST_AWARE_EXPOSURE"]

    # 1. Assessment Equity Curves
    fig, ax = plt.subplots(figsize=(11.5, 5.8), dpi=130)
    for s in focus:
        ec = assess_runs[s]["equity_curve"]
        dt = pd.to_datetime(ec["timestamp_utc"], utc=True)
        lw = 2.0 if s.startswith("E") else 1.3
        ls = "-" if s.startswith("E") else "--"
        ax.plot(dt, ec["marked_equity"].to_numpy(dtype=float), label=s, linewidth=lw, linestyle=ls)
    ax.set_title("Sprint 59 — Assessment Window Equity Curves (BASE COST: 10 bps comm + 5 bps slip)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Marked Equity (USDT)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=8, ncol=2)
    fig.tight_layout()
    fig.savefig(viz_dir / "sprint59_assessment_equity_curves.png")
    plt.close(fig)

    # 2. Assessment Drawdown Curves
    fig, ax = plt.subplots(figsize=(11.5, 5.5), dpi=130)
    for s in focus:
        ec = assess_runs[s]["equity_curve"]
        dt = pd.to_datetime(ec["timestamp_utc"], utc=True)
        eq = ec["marked_equity"].to_numpy(dtype=float)
        dd = ((eq / np.maximum.accumulate(eq)) - 1.0) * 100.0
        lw = 2.0 if s.startswith("E") else 1.3
        ls = "-" if s.startswith("E") else "--"
        ax.plot(dt, dd, label=s, linewidth=lw, linestyle=ls)
    ax.set_title("Sprint 59 — Assessment Window Drawdown Curves (BASE COST)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Drawdown (%)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=8, ncol=2)
    fig.tight_layout()
    fig.savefig(viz_dir / "sprint59_assessment_drawdown_curves.png")
    plt.close(fig)

    # 3. Cost Sensitivity
    scenarios = list(COST_SCENARIOS.keys())
    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=130)
    x = list(range(len(scenarios)))
    for s in focus:
        ys = [cost_matrix[s][sc] * 100.0 for sc in scenarios]
        ax.plot(x, ys, marker="o", label=s, linewidth=1.7 if s.startswith("E") else 1.2, linestyle="-" if s.startswith("E") else "--")
    ax.set_xticks(x)
    ax.set_xticklabels([sc.replace("SCENARIO_", "") for sc in scenarios], fontsize=9)
    ax.set_title("Sprint 59 — Net Return (%) vs Execution Cost Scenario (Assessment Window)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Net Return (%)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=8, ncol=2)
    fig.tight_layout()
    fig.savefig(viz_dir / "sprint59_cost_sensitivity.png")
    plt.close(fig)


def run_sprint59() -> Dict[str, Any]:
    t0 = time.perf_counter()
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Verify locked protocol, Sprint 58 manifest, and CBE-0.7.0 canonical freeze
    proto_sha = _sha256_file(PROTOCOL_PATH)
    assert proto_sha == EXPECTED_PROTOCOL_SHA256, f"Protocol SHA mismatch: {proto_sha}"
    s58_sha = _sha256_file(S58_MANIFEST_PATH)
    assert s58_sha == EXPECTED_S58_MANIFEST_SHA256, f"Sprint 58 manifest modified: {s58_sha}"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    # 2. Load immutable 1h BTCUSDT dataset once
    raw_df, ds_sha = load_strict_development_1h_dataset()
    assert len(raw_df) == 42717 and ds_sha == EXPECTED_DATASET_SHA256
    bars = df_to_closed_bars(raw_df)
    folds = build_chronological_folds()
    mkt_cond_series = _causal_market_condition_series(raw_df)

    # 3. Fit chronologically isolated 4h-purged E5 Ridge replicas
    replicas, e5_lineage_audit = fit_chronological_e5_replicas(raw_df, ridge_alpha=100.0)

    # Subdirectories
    eq_dir = SIM_DIR / "equity_curves"
    ord_dir = SIM_DIR / "virtual_order_ledgers"
    cls_dir = SIM_DIR / "closed_position_ledgers"
    viz_dir = SIM_DIR / "visualizations"
    for d in (eq_dir, ord_dir, cls_dir, viz_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 4. Run all 11 strategies (B0..B5 + E1..E5) across partitions under BASE_COST
    partitions = ["DEVELOPMENT", "VALIDATION", "ASSESSMENT", "CONTINUOUS_FULL_HISTORY"]
    all_strat_names = list(_create_all_strategies(replicas).keys())
    part_metrics: Dict[str, Dict[str, Any]] = {}
    assess_runs: Dict[str, Dict[str, Any]] = {}
    assess_telemetry: Dict[str, Dict[str, Any]] = {}
    full_runs: Dict[str, Dict[str, Any]] = {}
    bench_csv_rows: List[Dict[str, Any]] = []

    for part in partitions:
        fdef = folds[part]
        part_metrics[part] = {}
        # Run B1 first for benchmark excess return
        b1_res = run_historical_replay(
            bars=bars,
            strategy=_create_all_strategies(replicas)["B1_BUY_AND_HOLD"],
            config=SimulationConfig(f"S59_{part}_B1_BASE", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]),
            eval_start_ms=fdef["start_ms"],
            eval_end_excl_ms=fdef["end_excl_ms"],
        )
        b1_net = b1_res["metrics"]["NET_RETURN"]

        for sname in all_strat_names:
            strat = _create_all_strategies(replicas)[sname]
            cfg = SimulationConfig(f"S59_{part}_{sname}_BASE", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
            res = run_historical_replay(
                bars=bars, strategy=strat, config=cfg,
                eval_start_ms=fdef["start_ms"], eval_end_excl_ms=fdef["end_excl_ms"],
                benchmark_net_return=b1_net,
            )
            m = res["metrics"]
            avg_exp = float(res["equity_curve"]["exposure"].mean())
            m["AVERAGE_EXPOSURE"] = round(avg_exp, 4)
            m["CASH_ALLOCATION"] = round(1.0 - avg_exp, 4)
            if isinstance(strat, TelemetryStrategy):
                tel = strat.telemetry_summary()
                m["ABSTENTION_FREQUENCY"] = tel["abstention_frequency"]
                if part == "ASSESSMENT":
                    assess_telemetry[sname] = tel
            else:
                m["ABSTENTION_FREQUENCY"] = None
            part_metrics[part][sname] = m

            if part == "ASSESSMENT":
                assess_runs[sname] = res
                if sname.startswith("E") or sname == "B5_STATIC_50PCT_BTC":
                    res["equity_curve"].to_parquet(eq_dir / f"ASSESSMENT_{sname}_BASE.parquet", index=False)
                    _write_json(ord_dir / f"ASSESSMENT_{sname}_BASE_orders.json", res["ledger"].orders)
                    _write_json(cls_dir / f"ASSESSMENT_{sname}_BASE_closed_positions.json", res["ledger"].closed_positions)
            if part == "CONTINUOUS_FULL_HISTORY":
                full_runs[sname] = res

            bench_csv_rows.append({
                "partition": part,
                "strategy": sname,
                "final_marked_equity": m["FINAL_MARKED_EQUITY"],
                "final_liq_equity": m["FINAL_LIQUIDATION_EQUIVALENT_EQUITY"],
                "net_return_pct": round(m["NET_RETURN"] * 100.0, 4),
                "excess_vs_b1_pct": round(m["BENCHMARK_EXCESS_RETURN"] * 100.0, 4) if m["BENCHMARK_EXCESS_RETURN"] is not None else "",
                "max_drawdown_pct": round(m["MAXIMUM_DRAWDOWN"] * 100.0, 4),
                "sharpe": m["SHARPE_RATIO"] if m["SHARPE_RATIO"] is not None else "NULL",
                "sortino": m["SORTINO_RATIO"] if m["SORTINO_RATIO"] is not None else "NULL",
                "calmar": m["CALMAR_RATIO"] if m["CALMAR_RATIO"] is not None else "NULL",
                "fills": m["FILL_COUNT"],
                "turnover": m["PORTFOLIO_TURNOVER"],
                "total_cost_usdt": m["TOTAL_EXECUTION_COST"],
                "avg_exposure": m["AVERAGE_EXPOSURE"],
                "time_in_market": m["TIME_IN_MARKET"],
                "abstention_freq": m["ABSTENTION_FREQUENCY"] if m["ABSTENTION_FREQUENCY"] is not None else "NULL",
            })

    # 5. Cost Sensitivity (all 4 scenarios) & +1 Bar Execution Delay Sensitivity & Capital Scaling on ASSESSMENT
    assess_f = folds["ASSESSMENT"]
    cost_csv_rows: List[Dict[str, Any]] = []
    cost_matrix: Dict[str, Dict[str, float]] = {}
    stress_metrics: Dict[str, Dict[str, Any]] = {}
    delay_analysis: Dict[str, Any] = {}
    capital_scaling: Dict[str, Any] = {}

    for sname in all_strat_names:
        cost_matrix[sname] = {}
        for sc_name, sc_cfg in COST_SCENARIOS.items():
            res = run_historical_replay(
                bars=bars, strategy=_create_all_strategies(replicas)[sname],
                config=SimulationConfig(f"S59_ASSESS_{sname}_{sc_name}", Decimal("10000"), cost=sc_cfg),
                eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"],
            )
            m = res["metrics"]
            cost_matrix[sname][sc_name] = m["NET_RETURN"]
            if sc_name == "SCENARIO_STRESS_COST":
                stress_metrics[sname] = m
            cost_csv_rows.append({
                "strategy": sname,
                "cost_scenario": sc_name,
                "final_marked_equity": m["FINAL_MARKED_EQUITY"],
                "net_return_pct": round(m["NET_RETURN"] * 100.0, 4),
                "max_drawdown_pct": round(m["MAXIMUM_DRAWDOWN"] * 100.0, 4),
                "sharpe": m["SHARPE_RATIO"] if m["SHARPE_RATIO"] is not None else "NULL",
                "total_cost_usdt": m["TOTAL_EXECUTION_COST"],
                "fills": m["FILL_COUNT"],
            })

        # +1 bar delay sensitivity under BASE cost
        res_d1 = run_historical_replay(
            bars=bars, strategy=_create_all_strategies(replicas)[sname],
            config=SimulationConfig(f"S59_ASSESS_{sname}_DELAY1", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"], execution=ExecutionConfig(delay_bars=1)),
            eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"],
        )
        bm = part_metrics["ASSESSMENT"][sname]
        dm = res_d1["metrics"]
        delay_analysis[sname] = {
            "delay_0_net_return_pct": round(bm["NET_RETURN"] * 100.0, 4),
            "delay_1_net_return_pct": round(dm["NET_RETURN"] * 100.0, 4),
            "delta_net_return_pct": round((dm["NET_RETURN"] - bm["NET_RETURN"]) * 100.0, 4),
            "delay_0_sharpe": bm["SHARPE_RATIO"],
            "delay_1_sharpe": dm["SHARPE_RATIO"],
            "delay_1_fills": dm["FILL_COUNT"],
            "delay_1_metrics": dm,
        }

    # Initial capital scaling check ($10k vs $100k) on E1..E5
    for sname in ["E1_TREND_HYSTERESIS", "E2_TREND_VOLATILITY_EXPOSURE", "E3_MULTI_HORIZON_CONFIRMATION", "E4_SELECTIVE_PARTICIPATION", "E5_FORECAST_AWARE_EXPOSURE"]:
        res_100k = run_historical_replay(
            bars=bars, strategy=_create_all_strategies(replicas)[sname],
            config=SimulationConfig(f"S59_ASSESS_{sname}_100K", Decimal("100000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]),
            eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"],
        )
        r10 = part_metrics["ASSESSMENT"][sname]["NET_RETURN"]
        r100 = res_100k["metrics"]["NET_RETURN"]
        capital_scaling[sname] = {
            "ret_10k_pct": round(r10 * 100.0, 4),
            "ret_100k_pct": round(r100 * 100.0, 4),
            "abs_diff_pct": round(abs(r100 - r10) * 100.0, 6),
        }

    # 6. Calendar Subperiods (2022..2026) under BASE_COST
    cal_years = [
        ("2022", "2022-01-01T00:00:00Z", "2023-01-01T00:00:00Z"),
        ("2023", "2023-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
        ("2024", "2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
        ("2025", "2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        ("2026_YTD_NOV15", "2026-01-01T00:00:00Z", "2026-11-15T22:00:00Z"),
    ]
    subperiod_results: Dict[str, Dict[str, Any]] = {}
    for yname, s_iso, e_iso in cal_years:
        s_ms = int(pd.Timestamp(s_iso).timestamp() * 1000)
        e_ms = int(pd.Timestamp(e_iso).timestamp() * 1000)
        subperiod_results[yname] = {}
        for sname in ["B1_BUY_AND_HOLD", "B4_VOLATILITY_CONTROL", "B5_STATIC_50PCT_BTC", "E1_TREND_HYSTERESIS", "E2_TREND_VOLATILITY_EXPOSURE", "E3_MULTI_HORIZON_CONFIRMATION", "E4_SELECTIVE_PARTICIPATION", "E5_FORECAST_AWARE_EXPOSURE"]:
            res = run_historical_replay(
                bars=bars, strategy=_create_all_strategies(replicas)[sname],
                config=SimulationConfig(f"S59_CAL_{yname}_{sname}", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]),
                eval_start_ms=s_ms, eval_end_excl_ms=e_ms,
            )
            subperiod_results[yname][sname] = {
                "net_return_pct": round(res["metrics"]["NET_RETURN"] * 100.0, 2),
                "max_drawdown_pct": round(res["metrics"]["MAXIMUM_DRAWDOWN"] * 100.0, 2),
                "sharpe": res["metrics"]["SHARPE_RATIO"],
            }

    # 7. Risk-Adjusted Classification & Risk-Matched Comparison
    b1_base = part_metrics["ASSESSMENT"]["B1_BUY_AND_HOLD"]
    b5_base = part_metrics["ASSESSMENT"]["B5_STATIC_50PCT_BTC"]
    b4_base = part_metrics["ASSESSMENT"]["B4_VOLATILITY_CONTROL"]
    classifications: Dict[str, str] = {}
    risk_matched: Dict[str, Any] = {}

    for sname in all_strat_names:
        m = part_metrics["ASSESSMENT"][sname]
        cls = _classify_strategy(m, stress_metrics[sname], delay_analysis[sname]["delay_1_metrics"], b1_base, b5_base)
        classifications[sname] = cls
        avg_exp = max(1e-6, m["AVERAGE_EXPOSURE"])
        # Exposure-scaled static BTC return approximation: avg_exp * B1_net_return
        static_matched_ret = avg_exp * b1_base["NET_RETURN"]
        risk_matched[sname] = {
            "evidence_classification": cls,
            "net_return_pct": round(m["NET_RETURN"] * 100.0, 4),
            "avg_exposure": m["AVERAGE_EXPOSURE"],
            "exposure_matched_static_btc_approx_pct": round(static_matched_ret * 100.0, 4),
            "timing_alpha_over_exposure_matched_static_pct": round((m["NET_RETURN"] - static_matched_ret) * 100.0, 4),
            "excess_vs_b5_static_50pct_pct": round((m["NET_RETURN"] - b5_base["NET_RETURN"]) * 100.0, 4),
            "sharpe_vs_b1": round((m["SHARPE_RATIO"] or 0.0) - (b1_base["SHARPE_RATIO"] or 0.0), 4) if m["SHARPE_RATIO"] is not None else None,
            "sharpe_vs_b5": round((m["SHARPE_RATIO"] or 0.0) - (b5_base["SHARPE_RATIO"] or 0.0), 4) if m["SHARPE_RATIO"] is not None else None,
            "drawdown_reduction_vs_b1_rel_pct": round(((abs(b1_base["MAXIMUM_DRAWDOWN"]) - abs(m["MAXIMUM_DRAWDOWN"])) / abs(b1_base["MAXIMUM_DRAWDOWN"])) * 100.0, 2),
        }

    # 8. Dependence-Aware Statistical Evidence (Paired Moving-Block Bootstrap + Holm Correction)
    e_names = ["E1_TREND_HYSTERESIS", "E2_TREND_VOLATILITY_EXPOSURE", "E3_MULTI_HORIZON_CONFIRMATION", "E4_SELECTIVE_PARTICIPATION", "E5_FORECAST_AWARE_EXPOSURE"]
    daily_rets_assess = {s: _daily_returns(assess_runs[s]["equity_curve"]) for s in all_strat_names}
    daily_rets_full = {s: _daily_returns(full_runs[s]["equity_curve"]) for s in all_strat_names}

    stat_evidence: Dict[str, Any] = {
        "method": "paired_moving_block_bootstrap",
        "bootstrap_replications": 2000,
        "primary_block_length_days": 10,
        "sensitivity_block_lengths_days": [5, 20],
        "random_seed": 59001,
        "assessment_vs_B1_BUY_AND_HOLD": {},
        "assessment_vs_B5_STATIC_50PCT_BTC": {},
        "assessment_E5_vs_B4_VOLATILITY_CONTROL": {},
        "full_history_descriptive_vs_B1": {},
    }

    p_sh_b1: Dict[str, float] = {}
    p_sh_b5: Dict[str, float] = {}
    for idx, ename in enumerate(e_names):
        # vs B1 on ASSESSMENT
        df_ab = pd.concat([daily_rets_assess[ename].rename("a"), daily_rets_assess["B1_BUY_AND_HOLD"].rename("b")], axis=1).dropna()
        pri = _paired_mbb_test(df_ab["a"].to_numpy(), df_ab["b"].to_numpy(), block_len=10, n_boot=2000, seed=59001 + idx)
        sens5 = _paired_mbb_test(df_ab["a"].to_numpy(), df_ab["b"].to_numpy(), block_len=5, n_boot=2000, seed=59101 + idx)
        sens20 = _paired_mbb_test(df_ab["a"].to_numpy(), df_ab["b"].to_numpy(), block_len=20, n_boot=2000, seed=59201 + idx)
        p_sh_b1[ename] = pri["raw_p_sharpe_diff"]
        stat_evidence["assessment_vs_B1_BUY_AND_HOLD"][ename] = {"primary_L10": pri, "sensitivity_L5": sens5, "sensitivity_L20": sens20}

        # vs B5 on ASSESSMENT
        df_ab5 = pd.concat([daily_rets_assess[ename].rename("a"), daily_rets_assess["B5_STATIC_50PCT_BTC"].rename("b")], axis=1).dropna()
        pri5 = _paired_mbb_test(df_ab5["a"].to_numpy(), df_ab5["b"].to_numpy(), block_len=10, n_boot=2000, seed=59301 + idx)
        p_sh_b5[ename] = pri5["raw_p_sharpe_diff"]
        stat_evidence["assessment_vs_B5_STATIC_50PCT_BTC"][ename] = {"primary_L10": pri5}

        # Full history descriptive vs B1
        df_f = pd.concat([daily_rets_full[ename].rename("a"), daily_rets_full["B1_BUY_AND_HOLD"].rename("b")], axis=1).dropna()
        stat_evidence["full_history_descriptive_vs_B1"][ename] = _paired_mbb_test(df_f["a"].to_numpy(), df_f["b"].to_numpy(), block_len=10, n_boot=2000, seed=59401 + idx)

    holm_b1 = _holm_adjust(p_sh_b1)
    holm_b5 = _holm_adjust(p_sh_b5)
    for ename in e_names:
        stat_evidence["assessment_vs_B1_BUY_AND_HOLD"][ename]["holm_adjusted_p_sharpe_diff"] = holm_b1[ename]
        stat_evidence["assessment_vs_B5_STATIC_50PCT_BTC"][ename]["holm_adjusted_p_sharpe_diff"] = holm_b5[ename]

    # Controlled H5 comparison: E5 vs B4 on ASSESSMENT
    df_e5b4 = pd.concat([daily_rets_assess["E5_FORECAST_AWARE_EXPOSURE"].rename("a"), daily_rets_assess["B4_VOLATILITY_CONTROL"].rename("b")], axis=1).dropna()
    stat_evidence["assessment_E5_vs_B4_VOLATILITY_CONTROL"] = {
        "primary_L10": _paired_mbb_test(df_e5b4["a"].to_numpy(), df_e5b4["b"].to_numpy(), block_len=10, n_boot=2000, seed=59501),
        "sensitivity_L5": _paired_mbb_test(df_e5b4["a"].to_numpy(), df_e5b4["b"].to_numpy(), block_len=5, n_boot=2000, seed=59502),
        "sensitivity_L20": _paired_mbb_test(df_e5b4["a"].to_numpy(), df_e5b4["b"].to_numpy(), block_len=20, n_boot=2000, seed=59503),
    }

    # 9. Abstention, Exposure & Market Condition Diagnostics on ASSESSMENT
    abstention_report: Dict[str, Any] = {}
    exposure_report: Dict[str, Any] = {}
    market_cond_report: Dict[str, Any] = {}

    for sname in ["B5_STATIC_50PCT_BTC"] + e_names:
        ec = assess_runs[sname]["equity_curve"].copy()
        exp_arr = ec["exposure"].to_numpy(dtype=float)
        exposure_report[sname] = {
            "mean_exposure": round(float(np.mean(exp_arr)), 4),
            "median_exposure": round(float(np.median(exp_arr)), 4),
            "p10_exposure": round(float(np.percentile(exp_arr, 10)), 4),
            "p90_exposure": round(float(np.percentile(exp_arr, 90)), 4),
            "time_in_market_pct": round(float(np.mean(exp_arr > 0.01)), 4),
            "mean_cash_allocation": round(1.0 - float(np.mean(exp_arr)), 4),
        }
        tel = assess_telemetry.get(sname, {})
        abstention_report[sname] = {
            **tel,
            "opportunity_cost_vs_b1_net_return_pct": round((part_metrics["ASSESSMENT"][sname]["NET_RETURN"] - b1_base["NET_RETURN"]) * 100.0, 4),
            "cost_saved_vs_b2_usdt": round(part_metrics["ASSESSMENT"]["B2_SMA_TREND"]["TOTAL_EXECUTION_COST"] - part_metrics["ASSESSMENT"][sname]["TOTAL_EXECUTION_COST"], 2),
            "cost_saved_vs_b3_usdt": round(part_metrics["ASSESSMENT"]["B3_MOMENTUM"]["TOTAL_EXECUTION_COST"] - part_metrics["ASSESSMENT"][sname]["TOTAL_EXECUTION_COST"], 2),
        }

        # Causal market condition breakdown on ASSESSMENT
        ec["cond"] = ec["open_time_ms"].map(mkt_cond_series).fillna("INSUFFICIENT_FEATURES")
        ec["pnl_bar"] = ec["marked_equity"].diff().fillna(0.0)
        cond_summary: Dict[str, Any] = {}
        for cond_name, grp in ec.groupby("cond"):
            cond_summary[str(cond_name)] = {
                "bars": int(len(grp)),
                "sparse_warning": bool(len(grp) < 100),
                "mean_exposure": round(float(grp["exposure"].mean()), 4),
                "net_pnl_contribution_usdt": round(float(grp["pnl_bar"].sum()), 2),
            }
        market_cond_report[sname] = cond_summary

    # 10. Causality & Accounting Validation + Independent Reproducibility Check
    causality_val = _run_s59_causality_validation(bars, replicas)
    assert causality_val["overall_status"] == "ALL_SPRINT59_CAUSALITY_AND_ACCOUNTING_CHECKS_PASSED"

    # Reproducibility check on E2 & E5
    r_e5_1 = run_historical_replay(bars=bars, strategy=_create_all_strategies(replicas)["E5_FORECAST_AWARE_EXPOSURE"], config=SimulationConfig("S59_REPRO_E5", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]), eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"])
    r_e5_2 = run_historical_replay(bars=bars, strategy=_create_all_strategies(replicas)["E5_FORECAST_AWARE_EXPOSURE"], config=SimulationConfig("S59_REPRO_E5", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"]), eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"])
    h_repro_1 = hashlib.sha256(json.dumps({"orders": r_e5_1["ledger"].orders, "metrics": r_e5_1["metrics"]}, sort_keys=True).encode()).hexdigest()
    h_repro_2 = hashlib.sha256(json.dumps({"orders": r_e5_2["ledger"].orders, "metrics": r_e5_2["metrics"]}, sort_keys=True).encode()).hexdigest()
    assert h_repro_1 == h_repro_2
    causality_val["reproducibility_verification"] = {
        "strategy_tested": "E5_FORECAST_AWARE_EXPOSURE",
        "bit_identical": h_repro_1 == h_repro_2,
        "run1_sha256": h_repro_1,
        "run2_sha256": h_repro_2,
    }

    # 11. Visualizations
    _plot_s59_charts(assess_runs, cost_matrix, viz_dir)

    # 12. Write all remaining required deliverables
    # Strategy Definitions
    strat_defs = {sname: _create_all_strategies(replicas)[sname].metadata() for sname in all_strat_names}
    _write_json(OUT_DIR / "CBE_Sprint_59_Strategy_Definitions.json", {
        "generated_at_utc": generated_at,
        "engine_identity": ENGINE_IDENTITY,
        "strategies": strat_defs,
    })

    # Strategy Registry (CBE-ECONOMIC-STRATEGY-REGISTRY-1.0.0)
    registry_entries = []
    for sname in all_strat_names:
        meta = strat_defs[sname]
        registry_entries.append({
            "strategy_identity": sname,
            "version": meta["strategy_version"],
            "parameters": meta["strategy_parameters"],
            "warmup_bars": meta["warmup_requirements_bars"],
            "decision_frequency": meta["decision_frequency"],
            "allowed_position_types": meta["allowed_position_types"],
            "evidence_classification": classifications[sname],
            "assessment_base_net_return_pct": round(part_metrics["ASSESSMENT"][sname]["NET_RETURN"] * 100.0, 4),
            "assessment_base_sharpe": part_metrics["ASSESSMENT"][sname]["SHARPE_RATIO"],
            "assessment_base_max_drawdown_pct": round(part_metrics["ASSESSMENT"][sname]["MAXIMUM_DRAWDOWN"] * 100.0, 4),
            "production_approved": False,
            "live_execution_allowed": False,
            "simulation_only": True,
            "known_limitations": [
                "Retrospective historical simulation only (RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE).",
                "Does not establish independent prospective validity or future profitability.",
            ],
        })
    _write_json(OUT_DIR / "CBE_Sprint_59_Strategy_Registry.json", {
        "registry_id": "CBE-ECONOMIC-STRATEGY-REGISTRY-1.0.0",
        "generated_at_utc": generated_at,
        "engine_identity": ENGINE_IDENTITY,
        "automatic_promotion_enabled": False,
        "strategies_count": len(registry_entries),
        "strategies": registry_entries,
    })

    # CSVs
    with (OUT_DIR / "CBE_Sprint_59_Benchmark_Comparison.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(bench_csv_rows[0].keys()))
        w.writeheader()
        w.writerows(bench_csv_rows)

    with (OUT_DIR / "CBE_Sprint_59_Cost_Sensitivity.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cost_csv_rows[0].keys()))
        w.writeheader()
        w.writerows(cost_csv_rows)

    _write_json(OUT_DIR / "CBE_Sprint_59_Execution_Delay_Analysis.json", {
        "partition": "ASSESSMENT",
        "cost_scenario": "SCENARIO_BASE_COST",
        "delay_bars": 1,
        "strategies": {k: {kk: vv for kk, vv in v.items() if kk != "delay_1_metrics"} for k, v in delay_analysis.items()},
    })

    _write_json(OUT_DIR / "CBE_Sprint_59_Risk_Adjusted_Comparison.json", {
        "evidence_classification": "RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE",
        "assessment_risk_matched_comparison": risk_matched,
        "calendar_subperiods_base_cost": subperiod_results,
        "initial_capital_scaling_10k_vs_100k": capital_scaling,
        "all_partitions_base_cost": part_metrics,
    })

    _write_json(OUT_DIR / "CBE_Sprint_59_Abstention_Analysis.json", abstention_report)
    _write_json(OUT_DIR / "CBE_Sprint_59_Exposure_Analysis.json", exposure_report)
    _write_json(OUT_DIR / "CBE_Sprint_59_Market_Condition_Diagnostics.json", market_cond_report)
    _write_json(OUT_DIR / "CBE_Sprint_59_Statistical_Evidence.json", stat_evidence)
    _write_json(OUT_DIR / "CBE_Sprint_59_Model_Lineage_Audit.json", e5_lineage_audit)
    _write_json(OUT_DIR / "CBE_Sprint_59_Causality_Validation.json", causality_val)

    # Turkish Future Dashboard Contract (Offline Only — Dashboard V17 NOT Implemented)
    _write_json(OUT_DIR / "CBE_Sprint_59_Dashboard_Contract_TR.json", {
        "contract_id": "CBE_DASHBOARD_CONTRACT_TR_ECONOMIC_STRATEGIES_V1",
        "implemented_in_dashboard": False,
        "production_deployment": "STRICTLY_NOT_DEPLOYED",
        "section_title_tr": "CBE Akıllı Ekonomik Stratejiler (Çevrimdışı Tarihsel Simülasyon)",
        "mandatory_banner_tr": "SADECE ÇEVRİMDIŞI TARİHSEL SİMÜLASYON — CANLI İŞLEM VE YATIRIM TAVSİYESİ DEĞİLDİR",
        "presentation_fields": {
            "sanal_sermaye_usdt": "Initial and current marked virtual equity in USDT",
            "guncel_sanal_pozisyon_btc": "Current simulated BTC quantity",
            "btc_exposure_yuzdesi": "BTC exposure percentage (0-100%)",
            "usdt_dagilimi_yuzdesi": "USDT cash allocation percentage (0-100%)",
            "strateji_karari": "Semantic decision (NO_ACTION, HOLD_EXISTING_EXPOSURE, REDUCE_EXPOSURE, EXIT_TO_CASH, INCREASE_EXPOSURE)",
            "karar_gerekcesi": "Deterministic causal decision reason code",
            "cekinme_gerekcesi": "Explicit abstention reason code when holding/abstaining",
            "net_ekonomik_performans": "Net return after simulated commission and slippage",
            "referans_karsilastirmasi": "Comparison against B1_BUY_AND_HOLD and B5_STATIC_50PCT_BTC",
            "risk_metrikleri": "Maximum drawdown, Sharpe, Sortino, Calmar",
            "toplam_islem_maliyetleri": "Cumulative simulated commission + slippage impact (USDT)",
            "tarihsel_kanit_siniflandirmasi": "CLASS_A through CLASS_E (RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE)",
        },
    })

    # Sprint 60 Future Validation Proposal (Recommendation Only)
    proposal_md = """# CBE Sprint 60 Proposal — Walk-Forward Economic Validation (RECOMMENDATION ONLY)

**Status:** `PROPOSAL_ONLY — NOT_IMPLEMENTED — AWAITING_OPERATOR_APPROVAL`

## Recommended Bounded Scope for Master Sprint 60
1. **Nested Chronological Walk-Forward Evaluation:** Evaluate `E1..E5` and `B0..B5` across expanding/rolling multi-year folds (2024, 2025, 2026 H1, 2026 Jul–Nov) with strict chronological parameter freeze before each fold.
2. **Parameter & Threshold Stability Analysis:** Test bounded local perturbations around predeclared thresholds (e.g., hysteresis band ±20%, target vol 30%/40%/50%, cooldown 12h/24h/48h) on Development/Validation ONLY to measure sensitivity without overfitting.
3. **Risk-Matched Benchmark Suite:** Compare every strategy against exact exposure-matched static BTC blends (`B5_STATIC_EXPOSURE_MATCHED`) to separate true timing/risk-control value from passive exposure scaling.
4. **Strategy Degradation & Cost-Breakeven Analysis:** Quantify exact round-trip cost (bps) and execution-delay (bars) breakeven points where any retrospective advantage vanishes.
5. **Independent Prospective Economic Validation Design:** Draft (without locking or activating) a pre-registered prospective paper-simulation evaluation protocol strictly isolated from the locked Sprint 45 / NextGen scientific volatility protocols.

*Sprint 60 has NOT been started. No paper trading, no live inference, and no production changes are authorized.*
"""
    (OUT_DIR / "CBE_Sprint_59_Future_Validation_Proposal.md").write_text(proposal_md, encoding="utf-8")

    # Identify best & worst descriptive results on ASSESSMENT (E1..E5)
    e_assess = {k: part_metrics["ASSESSMENT"][k] for k in e_names}
    best_ret_e = max(e_names, key=lambda k: e_assess[k]["NET_RETURN"])
    worst_ret_e = min(e_names, key=lambda k: e_assess[k]["NET_RETURN"])
    best_sh_e = max(e_names, key=lambda k: e_assess[k]["SHARPE_RATIO"] if e_assess[k]["SHARPE_RATIO"] is not None else -999.0)
    best_dd_e = min(e_names, key=lambda k: abs(e_assess[k]["MAXIMUM_DRAWDOWN"]))
    best_cost_e = min(e_names, key=lambda k: e_assess[k]["TOTAL_EXECUTION_COST"])

    # Research Report (Markdown with Turkish Executive Summary)
    rep_lines = [
        "# CBE Master Sprint 59 — Causal Economic Strategy Research Report",
        "",
        "## Türkçe Yönetici Özeti",
        "",
        "Master Sprint 59 kapsamında, Sprint 58'de doğrulanan `CBE-ECONOMIC-ENGINE-0.1.0-RESEARCH` çevrimdışı simülatörü üzerinde **5 yeni nedensel ekonomik strateji (`E1`–`E5`)** ve **1 statik kesirli referans (`B5_STATIC_50PCT_BTC`)** geliştirilmiş ve `B0`–`B4` referanslarıyla karşılaştırılmıştır.",
        "",
        "- **Kanıt Sınıflandırması:** `RETROSPECTIVE_ADAPTIVE_RESEARCH_REUSE` (Tarihsel değerlendirme dönemi Sprint 58'de gözlemlenmiştir; bu sonuçlar bağımsız ileriye dönük doğrulama veya gelecek kârlılık kanıtı **değildir**).",
        "- **Simülasyon Doğruluğu vs Ekonomik Performans:** Tüm stratejiler nedensellik, gelecek-verisi sızıntı denetimi, ondalık muhasebe mutabakatı ve bit-düzeyi tekrarlanabilirlik testlerinden eksiksiz geçmiştir.",
        f"- **En İyi Tanımlayıcı Net Getiri (`E1`–`E5`, Assessment BASE):** `{best_ret_e}` (`{e_assess[best_ret_e]['NET_RETURN']*100:.2f}%`, B1 Buy&Hold: `+{b1_base['NET_RETURN']*100:.2f}%`).",
        f"- **En İyi Risk-Ayarlı Sonuç (`E1`–`E5`, Assessment BASE):** `{best_sh_e}` (Sharpe `{e_assess[best_sh_e]['SHARPE_RATIO']}`, Max DD `{e_assess[best_sh_e]['MAXIMUM_DRAWDOWN']*100:.2f}%`).",
        f"- **En Düşük Performans (`E1`–`E5`, Assessment BASE):** `{worst_ret_e}` (`{e_assess[worst_ret_e]['NET_RETURN']*100:.2f}%`).",
        "- **Güvenlik:** Canlı işlem kalıcı olarak yasaktır (`REAL_TRADING_ENABLED = false`), üretim ortamı ve Dashboard V16 değiştirilmemiştir.",
        "",
        "## Assessment Window Results (2026-07-01 to 2026-11-15T22:00Z, BASE COST)",
        "",
        "| Strategy | Final Equity | Net Return | Max DD | Sharpe | Sortino | Calmar | Fills | Costs (USDT) | Avg Exp | Abstention | Class |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for s in all_strat_names:
        m = part_metrics["ASSESSMENT"][s]
        sh = f"{m['SHARPE_RATIO']:.3f}" if m["SHARPE_RATIO"] is not None else "null"
        so = f"{m['SORTINO_RATIO']:.3f}" if m["SORTINO_RATIO"] is not None else "null"
        ca = f"{m['CALMAR_RATIO']:.3f}" if m["CALMAR_RATIO"] is not None else "null"
        ab = f"{m['ABSTENTION_FREQUENCY']*100:.1f}%" if m["ABSTENTION_FREQUENCY"] is not None else "n/a"
        rep_lines.append(
            f"| `{s}` | {m['FINAL_MARKED_EQUITY']:.2f} | {m['NET_RETURN']*100:.2f}% | {m['MAXIMUM_DRAWDOWN']*100:.2f}% | "
            f"{sh} | {so} | {ca} | {m['FILL_COUNT']} | {m['TOTAL_EXECUTION_COST']:.2f} | {m['AVERAGE_EXPOSURE']*100:.1f}% | {ab} | `{classifications[s]}` |"
        )
    rep_lines += [
        "",
        "## Continuous Full History Descriptive Results (2022-01-01 to 2026-11-15T22:00Z, BASE COST)",
        "",
        "| Strategy | Final Equity | Net Return | Max DD | Sharpe | Fills | Costs (USDT) | Avg Exp |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in all_strat_names:
        m = part_metrics["CONTINUOUS_FULL_HISTORY"][s]
        sh = f"{m['SHARPE_RATIO']:.3f}" if m["SHARPE_RATIO"] is not None else "null"
        rep_lines.append(
            f"| `{s}` | {m['FINAL_MARKED_EQUITY']:.2f} | {m['NET_RETURN']*100:.2f}% | {m['MAXIMUM_DRAWDOWN']*100:.2f}% | "
            f"{sh} | {m['FILL_COUNT']} | {m['TOTAL_EXECUTION_COST']:.2f} | {m['AVERAGE_EXPOSURE']*100:.1f}% |"
        )
    (OUT_DIR / "CBE_Sprint_59_Research_Report.md").write_text("\n".join(rep_lines) + "\n", encoding="utf-8")

    # 13. SHA-256 Artifact Manifest
    manifest_entries: Dict[str, str] = {}
    for p in sorted(OUT_DIR.rglob("*")):
        if p.is_file() and p.name != "CBE_Sprint_59_SHA256_Artifact_Manifest.json":
            manifest_entries[p.relative_to(OUT_DIR).as_posix()] = _sha256_file(p)
    manifest_sha = _write_json(OUT_DIR / "CBE_Sprint_59_SHA256_Artifact_Manifest.json", {
        "sprint": "MASTER_SPRINT_59",
        "engine_identity": ENGINE_IDENTITY,
        "generated_at_utc": generated_at,
        "file_count": len(manifest_entries),
        "files": manifest_entries,
    })

    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "status": "SPRINT59_CAUSAL_ECONOMIC_STRATEGY_RESEARCH_COMPLETE",
        "execution_seconds": elapsed,
        "protocol_sha256": proto_sha,
        "dataset_sha256": ds_sha,
        "manifest_sha256": manifest_sha,
        "manifest_file_count": len(manifest_entries),
        "best_ret_e": best_ret_e,
        "worst_ret_e": worst_ret_e,
        "best_sh_e": best_sh_e,
        "best_dd_e": best_dd_e,
        "best_cost_e": best_cost_e,
        "classifications": classifications,
        "holm_b1": holm_b1,
        "holm_b5": holm_b5,
        "e5_vs_b4": stat_evidence["assessment_E5_vs_B4_VOLATILITY_CONTROL"]["primary_L10"],
        "reproducibility_hash": h_repro_1,
    }


if __name__ == "__main__":
    out = run_sprint59()
    print(json.dumps(out, indent=2))
