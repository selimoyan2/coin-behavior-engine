"""Read-Only Economic Management API Service (/api/economic/v1/*) for Dashboard V17.

Strictly read-only (GET only). Zero real execution endpoints, zero activation endpoints,
zero filesystem path disclosure, zero synthetic fixture leakage into normal application APIs.
Unified authoritative operational state projection (Sprint 72.3) enforcing Option B isolation
across all ten Dashboard V17 views without hardcoding active or inactive states.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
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
    OBSERVATION_DURATION_HOURS,
    PAPER_RUNTIME_IDENTITY,
    PaperObservationRuntime,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S72_1_DIR = REPO_ROOT / "research_outputs" / "sprint72_1_runtime_completion"

_CACHE: Dict[str, Any] = {}

_LIFECYCLE_LABELS_TR: Dict[str, str] = {
    "ACTIVE": "Bilimsel gözlem aktif",
    "OBSERVING": "Bilimsel gözlem aktif",
    "INACTIVE": "Bilimsel gözlem henüz başlamadı",
    "DRAFT": "Bilimsel gözlem henüz başlamadı",
    "READY_NOT_STARTED": "Protokol kilitli — Gözlem başlatılmadı",
    "PAUSED": "Gözlem duraklatıldı",
    "INTEGRITY_REVIEW_REQUIRED": "Bütünlük incelemesi gerekli",
    "AWAITING_FINAL_EVALUATION": "Gözlem tamamlandı — Nihai değerlendirme bekliyor",
    "COMPLETED": "Gözlem tamamlandı",
    "DATA_UNAVAILABLE": "Veri geçici olarak kullanılamıyor",
    "UNKNOWN": "Durum doğrulanamadı",
}

_ACCESS_STATE_LABELS_TR: Dict[str, str] = {
    "NOT_INITIALIZED": "Henüz başlatılmadı",
    "RESTRICTED_BY_OPTION_B": "Bilimsel protokol kapsamında kısıtlı",
    "NOT_YET_AVAILABLE": "Henüz ölçüm oluşmadı",
    "DATA_UNAVAILABLE": "Veri şu anda kullanılamıyor",
    "NOT_APPLICABLE": "Bu portföy için uygulanmaz",
    "INTEGRITY_REVIEW_REQUIRED": "Bütünlük incelemesi gerekiyor",
    "UNKNOWN": "Durum doğrulanamadı",
}

APPROVED_COMPARISONS_DESIGN: List[Dict[str, str]] = [
    {"id": "H1", "pair": "C vs B", "description_tr": "Dengeli Bitcoin (C) vs Bitcoin Al ve Tut (B)"},
    {"id": "H2", "pair": "D vs B", "description_tr": "Yüksek Bitcoin Ağırlığı (D) vs Bitcoin Al ve Tut (B)"},
    {"id": "H3", "pair": "D vs C", "description_tr": "Yüksek Bitcoin Ağırlığı (D) vs Dengeli Bitcoin (C)"},
    {"id": "H4", "pair": "E vs D", "description_tr": "Eşit Ağırlıklı Çoklu Varlık (E) vs Yüksek Bitcoin Ağırlığı (D)"},
    {"id": "H5", "pair": "F vs C", "description_tr": "Muhafazakâr Ters Volatilite (F) vs Dengeli Bitcoin (C)"},
]


def _load_cached_json(key: str, path: Path) -> Dict[str, Any]:
    if key not in _CACHE and path.exists():
        _CACHE[key] = json.loads(path.read_text(encoding="utf-8"))
    return _CACHE.get(key, {})


def _parse_iso_utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        s = ts.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).astimezone(timezone.utc)
    except Exception:
        return None


def _derive_protocol_version_label(proto_id: Optional[str], locked: bool) -> str:
    pid = str(proto_id or "")
    if "V6.1" in pid or "V6_1" in pid:
        return "V6.1 — Resmî Olarak Kilitli" if locked else "V6.1 — Onay Bekliyor (Taslak)"
    if "V6" in pid:
        return "V6 — Resmî Olarak Kilitli" if locked else "V6 — Onay Bekliyor (Taslak)"
    return f"{pid} — Kilitli" if (pid and locked) else "DRAFT_V6.1 — Onay Bekliyor"


def _compute_next_daily_valuation_utc(now_dt: datetime) -> str:
    nxt = (now_dt.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    return nxt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_live_runtime_operational_state() -> Dict[str, Any]:
    """Single authoritative read-only operational state projection (strict Option B allowlist).

    Never reads or serializes protected balances, holdings, equity, PnL, returns, or fills.
    If CBE_PAPER_EVENT_STORE_DB is set and unreadable/corrupt, returns explicit DATA_UNAVAILABLE.
    """
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    next_daily_val = _compute_next_daily_valuation_utc(now_dt)

    v6_1_path = S72_1_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6_1.json"
    default_proto_sha = (
        hashlib.sha256(v6_1_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if v6_1_path.exists()
        else None
    )

    def _base_inactive(source: str, lc_state: str = CURRENT_CAMPAIGN_STATE) -> Dict[str, Any]:
        return {
            "schema_version": "2.0.0",
            "state_as_of_utc": now_iso,
            "source": source,
            "db_accessible": True,
            "campaign_exists": False,
            "campaign_id": None,
            "lifecycle_state": lc_state,
            "observation_active": False,
            "protocol_locked": False,
            "protocol_source_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1",
            "protocol_version": "V6.1",
            "protocol_version_label_tr": _derive_protocol_version_label("CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1", False),
            "protocol_sha256": default_proto_sha,
            "formal_lock_id": None,
            "formal_lock_timestamp_utc": None,
            "observation_start_utc": None,
            "observation_end_utc": None,
            "observation_duration_hours": OBSERVATION_DURATION_HOURS,
            "elapsed_hours": None,
            "remaining_hours": None,
            "observation_progress_pct": None,
            "initialized_portfolio_count": 0,
            "initial_allocation_operational_state": "NOT_STARTED",
            "next_scheduled_review_utc": None,
            "next_daily_valuation_utc": None,
            "scheduler_status": "STOPPED",
            "scheduler_state": "STOPPED",
            "scheduler_healthy": False,
            "scheduler_heartbeat_stale": True,
            "scheduler_expected_interval_seconds": 60,
            "scheduler_heartbeat_age_seconds": None,
            "last_scheduler_heartbeat_utc": None,
            "integrity_valid": True,
            "generic_incident_count": 0,
            "protected_fields_access_state": "NOT_INITIALIZED",
            "protected_fields_access_label_tr": _ACCESS_STATE_LABELS_TR["NOT_INITIALIZED"],
            "restricted_performance_transmitted": False,
        }

    db_env = os.environ.get("CBE_PAPER_EVENT_STORE_DB", "").strip()
    if not db_env:
        return _base_inactive("DEFAULT_INACTIVE_NO_DB_CONFIGURED", CURRENT_CAMPAIGN_STATE)

    try:
        db_path = Path(db_env)
        # Check for persisted formal protocol lock artifact alongside the DB (even before campaign start)
        lock_file = db_path.parent / "CBE_Sprint_72_2_Formal_Protocol_Lock.json"
        lock_doc: Optional[Dict[str, Any]] = None
        if lock_file.exists():
            try:
                lock_doc = json.loads(lock_file.read_text(encoding="utf-8"))
            except Exception:
                lock_doc = None

        if not db_path.exists():
            st = _base_inactive("CONFIGURED_DB_NOT_YET_INITIALIZED", "INACTIVE")
            if lock_doc and lock_doc.get("protocol_locked") is True:
                st["protocol_locked"] = True
                st["lifecycle_state"] = "READY_NOT_STARTED"
                st["formal_lock_id"] = lock_doc.get("formal_protocol_lock_id")
                st["formal_lock_timestamp_utc"] = lock_doc.get("formal_lock_timestamp_utc")
                st["protocol_source_identity"] = lock_doc.get("protocol_identity", st["protocol_source_identity"])
                st["protocol_sha256"] = lock_doc.get("protocol_sha256", st["protocol_sha256"])
                st["protocol_version_label_tr"] = _derive_protocol_version_label(st["protocol_source_identity"], True)
            return st

        rt = PaperObservationRuntime(db_path)
        snap = rt.get_option_b_operational_snapshot(now_utc=now_dt)

        # Read ONLY safe operational counts & campaign metadata (zero balances/holdings/fills!)
        init_port_count = 0
        init_alloc_state = "NOT_STARTED"
        proto_id = "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1"
        proto_sha = default_proto_sha
        with sqlite3.connect(str(db_path), timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            c_row = conn.execute(
                "SELECT protocol_identity, protocol_sha256, initial_allocation_status FROM runtime_campaigns LIMIT 1"
            ).fetchone()
            if c_row is not None:
                proto_id = c_row["protocol_identity"] or proto_id
                proto_sha = c_row["protocol_sha256"] or proto_sha
                init_alloc_state = c_row["initial_allocation_status"] or "PENDING"
            l_row = conn.execute("SELECT COUNT(*) AS c FROM runtime_ledgers").fetchone()
            if l_row is not None:
                init_port_count = int(l_row["c"])

        hb_dt = _parse_iso_utc(snap.get("last_scheduler_heartbeat_utc"))
        hb_age = round((now_dt - hb_dt).total_seconds(), 1) if hb_dt is not None else None
        # Presentation-only heartbeat freshness classification (does NOT alter scheduler execution!)
        if hb_age is None:
            sched_pres_state = "UNAVAILABLE" if snap["campaign_exists"] else "STOPPED"
        elif hb_age <= 180:
            sched_pres_state = snap["scheduler_status"] if snap["scheduler_status"] in ("RUNNING", "IDLE_HEALTHY") else "RUNNING"
        elif hb_age <= 900:
            sched_pres_state = "DELAYED"
        else:
            sched_pres_state = "STALE"

        lc = snap["lifecycle_state"]
        proto_locked = bool(snap["protocol_locked"] or (lock_doc and lock_doc.get("protocol_locked") is True))
        if not snap["campaign_exists"] and proto_locked:
            lc = "READY_NOT_STARTED"

        progress_pct = None
        if snap.get("elapsed_hours") is not None:
            progress_pct = round(max(0.0, min(100.0, (float(snap["elapsed_hours"]) / float(OBSERVATION_DURATION_HOURS)) * 100.0)), 2)

        if lc == "INTEGRITY_REVIEW_REQUIRED":
            access_state = "INTEGRITY_REVIEW_REQUIRED"
        elif snap["campaign_exists"]:
            access_state = "RESTRICTED_BY_OPTION_B"
        else:
            access_state = "NOT_INITIALIZED"

        return {
            "schema_version": "2.0.0",
            "state_as_of_utc": now_iso,
            "source": "LIVE_SQLITE_PERSISTED_STATE",
            "db_accessible": True,
            "campaign_exists": bool(snap["campaign_exists"]),
            "campaign_id": snap["campaign_id"],
            "lifecycle_state": lc,
            "observation_active": bool(snap["observation_active"]),
            "protocol_locked": proto_locked,
            "protocol_source_identity": proto_id,
            "protocol_version": "V6.1" if ("V6.1" in proto_id or "V6_1" in proto_id) else "V6",
            "protocol_version_label_tr": _derive_protocol_version_label(proto_id, proto_locked),
            "protocol_sha256": proto_sha,
            "formal_lock_id": snap.get("formal_lock_id") or (lock_doc.get("formal_protocol_lock_id") if lock_doc else None),
            "formal_lock_timestamp_utc": lock_doc.get("formal_lock_timestamp_utc") if lock_doc else None,
            "observation_start_utc": snap.get("observation_start_utc"),
            "observation_end_utc": snap.get("observation_end_utc"),
            "observation_duration_hours": OBSERVATION_DURATION_HOURS,
            "elapsed_hours": snap.get("elapsed_hours"),
            "remaining_hours": snap.get("remaining_hours"),
            "observation_progress_pct": progress_pct,
            "initialized_portfolio_count": init_port_count,
            "initial_allocation_operational_state": init_alloc_state,
            "next_scheduled_review_utc": snap.get("next_scheduled_review_utc"),
            "next_daily_valuation_utc": next_daily_val if snap["observation_active"] else None,
            "scheduler_status": snap.get("scheduler_status", "STOPPED"),
            "scheduler_state": sched_pres_state,
            "scheduler_healthy": bool(snap.get("scheduler_healthy", False)),
            "scheduler_heartbeat_stale": bool(snap.get("scheduler_heartbeat_stale", True)),
            "scheduler_expected_interval_seconds": 60,
            "scheduler_heartbeat_age_seconds": hb_age,
            "last_scheduler_heartbeat_utc": snap.get("last_scheduler_heartbeat_utc"),
            "integrity_valid": bool(snap.get("integrity_valid", False)),
            "generic_incident_count": int(snap.get("generic_incident_count", 0)),
            "protected_fields_access_state": access_state,
            "protected_fields_access_label_tr": _ACCESS_STATE_LABELS_TR[access_state],
            "restricted_performance_transmitted": False,
        }
    except Exception:
        return {
            "schema_version": "2.0.0",
            "state_as_of_utc": now_iso,
            "source": "SQLITE_ACCESS_ERROR",
            "db_accessible": False,
            "campaign_exists": False,
            "campaign_id": None,
            "lifecycle_state": "DATA_UNAVAILABLE",
            "observation_active": False,
            "protocol_locked": False,
            "protocol_source_identity": "UNAVAILABLE",
            "protocol_version": "UNKNOWN",
            "protocol_version_label_tr": "Protokol durumu doğrulanamadı",
            "protocol_sha256": None,
            "formal_lock_id": None,
            "formal_lock_timestamp_utc": None,
            "observation_start_utc": None,
            "observation_end_utc": None,
            "observation_duration_hours": OBSERVATION_DURATION_HOURS,
            "elapsed_hours": None,
            "remaining_hours": None,
            "observation_progress_pct": None,
            "initialized_portfolio_count": 0,
            "initial_allocation_operational_state": "UNKNOWN",
            "next_scheduled_review_utc": None,
            "next_daily_valuation_utc": None,
            "scheduler_status": "UNAVAILABLE",
            "scheduler_state": "UNAVAILABLE",
            "scheduler_healthy": False,
            "scheduler_heartbeat_stale": True,
            "scheduler_expected_interval_seconds": 60,
            "scheduler_heartbeat_age_seconds": None,
            "last_scheduler_heartbeat_utc": None,
            "integrity_valid": False,
            "generic_incident_count": 1,
            "protected_fields_access_state": "DATA_UNAVAILABLE",
            "protected_fields_access_label_tr": _ACCESS_STATE_LABELS_TR["DATA_UNAVAILABLE"],
            "restricted_performance_transmitted": False,
        }


PORTFOLIO_CATALOG: List[Dict[str, Any]] = [
    {
        "portfolio_id": "PORTFOLIO_A_CASH_CONTROL",
        "short_nav_label_tr": "A — Nakit Kontrol",
        "display_name_tr": "Portföy A — Nakit Kontrol (%100 USDT)",
        "policy_ref": "B0_CASH",
        "policy_hash_key": "strategies_b0_b4",
        "description_tr": "%100 nominal sanal USDT rezervi; faiz, staking veya periyodik dengeleme uygulanmaz (garantili USD eşdeğerliği ima etmez).",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 1.0, "BTCUSDT": 0.0, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_applicable": False,
        "rebalance_schedule": "Periyodik dengeleme uygulanmaz",
        "max_single_risky_cap": 0.0,
    },
    {
        "portfolio_id": "PORTFOLIO_B_BTC_CONTROL",
        "short_nav_label_tr": "B — Bitcoin Al ve Tut",
        "display_name_tr": "Portföy B — Bitcoin Al ve Tut Kontrol",
        "policy_ref": "B1_BUY_AND_HOLD",
        "policy_hash_key": "strategies_b0_b4",
        "description_tr": "%100 BTCUSDT başlangıç spot hedefi; başlangıç girişi sonrası periyodik stratejik yeniden dengeleme uygulanmaz.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.0, "BTCUSDT": 1.0, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_applicable": False,
        "rebalance_schedule": "Tek başlangıç alımı (Periyodik dengeleme yok)",
        "max_single_risky_cap": 1.0,
    },
    {
        "portfolio_id": "PORTFOLIO_C_BALANCED_BTC",
        "short_nav_label_tr": "C — Dengeli Bitcoin",
        "display_name_tr": "Portföy C — Dengeli Bitcoin / USDT (%50 / %50)",
        "policy_ref": "P0_BTC_CASH_REFERENCE (R50 / B5)",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%50 BTCUSDT + %50 sanal USDT rezervi; 168 saatlik planlı değerlendirme, 5 yüzde puanı (0,05) mutlak ölü bant.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.50, "BTCUSDT": 0.50, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_applicable": True,
        "rebalance_schedule": "168 saatlik planlı değerlendirme — 5 yüzde puanı ölü bant",
        "max_single_risky_cap": 0.50,
    },
    {
        "portfolio_id": "PORTFOLIO_D_HIGHER_BTC_EXPOSURE",
        "short_nav_label_tr": "D — Yüksek Bitcoin Ağırlığı",
        "display_name_tr": "Portföy D — Yüksek Bitcoin Ağırlığı (%80 / %20)",
        "policy_ref": "R20_BTC_80_RESERVE_20",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%80 BTCUSDT + %20 sanal USDT rezervi; 168 saatlik planlı değerlendirme, 5 yüzde puanı (0,05) mutlak ölü bant.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.20, "BTCUSDT": 0.80, "ETHUSDT": 0.0, "SOLUSDT": 0.0, "BNBUSDT": 0.0},
        "rebalance_applicable": True,
        "rebalance_schedule": "168 saatlik planlı değerlendirme — 5 yüzde puanı ölü bant",
        "max_single_risky_cap": 0.80,
    },
    {
        "portfolio_id": "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET",
        "short_nav_label_tr": "E — Eşit Ağırlıklı Çoklu Varlık",
        "display_name_tr": "Portföy E — Eşit Ağırlıklı Çoklu Varlık",
        "policy_ref": "P1_MULTI_ASSET_EQUAL_WEIGHT",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%20 USDT rezervi + BTC, ETH, SOL, BNB için %20'şer eşit ağırlık; 168 saatlik planlı değerlendirme, varlık başı 5 yüzde puanı ölü bant.",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "STATIC_FIXED",
        "target_weights": {"USDT_RESERVE": 0.20, "BTCUSDT": 0.20, "ETHUSDT": 0.20, "SOLUSDT": 0.20, "BNBUSDT": 0.20},
        "rebalance_applicable": True,
        "rebalance_schedule": "168 saatlik planlı değerlendirme — 5 yüzde puanı ölü bant",
        "max_single_risky_cap": 0.40,
    },
    {
        "portfolio_id": "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET",
        "short_nav_label_tr": "F — Muhafazakâr Ters Volatilite",
        "display_name_tr": "Portföy F — Muhafazakâr Ters Volatilite Çoklu Varlık",
        "policy_ref": "P4_CONSERVATIVE_MULTI_ASSET_RESERVE",
        "policy_hash_key": "policies_p0_p4_r20_r50",
        "description_tr": "%50 sabit USDT rezervi + %50 nedensel 168 saatlik ters-volatilite dağılımı (tekil riskli varlık tavanı %25, 169 saatlik mum ısınma koşulu).",
        "evidence_classification": "PORTFOLIO_POLICY_DEFINITION",
        "planned_initial_capital_usdt": 10000.0,
        "target_allocation_mode": "DYNAMIC_CAUSAL_INVERSE_VOL",
        "target_weights": {
            "USDT_RESERVE": 0.50,
            "DYNAMIC_RISKY_POOL": 0.50,
            "BTCUSDT": None, "ETHUSDT": None, "SOLUSDT": None, "BNBUSDT": None,
        },
        "target_weights_note_tr": "Riskli varlık dağılımı 168 saatlik ters-volatilite kuralına göre hesaplanır (varlık başı azami %25); aktif gözlemdeki güncel ağırlıklar Seçenek B gereği gösterilmez.",
        "rebalance_applicable": True,
        "rebalance_schedule": "168 saatlik planlı değerlendirme — 5 yüzde puanı ölü bant",
        "max_single_risky_cap": 0.25,
    },
]

VALID_PORTFOLIO_IDS = {p["portfolio_id"] for p in PORTFOLIO_CATALOG}


def _enrich_portfolio(item: Dict[str, Any], policy_hashes: Dict[str, Any], live: Dict[str, Any]) -> Dict[str, Any]:
    p_hash = policy_hashes.get(item["policy_hash_key"], {}).get("sha256", "")
    initialized = bool(live["campaign_exists"] and live["initialized_portfolio_count"] >= 6)
    access_state = live["protected_fields_access_state"]
    access_label_tr = live["protected_fields_access_label_tr"]

    if initialized:
        obs_state = live["lifecycle_state"]
        obs_state_tr = _LIFECYCLE_LABELS_TR.get(obs_state, "Bilimsel gözlem aktif")
        alloc_label_tr = "Gerçekleşen dağılım bilimsel protokol kapsamında kısıtlı"
        data_avail = "INITIALIZED_ACTIVE_OPTION_B_RESTRICTED"
        next_rev = live["next_scheduled_review_utc"] if item.get("rebalance_applicable") else None
    else:
        obs_state = live["lifecycle_state"]
        obs_state_tr = "Başlatılmadı (DRAFT)" if obs_state in ("DRAFT", "INACTIVE") else _LIFECYCLE_LABELS_TR.get(obs_state, "Başlatılmadı")
        alloc_label_tr = "Henüz oluşturulmadı"
        data_avail = "NOT_INITIALIZED" if live["db_accessible"] else "DATA_UNAVAILABLE"
        next_rev = None

    return {
        **item,
        "policy_implementation_sha256": p_hash,
        "protocol_reference": live["protocol_source_identity"],
        "protocol_version_label_tr": live["protocol_version_label_tr"],
        "formal_lock_id": live["formal_lock_id"],
        "campaign_id": live["campaign_id"],
        "observation_start_utc": live["observation_start_utc"],
        "observation_state": obs_state,
        "observation_state_tr": obs_state_tr,
        "balances_initialized": initialized,
        "protected_fields_access_state": access_state,
        "protected_fields_access_label_tr": access_label_tr,
        "actual_holdings": None,
        "actual_allocation": None,
        "actual_allocation_label_tr": alloc_label_tr,
        "current_equity_usdt": None,
        "realized_pnl_usdt": None,
        "unrealized_pnl_usdt": None,
        "net_return_pct": None,
        "peak_equity_usdt": None,
        "drawdown_pct": None,
        "transaction_costs_usdt": None,
        "last_rebalance_utc": None,
        "next_scheduled_review_utc": next_rev,
        "data_availability": data_avail,
    }


def _compute_readiness_gates(live: Dict[str, Any], dr_live: Dict[str, Any]) -> Dict[str, Any]:
    collector_auth_met = bool(dr_live.get("collector_enabled", False))
    multi_data_met = bool(dr_live.get("multi_asset_operational_data_ready", False))
    warmup_met = dr_live.get("warmup_status") == "MULTI_ASSET_OPERATIONAL_WARMUP_READY"
    prod_deployed = os.environ.get("CBE_ENV", "").strip().lower() == "production"
    proto_locked = bool(live["protocol_locked"])
    camp_active = bool(live["campaign_exists"])

    gates = [
        {"id": "G01", "name_tr": "Bağımsız Ekonomik Mimari Denetimi (Sprint 64)", "met": True, "deferred": False, "status": "PASSED_INTERNAL_AUDIT", "status_tr": "Karşılandı"},
        {"id": "G02", "name_tr": "Portföy Politika ve Uygulama SHA-256 Bağlaması", "met": True, "deferred": False, "status": "VERIFIED_IMPLEMENTATION_BINDINGS", "status_tr": "Karşılandı"},
        {"id": "G03", "name_tr": "Gözlem Protokolü Resmî Operatör Onayı (DRAFT_V6_1)", "met": proto_locked, "deferred": False, "status": "APPROVED_BY_OPERATOR" if proto_locked else "AWAITING_OPERATOR_APPROVAL", "status_tr": "Onaylandı" if proto_locked else "Onay bekliyor"},
        {"id": "G04", "name_tr": "Resmî Protokol Kilidi (Formal Protocol Lock)", "met": proto_locked, "deferred": False, "status": "FORMALLY_LOCKED" if proto_locked else "NOT_LOCKED", "status_tr": "Kilitli" if proto_locked else "Kilitli değil"},
        {"id": "G05", "name_tr": "Çoklu Varlık Veri Toplayıcı Aktivasyon İzni", "met": collector_auth_met, "deferred": False, "status": "AUTHORIZED_AND_ACTIVE" if collector_auth_met else "COLLECTOR_NOT_AUTHORIZED", "status_tr": "Aktif" if collector_auth_met else "Yetkisiz"},
        {"id": "G06", "name_tr": "Operasyonel Çoklu Varlık Veri Hazırlığı (ETH/SOL/BNB)", "met": multi_data_met, "deferred": False, "status": "MULTI_ASSET_WARMUP_ACQUIRED" if multi_data_met else "MULTI_ASSET_DATA_NOT_READY", "status_tr": "Hazır" if multi_data_met else "Hazır değil"},
        {"id": "G07", "name_tr": "Portföy F Nedensel Isınma Verisi (≥169 Saatlik Mum)", "met": warmup_met, "deferred": False, "status": "COMMON_169H_WARMUP_VERIFIED" if warmup_met else "PAPER_PORTFOLIO_WARMUP_NOT_READY", "status_tr": "Doğrulandı" if warmup_met else "Hazır değil"},
        {"id": "G08", "name_tr": "Nihai Yürütme ve İstatistik Sözleşmesi Onayı", "met": proto_locked, "deferred": False, "status": "APPROVED_AND_LOCKED" if proto_locked else "AWAITING_APPROVAL", "status_tr": "Onaylandı" if proto_locked else "Onay bekliyor"},
        {"id": "G09", "name_tr": "Yerel İşlemsel Olay Deposu (SQLite WAL) Doğrulaması", "met": bool(live["db_accessible"]), "deferred": False, "status": "LOCAL_TRANSACTIONAL_STORE_VERIFIED" if live["db_accessible"] else "DB_UNAVAILABLE", "status_tr": "Doğrulandı" if live["db_accessible"] else "Erişilemiyor"},
        {"id": "G10", "name_tr": "Yerel Veritabanı Kalıcılığı ve Muhasebe Bütünlüğü (G10_V3)", "met": bool(live["integrity_valid"] and live["db_accessible"]), "deferred": False, "status": "LOCAL_DATABASE_PERSISTENCE_AND_ACCOUNTING_INTEGRITY_VERIFIED" if live["integrity_valid"] else "INTEGRITY_REVIEW_REQUIRED", "status_tr": "Doğrulandı" if live["integrity_valid"] else "Bütünlük incelemesi"},
        {"id": "G11", "name_tr": "Çapraz Protokol Bilimsel İzolasyon Yönetişimi (Seçenek B)", "met": proto_locked, "deferred": False, "status": "OPTION_B_APPROVED_AND_ACTIVE" if proto_locked else "OPTION_B_FINAL_GOVERNANCE_APPROVAL_PENDING", "status_tr": "Aktif ve onaylı" if proto_locked else "Onay bekliyor"},
        {"id": "G12", "name_tr": "Yedekleme Gereksinimi (G12_V3 — Operatör Kararıyla Ertelendi)", "met": False, "deferred": True, "status": "BACKUP_REQUIREMENT_DEFERRED_BY_OPERATOR", "status_tr": "Operatör kararıyla ertelendi"},
        {"id": "G13", "name_tr": "Üretim Dağıtım Yetkisi ve Çalışma Zamanı", "met": prod_deployed or camp_active, "deferred": False, "status": "DEPLOYED_VERIFIED_V17" if (prod_deployed or camp_active) else "NOT_AUTHORIZED", "status_tr": "Üretimde doğrulandı" if (prod_deployed or camp_active) else "Yetkisiz"},
        {"id": "G14", "name_tr": "Sanal Portföy Gözlem Aktivasyon Yetkisi", "met": camp_active, "deferred": False, "status": "ACTIVATED_AND_OBSERVING" if camp_active else "NOT_AUTHORIZED", "status_tr": "Aktif gözlemde" if camp_active else "Yetkisiz"},
    ]

    satisfied_count = sum(1 for g in gates if g["met"])
    deferred_count = sum(1 for g in gates if g["deferred"])
    blocking_count = sum(1 for g in gates if (not g["met"]) and (not g["deferred"]))

    if not live["db_accessible"]:
        overall = "DATA_UNAVAILABLE"
    elif live["lifecycle_state"] == "INTEGRITY_REVIEW_REQUIRED":
        overall = "INTEGRITY_REVIEW_REQUIRED"
    elif camp_active and blocking_count == 0:
        overall = "OBSERVATION_ACTIVE"
    else:
        overall = "ACTIVATION_BLOCKED"

    return {
        "overall_status": overall,
        "satisfied_gate_count": satisfied_count,
        "deferred_gate_count": deferred_count,
        "blocking_gate_count": blocking_count,
        "gates": gates,
    }


def _read_data_readiness() -> Dict[str, Any]:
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
        return {
            "evidence_type": "OPERATIONAL_METADATA",
            "collector_identity": live_meta.get("collector_identity", COLLECTOR_IDENTITY),
            "collector_enabled": bool(live_meta.get("collector_enabled", False)),
            "network_fetch_enabled": bool(live_meta.get("network_fetch_enabled", False)),
            "scheduler_enabled": bool(live_meta.get("scheduler_enabled", False)),
            "actual_scheduler_execution_verified": bool(live_meta.get("actual_scheduler_execution_verified", False)),
            "last_scheduled_execution_utc": live_meta.get("last_scheduled_execution_utc"),
            "incremental_append_status": live_meta.get("incremental_append_status", "INCREMENTAL_APPEND_ACTIVE"),
            "multi_asset_operational_data_ready": bool(live_meta.get("multi_asset_warmup_ready", False)),
            "warmup_status": live_meta.get("warmup_status", "MULTI_ASSET_WARMUP_NOT_READY"),
            "common_contiguous_candle_count": live_meta.get("common_contiguous_candle_count", 0),
            "common_warmup_start_utc": live_meta.get("common_warmup_start_utc"),
            "common_warmup_end_utc": live_meta.get("common_warmup_end_utc"),
            "portfolio_f_min_contiguous_1h_candles": PORTFOLIO_F_MIN_CONTIGUOUS_CANDLES,
            "quote_infrastructure_readiness": "ON_DEMAND_BOUNDED_PUBLIC_QUOTE_ADAPTER",
            "quote_infrastructure_label_tr": "Karar anında çalışan teklif altyapısı",
            "continuous_quote_collection": False,
            "continuous_quote_label_tr": "Sürekli teklif toplama kapalı",
            "freshness_semantics_note_tr": "Çoklu varlık 1s toplayıcısı her 5 dakikada bir kontrol yapar (kapanış-duyarlı tazelik); genel grafikteki BTC 5dk arşivi ayrı bir yenileme işiyle güncellenir.",
            "instruments": live_meta.get("instruments", []),
        }
    return {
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
        "quote_infrastructure_readiness": "ON_DEMAND_BOUNDED_PUBLIC_QUOTE_ADAPTER",
        "quote_infrastructure_label_tr": "Karar anında çalışan teklif altyapısı",
        "continuous_quote_collection": False,
        "continuous_quote_label_tr": "Sürekli teklif toplama kapalı",
        "freshness_semantics_note_tr": "Çoklu varlık 1s toplayıcısı kapanış-duyarlı tazelik kullanır; sürekli teklif toplama kapalıdır.",
        "instruments": [
            {"symbol": "BTCUSDT", "data_source": "Mevcut BTC Operasyonel Arşivi", "timeframe": "1h", "collector_status": "EXISTING_5MIN_INCREMENTAL_ARCHIVE", "activated": True, "network_fetch": True, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": 0, "warmup_ready": True, "freshness": "OPERATIONAL_ARCHIVE_AVAILABLE", "scheduler_status": "ACTIVE_5M_CRON"},
            {"symbol": "ETHUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
            {"symbol": "SOLUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
            {"symbol": "BNBUSDT", "data_source": "Binance Vision Public Spot 1h", "timeframe": "1h", "collector_status": "OFFLINE_FOUNDATION_IMPLEMENTED", "activated": False, "network_fetch": False, "last_ingestion_utc": None, "latest_closed_candle_open_utc": None, "missing_interval_count": None, "warmup_ready": False, "freshness": "NOT_INITIALIZED", "scheduler_status": "DISABLED"},
        ],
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
        live = _read_live_runtime_operational_state()
        dr_live = _read_data_readiness()
        readiness = _compute_readiness_gates(live, dr_live)

        if url_path == "/api/economic/v1/status":
            lc_state = live["lifecycle_state"]
            lc_label_tr = _LIFECYCLE_LABELS_TR.get(lc_state, "Durum doğrulanamadı")
            sched_state = live["scheduler_state"]
            sched_map_tr = {
                "RUNNING": "Zamanlayıcı çalışıyor",
                "IDLE_HEALTHY": "Zamanlayıcı beklemede",
                "DELAYED": "Zamanlayıcı kalp atışı gecikmiş",
                "STALE": "Zamanlayıcı bağlantısı kesildi",
                "STOPPED": "Zamanlayıcı beklemede",
                "UNAVAILABLE": "Zamanlayıcı durumu doğrulanamadı",
            }
            sched_tr = sched_map_tr.get(sched_state, "Zamanlayıcı durumu doğrulanamadı")

            return 200, {
                "evidence_type": "OPERATIONAL_METADATA",
                "schema_version": live["schema_version"],
                "state_as_of_utc": live["state_as_of_utc"],
                "dashboard_version": "V17",
                "paper_engine_identity": PAPER_RUNTIME_IDENTITY if live["campaign_exists"] else PAPER_ENGINE_IDENTITY,
                "event_store_identity": EVENT_STORE_IDENTITY,
                "event_store_schema_version": SCHEMA_VERSION,
                "state_source": live["source"],
                "db_accessible": live["db_accessible"],
                "campaign_exists": live["campaign_exists"],
                "campaign_id": live["campaign_id"],
                "campaign_lifecycle_state": lc_state,
                "campaign_state": lc_state,
                "campaign_state_tr": lc_label_tr,
                "paper_observation_active": bool(live["observation_active"]),
                "observation_active": bool(live["observation_active"]),
                "observation_start_utc": live["observation_start_utc"],
                "observation_end_utc": live["observation_end_utc"],
                "actual_observation_start_utc": live["observation_start_utc"],
                "actual_observation_end_utc": live["observation_end_utc"],
                "observation_duration_hours": live["observation_duration_hours"],
                "elapsed_hours": live["elapsed_hours"],
                "actual_elapsed_duration_hours": live["elapsed_hours"],
                "remaining_hours": live["remaining_hours"],
                "remaining_duration_hours": live["remaining_hours"],
                "observation_progress_pct": live["observation_progress_pct"],
                "initialized_portfolio_count": live["initialized_portfolio_count"],
                "initial_simulated_capital_per_portfolio": 10000.0,
                "total_initial_simulated_capital": 60000.0,
                "planned_virtual_capital_usdt": 60000.0,
                "planned_portfolio_count": 6,
                "planned_observation_duration_days": 180,
                "initial_allocation_operational_state": live["initial_allocation_operational_state"],
                "protocol_version": live["protocol_version"],
                "protocol_source_identity": live["protocol_source_identity"],
                "protocol_version_label_tr": live["protocol_version_label_tr"],
                "latest_protocol_candidate": live["protocol_source_identity"],
                "protocol_sha256": live["protocol_sha256"],
                "protocol_locked": bool(live["protocol_locked"]),
                "formal_lock_id": live["formal_lock_id"],
                "formal_lock_timestamp_utc": live["formal_lock_timestamp_utc"],
                "scheduler_state": sched_state,
                "scheduler_status": live["scheduler_status"],
                "scheduler_healthy": live["scheduler_healthy"],
                "scheduler_heartbeat_stale": live["scheduler_heartbeat_stale"],
                "scheduler_expected_interval_seconds": live["scheduler_expected_interval_seconds"],
                "scheduler_heartbeat_age_seconds": live["scheduler_heartbeat_age_seconds"],
                "scheduler_last_heartbeat_utc": live["last_scheduler_heartbeat_utc"],
                "last_scheduler_heartbeat_utc": live["last_scheduler_heartbeat_utc"],
                "scheduler_status_tr": sched_tr,
                "next_scheduled_review_utc": live["next_scheduled_review_utc"],
                "next_daily_valuation_utc": live["next_daily_valuation_utc"],
                "scientific_isolation_mode": "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED",
                "visibility_policy": "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED",
                "restricted_performance_transmitted": False,
                "protected_fields_access_state": live["protected_fields_access_state"],
                "protected_fields_access_label_tr": live["protected_fields_access_label_tr"],
                "satisfied_gate_count": readiness["satisfied_gate_count"],
                "deferred_gate_count": readiness["deferred_gate_count"],
                "blocking_gate_count": readiness["blocking_gate_count"],
                "approved_execution_parameters_count": 17,
                "p1_order_book_sync_remediated": True,
                "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
                "backup_enabled": False,
                "external_backup_required": False,
                "external_backup_enabled": False,
                "daily_local_backup_required": False,
                "daily_local_backup_enabled": False,
                "scheduled_checkpoint_enabled": False,
                "backup_retention_automation_enabled": False,
                "independent_immutability_verified": False,
                "offhost_disaster_recovery_verified": False,
                "real_trading_allowed": False,
                "real_trading_enabled": REAL_TRADING_ENABLED,
                "real_execution_allowed": REAL_EXECUTION_ALLOWED,
                "predictive_worker_enabled": False,
                "live_model_inference_enabled": LIVE_MODEL_INFERENCE_ENABLED,
                "production_approved": PRODUCTION_APPROVED,
                "simulation_only": SIMULATION_ONLY,
                "market_data_health_state": dr_live.get("warmup_status", "UNKNOWN"),
                "governance_scope_labels_tr": {
                    "predictive_model": "Canlı tahmin modeli: Teknik NO-GO",
                    "live_authorization": "Canlı kullanım yetkisi: Verilmedi",
                    "paper_observation": "Bilimsel sanal gözlem: Aktif" if live["observation_active"] else f"Bilimsel sanal gözlem: {lc_label_tr}",
                    "real_trading": "Gerçek ticaret: Yasak",
                    "predictive_worker": "Mevcut tahmin worker: Kapalı",
                },
                "governance_labels_tr": {
                    "persistence": "Kalıcı yerel veri deposu",
                    "backup": "Yedekleme şu aşamada devre dışı",
                    "external_storage": "Harici depolama kullanılmıyor",
                    "disaster_recovery": "Bağımsız felaket kurtarma doğrulanmadı",
                    "observation": lc_label_tr,
                    "protocol": live["protocol_version_label_tr"],
                    "risk": "Veri kaybı riski: bağımsız yedekleme bulunmuyor",
                    "real_money": "Gerçek para kullanılmıyor",
                    "real_trading": "Gerçek ticaret devre dışı",
                    "option_b": "Korunan bilimsel sonuçlar kısıtlı",
                },
                "actual_current_equity_usdt": None,
                "actual_net_return_pct": None,
                "actual_realized_pnl_usdt": None,
                "actual_unrealized_pnl_usdt": None,
                "actual_drawdown_pct": None,
                "integrity_valid": live["integrity_valid"],
                "generic_incident_count": live["generic_incident_count"],
                "balances_initialized": bool(live["campaign_exists"]),
                "activation_readiness": "PAPER_OBSERVATION_ACTIVE" if live["observation_active"] else "PAPER_OBSERVATION_ACTIVATION_BLOCKED",
                "default_timezone": "Europe/Istanbul",
                "internal_timezone": "UTC",
            }

        if url_path == "/api/economic/v1/portfolios":
            items = [_enrich_portfolio(p, policy_hashes, live) for p in PORTFOLIO_CATALOG]
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "count": len(items),
                "initialized_portfolio_count": live["initialized_portfolio_count"],
                "planned_total_virtual_capital_usdt": 60000.0,
                "balances_initialized": bool(live["campaign_exists"]),
                "observation_active": bool(live["observation_active"]),
                "protected_fields_access_state": live["protected_fields_access_state"],
                "protected_fields_access_label_tr": live["protected_fields_access_label_tr"],
                "restricted_performance_transmitted": False,
                "portfolios": items,
            }

        if url_path.startswith("/api/economic/v1/portfolios/"):
            pid = url_path.rsplit("/", 1)[-1].strip()
            if pid not in VALID_PORTFOLIO_IDS:
                return 404, {"error": "PORTFOLIO_NOT_FOUND", "portfolio_id": pid}
            match = next(p for p in PORTFOLIO_CATALOG if p["portfolio_id"] == pid)
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "restricted_performance_transmitted": False,
                "portfolio": _enrich_portfolio(match, policy_hashes, live),
            }

        if url_path == "/api/economic/v1/transactions":
            if live["campaign_exists"]:
                return 200, {
                    "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                    "observation_active": bool(live["observation_active"]),
                    "campaign_lifecycle_state": live["lifecycle_state"],
                    "restricted_by_option_b": True,
                    "restricted_performance_transmitted": False,
                    "protected_fields_access_state": live["protected_fields_access_state"],
                    "event_store_integrity_valid": live["integrity_valid"],
                    "initial_allocation_operational_state": live["initial_allocation_operational_state"],
                    "total_count": None,
                    "empty_state_tr": "Sanal işlem kayıtları bilimsel koruma altında.",
                    "detail_note_tr": "Sanal işlem ve muhasebe kayıtları kilitli protokol kapsamında tutulmaktadır. İşlem fiyatları, miktarları, yönleri ve portföy bazındaki ayrıntılar gözlem süresince gösterilmez.",
                    "filters_enabled": False,
                    "transactions": [],
                }
            return 200, {
                "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                "observation_active": False,
                "campaign_lifecycle_state": live["lifecycle_state"],
                "restricted_by_option_b": False,
                "restricted_performance_transmitted": False,
                "protected_fields_access_state": live["protected_fields_access_state"],
                "total_count": 0,
                "empty_state_tr": "Henüz sanal işlem oluşturulmadı.",
                "filters_enabled": False,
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
                    "verdict_tr": "İstikrarlı ek ekonomik değer gösterilemedi.",
                    "period_utc": "2023-01-01T00:00:00Z .. 2026-11-15T22:00:00Z",
                    "initial_capital_usdt": 10000.0,
                    "cost_assumption": "SCENARIO_BASE_COST (10 bps comm + 5 bps slip)",
                    "series_note_tr": "Tarihsel araştırma sonuçları yalnızca geçmiş dönem kanıtıdır; gelecek getiriyi garanti etmez ve aktif gözlemle birleştirilmez.",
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
                    "status": "OBSERVING_RESTRICTED" if live["campaign_exists"] else "NOT_STARTED",
                    "lifecycle_state": live["lifecycle_state"],
                    "lifecycle_label_tr": _LIFECYCLE_LABELS_TR.get(live["lifecycle_state"], "Durum doğrulanamadı"),
                    "campaign_id": live["campaign_id"],
                    "observation_start_utc": live["observation_start_utc"],
                    "observation_end_utc": live["observation_end_utc"],
                    "observation_duration_hours": live["observation_duration_hours"],
                    "initialized_portfolio_count": live["initialized_portfolio_count"],
                    "protected_fields_access_state": live["protected_fields_access_state"],
                    "approved_comparison_count": len(APPROVED_COMPARISONS_DESIGN),
                    "approved_comparisons_design": APPROVED_COMPARISONS_DESIGN,
                    "empty_state_tr": (
                        "Bilimsel performans sonuçları koruma altında. Gözlem aktif olarak devam etmektedir; karşılaştırmalı sonuçlar kilitli protokol gereği gözlem bitimi ve ayrı değerlendirme yetkisi olmadan gösterilmez."
                        if live["campaign_exists"]
                        else "İleriye dönük sanal portföy gözlemi henüz başlatılmadı."
                    ),
                    "rows": [],
                },
            }

        if url_path == "/api/economic/v1/risk":
            return 200, {
                "evidence_type": "PROSPECTIVE_PAPER_OBSERVATION",
                "observation_active": bool(live["observation_active"]),
                "campaign_exists": bool(live["campaign_exists"]),
                "protected_fields_access_state": live["protected_fields_access_state"],
                "protected_fields_access_label_tr": live["protected_fields_access_label_tr"],
                "restricted_performance_transmitted": False,
                "actual_metrics": {
                    "max_drawdown_pct": None, "current_drawdown_pct": None, "annualized_volatility_pct": None,
                    "sharpe_ratio": None, "sortino_ratio": None, "calmar_ratio": None,
                    "reserve_exposure_pct": None, "asset_concentration_hhi": None, "turnover": None,
                    "cost_drag_pct": None, "data_coverage_pct": None, "stale_valuation_count": None,
                },
                "undefined_reason": (
                    "RESTRICTED_BY_OPTION_B_ACTIVE_OBSERVATION"
                    if live["campaign_exists"]
                    else "OBSERVATION_NOT_STARTED_NO_DAILY_OBSERVATIONS"
                ),
                "message_tr": (
                    "İleriye dönük risk ölçümleri bilimsel koruma altında."
                    if live["campaign_exists"]
                    else "Gözlem başlatılmadığı için ileriye dönük risk ölçümleri henüz oluşmamıştır."
                ),
                "static_policy_constraints": [
                    {
                        "portfolio_id": p["portfolio_id"],
                        "short_nav_label_tr": p["short_nav_label_tr"],
                        "max_single_risky_cap": p["max_single_risky_cap"],
                        "target_reserve": p["target_weights"]["USDT_RESERVE"],
                        "rebalance_schedule": p["rebalance_schedule"],
                    }
                    for p in PORTFOLIO_CATALOG
                ],
            }

        if url_path == "/api/economic/v1/costs":
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "primary_proposed_scenario": "SCENARIO_BASE_COST",
                "restricted_performance_transmitted": False,
                "approved_execution_assumptions": {
                    "commission_bps": 10,
                    "commission_pct_tr": "%0,10",
                    "modeled_slippage_bps": 5,
                    "modeled_slippage_pct_tr": "%0,05",
                    "max_acceptable_spread_bps": 50,
                    "max_acceptable_spread_pct_tr": "%0,50 (uygunluk eşiği, sabit komisyon değildir)",
                    "min_notional_usdt": 10.0,
                    "partial_fills_allowed": False,
                },
                "disclaimer_tr": "Onaylı yürütme maliyet varsayımları: yön başına 10 bps (%0,10) komisyon, gözlenen alış/satış fiyatı ötesinde 5 bps (%0,05) ek kayma, 50 bps (%0,50) azami yayılım uygunluk eşiği (yayılım çift sayılmaz). Toplam gerçekleşen maliyet sabit 15 bps olarak varsayılmaz.",
                "scenarios": {
                    k: {"commission_bps": str(v.commission_bps), "slippage_bps": str(v.slippage_bps), "min_notional_usdt": str(v.min_notional_usdt)}
                    for k, v in COST_SCENARIOS.items()
                },
                "actual_cumulative_costs": {
                    "total_commission_usdt": None,
                    "total_slippage_usdt": None,
                    "total_costs_usdt": None,
                    "protected_fields_access_state": live["protected_fields_access_state"],
                    "reason": "RESTRICTED_BY_OPTION_B_ACTIVE_OBSERVATION" if live["campaign_exists"] else "OBSERVATION_NOT_STARTED",
                    "message_tr": (
                        "Gerçekleşen sanal işlem maliyetleri bilimsel koruma altında."
                        if live["campaign_exists"]
                        else "Gözlem başlatılmadığı için gerçekleşen maliyet henüz oluşmamıştır."
                    ),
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
                "verdict_tr": "İstikrarlı ek ekonomik değer gösterilemedi.",
                "production_approval_scope_note_tr": "Gerçek kullanım / model terfi onayı sütunu gerçek ticaret veya canlı model terfisini ifade eder; bilimsel sanal gözlem izniyle karıştırılmamalıdır.",
                "total_entries": ev_reg.get("entries_count", len(entries)),
                "filtered_count": len(entries),
                "entries": entries,
            }

        if url_path == "/api/economic/v1/protocol":
            return 200, {
                "evidence_type": "PORTFOLIO_POLICY_DEFINITION",
                "protocol_identity": live["protocol_source_identity"],
                "protocol_version": live["protocol_version"],
                "effective_protocol_label_tr": live["protocol_version_label_tr"],
                "protocol_sha256": live["protocol_sha256"],
                "status": "FORMALLY_LOCKED" if live["protocol_locked"] else "DRAFT_NOT_LOCKED",
                "protocol_locked": bool(live["protocol_locked"]),
                "formal_lock_id": live["formal_lock_id"],
                "formal_lock_timestamp_utc": live["formal_lock_timestamp_utc"],
                "operator_approval_status": "APPROVED" if live["protocol_locked"] else "PENDING",
                "execution_contract_approval": "APPROVED (17 parametre)" if live["protocol_locked"] else "PENDING",
                "statistical_contract_approval": "APPROVED (5 karşılaştırma, M=5 Holm-Bonferroni)" if live["protocol_locked"] else "PENDING",
                "option_b_approval": "APPROVED_AND_ACTIVE" if live["protocol_locked"] else "PENDING",
                "campaign_id": live["campaign_id"],
                "proposed_duration_days": 180,
                "fixed_duration_hours": OBSERVATION_DURATION_HOURS,
                "actual_observation_start_utc": live["observation_start_utc"],
                "actual_observation_end_utc": live["observation_end_utc"],
                "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
                "backup_deferral_tr": "Yedekleme operatör kararıyla bu aşamada ertelenmiştir (harici depolama kapalı).",
                "formal_evaluation_authorized": False,
                "approved_comparisons_design": APPROVED_COMPARISONS_DESIGN,
                "draft_v1_preserved_sha256": "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e",
                "protocol_history": [
                    {"version": "DRAFT_V1", "sha256": "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V2", "sha256": "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V3", "sha256": "52d8e314781069d4c7a425d1b7591238052579ae1f70713d1faaba28555e6cde", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V4", "sha256": "4544c1cd116e95cf188bc6981a8bfd6b4be40fa422c149327052d5be016aaa64", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V5", "sha256": "9280f716918d2269cf965f1db28d29f4729cc7a2d41e3009c27525450276ef9b", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V6", "sha256": "583337e0fea25e53a6f3db925e0b3a568a8160cde512a2b46c531adae9b66da9", "role": "Tarihsel taslak"},
                    {"version": "DRAFT_V6_1", "sha256": "032919f030389a6cc199d03a29766bfc9a8d0c8bb84345a4eda8b5ae8a639010", "role": "Yürürlükteki kilitli kaynak" if live["protocol_locked"] else "Güncel taslak aday"},
                ],
                "policy_hashes_count": len(policy_hashes),
            }

        if url_path == "/api/economic/v1/data-readiness":
            return 200, dr_live

        if url_path == "/api/economic/v1/activation-readiness":
            return 200, {
                "evidence_type": "OPERATIONAL_METADATA",
                "overall_status": readiness["overall_status"],
                "automatic_activation_allowed": False,
                "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
                "option_b_visibility_policy": "OPERATIONAL_HEALTH_ONLY_ECONOMIC_PERFORMANCE_RESTRICTED",
                "scientific_gates": {"Gate_A": "2027-03-14T20:00:00Z", "Gate_B": "2027-06-12T20:00:00Z", "Gate_C": "2027-07-01T00:00:00Z"},
                "gate_separation": {
                    "technically_verified_gates": readiness["satisfied_gate_count"],
                    "operator_deferred_requirements": readiness["deferred_gate_count"],
                    "pending_approvals": readiness["blocking_gate_count"],
                },
                "satisfied_gate_count": readiness["satisfied_gate_count"],
                "deferred_gate_count": readiness["deferred_gate_count"],
                "blocking_gate_count": readiness["blocking_gate_count"],
                "gates": readiness["gates"],
            }

        return 404, {"error": "ECONOMIC_ENDPOINT_NOT_FOUND", "path": url_path}
