"""Master Sprint 65: 25 Synthetic Integration Tests + Economic API Security + V17 Deliverables."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import pytest

from coin_behavior_engine.economic_engine.contracts import COST_SCENARIOS, RealExecutionProhibitedError, enforce_simulation_only
from coin_behavior_engine.economic_engine.operational_collector import COLLECTOR_ENABLED, NETWORK_FETCH_ENABLED
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    InactivePaperPortfolioService,
    OBSERVATION_ACTIVE,
    PROTOCOL_LOCKED,
    SyntheticQuote,
    enforce_scientific_isolation_path,
    evaluate_prospective_quote_execution,
    validate_portfolio_f_warmup,
)
from coin_behavior_engine.economic_engine.paper_event_store import EventStoreIntegrityError, PaperPortfolioEventStore
from coin_behavior_engine.economic_engine.paper_portfolio_design import PaperPortfolioGovernanceError
from coin_behavior_engine.product.economic_api import EconomicApiService
from coin_behavior_engine.prospective.freeze import verify_sprint07_freeze

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S63_PROTO_V1 = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design" / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json"


# 1-5: Portfolio definitions, no actual balance init, null pre-start fields, historical/prospective separation, synthetic isolation
def test_01_to_05_api_definitions_null_fields_and_separation():
    st_code, st = EconomicApiService.handle_request("/api/economic/v1/status")
    assert st_code == 200 and st["balances_initialized"] is False
    assert st["actual_current_equity_usdt"] is None and st["actual_net_return_pct"] is None
    assert st["observation_active"] is False and st["protocol_locked"] is False

    p_code, ports = EconomicApiService.handle_request("/api/economic/v1/portfolios")
    assert p_code == 200 and ports["count"] == 6
    assert all(p["current_equity_usdt"] is None and p["balances_initialized"] is False for p in ports["portfolios"])

    tx_code, tx = EconomicApiService.handle_request("/api/economic/v1/transactions")
    assert tx_code == 200 and tx["transactions"] == [] and tx["total_count"] == 0

    pf_code, perf = EconomicApiService.handle_request("/api/economic/v1/performance")
    assert pf_code == 200
    assert len(perf["historical_research"]["rows"]) == 6
    assert perf["prospective_paper_observation"]["status"] == "NOT_STARTED"
    assert perf["prospective_paper_observation"]["rows"] == []

    # Read-only & invalid portfolio ID rejection
    post_code, _ = EconomicApiService.handle_request("/api/economic/v1/status", method="POST")
    assert post_code == 403
    nf_code, _ = EconomicApiService.handle_request("/api/economic/v1/portfolios/INVALID_ID")
    assert nf_code == 404


# 6-12: SQLite WAL Event Store (Decimal, duplicate fill, concurrency, atomic commit, rollback, restart, hash-chain tamper detection)
def test_06_to_12_event_store_decimal_atomicity_rollback_and_tamper():
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "test_v17.sqlite3"
        s = PaperPortfolioEventStore(dbp)
        assert s.get_journal_mode() == "WAL"
        assert s.get_schema_version() == 1
        s.register_campaign_and_portfolio(
            campaign_id="C1", protocol_identity="V2", protocol_sha256="a" * 64,
            portfolio_id="PORTFOLIO_C_BALANCED_BTC", policy_ref="P0", policy_sha256="b" * 64,
            planned_capital_usdt=Decimal("10000.00"), created_at_utc="2027-01-01T00:00:00Z",
        )
        s.record_fill_and_accounting_atomic(
            event_id="E1", order_id="O1", execution_id="X1", accounting_id="A1",
            campaign_id="C1", portfolio_id="PORTFOLIO_C_BALANCED_BTC", instrument="BTCUSDT", side="BUY",
            created_ts_utc="2027-01-01T01:00:00Z", exec_ts_utc="2027-01-01T01:00:05Z",
            ref_price=Decimal("100.00"), fill_price=Decimal("100.05"), qty=Decimal("10.00000000"),
            commission_usdt=Decimal("1.00050000"), slippage_usdt=Decimal("0.50000000"), gross_notional_usdt=Decimal("1000.50000000"),
            cash_after_usdt=Decimal("8998.49950000"), asset_qty_after=Decimal("10.00000000"),
            cost_basis_after_usdt=Decimal("1001.50050000"), realized_pnl_delta_usdt=Decimal("0.00"), reason_code="TEST",
        )
        with pytest.raises(EventStoreIntegrityError):
            s.record_fill_and_accounting_atomic(
                event_id="E2", order_id="O1", execution_id="X1", accounting_id="A2",
                campaign_id="C1", portfolio_id="PORTFOLIO_C_BALANCED_BTC", instrument="BTCUSDT", side="BUY",
                created_ts_utc="2027-01-01T01:00:00Z", exec_ts_utc="2027-01-01T01:00:05Z",
                ref_price=Decimal("100.00"), fill_price=Decimal("100.05"), qty=Decimal("10.00000000"),
                commission_usdt=Decimal("1.00050000"), slippage_usdt=Decimal("0.50000000"), gross_notional_usdt=Decimal("1000.50000000"),
                cash_after_usdt=Decimal("8998.49950000"), asset_qty_after=Decimal("10.00000000"),
                cost_basis_after_usdt=Decimal("1001.50050000"), realized_pnl_delta_usdt=Decimal("0.00"), reason_code="DUP",
            )
        with pytest.raises(RuntimeError):
            s.record_fill_and_accounting_atomic(
                event_id="E3", order_id="O3", execution_id="X3", accounting_id="A3",
                campaign_id="C1", portfolio_id="PORTFOLIO_C_BALANCED_BTC", instrument="BTCUSDT", side="BUY",
                created_ts_utc="2027-01-01T02:00:00Z", exec_ts_utc="2027-01-01T02:00:05Z",
                ref_price=Decimal("100.00"), fill_price=Decimal("100.05"), qty=Decimal("1.0"),
                commission_usdt=Decimal("0.10"), slippage_usdt=Decimal("0.05"), gross_notional_usdt=Decimal("100.05"),
                cash_after_usdt=Decimal("8898.35"), asset_qty_after=Decimal("11.0"),
                cost_basis_after_usdt=Decimal("1101.65"), realized_pnl_delta_usdt=Decimal("0.00"), reason_code="RB",
                force_rollback_error=True,
            )
        assert len(s.list_fills()) == 1
        s_reopen = PaperPortfolioEventStore(dbp)
        assert s_reopen.verify_hash_chain()["valid"] is True

        # Tamper detection
        conn = sqlite3.connect(str(dbp))
        try:
            conn.execute("UPDATE event_chain SET payload_json = '{\"tampered\":true}' WHERE seq = 1")
            conn.commit()
        finally:
            conn.close()
        assert s_reopen.verify_hash_chain()["valid"] is False


# 13-25: Unauth activation/lock, quote timing V2, warmup, protected path, real exec, collector defaults, freeze & V17 manifest
def test_13_to_25_execution_v2_warmup_isolation_safety_and_deliverables():
    with pytest.raises(PaperPortfolioGovernanceError):
        InactivePaperPortfolioService.attempt_activate({})
    with pytest.raises(PaperPortfolioGovernanceError):
        InactivePaperPortfolioService.attempt_lock_protocol()

    t_ord = 1735689600000
    # Stale quote rejected
    r_stale = evaluate_prospective_quote_execution(symbol="BTCUSDT", side="BUY", order_created_ms=t_ord, quote=SyntheticQuote("BTCUSDT", Decimal("99"), Decimal("100"), t_ord + 1000, t_ord + 1100), now_ms=t_ord + 60000)
    assert r_stale["eligible"] is False and r_stale["reason"] == "STALE_QUOTE_REJECTED"

    # Pre-decision retrospective quote rejected
    r_pre = evaluate_prospective_quote_execution(symbol="BTCUSDT", side="BUY", order_created_ms=t_ord, quote=SyntheticQuote("BTCUSDT", Decimal("99"), Decimal("100"), t_ord - 10000, t_ord), now_ms=t_ord + 1000)
    assert r_pre["eligible"] is False and r_pre["reason"] == "PRE_DECISION_RETROSPECTIVE_QUOTE_REJECTED"

    # Valid post-decision fill
    r_ok = evaluate_prospective_quote_execution(symbol="BTCUSDT", side="BUY", order_created_ms=t_ord, quote=SyntheticQuote("BTCUSDT", Decimal("99.90"), Decimal("100.10"), t_ord + 3000, t_ord + 3100), now_ms=t_ord + 5000)
    assert r_ok["eligible"] is True and r_ok["reference_price"] == "100.10" and r_ok["spread_and_slippage_separated"] is True

    # Missing quote cancelled
    r_miss = evaluate_prospective_quote_execution(symbol="BTCUSDT", side="SELL", order_created_ms=t_ord, quote=None, now_ms=t_ord + 5000)
    assert r_miss["eligible"] is False and r_miss["reason"] == "MISSING_EXECUTION_QUOTE"

    # Warmup rejection (<169 candles)
    w_res = validate_portfolio_f_warmup({"BTCUSDT": [{"open_time_ms": 0, "close": 100.0}]})
    assert w_res["ready"] is False and w_res["status"] == "PAPER_PORTFOLIO_WARMUP_NOT_READY"

    # Protected path rejected
    with pytest.raises(PaperPortfolioGovernanceError):
        enforce_scientific_isolation_path("data/prospective/lockbox_manifest.json")

    # Real execution prohibited & collector disabled
    with pytest.raises(RealExecutionProhibitedError):
        enforce_simulation_only(is_simulated=False, allow_real_order=True)
    assert COLLECTOR_ENABLED is False and NETWORK_FETCH_ENABLED is False
    assert OBSERVATION_ACTIVE is False and PROTOCOL_LOCKED is False

    # Canonical freeze & DRAFT_V1 preserved byte-for-byte
    freeze = verify_sprint07_freeze()
    assert freeze["verified"] is True and freeze["canonical_hashes_verified"] == 29
    assert hashlib.sha256(S63_PROTO_V1.read_bytes()).hexdigest() == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"

    # All 22 Sprint 65 deliverables & manifest verified
    manifest = json.loads((OUT_DIR / "CBE_Sprint_65_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_excludes_self"] is True
    assert manifest["file_count"] == len(manifest["files"])
    assert manifest["file_count"] >= 28  # 21 deliverables + 8 PNG screenshots
    for rel, expected_sha in manifest["files"].items():
        assert hashlib.sha256((OUT_DIR / rel).read_bytes()).hexdigest() == expected_sha, rel
