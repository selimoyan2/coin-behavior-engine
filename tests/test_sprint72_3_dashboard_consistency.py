"""Master Sprint 72.3 — Active Observation Dashboard Consistency & 18-Scenario Acceptance Tests.

Covers TEST A through TEST R (Section 31) using isolated synthetic fixtures,
without touching or inspecting actual protected production outcomes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from coin_behavior_engine.economic_engine.paper_observation_runtime import (
    BoundedPublicQuote,
    PaperObservationRuntime,
    RISKY_ASSETS,
)
from coin_behavior_engine.economic_engine.paper_observation_scheduler import PaperObservationScheduler
from coin_behavior_engine.product.economic_api import EconomicApiService
from coin_behavior_engine.product.economic_v17_ui import render_v17_economic_html, render_v17_economic_scripts


def _make_candles(start_ms: int = 1798000000000, count: int = 180):
    base = {"BTCUSDT": 90000.0, "ETHUSDT": 3200.0, "SOLUSDT": 180.0, "BNBUSDT": 620.0}
    out = {}
    for idx, sym in enumerate(RISKY_ASSETS):
        p = base[sym]
        rows = []
        for i in range(count):
            p *= (1.0 + 0.001 * ((i + idx) % 5 - 2))
            rows.append({"open_time_ms": start_ms + i * 3600 * 1000, "close": round(p, 4)})
        out[sym] = rows
    return out


def _make_active_synthetic_db(tmp_path: Path, now_dt: datetime) -> Path:
    db_path = tmp_path / "synth_active.sqlite3"
    proto = tmp_path / "proto.json"
    proto_bytes = b'{"protocol_identity":"CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1"}\n'
    proto.write_bytes(proto_bytes)
    proto_sha = hashlib.sha256(proto_bytes).hexdigest()
    lock_doc = {
        "protocol_locked": True,
        "formal_protocol_lock_id": "SYNTH-LOCK-V6.1",
        "protocol_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1",
        "protocol_sha256": proto_sha,
        "formal_lock_timestamp_utc": (now_dt - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (tmp_path / "CBE_Sprint_72_2_Formal_Protocol_Lock.json").write_text(json.dumps(lock_doc), encoding="utf-8")
    rt = PaperObservationRuntime(db_path)
    rt.activate_campaign(
        campaign_id="SYNTH-CAMP-723",
        now_utc=now_dt,
        protocol_identity="CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1",
        protocol_path=proto,
        expected_protocol_sha256=proto_sha,
        formal_lock=lock_doc,
        binding_manifest={"self_referential": False, "files": [{"path": "x.py", "file_content_lf_sha256": "0" * 64}]},
        operator_auth={"activation_authorized": True, "authorization_id": "SYNTH-AUTH"},
        verify_binding_files_root=None,
    )
    # Canary price 98765.4321 must NEVER leak into any API response!
    px = {"BTCUSDT": Decimal("98765.4321"), "ETHUSDT": Decimal("3200"), "SOLUSDT": Decimal("180"), "BNBUSDT": Decimal("620")}

    def _qp(sym: str, dec_ms: int):
        p = px[sym]
        return BoundedPublicQuote(sym, p * Decimal("0.9998"), p * Decimal("1.0002"), Decimal("100"), Decimal("100"), dec_ms + 50, dec_ms + 100)

    rt.execute_initial_allocation(now_utc=now_dt, quote_provider=_qp, candles_by_asset=_make_candles())
    PaperObservationScheduler(db_path).run_once(now_utc=now_dt + timedelta(seconds=10))
    return db_path


def test_a_and_b_inactive_and_locked_not_started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST A: No campaign exists -> genuine inactive state
    monkeypatch.delenv("CBE_PAPER_EVENT_STORE_DB", raising=False)
    code, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and st["campaign_exists"] is False and st["paper_observation_active"] is False
    assert st["protected_fields_access_state"] == "NOT_INITIALIZED"

    # TEST B: Formal lock exists on disk, campaign not yet started -> READY_NOT_STARTED
    db_missing = tmp_path / "not_started.sqlite3"
    (tmp_path / "CBE_Sprint_72_2_Formal_Protocol_Lock.json").write_text(
        json.dumps({"protocol_locked": True, "formal_protocol_lock_id": "LOCK-ONLY", "protocol_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1", "formal_lock_timestamp_utc": "2026-12-30T00:36:25Z"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(db_missing))
    _, st_b = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_b["protocol_locked"] is True and st_b["campaign_exists"] is False and st_b["campaign_lifecycle_state"] == "READY_NOT_STARTED"


def test_c_d_l_m_n_o_p_q_active_campaign_all_endpoints_and_option_b_canary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now_dt = datetime.now(timezone.utc) - timedelta(seconds=20)
    db_path = _make_active_synthetic_db(tmp_path, now_dt)
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(db_path))

    # TEST C & D: Active campaign with 6 initialized portfolios & RESTRICTED_BY_OPTION_B
    _, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st["campaign_exists"] is True and st["paper_observation_active"] is True
    assert st["initialized_portfolio_count"] == 6 and st["protocol_locked"] is True
    assert st["protected_fields_access_state"] == "RESTRICTED_BY_OPTION_B"
    assert st["protected_fields_access_label_tr"] == "Bilimsel protokol kapsamında kısıtlı"
    assert st["scheduler_state"] == "RUNNING" and st["scheduler_healthy"] is True

    # TEST O & P: Portfolio A/B no periodic rebalance; C..F have next_scheduled_review_utc; target vs realized separated
    _, ports_resp = EconomicApiService.handle_request("/api/economic/v1/portfolios", method="GET")
    ports = {p["portfolio_id"]: p for p in ports_resp["portfolios"]}
    assert ports["PORTFOLIO_A_CASH_CONTROL"]["next_scheduled_review_utc"] is None
    assert ports["PORTFOLIO_B_BTC_CONTROL"]["next_scheduled_review_utc"] is None
    assert ports["PORTFOLIO_C_BALANCED_BTC"]["next_scheduled_review_utc"] is not None
    assert ports["PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET"]["balances_initialized"] is True
    assert "kısıtlı" in ports["PORTFOLIO_C_BALANCED_BTC"]["actual_allocation_label_tr"].lower()
    assert ports["PORTFOLIO_C_BALANCED_BTC"]["protocol_reference"] == "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6.1"

    # TEST Q: Effective locked protocol displayed, historical drafts remain historical
    _, proto_resp = EconomicApiService.handle_request("/api/economic/v1/protocol", method="GET")
    assert proto_resp["protocol_locked"] is True and "V6.1" in proto_resp["effective_protocol_label_tr"]
    assert len(proto_resp["protocol_history"]) == 7

    # TEST M: Historical evidence registry preserved (18 records)
    _, ev_resp = EconomicApiService.handle_request("/api/economic/v1/evidence", method="GET")
    assert ev_resp["total_entries"] == 18 and ev_resp["verdict"] == "NO_STABLE_INCREMENTAL_ECONOMIC_VALUE_DEMONSTRATED"

    # TEST N: Readiness matrix with 1 deferred gate (G12_V3 never counted as technically passed!)
    _, act_resp = EconomicApiService.handle_request("/api/economic/v1/activation-readiness", method="GET")
    g12 = next(g for g in act_resp["gates"] if g["id"] == "G12")
    assert g12["met"] is False and g12["deferred"] is True and act_resp["deferred_gate_count"] == 1

    # TEST L: Option B synthetic canary leakage check across ALL 10 endpoints + HTML/JS
    all_payloads = []
    for ep in [
        "/api/economic/v1/status", "/api/economic/v1/portfolios",
        "/api/economic/v1/portfolios/PORTFOLIO_B_BTC_CONTROL", "/api/economic/v1/transactions",
        "/api/economic/v1/performance", "/api/economic/v1/risk", "/api/economic/v1/costs",
        "/api/economic/v1/protocol", "/api/economic/v1/evidence",
        "/api/economic/v1/data-readiness", "/api/economic/v1/activation-readiness",
    ]:
        code, body = EconomicApiService.handle_request(ep, method="GET")
        assert code == 200
        all_payloads.append(json.dumps(body))
    joined = "\n".join(all_payloads) + render_v17_economic_html() + render_v17_economic_scripts()
    assert "98765" not in joined and "98834" not in joined


def test_e_f_g_h_i_j_k_r_degraded_paused_completed_integrity_tz_and_ui_refresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now_dt = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_path = _make_active_synthetic_db(tmp_path, now_dt)
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(db_path))

    # TEST E: Delayed heartbeat (10 min old -> >180s <=900s -> DELAYED)
    _, st_e = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_e["scheduler_state"] == "DELAYED" and "gecikmiş" in st_e["scheduler_status_tr"].lower()
    assert st_e["campaign_exists"] is True  # No false campaign reset!

    # TEST F: Scheduler metadata unavailable
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("DELETE FROM runtime_scheduler_state")
    _, st_f = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_f["scheduler_state"] == "UNAVAILABLE"

    # TEST H: Paused observation preserves original start/end dates
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE runtime_campaigns SET lifecycle_state = 'PAUSED'")
    _, st_h = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_h["campaign_lifecycle_state"] == "PAUSED" and st_h["observation_start_utc"] is not None

    # TEST I: Completed observation awaiting final evaluation -> protected results remain restricted
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE runtime_campaigns SET lifecycle_state = 'AWAITING_FINAL_EVALUATION'")
    _, st_i = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_i["campaign_lifecycle_state"] == "AWAITING_FINAL_EVALUATION"
    assert st_i["protected_fields_access_state"] == "RESTRICTED_BY_OPTION_B" and st_i["actual_current_equity_usdt"] is None

    # TEST J: Integrity review required
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE runtime_campaigns SET lifecycle_state = 'ACTIVE'")
        conn.execute("UPDATE event_chain SET payload_json = '{\"tampered\":1}' WHERE seq = 1")
    _, st_j = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_j["campaign_lifecycle_state"] == "INTEGRITY_REVIEW_REQUIRED" and st_j["integrity_valid"] is False

    # TEST G: API DB access failure -> DATA_UNAVAILABLE (never fallback to DRAFT_V2!)
    bad_db = tmp_path / "corrupt.sqlite3"
    bad_db.write_bytes(b"not-a-sqlite-db")
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(bad_db))
    _, st_g = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert st_g["campaign_lifecycle_state"] == "DATA_UNAVAILABLE" and "DRAFT_V2" not in json.dumps(st_g)

    # TEST K & R: UI script supports Istanbul/UTC switching, single refresh timer, no obsolete DRAFT_V2 banner
    html = render_v17_economic_html()
    js = render_v17_economic_scripts()
    assert "DRAFT_V2 (KİLİTSİZ)" not in html and "PASİF TASARIM MODU" not in html
    assert "Europe/Istanbul" in js and "cbe-timezone-changed" in js and "syncRefreshLoop" in js
    assert "AKTİF BİLİMSEL SİMÜLASYON GÖZLEMİ" in js and "Takvimsel Gözlem İlerlemesi" in js
    assert "Karar anında çalışan teklif altyapısı" in js
