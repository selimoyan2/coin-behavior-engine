"""Master Sprint 58: CBE Economic Engine Foundation Runner & Deliverables Generator."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    ENGINE_IDENTITY,
    ENGINE_VERSION,
    ExecutionConfig,
    LIVE_MODEL_INFERENCE_ENABLED,
    MODEL_BASED_TRADING_STRATEGY,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    RiskConfig,
    SIMULATION_ONLY,
    SimulationConfig,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.replay import (
    build_chronological_folds,
    df_to_closed_bars,
    run_historical_replay,
)
from coin_behavior_engine.economic_engine.strategies import create_benchmark_strategies
from coin_behavior_engine.economic_engine.validation import (
    run_causality_and_leakage_audit,
    run_synthetic_accounting_validation,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze
from coin_behavior_engine.research.sprint47_model_development import (
    MAX_DEV_BAR_OPEN_UTC,
    load_strict_development_1h_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint58_economic_engine_foundation"
SIM_RUNS_DIR = OUT_DIR / "simulation_runs"
PROTOCOL_PATH = OUT_DIR / "CBE_Sprint_58_Economic_Research_Protocol.json"

EXPECTED_DATASET_SHA256 = "58f821189ea5ad3fab269261ec2048f987fc37cb2cc974b78423569cd17fd127"
EXPECTED_PROTOCOL_SHA256 = "7b9c1d372dd05d052c7436b73c54bd8a9e260ad1271b87aac359577f1d566eb8"
EXPECTED_DATASET_BARS = 42717


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, data: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return _sha256_file(path)


def _monthly_perf(eq_df: pd.DataFrame) -> List[Dict[str, Any]]:
    ec = eq_df.copy()
    ec["dt"] = pd.to_datetime(ec["timestamp_utc"], utc=True)
    ec["month"] = ec["dt"].dt.strftime("%Y-%m")
    out: List[Dict[str, Any]] = []
    prev_end: float | None = None
    for m, grp in ec.groupby("month", sort=True):
        start_eq = prev_end if prev_end is not None else float(grp["marked_equity"].iloc[0])
        end_eq = float(grp["marked_equity"].iloc[-1])
        ret = (end_eq / start_eq) - 1.0 if start_eq > 0 else 0.0
        out.append({
            "month": m,
            "start_equity": round(start_eq, 4),
            "end_equity": round(end_eq, 4),
            "monthly_return_pct": round(ret * 100.0, 4),
            "bars": int(len(grp)),
        })
        prev_end = end_eq
    return out


def _plot_curves(
    *,
    runs: Dict[str, Dict[str, Any]],
    title: str,
    out_path: Path,
    mode: str = "equity",
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(11, 5.5), dpi=130)
    for name, res in runs.items():
        ec = res["equity_curve"]
        dt = pd.to_datetime(ec["timestamp_utc"], utc=True)
        eq = ec["marked_equity"].to_numpy(dtype=float)
        if mode == "equity":
            ax.plot(dt, eq, label=name, linewidth=1.6)
        else:
            import numpy as np
            pk = np.maximum.accumulate(eq)
            dd = ((eq / pk) - 1.0) * 100.0
            ax.plot(dt, dd, label=name, linewidth=1.5)
    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.set_xlabel("UTC Date")
    ax.set_ylabel("Marked Equity (USDT)" if mode == "equity" else "Drawdown (%)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def _plot_cost_sensitivity(cost_table: Dict[str, Dict[str, float]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scenarios = list(COST_SCENARIOS.keys())
    strats = list(cost_table.keys())
    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=130)
    x = list(range(len(scenarios)))
    for s in strats:
        ys = [cost_table[s][sc] * 100.0 for sc in scenarios]
        ax.plot(x, ys, marker="o", label=s, linewidth=1.8)
    ax.set_xticks(x)
    ax.set_xticklabels([sc.replace("SCENARIO_", "") for sc in scenarios], fontsize=9)
    ax.set_title("Assessment Window (2026-07 to 2026-11-15) — Net Return (%) vs Execution Cost Scenario", fontsize=11, fontweight="bold")
    ax.set_ylabel("Net Return (%)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def run_sprint58() -> Dict[str, Any]:
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Verify pre-outcome protocol & canonical freeze
    assert PROTOCOL_PATH.exists(), f"Missing locked protocol: {PROTOCOL_PATH}"
    proto_sha = _sha256_file(PROTOCOL_PATH)
    assert proto_sha == EXPECTED_PROTOCOL_SHA256, f"Protocol SHA mismatch: {proto_sha}"
    freeze = verify_sprint07_freeze()
    assert freeze["canonical_hashes_verified"] == 29 and freeze["verified"], f"Canonical freeze failed: {freeze}"

    # 2. Load immutable 1h BTCUSDT dataset once
    raw_df, ds_sha = load_strict_development_1h_dataset()
    assert len(raw_df) == EXPECTED_DATASET_BARS, f"Expected {EXPECTED_DATASET_BARS} bars, got {len(raw_df)}"
    assert ds_sha == EXPECTED_DATASET_SHA256, f"Dataset SHA mismatch: {ds_sha}"
    bars = df_to_closed_bars(raw_df)
    folds = build_chronological_folds()

    # Create organized simulation_runs subdirectories
    eq_dir = SIM_RUNS_DIR / "benchmark_equity_curves"
    ord_dir = SIM_RUNS_DIR / "virtual_order_ledgers"
    cls_dir = SIM_RUNS_DIR / "closed_position_ledgers"
    mon_dir = SIM_RUNS_DIR / "monthly_performance"
    viz_dir = SIM_RUNS_DIR / "visualizations"
    for d in (eq_dir, ord_dir, cls_dir, mon_dir, viz_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 3. Run all 5 benchmarks across DEVELOPMENT, VALIDATION, ASSESSMENT, CONTINUOUS_FULL_HISTORY (BASE_COST)
    partitions = ["DEVELOPMENT", "VALIDATION", "ASSESSMENT", "CONTINUOUS_FULL_HISTORY"]
    benchmark_results: Dict[str, Dict[str, Any]] = {}
    csv_rows: List[Dict[str, Any]] = []
    assessment_base_runs: Dict[str, Dict[str, Any]] = {}
    full_base_runs: Dict[str, Dict[str, Any]] = {}

    for part in partitions:
        fdef = folds[part]
        benchmark_results[part] = {}
        # First run B1_BUY_AND_HOLD to obtain benchmark net return for excess return computation
        b1_cfg = SimulationConfig(f"S58_{part}_B1_BUY_AND_HOLD_BASE", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
        b1_res = run_historical_replay(
            bars=bars, strategy=create_benchmark_strategies()["B1_BUY_AND_HOLD"],
            config=b1_cfg, eval_start_ms=fdef["start_ms"], eval_end_excl_ms=fdef["end_excl_ms"],
        )
        b1_net = b1_res["metrics"]["NET_RETURN"]

        for sname, strat in create_benchmark_strategies().items():
            cfg = SimulationConfig(f"S58_{part}_{sname}_BASE", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
            res = run_historical_replay(
                bars=bars, strategy=strat, config=cfg,
                eval_start_ms=fdef["start_ms"], eval_end_excl_ms=fdef["end_excl_ms"],
                benchmark_net_return=b1_net,
            )
            benchmark_results[part][sname] = res["metrics"]
            if part == "ASSESSMENT":
                assessment_base_runs[sname] = res
            if part == "CONTINUOUS_FULL_HISTORY":
                full_base_runs[sname] = res

            # Persist per-run artifacts for ASSESSMENT & CONTINUOUS_FULL_HISTORY
            if part in ("ASSESSMENT", "CONTINUOUS_FULL_HISTORY"):
                res["equity_curve"].to_parquet(eq_dir / f"{part}_{sname}_BASE.parquet", index=False)
                _write_json(ord_dir / f"{part}_{sname}_BASE_orders.json", res["ledger"].orders)
                _write_json(cls_dir / f"{part}_{sname}_BASE_closed_positions.json", res["ledger"].closed_positions)
                _write_json(mon_dir / f"{part}_{sname}_BASE_monthly.json", _monthly_perf(res["equity_curve"]))

            m = res["metrics"]
            csv_rows.append({
                "partition": part,
                "strategy": sname,
                "cost_scenario": "SCENARIO_BASE_COST",
                "delay_bars": 0,
                "final_marked_equity_usdt": m["FINAL_MARKED_EQUITY"],
                "final_liquidation_equity_usdt": m["FINAL_LIQUIDATION_EQUIVALENT_EQUITY"],
                "net_return_pct": round(m["NET_RETURN"] * 100.0, 4),
                "gross_return_pct": round(m["GROSS_RETURN"] * 100.0, 4),
                "excess_return_vs_b1_pct": round(m["BENCHMARK_EXCESS_RETURN"] * 100.0, 4) if m["BENCHMARK_EXCESS_RETURN"] is not None else "",
                "max_drawdown_pct": round(m["MAXIMUM_DRAWDOWN"] * 100.0, 4),
                "sharpe_ratio": round(m["SHARPE_RATIO"], 4) if m["SHARPE_RATIO"] is not None else "NULL",
                "sortino_ratio": round(m["SORTINO_RATIO"], 4) if m["SORTINO_RATIO"] is not None else "NULL",
                "calmar_ratio": round(m["CALMAR_RATIO"], 4) if m["CALMAR_RATIO"] is not None else "NULL",
                "executed_orders": m["FILL_COUNT"],
                "closed_positions": m["CLOSED_POSITION_COUNT"],
                "total_costs_usdt": m["TOTAL_EXECUTION_COST"],
                "exposure_ratio": round(m["TIME_IN_MARKET"], 4),
            })

    # 4. Cost Sensitivity (4 scenarios) & +1 Bar Delay Sensitivity on ASSESSMENT
    assess_f = folds["ASSESSMENT"]
    cost_sens: Dict[str, Dict[str, Any]] = {}
    cost_plot_data: Dict[str, Dict[str, float]] = {}
    delay_sens: Dict[str, Dict[str, Any]] = {}

    for sname in create_benchmark_strategies().keys():
        cost_sens[sname] = {}
        cost_plot_data[sname] = {}
        for sc_name, sc_cfg in COST_SCENARIOS.items():
            cfg = SimulationConfig(f"S58_ASSESS_{sname}_{sc_name}", Decimal("10000"), cost=sc_cfg)
            res = run_historical_replay(
                bars=bars, strategy=create_benchmark_strategies()[sname],
                config=cfg, eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"],
            )
            cost_sens[sname][sc_name] = {
                "final_marked_equity_usdt": res["metrics"]["FINAL_MARKED_EQUITY"],
                "net_return_pct": res["metrics"]["NET_RETURN"],
                "total_costs_usdt": res["metrics"]["TOTAL_EXECUTION_COST"],
                "executed_orders": res["metrics"]["FILL_COUNT"],
            }
            cost_plot_data[sname][sc_name] = res["metrics"]["NET_RETURN"]

        # +1 bar delay sensitivity under BASE cost
        cfg_d1 = SimulationConfig(
            f"S58_ASSESS_{sname}_BASE_DELAY1", Decimal("10000"),
            cost=COST_SCENARIOS["SCENARIO_BASE_COST"],
            execution=ExecutionConfig(delay_bars=1),
        )
        res_d1 = run_historical_replay(
            bars=bars, strategy=create_benchmark_strategies()[sname],
            config=cfg_d1, eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"],
        )
        base_m = benchmark_results["ASSESSMENT"][sname]
        d1_m = res_d1["metrics"]
        delay_sens[sname] = {
            "delay_0_net_return_pct": base_m["NET_RETURN"],
            "delay_1_net_return_pct": d1_m["NET_RETURN"],
            "delay_delta_net_return_pct": round(d1_m["NET_RETURN"] - base_m["NET_RETURN"], 6),
            "delay_0_final_equity": base_m["FINAL_MARKED_EQUITY"],
            "delay_1_final_equity": d1_m["FINAL_MARKED_EQUITY"],
            "delay_1_executed_orders": d1_m["FILL_COUNT"],
        }

    # 5. Visualizations
    _plot_curves(
        runs=assessment_base_runs,
        title="CBE Economic Engine (V0.1.0-RESEARCH) — Assessment Equity Curves (BASE COST)",
        out_path=viz_dir / "assessment_equity_curves.png",
        mode="equity",
    )
    _plot_curves(
        runs=assessment_base_runs,
        title="CBE Economic Engine (V0.1.0-RESEARCH) — Assessment Drawdown Curves (BASE COST)",
        out_path=viz_dir / "assessment_drawdown_curves.png",
        mode="drawdown",
    )
    _plot_cost_sensitivity(cost_plot_data, viz_dir / "assessment_cost_sensitivity.png")
    _plot_curves(
        runs=full_base_runs,
        title="CBE Economic Engine (V0.1.0-RESEARCH) — Continuous Full History Equity (2022–2026-11-15, BASE COST)",
        out_path=viz_dir / "full_history_equity_curves.png",
        mode="equity",
    )

    # 6. Synthetic Accounting Validation (A-J) & Causality Audit
    syn_val = run_synthetic_accounting_validation()
    assert syn_val["overall_status"] == "ALL_10_SYNTHETIC_SCENARIOS_PASSED", f"Synthetic validation failed: {syn_val}"
    causal_audit = run_causality_and_leakage_audit(bars)
    assert causal_audit["overall_status"] == "ALL_CAUSALITY_AND_LEAKAGE_CHECKS_PASSED", f"Causality audit failed: {causal_audit}"

    # 7. Independent Reproducibility Check (two independent runs of B2_SMA_TREND on ASSESSMENT)
    rep_cfg = SimulationConfig("S58_REPRO_B2", Decimal("10000"), cost=COST_SCENARIOS["SCENARIO_BASE_COST"])
    rep1 = run_historical_replay(bars=bars, strategy=create_benchmark_strategies()["B2_SMA_TREND"], config=rep_cfg, eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"])
    rep2 = run_historical_replay(bars=bars, strategy=create_benchmark_strategies()["B2_SMA_TREND"], config=rep_cfg, eval_start_ms=assess_f["start_ms"], eval_end_excl_ms=assess_f["end_excl_ms"])
    h_rep1 = hashlib.sha256(json.dumps({"orders": rep1["ledger"].orders, "metrics": rep1["metrics"]}, sort_keys=True).encode()).hexdigest()
    h_rep2 = hashlib.sha256(json.dumps({"orders": rep2["ledger"].orders, "metrics": rep2["metrics"]}, sort_keys=True).encode()).hexdigest()
    assert h_rep1 == h_rep2, "Reproducibility mismatch!"

    # 8. Write all required Sprint 58 Deliverables
    _write_json(OUT_DIR / "CBE_Sprint_58_Engine_Architecture.json", {
        "engine_identity": ENGINE_IDENTITY,
        "engine_version": ENGINE_VERSION,
        "generated_at_utc": generated_at,
        "simulation_only": SIMULATION_ONLY,
        "real_trading_enabled": REAL_TRADING_ENABLED,
        "live_model_inference_enabled": LIVE_MODEL_INFERENCE_ENABLED,
        "production_approved": PRODUCTION_APPROVED,
        "model_based_trading_strategy": MODEL_BASED_TRADING_STRATEGY,
        "modules": [
            "coin_behavior_engine.economic_engine.contracts",
            "coin_behavior_engine.economic_engine.accounting",
            "coin_behavior_engine.economic_engine.strategies",
            "coin_behavior_engine.economic_engine.metrics",
            "coin_behavior_engine.economic_engine.replay",
            "coin_behavior_engine.economic_engine.validation",
            "coin_behavior_engine.economic_engine.runner",
        ],
        "isolation": "Completely isolated from production API, Dashboard V16, scheduler, and frozen CBE-0.7.0.",
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Market_Data_Contract.json", {
        "dataset_id": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV",
        "dataset_sha256": ds_sha,
        "bar_count": len(raw_df),
        "first_bar_open_utc": pd.Timestamp(int(raw_df["open_time"].iloc[0]), unit="ms", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_bar_open_utc": pd.Timestamp(int(raw_df["open_time"].iloc[-1]), unit="ms", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "strict_cutoff_exclusive_utc": "2026-11-15T22:00:00Z",
        "max_allowed_bar_open_utc": MAX_DEV_BAR_OPEN_UTC,
        "protected_data_boundary_enforced": True,
        "protected_post_cutoff_bars_accessed": 0,
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Portfolio_Accounting_Specification.json", {
        "arithmetic_precision": "Python Decimal (8dp BTC qty ROUND_DOWN, 8dp USDT ROUND_HALF_UP)",
        "initial_capital_usdt": "10000.00",
        "position_modes": ["LONG_ONLY", "CASH_ONLY"],
        "leverage_allowed": False,
        "shorting_allowed": False,
        "negative_cash_allowed": False,
        "cost_basis_convention": "WEIGHTED_AVERAGE_ACQUISITION_COST_INCLUDING_ENTRY_COMMISSION",
        "realized_pnl_formula": "net_sale_proceeds - allocated_cost_basis (zero fee double-counting)",
        "equity_definitions": {
            "marked_equity": "cash_usdt + btc_qty * mark_price",
            "liquidation_equivalent_equity": "cash_usdt + btc_qty * mark_price * (1 - slippage_rate) * (1 - commission_rate)",
        },
        "stablecoin_disclaimer": "USDT is treated as quote cash in simulation; stablecoin depeg/counterparty risks exist in reality.",
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Execution_Cost_Model.json", {
        "execution_timing_default": "NEXT_BAR_OPEN (t+1 open after closed bar t)",
        "delay_sensitivity_mode": "DELAY_1_BAR (t+2 open)",
        "missing_candle_policy": "CANCEL_PENDING_ORDER_ON_GAP (no synthetic fill)",
        "cost_scenarios": {
            k: {
                "commission_bps": str(v.commission_bps),
                "slippage_bps": str(v.slippage_bps),
                "min_notional_usdt": str(v.min_notional_usdt),
            }
            for k, v in COST_SCENARIOS.items()
        },
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Strategy_Interface_Contract.json", {
        "interface": "CausalStrategy.on_bar(bar: ClosedBar, current_exposure: Decimal) -> StrategyDecision",
        "future_bar_access": "PROHIBITED_BY_INTERFACE",
        "fixed_benchmark_strategies": {k: v.metadata() for k, v in create_benchmark_strategies().items()},
        "model_based_trading_strategy": MODEL_BASED_TRADING_STRATEGY,
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_WalkForward_Infrastructure.json", folds)

    _write_json(OUT_DIR / "CBE_Sprint_58_Benchmark_Simulation_Results.json", {
        "generated_at_utc": generated_at,
        "engine_identity": ENGINE_IDENTITY,
        "cost_scenario": "SCENARIO_BASE_COST",
        "dataset_sha256": ds_sha,
        "partitions": benchmark_results,
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Cost_And_Delay_Sensitivity.json", {
        "partition": "ASSESSMENT",
        "cost_sensitivity": cost_sens,
        "execution_delay_sensitivity": delay_sens,
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Synthetic_Accounting_Validation.json", syn_val)
    _write_json(OUT_DIR / "CBE_Sprint_58_Causality_And_Leakage_Audit.json", causal_audit)

    _write_json(OUT_DIR / "CBE_Sprint_58_Reproducibility_Verification.json", {
        "status": "IDENTICAL_REPRODUCIBILITY_VERIFIED",
        "strategy_tested": "B2_SMA_TREND",
        "partition": "ASSESSMENT",
        "run1_sha256": h_rep1,
        "run2_sha256": h_rep2,
        "bit_identical": h_rep1 == h_rep2,
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Economic_Metrics_Catalog.json", {
        "calendar_convention": "365_DAY_CRYPTO_CALENDAR",
        "risk_free_rate": 0.0,
        "undefined_metric_policy": "EXPLICIT_NULL_WITH_REASON_ZERO_FABRICATED_FALLBACKS",
        "metrics_count": len(benchmark_results["ASSESSMENT"]["B2_SMA_TREND"]),
        "metrics_keys": sorted(benchmark_results["ASSESSMENT"]["B2_SMA_TREND"].keys()),
    })

    _write_json(OUT_DIR / "CBE_Sprint_58_Simulation_Safety_Audit.json", {
        "engine_identity": ENGINE_IDENTITY,
        "real_trading_enabled": REAL_TRADING_ENABLED,
        "simulation_only": SIMULATION_ONLY,
        "live_model_inference_enabled": LIVE_MODEL_INFERENCE_ENABLED,
        "production_approved": PRODUCTION_APPROVED,
        "model_based_trading_strategy": MODEL_BASED_TRADING_STRATEGY,
        "exchange_api_credentials_present": False,
        "order_submission_endpoints_present": False,
        "canonical_model_cbe_070_freeze_verified": f"{freeze['canonical_hashes_verified']}/{freeze['total_artifacts_checked']}",
        "protocol_sha256_verified": proto_sha,
    })

    # CSV comparison table
    csv_path = OUT_DIR / "CBE_Sprint_58_Benchmark_Comparison_Table.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(csv_rows)

    # Markdown Executive Summary
    md_lines = [
        "# CBE Master Sprint 58 — Economic Engine Foundation Execution Summary",
        "",
        f"- **Engine Identity:** `{ENGINE_IDENTITY}`",
        f"- **Dataset:** `BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV` (`{len(raw_df)}` bars, SHA-256 `{ds_sha}`)",
        f"- **Protocol SHA-256:** `{proto_sha}`",
        f"- **Real Trading:** `PERMANENTLY_PROHIBITED` (`SIMULATION_ONLY = true`)",
        f"- **Synthetic Accounting Validation:** `{syn_val['scenarios_passed']}/{syn_val['scenarios_total']}` PASSED",
        f"- **Causality & Leakage Audit:** `{causal_audit['overall_status']}`",
        f"- **Reproducibility Verification:** `IDENTICAL` (`{h_rep1[:16]}...`)",
        "",
        "## Assessment Window Results (2026-07-01 to 2026-11-15T22:00Z, BASE COST: 10 bps comm + 5 bps slip)",
        "",
        "| Strategy | Final Equity (USDT) | Net Return (%) | Max Drawdown (%) | Sharpe | Orders | Total Costs (USDT) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for sname, m in benchmark_results["ASSESSMENT"].items():
        sh = f"{m['SHARPE_RATIO']:.3f}" if m["SHARPE_RATIO"] is not None else "null"
        md_lines.append(
            f"| `{sname}` | {m['FINAL_MARKED_EQUITY']:.2f} | {m['NET_RETURN']*100:.2f}% | "
            f"{m['MAXIMUM_DRAWDOWN']*100:.2f}% | {sh} | {m['FILL_COUNT']} | {m['TOTAL_EXECUTION_COST']:.2f} |"
        )
    md_lines += [
        "",
        "## Full Continuous History (2022-01-01 to 2026-11-15T22:00Z, BASE COST)",
        "",
        "| Strategy | Final Equity (USDT) | Net Return (%) | Max Drawdown (%) | Sharpe | Orders | Total Costs (USDT) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for sname, m in benchmark_results["CONTINUOUS_FULL_HISTORY"].items():
        sh = f"{m['SHARPE_RATIO']:.3f}" if m["SHARPE_RATIO"] is not None else "null"
        md_lines.append(
            f"| `{sname}` | {m['FINAL_MARKED_EQUITY']:.2f} | {m['NET_RETURN']*100:.2f}% | "
            f"{m['MAXIMUM_DRAWDOWN']*100:.2f}% | {sh} | {m['FILL_COUNT']} | {m['TOTAL_EXECUTION_COST']:.2f} |"
        )
    (OUT_DIR / "CBE_Sprint_58_Execution_Summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 9. SHA-256 Artifact Manifest (all top-level deliverables + visualizations)
    manifest_entries: Dict[str, str] = {}
    for p in sorted(OUT_DIR.rglob("*")):
        if p.is_file() and p.name != "CBE_Sprint_58_SHA256_Artifact_Manifest.json":
            rel = p.relative_to(OUT_DIR).as_posix()
            manifest_entries[rel] = _sha256_file(p)
    manifest_path = OUT_DIR / "CBE_Sprint_58_SHA256_Artifact_Manifest.json"
    manifest_sha = _write_json(manifest_path, {
        "sprint": "MASTER_SPRINT_58",
        "engine_identity": ENGINE_IDENTITY,
        "generated_at_utc": generated_at,
        "file_count": len(manifest_entries),
        "files": manifest_entries,
    })

    return {
        "status": "SPRINT58_ECONOMIC_ENGINE_FOUNDATION_COMPLETE",
        "dataset_sha256": ds_sha,
        "protocol_sha256": proto_sha,
        "manifest_sha256": manifest_sha,
        "manifest_file_count": len(manifest_entries),
        "assessment_results": benchmark_results["ASSESSMENT"],
        "full_history_results": benchmark_results["CONTINUOUS_FULL_HISTORY"],
        "synthetic_validation": syn_val["overall_status"],
        "causality_audit": causal_audit["overall_status"],
        "reproducibility_hash": h_rep1,
    }


if __name__ == "__main__":
    summary = run_sprint58()
    print(json.dumps({
        "status": summary["status"],
        "dataset_sha256": summary["dataset_sha256"],
        "protocol_sha256": summary["protocol_sha256"],
        "manifest_sha256": summary["manifest_sha256"],
        "manifest_file_count": summary["manifest_file_count"],
        "synthetic_validation": summary["synthetic_validation"],
        "causality_audit": summary["causality_audit"],
        "reproducibility_hash": summary["reproducibility_hash"],
    }, indent=2))
