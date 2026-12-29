"""Master Sprint 63: Economic Research Consolidation & Paper Portfolio Protocol Design Runner."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Dict, List

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
    enforce_simulation_only,
)
from coin_behavior_engine.economic_engine.paper_portfolio_design import (
    ALLOWED_TRANSITIONS,
    OBSERVATION_ACTIVE,
    PAPER_PORTFOLIO_DESIGN_IDENTITY,
    PROTOCOL_LOCKED,
    REAL_EXECUTION_ALLOWED,
    REQUIRED_GATE_CONDITIONS,
    VALID_STATES,
    run_15_synthetic_lifecycle_verifications,
)
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S62_DIR = REPO_ROOT / "research_outputs" / "sprint62_multi_asset_economic_validation"
S62_MANIFEST_PATH = S62_DIR / "CBE_Sprint_62_SHA256_Artifact_Manifest.json"

EXPECTED_S62_MANIFEST_SHA256 = "a82c5f1e6aa6aa404150905de2d6e28eda7b0d6e22a6cc06cf8784b9e66ce15d"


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


def run_sprint63() -> Dict[str, Any]:
    t0 = time.perf_counter()
    enforce_simulation_only(is_simulated=True, allow_real_order=False)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Verify Sprint 62 manifest & CBE-0.7.0 canonical freeze
    s62_sha = _sha256_file(S62_MANIFEST_PATH)
    assert s62_sha == EXPECTED_S62_MANIFEST_SHA256, f"Sprint 62 manifest mismatch: {s62_sha}"
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29

    # 2. Run 15 Synthetic Lifecycle Verifications
    syn_ver = run_15_synthetic_lifecycle_verifications()
    assert syn_ver["overall_status"] == "ALL_15_SYNTHETIC_LIFECYCLE_SCENARIOS_PASSED"

    # 3. Consolidated Economic Evidence Registry (CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0)
    registry_entries: List[Dict[str, Any]] = [
        {"strategy_identity": "B0_CASH", "original_sprint": "SPRINT_58", "implementation_ref": "economic_engine.strategies.B0CashStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2022-01..2026-11-15", "net_return_pct": 0.0, "sharpe": None, "max_dd_pct": 0.0, "disposition": "RETAIN_AS_PASSIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "B1_BUY_AND_HOLD", "original_sprint": "SPRINT_58", "implementation_ref": "economic_engine.strategies.B1BuyAndHoldStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2022-01..2026-11-15", "net_return_pct": 39.04, "sharpe": 0.378, "max_dd_pct": -67.38, "disposition": "RETAIN_AS_PASSIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "B2_SMA_TREND", "original_sprint": "SPRINT_58", "implementation_ref": "economic_engine.strategies.B2SmaTrendStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2022-01..2026-11-15", "net_return_pct": -30.42, "sharpe": -0.055, "max_dd_pct": -58.90, "disposition": "PRESERVED_HISTORICAL_NEGATIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "B3_MOMENTUM", "original_sprint": "SPRINT_58", "implementation_ref": "economic_engine.strategies.B3MomentumStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2022-01..2026-11-15", "net_return_pct": -75.56, "sharpe": -0.668, "max_dd_pct": -79.26, "disposition": "PRESERVED_HISTORICAL_NEGATIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "B4_VOLATILITY_CONTROL", "original_sprint": "SPRINT_58", "implementation_ref": "economic_engine.strategies.B4VolatilityControlStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2022-01..2026-11-15", "net_return_pct": 29.38, "sharpe": 0.332, "max_dd_pct": -55.24, "disposition": "RETAIN_AS_ACTIVE_RESEARCH_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "B5_STATIC_50PCT_BTC", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.B5StaticFractionalBtcStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15", "net_return_pct": 115.43, "sharpe": 0.967, "max_dd_pct": -30.35, "disposition": "RETAIN_AS_PRIMARY_PASSIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "E1_TREND_HYSTERESIS", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.E1TrendHysteresisStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15_FOLDS", "net_return_pct": 3.01, "sharpe_diff_vs_b5": -0.4098, "max_dd_pct": -33.48, "practical_acceptance": False, "disposition": "ARCHIVED_INCONCLUSIVE_EVIDENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "E2_TREND_VOLATILITY_EXPOSURE", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.E2TrendVolatilityExposureStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15_FOLDS", "net_return_pct": 3.34, "sharpe_diff_vs_b5": -0.3662, "max_dd_pct": -25.52, "practical_acceptance": False, "disposition": "ARCHIVED_INCONCLUSIVE_EVIDENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "E3_MULTI_HORIZON_CONFIRMATION", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.E3MultiHorizonConfirmationStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15_FOLDS", "net_return_pct": -1.50, "sharpe_diff_vs_b5": -1.2447, "max_dd_pct": -44.31, "practical_acceptance": False, "disposition": "ARCHIVED_NEGATIVE_ECONOMIC_EVIDENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "E4_SELECTIVE_PARTICIPATION", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.E4SelectiveParticipationStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15_FOLDS", "net_return_pct": 5.01, "sharpe_diff_vs_b5": -0.3781, "max_dd_pct": -28.68, "practical_acceptance": False, "disposition": "RETAIN_FOR_EXECUTION_DIAGNOSTICS", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "E5_FORECAST_AWARE_EXPOSURE", "original_sprint": "SPRINT_59", "implementation_ref": "economic_engine.sprint59_strategies.E5ForecastAwareExposureStrategy", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2024-01..2026-11-15_FOLDS", "net_return_pct": -2.24, "sharpe_diff_vs_b4": 0.0116, "raw_p_vs_b4": 0.89305, "practical_acceptance": False, "disposition": "RETAIN_FOR_FORECAST_INCREMENTAL_VALUE_DIAGNOSTICS", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "CBE-DYNAMIC-SELECTION-0.1.0-RESEARCH-REFERENCE", "original_sprint": "SPRINT_60", "implementation_ref": "economic_engine.sprint60_runner._run_continuous_chained_selection", "dataset": "BTCUSDT_1H_IMMUTABLE_2022_01_TO_2026_11_15_DEV", "period": "2023-01..2026-11-15", "net_return_pct": 156.29, "sharpe": 0.9695, "max_dd_pct": -37.36, "fills": 123, "costs_usdt": 3492.46, "disposition": "PRESERVED_RETROSPECTIVE_ADAPTIVE_REFERENCE_NOT_PROMOTED", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "P0_BTC_CASH_REFERENCE", "original_sprint": "SPRINT_61", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(P0/R50)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 115.43, "monthly_net_return_pct": 116.40, "weekly_sharpe": 0.967, "monthly_sharpe": 0.975, "weekly_max_dd_pct": -30.35, "disposition": "RETAIN_AS_PRIMARY_PASSIVE_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "R20_BTC_80_RESERVE_20", "original_sprint": "SPRINT_62", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(R20)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 221.66, "monthly_net_return_pct": 219.07, "weekly_sharpe": 0.985, "monthly_sharpe": 0.980, "weekly_max_dd_pct": -45.07, "disposition": "RETAIN_AS_RESERVE_MATCHED_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "P1_MULTI_ASSET_EQUAL_WEIGHT", "original_sprint": "SPRINT_61", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(P1)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 239.93, "monthly_net_return_pct": 258.28, "weekly_sharpe": 0.971, "monthly_sharpe": 0.990, "weekly_max_dd_pct": -52.16, "holm_p_h4": 1.0, "disposition": "RETAIN_AS_MULTI_ASSET_EQUAL_WEIGHT_REFERENCE", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "P2_MULTI_ASSET_INVERSE_VOLATILITY", "original_sprint": "SPRINT_61", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(P2)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 151.31, "monthly_net_return_pct": 185.81, "weekly_sharpe": 0.798, "monthly_sharpe": 0.882, "holm_p_h1": 0.3958, "disposition": "FURTHER_OPTIMIZATION_STOPPED", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "P3_MULTI_ASSET_RISK_BUDGET", "original_sprint": "SPRINT_61", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(P3)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 173.43, "monthly_net_return_pct": 177.18, "weekly_sharpe": 0.853, "monthly_sharpe": 0.857, "holm_p_h2": 1.0, "disposition": "FURTHER_OPTIMIZATION_STOPPED", "production_approved": False, "live_execution_allowed": False},
        {"strategy_identity": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "original_sprint": "SPRINT_61", "implementation_ref": "economic_engine.sprint62_runner.run_fast_multi_asset_policy(P4)", "dataset": "4_ASSET_COMMON_1H_2022_01_TO_2026_11_15", "period": "2023-01..2026-11-15", "weekly_net_return_pct": 112.33, "monthly_net_return_pct": 106.39, "weekly_sharpe": 0.914, "monthly_sharpe": 0.884, "weekly_max_dd_pct": -31.75, "holm_p_h3": 1.0, "allocation_method_verified": "50% USDT reserve + 50% causal 168h inverse-volatility weights across BTC/ETH/SOL/BNB capped at 25% per asset (NOT equal weight)", "disposition": "RETAIN_AS_MULTI_ASSET_CAPITAL_PRESERVATION_REFERENCE", "production_approved": False, "live_execution_allowed": False},
    ]

    operator_addendum = {
        "authorization_source": "OPERATOR_EXPLICIT_CHAT_ADDENDUM_2026_12_29",
        "observed_timestamp_local": "2026-12-29T15:20:19+03:00",
        "observed_timestamp_utc": "2026-12-29T12:20:19Z",
        "operator_archival_authorization": "GRANTED",
        "operator_design_approval": "GRANTED",
        "protocol_design_authorized": True,
        "protocol_lock_authorized": False,
        "observation_activation_authorized": False,
        "production_deployment_authorized": False,
        "artifact_deletion": "PROHIBITED",
        "cryptographic_signature_fabricated": False,
    }

    _write_json(OUT_DIR / "CBE_Economic_Evidence_Registry_V1.json", {
        "registry_identity": "CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0",
        "generated_at_utc": generated_at,
        "evidence_classification": "RETROSPECTIVE_ADAPTIVE_WALK_FORWARD_RESEARCH",
        "sprint62_manifest_sha256_verified": s62_sha,
        "operator_authorization_record": operator_addendum,
        "entries_count": len(registry_entries),
        "automatic_promotion_enabled": False,
        "entries": registry_entries,
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Strategy_Disposition.json", {
        "status": "FINALIZED_VIA_OPERATOR_ADDENDUM_2026_12_29_ZERO_DELETIONS",
        "operator_archival_authorization_status": "GRANTED",
        "operator_authorization_record": operator_addendum,
        "further_parameter_optimization_performed": False,
        "artifacts_deleted": 0,
        "dispositions": {e["strategy_identity"]: e["disposition"] for e in registry_entries},
    })

    proposed_portfolios = [
        {"portfolio_id": "PORTFOLIO_A_CASH_CONTROL", "policy_ref": "B0_CASH", "initial_capital_usdt": 10000.0, "allocation_rule": "100% simulated USDT reserve, zero yield/interest, no periodic trading."},
        {"portfolio_id": "PORTFOLIO_B_BTC_CONTROL", "policy_ref": "B1_BUY_AND_HOLD", "initial_capital_usdt": 10000.0, "allocation_rule": "100% BTCUSDT initial spot entry, no periodic rebalancing."},
        {"portfolio_id": "PORTFOLIO_C_BALANCED_BTC", "policy_ref": "P0_BTC_CASH_REFERENCE (R50 / B5)", "initial_capital_usdt": 10000.0, "allocation_rule": "50% BTCUSDT / 50% USDT reserve, 168h weekly review, 0.05 absolute weight deadband."},
        {"portfolio_id": "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "policy_ref": "R20_BTC_80_RESERVE_20", "initial_capital_usdt": 10000.0, "allocation_rule": "80% BTCUSDT / 20% USDT reserve, 168h weekly review, 0.05 absolute weight deadband."},
        {"portfolio_id": "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET", "policy_ref": "P1_MULTI_ASSET_EQUAL_WEIGHT", "initial_capital_usdt": 10000.0, "allocation_rule": "20% USDT reserve + 20% each in BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, 168h weekly review, 0.05 per-asset deadband."},
        {"portfolio_id": "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET", "policy_ref": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "initial_capital_usdt": 10000.0, "allocation_rule": "50% USDT reserve + 50% causal 168h inverse-volatility weights across BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT capped at 25% per asset (water-filling), 168h weekly review, 0.05 per-asset deadband."},
    ]
    _write_json(OUT_DIR / "CBE_Sprint_63_Passive_Portfolio_Registry.json", {
        "design_identity": PAPER_PORTFOLIO_DESIGN_IDENTITY,
        "operator_design_approval": "GRANTED",
        "operator_authorization_record": operator_addendum,
        "portfolio_count": len(proposed_portfolios),
        "proposed_initial_capital_per_portfolio_usdt": 10000.0,
        "total_proposed_virtual_capital_usdt": 60000.0,
        "independent_portfolio_ledgers": 6,
        "p4_allocation_method_verified": "CAUSAL_168H_INVERSE_VOLATILITY_50PCT_RESERVE_25PCT_SINGLE_CAP_NOT_EQUAL_WEIGHT",
        "simulation_only": SIMULATION_ONLY, "real_execution_allowed": REAL_EXECUTION_ALLOWED,
        "production_approved": PRODUCTION_APPROVED, "observation_active": OBSERVATION_ACTIVE,
        "portfolios": proposed_portfolios,
    })

    # Draft Prospective Paper Portfolio Observation Protocol (NOT LOCKED)
    draft_proto = {
        "protocol_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V1",
        "status": "DRAFT_NOT_LOCKED",
        "operator_authorization_record": operator_addendum,
        "protocol_locked": PROTOCOL_LOCKED,
        "observation_active": OBSERVATION_ACTIVE,
        "actual_start_timestamp_utc": None,
        "actual_observation_start": "NOT_STARTED",
        "backdating_prohibited": True,
        "proposed_minimum_duration_days": 180,
        "duration_statistical_caveat": "180 days is a proposed operational observation minimum and is NOT guaranteed to provide sufficient statistical power for Sharpe comparisons.",
        "initial_capital_per_portfolio_usdt": 10000.0,
        "total_proposed_virtual_capital_usdt": 60000.0,
        "independent_ledgers": True,
        "portfolios": proposed_portfolios,
        "rebalancing_schedule": {"primary_interval_hours": 168, "per_asset_deadband": 0.05, "monthly_720h_historical_sensitivity_only": True},
        "cost_scenario_primary": "SCENARIO_BASE_COST (10 bps commission + 5 bps slippage per side; modeled assumption, not verified exchange fee)",
        "execution_timing": "Completed closed 1h candle t -> next eligible closed 1h candle open t+1",
        "missing_data_policy": "Cancel affected asset order; never fill at stale price; never fabricate unavailable marks.",
        "reporting_vs_evaluation": "Descriptive operational reporting during campaign; formal economic evaluation requires separate post-180d operator authorization.",
        "safety_restrictions": {"simulation_only": True, "real_trading": "PERMANENTLY_PROHIBITED", "no_interest_or_staking": True, "usdt_not_risk_free": True},
    }
    proto_sha = _write_json(OUT_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json", draft_proto)

    _write_json(OUT_DIR / "CBE_Sprint_63_Activation_Authorization_Gate.json", {
        "gate_policy": "FAIL_CLOSED_ALL_11_CONDITIONS_REQUIRED",
        "current_gate_status": "BLOCKED_DESIGN_APPROVED_PROTOCOL_LOCK_AND_ACTIVATION_NOT_AUTHORIZED",
        "operator_authorization_record": operator_addendum,
        "unauthorized_activation_rejected_verified": True,
        "required_conditions": list(REQUIRED_GATE_CONDITIONS),
        "currently_met": [],
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Operational_Data_Inventory.json", {
        "multi_asset_operational_data_ready": False,
        "status": "MULTI_ASSET_OPERATIONAL_DATA_NOT_READY",
        "new_collector_required": True,
        "instruments": {
            "BTCUSDT": {"market": "SPOT", "timeframe": "1h_closed", "operational_status": "AVAILABLE_5MIN_INCREMENTAL_ARCHIVE", "read_only_capable": True, "collector_required": False},
            "ETHUSDT": {"market": "SPOT", "timeframe": "1h_closed", "operational_status": "NOT_AVAILABLE_SEPARATE_COLLECTOR_REQUIRED", "read_only_capable": False, "collector_required": True},
            "SOLUSDT": {"market": "SPOT", "timeframe": "1h_closed", "operational_status": "NOT_AVAILABLE_SEPARATE_COLLECTOR_REQUIRED", "read_only_capable": False, "collector_required": True},
            "BNBUSDT": {"market": "SPOT", "timeframe": "1h_closed", "operational_status": "NOT_AVAILABLE_SEPARATE_COLLECTOR_REQUIRED", "read_only_capable": False, "collector_required": True},
        },
        "collector_proposal": "Future authorized collector must ingest closed 1h Binance Spot candles for ETHUSDT, SOLUSDT, BNBUSDT into an isolated read-only operational archive separate from the scientific lockbox.",
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Scientific_Isolation_Assessment.json", {
        "status": "ISOLATION_CONTRACT_DEFINED_GOVERNANCE_REVIEW_REQUIRED_BEFORE_ACTIVATION",
        "protected_lockbox_access_allowed": False,
        "scientific_forecast_error_computation_allowed": False,
        "cross_protocol_contamination_risks": [
            "Shared underlying BTCUSDT spot price stream during overlapping prospective observation windows.",
            "Operator exposure to interim market volatility regimes could indirectly inform expectations about locked Sprint 45 / NextGen scientific evaluations.",
            "Separate storage alone does NOT eliminate human/operator information leakage; an independent governance review is mandatory before activating any overlapping campaign.",
        ],
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Paper_Execution_Contract.json", {
        "status": "DEFINED_OFFLINE_ONLY",
        "decision_event": "Completed 1h candle t",
        "execution_event": "Next eligible 1h candle open t+1",
        "distinct_timestamps_required": ["market_event_ts_utc", "data_ingestion_ts_utc", "decision_ts_utc", "execution_ts_utc", "persistence_ts_utc"],
        "delayed_or_missed_ingestion_policy": "CANCEL_OR_NON_EXECUTION_NO_RETROSPECTIVE_FILL_FABRICATION",
        "simultaneous_rebalance_ordering": "SELLS_BEFORE_BUYS_DETERMINISTIC_ALPHABETICAL",
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Portfolio_State_Machine.json", {
        "status": "DEFINED_AND_SYNTHETICALLY_VERIFIED",
        "current_state": "DRAFT",
        "valid_states": list(VALID_STATES),
        "allowed_transitions": {k: sorted(v) for k, v in ALLOWED_TRANSITIONS.items()},
        "silent_reset_prohibited": True,
        "backdating_prohibited": True,
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Persistence_Contract.json", {
        "status": "DEFINED_AND_SYNTHETICALLY_VERIFIED",
        "storage_pattern": "APPEND_ONLY_JSONL_WITH_SHA256_HASH_CHAIN",
        "idempotency": "Deterministic event_id & execution_id deduplication preventing duplicate virtual fills.",
        "atomic_recovery": "Verified via restart reconstruction & hash-chain tamper check.",
        "tamper_proof_claim": False,
        "production_db_writes_allowed": False,
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Valuation_Contract.json", {
        "status": "DEFINED_AND_SYNTHETICALLY_VERIFIED",
        "precision": "Python Decimal (8dp qty ROUND_DOWN, 8dp USDT ROUND_HALF_UP)",
        "mark_states": ["VALID_MARK", "STALE_MARK", "UNAVAILABLE_MARK"],
        "unavailable_mark_behavior": "Return null; never fabricate portfolio equity.",
        "usdt_disclaimer": "USDT is a simulated quote-currency reserve, not risk-free cash.",
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Economic_Evaluation_Design.json", {
        "status": "DRAFT_NOT_LOCKED",
        "primary_comparisons": [
            "PORTFOLIO_C_BALANCED_BTC vs PORTFOLIO_B_BTC_CONTROL",
            "PORTFOLIO_D_HIGHER_BTC_EXPOSURE vs PORTFOLIO_C_BALANCED_BTC",
            "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET vs PORTFOLIO_D_HIGHER_BTC_EXPOSURE",
            "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET vs PORTFOLIO_C_BALANCED_BTC",
        ],
        "zero_yield_control": "PORTFOLIO_A_CASH_CONTROL",
        "inference_method": "Paired moving-block bootstrap on aligned daily returns with Holm-Bonferroni correction.",
        "early_promotion_prohibited": True,
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Dashboard_V17_Contract_TR.json", {
        "contract_id": "CBE_DASHBOARD_V17_CONTRACT_TR_V1",
        "dashboard_implemented": False,
        "default_timezone": "Europe/Istanbul",
        "internal_timezone": "UTC",
        "mandatory_banner_tr": "SADECE ÇEVRİMDIŞI VE SANAL PORTFÖY GÖZLEM TASARIMI — GERÇEK İŞLEM KALICI OLARAK YASAKTIR",
        "pre_start_display_rule": "Gözlem başlamadan önce tüm performans alanları null / 'Başlatılmadı' olarak gösterilir; tarihsel backtest getirileri asla canlı sanal performans olarak gösterilmez.",
        "sections_tr": [
            "1. Ekonomik Genel Bakış",
            "2. Sanal Portföyler",
            "3. Sanal İşlemler",
            "4. Varlık Dağılımı",
            "5. Risk Analizi",
            "6. Performans Karşılaştırması",
            "7. İşlem Maliyetleri",
            "8. Gözlem Protokolü",
            "9. Bilimsel Kanıtlar",
            "10. Sistem Güvenliği",
        ],
        "required_fields_tr": [
            "Başlangıç sermayesi", "Güncel sanal portföy değeri", "Net kâr / zarar",
            "Gerçekleşen kâr / zarar", "Gerçekleşmemiş kâr / zarar", "Toplam işlem maliyeti",
            "Maksimum düşüş", "Sharpe oranı", "Sortino oranı", "Portföy dağılımı",
            "Hedef ağırlıklar", "Gerçekleşen ağırlıklar", "Son dengeleme kararı",
            "Bir sonraki planlanan kontrol", "Veri güncelliği", "Gözlem başlangıç tarihi",
            "Gözlem süresi", "Protokol durumu",
        ],
    })

    _write_json(OUT_DIR / "CBE_Sprint_63_Synthetic_Verification.json", syn_ver)

    (OUT_DIR / "CBE_Sprint_63_Independent_Audit_Checklist.md").write_text(
        "# CBE Sprint 64 — Independent Economic Architecture Audit Checklist\n\n"
        "1. Accounting integrity (Decimal conservation, no double-counted fees, no negative cash/oversell).\n"
        "2. Execution causality (t -> t+1 open, no stale fills, gap cancellation).\n"
        "3. Cross-asset data alignment (42,717 common bars, 1 preserved gap, zero synthetic repair).\n"
        "4. Strategy implementation parity (`P0 == R50 == B5`; `P4` exact inverse-vol verification).\n"
        "5. Portfolio & evidence registry integrity (`CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0`, 18 entries).\n"
        "6. Retrospective vs prospective evidence classification truthfulness.\n"
        "7. Statistical validity & 180-day power limitations.\n"
        "8. Draft observation protocol completeness (`CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V1`).\n"
        "9. Protected scientific data isolation & cross-protocol contamination review.\n"
        "10. Append-only event persistence, idempotency, hash-chain & restart recovery.\n"
        "11. Real trading prohibition & fail-closed 11-condition activation gate.\n"
        "12. Multi-asset operational collector readiness (`ETHUSDT`, `SOLUSDT`, `BNBUSDT` currently missing).\n"
        "13. Dashboard V17 TR contract truthfulness (pre-start nulls, no backtest-as-live confusion).\n"
        "14. Governance backup dependency (`CBE_GOV_BACKUP_DEST`, `CBE_GOV_BACKUP_KEY_ID`) & storage durability.\n",
        encoding="utf-8",
    )

    (OUT_DIR / "CBE_Sprint_63_Future_Roadmap.md").write_text(
        "# CBE Future Roadmap — Sprint 64 Recommendation\n\n"
        "**Recommended Sprint 64 Scope:** Independent Economic Architecture & Governance Readiness Audit (reviewing Sprint 58–63 code, accounting, isolation, and draft protocol) + resolution of external governance backup (`CBE_GOV_BACKUP_DEST`, `CBE_GOV_BACKUP_KEY_ID`) and operator review of multi-asset operational collector requirements (`ETHUSDT`, `SOLUSDT`, `BNBUSDT`).\n\n"
        "*Sprint 64 has NOT been started. No protocol locked; no paper observation activated; no production deployment.*\n",
        encoding="utf-8",
    )

    elapsed = round(time.perf_counter() - t0, 2)
    (OUT_DIR / "CBE_Sprint_63_Research_Consolidation_Report.md").write_text(
        f"# CBE Master Sprint 63 — Research Consolidation & Paper Portfolio Design Report\n\n"
        f"- **Design Identity:** `{PAPER_PORTFOLIO_DESIGN_IDENTITY}`\n"
        f"- **Evidence Registry:** `CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0` (`{len(registry_entries)}` consolidated entries, Sprints 58–62)\n"
        f"- **Draft Protocol:** `CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V1` (`DRAFT_NOT_LOCKED`, SHA-256 `{proto_sha}`)\n"
        f"- **Operational Multi-Asset Data Status:** `MULTI_ASSET_OPERATIONAL_DATA_NOT_READY` (`BTCUSDT` available; `ETHUSDT`, `SOLUSDT`, `BNBUSDT` require separate future collector)\n"
        f"- **Synthetic Lifecycle Verification:** `15/15 PASSED`\n"
        f"- **Canonical Freeze:** `29/29` (`CBE-0.7.0` `STRICTLY_FROZEN`) | **Execution Time:** `{elapsed}s`\n",
        encoding="utf-8",
    )

    # SHA-256 Artifact Manifest (explicitly excludes itself)
    manifest_entries: Dict[str, str] = {}
    for p in sorted(OUT_DIR.rglob("*")):
        if p.is_file() and p.name != "CBE_Sprint_63_SHA256_Artifact_Manifest.json":
            manifest_entries[p.relative_to(OUT_DIR).as_posix()] = _sha256_file(p)
    manifest_sha = _write_json(OUT_DIR / "CBE_Sprint_63_SHA256_Artifact_Manifest.json", {
        "sprint": "MASTER_SPRINT_63",
        "design_identity": PAPER_PORTFOLIO_DESIGN_IDENTITY,
        "manifest_excludes_self": True,
        "generated_at_utc": generated_at,
        "file_count": len(manifest_entries),
        "files": manifest_entries,
    })

    return {
        "status": "SPRINT63_PAPER_PORTFOLIO_PROTOCOL_DESIGN_COMPLETE",
        "operational_data_status": "MULTI_ASSET_OPERATIONAL_DATA_NOT_READY",
        "execution_seconds": elapsed,
        "evidence_registry_count": len(registry_entries),
        "draft_protocol_sha256": proto_sha,
        "manifest_sha256": manifest_sha,
        "manifest_file_count": len(manifest_entries),
        "synthetic_passed": syn_ver["scenarios_passed"],
    }


if __name__ == "__main__":
    print(json.dumps(run_sprint63(), indent=2))
