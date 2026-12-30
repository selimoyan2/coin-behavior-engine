"""Read-Only Economic Management API Service (/api/economic/v1/*) for Dashboard V17.

Strictly read-only (GET only). Zero real execution endpoints, zero activation endpoints,
zero filesystem path disclosure, zero synthetic fixture leakage into normal application APIs.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from coin_behavior_engine.economic_engine.contracts import (
    COST_SCENARIOS,
    LIVE_MODEL_INFERENCE_ENABLED,
    PRODUCTION_APPROVED,
    REAL_TRADING_ENABLED,
    SIMULATION_ONLY,
)
from coin_behavior_engine.economic_engine.operational_collector import (
    COLLECTOR_ENABLED,
    COLLECTOR_IDENTITY,
    NETWORK_FETCH_ENABLED,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    CURRENT_CAMPAIGN_STATE,
    OBSERVATION_ACTIVE,
    PAPER_ENGINE_IDENTITY,
    PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
    PROTOCOL_LOCKED,
    REAL_EXECUTION_ALLOWED,
    compute_policy_hash_manifest,
)
from coin_behavior_engine.economic_engine.paper_event_store import EVENT_STORE_IDENTITY, SCHEMA_VERSION
from coin_behavior_engine.economic_engine.paper_observation_runtime import (
    PAPER_RUNTIME_IDENTITY,
    PaperObservationRuntime,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"

_CACHE: Dict[str, Any] = {}

_LIFECYCLE_LABELS_TR: Dict[str, str] = {
    "ACTIVE": "Bilimsel gözlem aktif",
    "INACTIVE": "Bilimsel gözlem henüz başlamadı",
    "DRAFT": "Bilimsel gözlem henüz başlamadı",
    "PAUSED": "Gözlem duraklatıldı",
    "INTEGRITY_REVIEW_REQUIRED": "Bütünlük incelemesi gerekli",
    "AWAITING_FINAL_EVALUATION": "Gözlem tamamlandı",
    "COMPLETED": "Gözlem tamamlandı",
    "DATA_UNAVAILABLE": "Veri geçici olarak kullanılamıyor",
}


def _read_live_runtime_operational_state() -> Dict[str, Any]:
    """Read live persisted SQLite operational state under strict Option B allowlist.

    If CBE_PAPER_EVENT_STORE_DB is set and cannot be opened/verified, returns explicit
    DATA_UNAVAILABLE degraded state (never silently fakes healthy inactive!).
    """
    db_env = os.environ.get("CBE_PAPER_EVENT_STORE_DB", "").strip()
    if not db_env:
        return {
            "source": "DEFAULT_INACTIVE_NO_DB_CONFIGURED",
            "db_accessible": True,
            "campaign_exists": False,
            "campaign_id": None,
            "lifecycle_state": CURRENT_CAMPAIGN_STATE,
            "observation_active": OBSERVATION_ACTIVE,
            "protocol_locked": PROTOCOL_LOCKED,
            "formal_lock_id": None,
            "observation_start_utc": None,
            "observation_end_utc": None,
            "elapsed_hours": None,
            "remaining_hours": None,
            "next_scheduled_review_utc": None,
            "scheduler_status": "STOPPED",
            "scheduler_healthy": False,
            "scheduler_heartbeat_stale": True,
            "last_scheduler_heartbeat_utc": None,
            "integrity_valid": True,
            "generic_incident_count": 0,
            "restricted_performance_transmitted": False,
        }
    try:
        db_path = Path(db_env)
        if not db_path.exists():
            return {
                "source": "CONFIGURED_DB_NOT_YET_INITIALIZED",
                "db_accessible": True,
                "campaign_exists": False,
                "campaign_id": None,
                "lifecycle_state": "INACTIVE",
                "observation_active": False,
                "protocol_locked": False,
                "formal_lock_id": None,
                "observation_start_utc": None,
                "observation_end_utc": None,
                "elapsed_hours": None,
                "remaining_hours": None,
                "next_scheduled_review_utc": None,
                "scheduler_status": "STOPPED",
                "scheduler_healthy": False,
                "scheduler_heartbeat_stale": True,
                "last_scheduler_heartbeat_utc": None,
                "integrity_valid": True,
                "generic_incident_count": 0,
                "restricted_performance_transmitted": False,
            }
        rt = PaperObservationRuntime(db_path)
        snap = rt.get_option_b_operational_snapshot()
        snap["source"] = "LIVE_SQLITE_PERSISTED_STATE"
        snap["db_accessible"] = True
        return snap
    except Exception:
        return {
            "source": "SQLITE_ACCESS_ERROR",
            "db_accessible": False,
            "campaign_exists": False,
            "campaign_id": None,
            "lifecycle_state": "DATA_UNAVAILABLE",
            "observation_active": False,
            "protocol_locked": False,
            "formal_lock_id": None,
            "observation_start_utc": None,
            "observation_end_utc": None,
            "elapsed_hours": None,
            "remaining_hours": None,
            "next_scheduled_review_utc": None,
            "scheduler_status": "UNAVAILABLE",
            "scheduler_healthy": False,
            "scheduler_heartbeat_stale": True,
            "last_scheduler_heartbeat_utc": None,
            "integrity_valid": False,
            "generic_incident_count": 1,
            "restricted_performance_transmitted": False,
        }


def _load_cached_json(key: str, path: Path) -> Dict[str, Any]:
    if key not in _CACHE and path.exists():
        _CACHE[key] = json.loads(path.read_text(encoding="utf-8"))
    return _CACHE.get(key, {})


PORTFOLIO_CATALOG: List[Dict[str, Any]] = [
    {
        "portfolio_id": "PORTFOLIO_A_CASH_CONTROL",
        "display_name_tr": "Portföy A — Nakit Kontrol (100% USDT)",
        "policy_ref": "B0_CASH",
        "policy_hash_key": "strategies_b0_b4",
        "description_tr": "%100 sanal USDT rezervi; sıfır faiz, sıfır getiri, periyodik işlem yok.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 1.0, "BTCUSDT": 0.0, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_schedule": "NONE (Periyodik işlem yok)",
        "max_single_risky_cap": 0.0,
    },
    {
        "portfolio_id": "PORTFOLIO_B_BTC_CONTROL",
        "display_name_tr": "Portföy B — BTC Al-ve-Tut Kontrol",
        "policy_ref": "B1_BUY_AND_HOLD",
        "policy_hash_key": "strategies_b0_b4",
        "description_tr": "%100 BTCUSDT başlangıç spot girişi; ücret-duyarlı giriş, periyodik yeniden dengeleme yok.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.0, "BTCUSDT": 1.0, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_schedule": "NONE (Tek başlangıç girişi)",
        "max_single_risky_cap": 1.0,
    },
    {
        "portfolio_id": "PORTFOLIO_C_BALANCED_BTC",
        "display_name_tr": "Portföy C — Dengeli BTC / USDT (%50 / %50)",
        "policy_ref": "P0_BTC_CASH_REFERENCE (R50 / B5)",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%50 BTCUSDT + %50 sanal USDT rezervi; 168 saatlik haftalık kontrol, %5 ölü bant.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.50, "BTCUSDT": 0.50, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_schedule": "168 saat (Haftalık) — 0.05 ölü bant",
        "max_single_risky_cap": 0.50,
    },
    {
        "portfolio_id": "PORTFOLIO_D_HIGHER_BTC_EXPOSURE",
        "display_name_tr": "Portföy D — Yüksek BTC Ağırlıklı (%80 / %20)",
        "policy_ref": "R20_BTC_80_RESERVE_20",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%80 BTCUSDT + %20 sanal USDT rezervi; 168 saatlik haftalık kontrol, %5 ölü bant.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.20, "BTCUSDT": 0.80, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_schedule": "168 saat (Haftalık) — 0.05 ölü bant",
        "max_single_risky_cap": 0.80,
    },
    {
        "portfolio_id": "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET",
        "display_name_tr": "Portföy E — Eşit Ağırlıklı Çoklu Varlık",
        "policy_ref": "P1_MULTI_ASSET_EQUAL_WEIGHT",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%20 USDT rezervi + BTC, ETH, SOL, BNB için %20'şer eşit ağırlık; 168 saatlik haftalık kontrol.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.20, "BTCUSDT": 0.20, "ETHUSDT": 0.20, "SOLUSDT": 0.20, "BNBUSDT": 0.20},
        "rebalance_schedule": "168 saat (Haftalık) — 0.05 varlık başı ölü bant",
        "max_single_risky_cap": 0.40,
    },
    {
        "portfolio_id": "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET",
        "display_name_tr": "Portföy F — Muhafazakâr Ters-Volatilite Çoklu Varlık",
        "policy_ref": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%50 sabit USDT rezervi + %50 nedensel 168 saatlik ters-volatilite dağılımı (varlık başı azami %25 tavan).",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "DYNAMIC_CAUSAL_INVERSE_VOL",
        "target_weights": {
            "USDT_RESERVE": 0.50,
            "DYNAMIC_RISKY_POOL": 0.50,
            "BTCUSDT": None, "ETHUSDT": None, "SOLUSDT": None, "BNBUSDT": None,
        },
        "target_weights_note_tr": "Riskli varlık ağırlıkları nedensel 168 saatlik volatilite verisi hazır olmadan hesaplanmaz (eşit ağırlık yerine konmaz).",
        "rebalance_schedule": "168 saat (Haftalık) — 0.05 varlık başı ölü bant",
        "max_single_risky_cap": 0.25,
    },
]

VALID_PORTFOLIO_IDS = {p["portfolio_id"] for p in PORTFOLIO_CATALOG}


def _enrich_portfolio(item: Dict[str, Any], policy_hashes: Dict[str, Any]) -> Dict[str, Any]:
    p_hash = policy_hashes.get(item["policy_hash_key"], {}).get("sha256", "")
    return {
        **item,
        "policy_implementation_sha256": p_hash,
        "protocol_reference": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V2",
        "observation_state": CURRENT_CAMPAIGN_STATE,
        "observation_state_tr": "Başlatılmadı (DRAFT)",
        "balances_initialized": False,
        "actual_holdings": None,
        "actual_allocation": None,
        "actual_allocation_label_tr": "Henüz oluşturulmadı",
        "current_equity_usdt": None,
        "realized_pnl_usdt": None,
        "unrealized_pnl_usdt": None,
        "net_return_pct": None,
        "peak_equity_usdt": None,
        "drawdown_pct": None,
        "transaction_costs_usdt": None,
        "last_rebalance_utc": None,
        "next_scheduled_review_utc": None,
        "data_availability": "NOT_INITIALIZED",
    }


class EconomicApiService:
    """Strictly read-only Economic Management API (/api/economic/v1/*)."""

    @classmethod
    def handle_request(
        cls,
        url_path: str,
        query_params: Optional[Dict[str, List[str]]] = None,
        method: str = "GET",
    ) -> Tuple[int, Dict[str, Any]]:
        if method.upper() != "GET":
            return 403, {
                "error": "READ_ONLY_ENDPOINT",
                "message": "Economic API v1 is strictly read-only. Activation, protocol locking, and real orders are prohibited.",
            }
        qp = query_params or {}
        policy_hashes = compute_policy_hash_manifest()
        ev_reg = _load_cached_json("evidence", S63_DIR / "CBE_Economic_Evidence_Registry_V1.json")
        v2_proto = _load_cached_json("proto_v2", S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json")
        v2_sha = (
            hashlib.sha256((S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json").read_bytes()).hexdigest()
            if (S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json").exists()
            else None
        )

        if url_path == "/api/economic/v1/status":
            live = _read_live_runtime_operational_state()
            lc_state = live["lifecycle_state"]
            lc_label_tr = _LIFECYCLE_LABELS_TR.get(lc_state, "Bilimsel gözlem henüz başlamadı")
            sched_tr = (
                "Zamanlayıcı çalışıyor"
                if live["scheduler_healthy"]
                else ("Zamanlayıcı bağlantısı kesildi" if live["campaign_exists"] else "Zamanlayıcı beklemede")
            )
            return 200, {
                "evidence_type": "OPERATIONAL_METADATA",
                "dashboard_version": "V17",
                "paper_engine_identity": PAPER_RUNTIME_IDENTITY if live["campaign_exists"] else PAPER_ENGINE_IDENTITY,
                "event_store_identity": EVENT_STORE_IDENTITY,
                "event_store_schema_version": SCHEMA_VERSION,
                "state_source": live["source"],
                "db_accessible": live["db_accessible"],
                "campaign_exists": live["campaign_exists"],
                "campaign_id": live["campaign_id"],
                "campaign_state": lc_state,
                "campaign_state_tr": lc_label_tr,
                "visibility_policy": "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED",
                "restricted_performance_transmitted": False,
                "approved_execution_parameters_count": 17,
                "p1_order_book_sync_remediated": True,
                "latest_protocol_candidate": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1",
                "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
                "external_backup_required": False,
                "external_backup_enabled": False,
                "daily_local_backup_required": False,
                "daily_local_backup_enabled": False,
                "scheduled_checkpoint_enabled": False,
                "backup_retention_automation_enabled": False,
                "independent_immutability_verified": False,
                "offhost_disaster_recovery_verified": False,
                "governance_labels_tr": {
                    "persistence": "Kalıcı yerel veri deposu",
                    "backup": "Yedekleme şu aşamada devre dışı",
                    "external_storage": "Harici depolama kullanılmıyor",
                    "observation": lc_label_tr,
                    "protocol": "Protokol kilitli" if live["protocol_locked"] else "Protokol nihai onay bekliyor",
                    "risk": "Veri kaybı riski: bağımsız yedekleme bulunmuyor",
                    "real_money": "Gerçek para kullanılmıyor",
                    "real_trading": "Gerçek ticaret devre dışı",
                    "option_b": "Korunan bilimsel sonuçlar kısıtlı",
                },
                "simulation_only": SIMULATION_ONLY,
                "real_trading_enabled": REAL_TRADING_ENABLED,
                "real_execution_allowed": REAL_EXECUTION_ALLOWED,
                "live_model_inference_enabled": LIVE_MODEL_INFERENCE_ENABLED,
                "production_approved": PRODUCTION_APPROVED,
                "observation_active": bool(live["observation_active"]),
                "protocol_locked": bool(live["protocol_locked"]),
                "formal_lock_id": live["formal_lock_id"],
                "planned_virtual_capital_usdt": 60000.0,
                "planned_portfolio_count": 6,
                "planned_observation_duration_days": 180,
                "actual_current_equity_usdt": None,
                "actual_net_return_pct": None,
                "actual_realized_pnl_usdt": None,
                "actual_unrealized_pnl_usdt": None,
                "actual_drawdown_pct": None,
                "actual_observation_start_utc": live["observation_start_utc"],
                "actual_observation_end_utc": live["observation_end_utc"],
                "actual_elapsed_duration_hours": live["elapsed_hours"],
                "remaining_duration_hours": live["remaining_hours"],
                "next_scheduled_review_utc": live["next_scheduled_review_utc"],
                "last_scheduler_heartbeat_utc": live["last_scheduler_heartbeat_utc"],
                "scheduler_status": live["scheduler_status"],
                "scheduler_healthy": live["scheduler_healthy"],
                "scheduler_heartbeat_stale": live["scheduler_heartbeat_stale"],
                "scheduler_status_tr": sched_tr,
                "integrity_valid": live["integrity_valid"],
                "generic_incident_count": live["generic_incident_count"],
                "balances_initialized": bool(live["campaign_exists"]),
                "activation_readiness": "PAPER_OBSERVATION_ACTIVE" if live["observation_active"] else "PAPER_OBSERVATION_ACTIVATION_BLOCKED",
                "default_timezone": "Europe/Istanbul",
                "internal_timezone": "UTC",
            }

        if url_path == "/api/economic/v1/portfolios":
            items = [_enrich_portfolio(p, policy_hashes) for p in PORTFOLIO_CATALOG]
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "count": len(items),
                "planned_total_virtual_capital_usdt": 60000.0,
                "balances_initialized": False,
                "portfolios": items,
            }

        if url_path.startswith("/api/economic/v1/portfolios/"):
            pid = url_path.rsplit("/", 1)[-1].strip()
            if pid not in VALID_PORTFOLIO_IDS:
                return 404, {"error": "PORTFOLIO_NOT_FOUND", "portfolio_id": pid}
            match = next(p for p in PORTFOLIO_CATALOG if p["portfolio_id"] == pid)
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "portfolio": _enrich_portfolio(match, policy_hashes),
            }

        if url_path == "/api/economic/v1/transactions":
            return 200, {
                "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                "observation_active": False,
                "total_count": 0,
                "empty_state_tr": "Henüz sanal işlem oluşturulmadı.",
                "filters_supported": ["portfolio", "instrument", "date_range", "side", "status"],
                "transactions": [],
            }

        if url_path == "/api/economic/v1/performance":
            return 200, {
                "evidence_type": "HISTORICAL_AND_PROSPECTIVE_SEPARATED",
                "visibility_policy": "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED",
                "restricted_performance_transmitted": False,
                "historical_research": {
                    "evidence_type": "HISTORICAL_RESEARCH",
                    "classification": "RETROSPECTIVE_ADAPTIVE_WALK_FORWARD_RESEARCH",
                    "verdict": "NO_STABLE_INCREMENTAL_ECONOMIC_VALUE_DEMONSTRATED",
                    "period_utc": "2023-01-01T00:00:00Z .. 2026-11-15T22:00:00Z",
                    "initial_capital_usdt": 10000.0,
                    "cost_assumption": "SCENARIO_BASE_COST (10 bps comm + 5 bps slip)",
                    "series_note_tr": "Tarihsel backtest sonuçları asla ileriye dönük sanal portföy performansıyla birleştirilmez.",
                    "rows": [
                        {"portfolio": "P0_BTC_CASH_REFERENCE (R50)", "schedule": "WEEKLY (168h)", "net_return_pct": 115.43, "max_drawdown_pct": -30.35, "sharpe": 0.967, "costs_usdt": 26.75, "stat_accepted": False},
                        {"portfolio": "R20_BTC_80_RESERVE_20", "schedule": "WEEKLY (168h)", "net_return_pct": 221.66, "max_drawdown_pct": -45.07, "sharpe": 0.985, "costs_usdt": 30.21, "stat_accepted": False},
                        {"portfolio": "P1_MULTI_ASSET_EQUAL_WEIGHT", "schedule": "WEEKLY (168h)", "net_return_pct": 239.93, "max_drawdown_pct": -52.16, "sharpe": 0.971, "costs_usdt": 73.56, "stat_accepted": False},
                        {"portfolio": "P2_MULTI_ASSET_INVERSE_VOLATILITY", "schedule": "WEEKLY (168h)", "net_return_pct": 151.31, "max_drawdown_pct": -51.67, "sharpe": 0.798, "costs_usdt": 310.80, "stat_accepted": False},
                        {"portfolio": "P3_MULTI_ASSET_RISK_BUDGET", "schedule": "WEEKLY (168h)", "net_return_pct": 173.43, "max_drawdown_pct": -50.94, "sharpe": 0.853, "costs_usdt": 308.47, "stat_accepted": False},
                        {"portfolio": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE", "schedule": "WEEKLY (168h)", "net_return_pct": 112.33, "max_drawdown_pct": -31.75, "sharpe": 0.914, "costs_usdt": 99.09, "stat_accepted": False},
                    ],
                },
                "prospective_paper_observation": {
                    "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                    "status": "NOT_STARTED",
                    "empty_state_tr": "İleriye dönük sanal portföy gözlemi henüz başlatılmadı.",
                    "rows": [],
                },
            }

        if url_path == "/api/economic/v1/risk":
            return 200, {
                "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                "observation_active": False,
                "actual_metrics": {
                    "max_drawdown_pct": None, "current_drawdown_pct": None, "annualized_volatility_pct": None,
                    "sharpe_ratio": None, "sortino_ratio": None, "calmar_ratio": None,
                    "reserve_exposure_pct": None, "asset_concentration_hhi": None, "turnover": None,
                    "cost_drag_pct": None, "data_coverage_pct": None, "stale_valuation_count": None,
                },
                "undefined_reason": "OBSERVATION_NOT_STARTED_NO_DAILY_OBSERVATIONS",
                "static_policy_constraints": [
                    {"portfolio_id": p["portfolio_id"], "max_single_risky_cap": p["max_single_risky_cap"], "target_reserve": p["target_weights"]["USDT_RESERVE"]}
                    for p in PORTFOLIO_CATALOG
                ],
            }

        if url_path == "/api/economic/v1/costs":
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "primary_proposed_scenario": "SCENARIO_BASE_COST",
                "disclaimer_tr": "Bu değerler modellenmiş araştırma varsayımlarıdır; doğrulanmış güncel borsa komisyon tarifesi değildir.",
                "scenarios": {
                    k: {"commission_bps": str(v.commission_bps), "slippage_bps": str(v.slippage_bps), "min_notional_usdt": str(v.min_notional_usdt)}
                    for k, v in COST_SCENARIOS.items()
                },
                "actual_cumulative_costs": {
                    "total_commission_usdt": None, "total_slippage_usdt": None, "total_costs_usdt": None,
                    "reason": "OBSERVATION_NOT_STARTED",
                },
            }

        if url_path == "/api/economic/v1/evidence":
            entries = list(ev_reg.get("entries", []))
            sprint_f = (qp.get("sprint", [""])[0] or "").strip().upper()
            disp_f = (qp.get("disposition", [""])[0] or "").strip().upper()
            q_f = (qp.get("q", [""])[0] or "").strip().lower()
            if sprint_f:
                entries = [e for e in entries if str(e.get("original_sprint", "")).upper() == sprint_f]
            if disp_f:
                entries = [e for e in entries if disp_f in str(e.get("disposition", "")).upper()]
            if q_f:
                entries = [e for e in entries if q_f in str(e.get("strategy_identity", "")).lower() or q_f in str(e.get("disposition", "")).lower()]
            return 200, {
                "evidence_type": "HISTORICAL_RESEARCH",
                "registry_identity": ev_reg.get("registry_identity", "CBE-ECONOMIC-EVIDENCE-REGISTRY-1.0.0"),
                "verdict": "NO_STABLE_INCREMENTAL_ECONOMIC_VALUE_DEMONSTRATED",
                "total_entries": ev_reg.get("entries_count", len(entries)),
                "filtered_count": len(entries),
                "entries": entries,
            }

        if url_path == "/api/economic/v1/protocol":
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "protocol_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V2",
                "protocol_version": "2.0.0-DRAFT",
                "protocol_sha256": v2_sha,
                "status": "DRAFT_NOT_LOCKED",
                "protocol_locked": PROTOCOL_LOCKED,
                "proposed_duration_days": 180,
                "actual_observation_start_utc": None,
                "actual_observation_end_utc": None,
                "formal_evaluation_authorized": False,
                "draft_v1_preserved_sha256": "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e",
                "v1_to_v2_changes": [
                    "Prospective Execution Contract V2: post-decision bid/ask quote validation (zero retrospective t+1 open fills).",
                    "Exact SHA-256 bindings for all 7 policy, accounting, execution, and event-store implementation files.",
                    "Explicit Portfolio F causal warmup requirement (>=169 contiguous closed 1h candles = 168 valid hourly returns).",
                    "Transactional local SQLite WAL event store (CBE-PAPER-EVENT-STORE-0.1.0) specification.",
                    "Technical scientific isolation controls & Option B cross-protocol governance sign-off gate.",
                ],
                "policy_hashes_count": len(policy_hashes),
                "protocol_summary": v2_proto.get("summary", {}) if v2_proto else {},
            }

        if url_path == "/api/economic/v1/data-readiness":
            op_dir_env = os.environ.get("CBE_MULTI_ASSET_OPERATIONAL_DIR", "").strip()
            meta_candidates = [Path(op_dir_env) / "operational_readiness_metadata.json"] if op_dir_env else []
            meta_candidates.append(Path("/app/data/multi_asset_operational/operational_readiness_metadata.json"))
            live_meta = None
            for cand in meta_candidates:
                if cand.exists():
                    try:
                        live_meta = json.loads(cand.read_text(encoding="utf-8"))
                        break
                    except Exception:
                        live_meta = None
            if live_meta:
                return 200, {
                    "evidence_type": "OPERATIONAL_METADATA",
                    "collector_identity": live_meta.get("collector_identity", COLLECTOR_IDENTITY),
                    "collector_enabled": bool(live_meta.get("collector_enabled", False)),
                    "network_fetch_enabled": bool(live_meta.get("network_fetch_enabled", False)),
                    "scheduler_enabled": bool(live_meta.get("scheduler_enabled", False)),
                    "actual_scheduler_execution_verified": bool(live_meta.get("actual_scheduler_execution_verified", False)),
                    "last_scheduled_execution_utc": live_meta.get("last_scheduled_execution_utc"),
                    "incremental_append_status": live_meta.get("incremental_append_status", "INCREMENTAL_APPEND_PENDING_NEXT_HOURLY_CLOSE"),
                    "multi_asset_operational_data_ready": bool(live_meta.get("multi_asset_warmup_ready", False)),
                    "warmup_status": live_meta.get("warmup_status", "MULTI_ASSET_WARMUP_NOT_READY"),
                    "common_contiguous_candle_count": live_meta.get("common_contiguous_candle_count", 0),
                    "common_warmup_start_utc": live_meta.get("common_warmup_start_utc"),
                    "common_warmup_end_utc": live_meta.get("common_warmup_end_utc"),
                    "portfolio_f_min_contiguous_1h_candles": PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
                    "quote_infrastructure_readiness": "CONTRACT_DEFINED_INACTIVE_NOT_COLLECTING",
                    "instruments": live_meta.get("instruments", []),
                }
            return 200, {
                "evidence_type": "OPERATIONAL_METADATA",
                "collector_identity": COLLECTOR_IDENTITY,
                "collector_enabled": COLLECTOR_ENABLED,
                "network_fetch_enabled": NETWORK_FETCH_ENABLED,
                "scheduler_enabled": False,
                "actual_scheduler_execution_verified": False,
                "last_scheduled_execution_utc": None,
                "incremental_append_status": "NOT_STARTED",
                "multi_asset_operational_data_ready": False,
                "warmup_status": "PAPER_PORTFOLIO_WARMUP_NOT_READY",
                "portfolio_f_min_contiguous_1h_candles": PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
                "quote_infrastructure_readiness": "CONTRACT_DEFINED_INACTIVE_NOT_COLLECTING",
                "instruments": [
                    {"symbol": "BTCUSDT", "data_source": "Mevcut BTC Operasyonel Arşivi", "timeframe": "1h", "collector_status": "EXISTING_5MIN_INCREMENTAL_ARCHIVE", "activated": True, "network_fetch": True, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": 0, "warmup_ready": True, "freshness": "OPERATIONAL_ARCHIVE_AVAILABLE", "scheduler_status": "ACTIVE_5M_CRON"},
                    {"symbol": "ETHUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
                    {"symbol": "SOLUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
                    {"symbol": "BNBUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
                ],
            }

        if url_path == "/api/economic/v1/activation-readiness":
            backup_set = bool(os.environ.get("CBE_GOV_BACKUP_DEST")) and bool(os.environ.get("CBE_GOV_BACKUP_KEY_ID"))
            _, dr_live = EconomicApiService.handle_request("/api/economic/v1/data-readiness", method="GET")
            collector_auth_met = bool(dr_live.get("collector_enabled", False))
            multi_data_met = bool(dr_live.get("multi_asset_operational_data_ready", False))
            warmup_met = dr_live.get("warmup_status") == "MULTI_ASSET_OPERATIONAL_WARMUP_READY"
            prod_deployed = os.environ.get("CBE_ENV", "").strip().lower() == "production"
            gates = [
                {"id": "G01", "name_tr": "Bağımsız Ekonomik Mimari Denetimi (Sprint 64)", "met": True, "status": "PASSED_INTERNAL_AUDIT"},
                {"id": "G02", "name_tr": "Portföy Politika SHA-256 Hash Bağlaması", "met": True, "status": "VERIFIED_IN_DRAFT_V2"},
                {"id": "G03", "name_tr": "Gözlem Protokolü DRAFT_V2 Operatör Onayı", "met": False, "status": "AWAITING_OPERATOR_APPROVAL"},
                {"id": "G04", "name_tr": "Resmi Protokol Kilidi (Protocol Lock)", "met": False, "status": "NOT_LOCKED"},
                {"id": "G05", "name_tr": "Çoklu Varlık Veri Toplayıcı Aktivasyon İzni", "met": collector_auth_met, "status": "AUTHORIZED_AND_ACTIVE" if collector_auth_met else "COLLECTOR_NOT_AUTHORIZED"},
                {"id": "G06", "name_tr": "Operasyonel Çoklu Varlık Veri Hazırlığı (ETH/SOL/BNB)", "met": multi_data_met, "status": "MULTI_ASSET_WARMUP_ACQUIRED" if multi_data_met else "MULTI_ASSET_DATA_NOT_READY"},
                {"id": "G07", "name_tr": "Portföy F Nedensel Isınma Verisi (>=169 Saatlik Mum)", "met": warmup_met, "status": "COMMON_169H_WARMUP_VERIFIED" if warmup_met else "PAPER_PORTFOLIO_WARMUP_NOT_READY"},
                {"id": "G08", "name_tr": "İleriye Dönük Yürütme Sözleşmesi V2 Onayı", "met": False, "status": "DRAFT_REMEDIATION_AWAITING_APPROVAL"},
                {"id": "G09", "name_tr": "Yerel İşlemsel Olay Deposu (SQLite WAL) Doğrulaması", "met": True, "status": "LOCAL_TRANSACTIONAL_STORE_VERIFIED"},
                {"id": "G10", "name_tr": "Yerel Veritabanı Kalıcılığı ve Muhasebe Bütünlüğü (G10_V3)", "met": True, "status": "LOCAL_DATABASE_PERSISTENCE_AND_ACCOUNTING_INTEGRITY_VERIFIED"},
                {"id": "G11", "name_tr": "Çapraz Protokol Bilimsel İzolasyon Yönetişim Onayı (Seçenek B)", "met": False, "status": "OPTION_B_FINAL_GOVERNANCE_APPROVAL_PENDING"},
                {"id": "G12", "name_tr": "Yedekleme Gereksinimi Operatör Tarafından Ertelendi (G12_V3)", "met": False, "status": "BACKUP_REQUIREMENT_DEFERRED_BY_OPERATOR"},
                {"id": "G13", "name_tr": "Üretim Dağıtım Yetkisi", "met": prod_deployed, "status": "DEPLOYED_INACTIVE_V17" if prod_deployed else "NOT_AUTHORIZED"},
                {"id": "G14", "name_tr": "Sanal Portföy Gözlem Aktivasyon Yetkisi", "met": False, "status": "NOT_AUTHORIZED"},
            ]
            return 200, {
                "evidence_type": "OPERATIONAL_METADATA",
                "overall_status": "ACTIVATION_BLOCKED",
                "automatic_activation_allowed": False,
                "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
                "option_b_visibility_policy": "OPERATIONAL_HEALTH_ONLY_ECONOMIC_PERFORMANCE_RESTRICTED",
                "scientific_gates": {"Gate_A": "2027-03-14T20:00:00Z", "Gate_B": "2027-06-12T20:00:00Z", "Gate_C": "2027-07-01T00:00:00Z"},
                "gate_separation": {
                    "technically_verified_gates": sum(1 for g in gates if g["met"]),
                    "operator_deferred_requirements": 1,
                    "pending_approvals": sum(1 for g in gates if not g["met"] and g["id"] != "G12"),
                },
                "gates": gates,
            }

        return 404, {"error": "ECONOMIC_ENDPOINT_NOT_FOUND", "path": url_path}
