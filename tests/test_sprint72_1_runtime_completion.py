"""Master Sprint 72.1 End-to-End Runtime, Subprocess Smoke & 16 Failure Tests.

Covers:
  - Section 19: Complete 27-step isolated end-to-end observation lifecycle using real runtime & scheduler modules
  - Section 20: Real local subprocess smoke test for paper_observation_scheduler & paper_observation_runtime
  - Section 21: All 16 critical failure cases (unauthorized, bad lock/hash/binding, duplicate, concurrent scheduler,
                stale quote, low liquidity, missing metadata, insufficient cash, missing valuation, expired window,
                DB corruption -> fail-closed pause, Option B canary leakage, DB error -> DATA_UNAVAILABLE)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import Any, Dict, List, Optional

import pytest

from coin_behavior_engine.economic_engine.contracts import REAL_TRADING_ENABLED
from coin_behavior_engine.economic_engine.local_persistence_governance import quantize_order_quantity_v5
from coin_behavior_engine.economic_engine.paper_engine_v2 import REAL_EXECUTION_ALLOWED
from coin_behavior_engine.economic_engine.paper_observation_runtime import (
    BoundedPublicQuote,
    OBSERVATION_DURATION_HOURS,
    PaperObservationRuntime,
    PaperRuntimeError,
    RISKY_ASSETS,
    validate_bounded_quote,
)
from coin_behavior_engine.economic_engine.paper_observation_scheduler import (
    PaperObservationScheduler,
    SchedulerConcurrencyError,
)
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[1]
S72_1_DIR = REPO_ROOT / "research_outputs" / "sprint72_1_runtime_completion"


def _make_synthetic_candles(start_ms: int = 1798000000000, count: int = 180) -> Dict[str, List[Dict[str, Any]]]:
    base_px = {"BTCUSDT": 90000.0, "ETHUSDT": 3200.0, "SOLUSDT": 180.0, "BNBUSDT": 620.0}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for idx, sym in enumerate(RISKY_ASSETS):
        rows = []
        p = base_px[sym]
        for i in range(count):
            p = p * (1.0 + 0.001 * ((i + idx) % 5 - 2))
            rows.append({"open_time_ms": start_ms + i * 3600 * 1000, "close": round(p, 4)})
        out[sym] = rows
    return out


def _make_quote_provider(prices: Dict[str, Decimal], qty: Decimal = Decimal("100")) -> Any:
    def _prov(sym: str, decision_ms: int) -> Optional[BoundedPublicQuote]:
        px = prices.get(sym)
        if px is None:
            return None
        return BoundedPublicQuote(
            symbol=sym,
            bid=px * Decimal("0.9998"),
            ask=px * Decimal("1.0002"),
            bid_qty=qty,
            ask_qty=qty,
            exchange_event_ms=decision_ms + 100,
            local_receipt_ms=decision_ms + 150,
            book_sync_age_ms=80,
            clock_uncertainty_ms=40,
        )
    return _prov


def _make_valid_prereqs(tmp_path: Path) -> Dict[str, Any]:
    proto_path = tmp_path / "synthetic_protocol.json"
    proto_bytes = b'{"protocol_identity":"SYNTH-V6.1"}\n'
    proto_path.write_bytes(proto_bytes)
    proto_sha = hashlib.sha256(proto_bytes).hexdigest()
    bound_file = tmp_path / "bound_mod.py"
    bound_file.write_bytes(b"# synthetic bound\n")
    return {
        "protocol_path": proto_path,
        "expected_protocol_sha256": proto_sha,
        "formal_lock": {"protocol_locked": True, "formal_protocol_lock_id": "SYNTH-LOCK-001", "protocol_sha256": proto_sha},
        "binding_manifest": {
            "self_referential": False,
            "files": [{"path": "bound_mod.py", "file_content_lf_sha256": hashlib.sha256(b"# synthetic bound\n").hexdigest()}],
        },
        "operator_auth": {"activation_authorized": True, "authorization_id": "SYNTH-AUTH-001"},
        "verify_binding_files_root": tmp_path,
    }


def test_s72_1_complete_27_step_end_to_end_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Section 19: Complete 27-step isolated end-to-end runtime lifecycle."""
    db_path = tmp_path / "e2e_paper.sqlite3"
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(db_path))

    # 1 & 2. Start actual runtime entrypoint & verify default inactive state
    rt = PaperObservationRuntime(db_path)
    snap0 = rt.get_option_b_operational_snapshot()
    assert snap0["lifecycle_state"] == "INACTIVE" and snap0["observation_active"] is False

    # 3. Reject unauthorized activation
    prereqs = _make_valid_prereqs(tmp_path)
    bad_auth = dict(prereqs, operator_auth={"activation_authorized": False})
    t0 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(PaperRuntimeError, match="OPERATOR_ACTIVATION_AUTHORIZATION"):
        rt.activate_campaign(campaign_id="CAMP-E2E", now_utc=t0, protocol_identity="SYNTH-V6.1", **bad_auth)

    # 4, 5, 6. Supply synthetic valid auth + lock -> create 1 campaign & 6 isolated ledgers
    act_res = rt.activate_campaign(campaign_id="CAMP-E2E", now_utc=t0, protocol_identity="SYNTH-V6.1", **prereqs)
    assert act_res["portfolios_initialized"] == 6 and act_res["total_initial_capital_usdt"] == "60000"

    # 7 & 8. Execute initial causal allocation using synthetic quotes & persist accounting events
    candles = _make_synthetic_candles()
    px0 = {"BTCUSDT": Decimal("90000"), "ETHUSDT": Decimal("3200"), "SOLUSDT": Decimal("180"), "BNBUSDT": Decimal("620")}
    init_res = rt.execute_initial_allocation(now_utc=t0, quote_provider=_make_quote_provider(px0), candles_by_asset=candles)
    assert init_res["initial_allocation_status"] == "COMPLETE" and init_res["portfolio_b_init_failed"] is False
    assert rt.store.verify_hash_chain()["valid"] is True

    # 9, 10, 11. Start dedicated scheduler -> heartbeat & daily valuation
    sched = PaperObservationScheduler(
        db_path,
        quote_provider=_make_quote_provider(px0),
        candles_provider=lambda: candles,
        valuation_price_provider=lambda: px0,
    )
    c1 = sched.run_once(now_utc=t0 + timedelta(minutes=5))
    assert c1["status"] == "RUNNING" and c1["valuation"]["valuation_date_utc"] == "2027-01-01"

    # 12 & 13. Advance controlled clock to first 168h review with shifted BTC price to trigger rebalance
    t_rev1 = t0 + timedelta(hours=168)
    px1 = {"BTCUSDT": Decimal("120000"), "ETHUSDT": Decimal("3000"), "SOLUSDT": Decimal("160"), "BNBUSDT": Decimal("600")}
    sched.quote_provider = _make_quote_provider(px1)
    sched.valuation_price_provider = lambda: px1
    c_rev = sched.run_once(now_utc=t_rev1)
    assert c_rev["review"] is not None and c_rev["review"]["review_index"] == 1
    assert c_rev["review"]["portfolios"]["PORTFOLIO_C_BALANCED_BTC"]["status"] == "REBALANCED"

    # 14 & 15. Restart runtime process (fresh instances) & verify persisted state recovery
    rt_restarted = PaperObservationRuntime(db_path)
    snap_after = rt_restarted.get_option_b_operational_snapshot(now_utc=t_rev1 + timedelta(minutes=1))
    assert snap_after["campaign_id"] == "CAMP-E2E" and snap_after["observation_active"] is True
    assert snap_after["scheduler_healthy"] is True

    # 16 & 17. Verify duplicate review & duplicate campaign/activation rejection
    with pytest.raises(PaperRuntimeError, match="DUPLICATE_REVIEW_REJECTED"):
        rt_restarted.execute_scheduled_review(
            review_index=1, review_ts_utc=t_rev1, now_utc=t_rev1, quote_provider=_make_quote_provider(px1), candles_by_asset=candles
        )
    with pytest.raises(PaperRuntimeError, match="DUPLICATE_CAMPAIGN_REJECTED"):
        rt_restarted.activate_campaign(campaign_id="CAMP-E2E-2", now_utc=t_rev1, protocol_identity="SYNTH-V6.1", **prereqs)

    # 18. Failed initial BTC acquisition behavior in separate isolated DB
    db_fail = tmp_path / "e2e_fail_b.sqlite3"
    rt_fail = PaperObservationRuntime(db_fail)
    rt_fail.activate_campaign(campaign_id="CAMP-FAIL-B", now_utc=t0, protocol_identity="SYNTH-V6.1", **prereqs)
    px_no_btc = {"BTCUSDT": None, "ETHUSDT": Decimal("3200"), "SOLUSDT": Decimal("180"), "BNBUSDT": Decimal("620")}
    fail_res = rt_fail.execute_initial_allocation(now_utc=t0, quote_provider=_make_quote_provider(px_no_btc), candles_by_asset=candles)
    assert fail_res["portfolio_b_init_failed"] is True
    assert fail_res["portfolios"]["PORTFOLIO_B_BTC_CONTROL"]["preserved_unspent_cash_usdt"] == 10000.0
    assert fail_res["portfolios"]["PORTFOLIO_B_BTC_CONTROL"]["observation_calendar_reset"] is False

    # 19. Missing valuation behavior -> CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE
    val_miss = rt_restarted.record_daily_valuation(
        now_utc=t_rev1 + timedelta(days=1),
        current_prices={"BTCUSDT": None, "ETHUSDT": None, "SOLUSDT": None, "BNBUSDT": None},
    )
    assert val_miss["portfolios"]["PORTFOLIO_B_BTC_CONTROL"]["valuation_status"] == "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE"

    # 20 & 21. Actual API reflects persisted state & Option B prevents protected canary leakage
    code, api_st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and api_st["observation_active"] is True and api_st["campaign_state_tr"] == "Bilimsel gözlem aktif"
    assert api_st["restricted_performance_transmitted"] is False
    assert api_st["actual_current_equity_usdt"] is None and api_st["actual_net_return_pct"] is None
    # Canary check: exact synthetic fill price 120000 * 1.0002 * 1.0005 must NEVER appear in API JSON
    raw_api_dump = json.dumps(api_st)
    assert "120084" not in raw_api_dump and "90063" not in raw_api_dump

    # 22, 23, 24, 25. Advance clock to 4320h end -> termination, no post-end execution, no auto stat eval
    t_end = t0 + timedelta(hours=OBSERVATION_DURATION_HOURS)
    c_end = sched.run_once(now_utc=t_end)
    assert c_end["status"] == "OBSERVATION_TERMINATED"
    assert c_end["termination"]["lifecycle_state"] == "AWAITING_FINAL_EVALUATION"
    assert c_end["termination"]["automatic_final_evaluation"] is False
    with pytest.raises(PaperRuntimeError, match="CAMPAIGN_NOT_ACTIVE"):
        rt_restarted.execute_scheduled_review(
            review_index=26, review_ts_utc=t_end + timedelta(hours=1), now_utc=t_end + timedelta(hours=1),
            quote_provider=_make_quote_provider(px1), candles_by_asset=candles,
        )

    # 26 & 27. Real trading impossible
    assert REAL_TRADING_ENABLED is False and REAL_EXECUTION_ALLOWED is False


def test_s72_1_real_subprocess_scheduler_and_runtime_smoke(tmp_path: Path) -> None:
    """Section 20: Real OS subprocess execution of paper_observation_scheduler and paper_observation_runtime."""
    db_path = tmp_path / "smoke_proc.sqlite3"
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    p_sched = subprocess.run(
        [sys.executable, "-m", "coin_behavior_engine.economic_engine.paper_observation_scheduler",
         "--db", str(db_path), "--interval-sec", "0.05", "--max-cycles", "2"],
        env=env, capture_output=True, text=True, timeout=20, check=True,
    )
    sched_out = json.loads(p_sched.stdout)
    assert sched_out["cycles_executed"] == 2 and sched_out["last_cycle"]["status"] == "IDLE_HEALTHY"

    p_rt = subprocess.run(
        [sys.executable, "-m", "coin_behavior_engine.economic_engine.paper_observation_runtime",
         "--db", str(db_path), "status"],
        env=env, capture_output=True, text=True, timeout=20, check=True,
    )
    rt_out = json.loads(p_rt.stdout)
    assert rt_out["lifecycle_state"] == "INACTIVE" and rt_out["scheduler_healthy"] is True
    assert rt_out["last_scheduler_heartbeat_utc"] is not None


def test_s72_1_critical_failure_cases_and_deliverables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Section 21: Critical failure cases + 8 deliverables & DRAFT_V6_1 semantic diff verification."""
    db_path = tmp_path / "fail_cases.sqlite3"
    rt = PaperObservationRuntime(db_path)
    prereqs = _make_valid_prereqs(tmp_path)
    t0 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    # Invalid lock, wrong protocol hash, wrong binding hash
    with pytest.raises(PaperRuntimeError, match="FORMAL_PROTOCOL_LOCK"):
        rt.activate_campaign(campaign_id="C1", now_utc=t0, protocol_identity="X", **dict(prereqs, formal_lock={"protocol_locked": False}))
    with pytest.raises(PaperRuntimeError, match="PROTOCOL_SHA256_MISMATCH"):
        rt.activate_campaign(campaign_id="C1", now_utc=t0, protocol_identity="X", **dict(prereqs, expected_protocol_sha256="f" * 64))
    (tmp_path / "bound_mod.py").write_bytes(b"# tampered\n")
    with pytest.raises(PaperRuntimeError, match="BOUND_FILE_HASH_MISMATCH"):
        rt.activate_campaign(campaign_id="C1", now_utc=t0, protocol_identity="X", **prereqs)

    # Concurrent scheduler startup rejected
    s1 = PaperObservationScheduler(db_path)
    s2 = PaperObservationScheduler(db_path)
    s1.acquire_owner_lock()
    try:
        with pytest.raises(SchedulerConcurrencyError):
            s2.acquire_owner_lock()
    finally:
        s1.release_owner_lock()

    # Quote failure cases: stale, low liquidity, expired window, missing metadata, insufficient cash
    good_q = BoundedPublicQuote("BTCUSDT", Decimal("90000"), Decimal("90010"), Decimal("0.01"), Decimal("0.01"), 1000, 1100)
    assert validate_bounded_quote(quote=good_q, symbol="BTCUSDT", side="BUY", requested_qty=Decimal("1.0"), decision_ms=1000, now_ms=1200)["reason"] == "INSUFFICIENT_DISPLAYED_LIQUIDITY"
    assert validate_bounded_quote(quote=good_q, symbol="BTCUSDT", side="BUY", requested_qty=Decimal("0.001"), decision_ms=1000, now_ms=9000)["reason"] == "STALE_QUOTE_REJECTED"
    assert validate_bounded_quote(quote=good_q, symbol="BTCUSDT", side="BUY", requested_qty=Decimal("0.001"), decision_ms=1000, now_ms=70000)["reason"] == "EXECUTION_WINDOW_EXCEEDED"
    assert quantize_order_quantity_v5(instrument="UNKNOWN", raw_qty=Decimal("1"), execution_price=Decimal("100"))["reason"] == "INSTRUMENT_METADATA_UNAVAILABLE"
    assert quantize_order_quantity_v5(instrument="BTCUSDT", raw_qty=Decimal("1"), execution_price=Decimal("90000"), available_cash_usdt=Decimal("5"))["reason"] == "INSUFFICIENT_CASH_INCLUSIVE_OF_FEES"

    # DB integrity corruption -> scheduler fails closed to INTEGRITY_HALTED
    (tmp_path / "bound_mod.py").write_bytes(b"# synthetic bound\n")
    rt.activate_campaign(campaign_id="C-CORRUPT", now_utc=t0, protocol_identity="SYNTH-V6.1", **prereqs)
    rt.execute_initial_allocation(now_utc=t0, quote_provider=_make_quote_provider({"BTCUSDT": Decimal("90000"), "ETHUSDT": Decimal("3200"), "SOLUSDT": Decimal("180"), "BNBUSDT": Decimal("620")}), candles_by_asset=_make_synthetic_candles())
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE event_chain SET payload_json = '{\"tampered\":true}' WHERE seq = 1")
    hc_res = PaperObservationScheduler(db_path).run_once(now_utc=t0 + timedelta(minutes=1))
    assert hc_res["status"] == "INTEGRITY_HALTED" and hc_res["integrity_valid"] is False

    # DB access failure -> explicit DATA_UNAVAILABLE (never silently healthy inactive!)
    corrupt_file = tmp_path / "not_a_sqlite.db"
    corrupt_file.write_bytes(b"corrupted-binary-garbage")
    monkeypatch.setenv("CBE_PAPER_EVENT_STORE_DB", str(corrupt_file))
    _, err_st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert err_st["campaign_state"] == "DATA_UNAVAILABLE" and err_st["db_accessible"] is False
    assert err_st["campaign_state_tr"] == "Veri geçici olarak kullanılamıyor"

    # 8 minimal deliverables + DRAFT_V6_1 semantic diff check
    sem = json.loads((S72_1_DIR / "CBE_Sprint_72_1_Protocol_Semantic_Diff.json").read_text(encoding="utf-8"))
    assert sem["substantive_scientific_rules_changed"] is False and all(sem["unchanged_substantive_sections_verified"].values())
    man = json.loads((S72_1_DIR / "CBE_Sprint_72_1_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True and man["total_deliverables_including_manifest"] == 8
    for rel, exp_h in man["files"].items():
        fp = S72_1_DIR / rel
        assert fp.exists() and hashlib.sha256(fp.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == exp_h
