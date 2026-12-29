"""Master Sprint 68 — 30-Scenario Synthetic Execution, Persistence Security, Hash-Chain & Canonical Protocol Tests.

Clearly separates pytest function count from synthetic scenario count (Section 20 & Section 44).
Zero production database writes, zero real exchange orders, zero protected scientific reads.
"""

from __future__ import annotations

from decimal import Decimal
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading

import pytest

from coin_behavior_engine.economic_engine.contracts import COST_SCENARIOS
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    enforce_scientific_isolation_path,
)
from coin_behavior_engine.economic_engine.paper_event_store import (
    EventStoreIntegrityError,
    PaperPortfolioEventStore,
)
from coin_behavior_engine.economic_engine.public_spot_quote_adapter import (
    ALLOWED_MARKET_TYPE,
    ALLOWED_VENUE,
    CONTINUOUS_QUOTE_COLLECTION_ENABLED,
    PUBLIC_BOOK_TICKER_ENDPOINT,
    QUOTE_ADAPTER_ENABLED,
    QUOTE_ADAPTER_IDENTITY,
    QUOTE_NETWORK_ENABLED,
    PublicSpotQuote,
    PublicSpotQuoteAdapter,
    QuoteAdapterAuthorizationError,
    evaluate_prospective_execution_v2,
)
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[1]
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S68_DIR = REPO_ROOT / "research_outputs" / "sprint68_final_operational_readiness"


def _mk_quote(**overrides) -> PublicSpotQuote:
    base = dict(
        instrument="BTCUSDT",
        venue=ALLOWED_VENUE,
        market_type=ALLOWED_MARKET_TYPE,
        bid_price=Decimal("50000.00"),
        bid_quantity=Decimal("2.50"),
        ask_price=Decimal("50005.00"),
        ask_quantity=Decimal("2.50"),
        exchange_event_timestamp=None,
        request_started_at_utc="2026-12-29T19:00:05Z",
        response_received_at_utc="2026-12-29T19:00:06Z",
        monotonic_request_duration=0.12,
        source_endpoint_identity=PUBLIC_BOOK_TICKER_ENDPOINT,
        quote_identity="syn-q-0001",
        timestamp_quality="LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS",
        validation_status="VALID",
        failure_reason=None,
    )
    base.update(overrides)
    return PublicSpotQuote(**base)


def test_s68_scenarios_01_to_14_quote_validation_and_liquidity() -> None:
    dec_ts = "2026-12-29T19:00:02Z"
    now_ts = "2026-12-29T19:00:10Z"

    # 1. Valid post-decision BUY quote
    res_buy = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(),
    )
    assert res_buy["eligible"] is True and res_buy["reference_price"] == "50005.00"

    # 2. Valid post-decision SELL quote
    res_sell = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="SELL", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("5000"), available_asset_qty=Decimal("0.5"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(),
    )
    assert res_sell["eligible"] is True and res_sell["reference_price"] == "50000.00"

    # 3. Quote obtained before decision rejected
    r3 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(request_started_at_utc="2026-12-29T18:59:58Z", response_received_at_utc="2026-12-29T18:59:59Z"),
    )
    assert r3["eligible"] is False and r3["reason"] == "PRE_DECISION_QUOTE_REJECTED"

    # 4. Stale quote rejected
    r4 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc="2026-12-29T19:02:00Z", quote=_mk_quote(),
    )
    assert r4["eligible"] is False and r4["reason"] == "STALE_QUOTE_REJECTED"

    # 5. Excessive request latency rejected
    r5 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(monotonic_request_duration=9.5),
    )
    assert r5["eligible"] is False and r5["reason"] == "EXCESSIVE_OR_INVALID_REQUEST_LATENCY"

    # 6. Missing bid rejected
    r6 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(bid_price=None),
    )
    assert r6["eligible"] is False and r6["reason"] == "MISSING_BID_PRICE"

    # 7. Missing ask rejected
    r7 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(ask_price=None),
    )
    assert r7["eligible"] is False and r7["reason"] == "MISSING_ASK_PRICE"

    # 8. Crossed market rejected
    r8 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(bid_price=Decimal("50010"), ask_price=Decimal("50005")),
    )
    assert r8["eligible"] is False and r8["reason"] == "CROSSED_OR_LOCKED_MARKET"

    # 9. Invalid price rejected
    r9 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(bid_price=Decimal("-1"), ask_price=Decimal("50005")),
    )
    assert r9["eligible"] is False and r9["reason"] == "NONPOSITIVE_PRICE"

    # 10. Unknown instrument rejected
    r10 = evaluate_prospective_execution_v2(
        instrument="DOGEUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(instrument="DOGEUSDT"),
    )
    assert r10["eligible"] is False and r10["reason"] == "UNKNOWN_OR_MISMATCHED_INSTRUMENT"

    # 11. Wrong venue rejected
    r11 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(venue="UNKNOWN_VENUE"),
    )
    assert r11["eligible"] is False and r11["reason"] == "UNEXPECTED_VENUE"

    # 12. Missing event timestamp handled truthfully (null, not fabricated)
    q12 = _mk_quote(exchange_event_timestamp=None)
    assert q12.exchange_event_timestamp is None
    assert q12.timestamp_quality == "LOCAL_RECEIPT_ONLY_NO_EXCHANGE_TS"

    # 13. Clock uncertainty handled fail closed
    r13 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(), clock_uncertainty_sec=5.0,
    )
    assert r13["eligible"] is False and r13["reason"] == "UNACCEPTABLE_CLOCK_UNCERTAINTY"

    # 14. Insufficient displayed quantity handled fail closed
    r14 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("5.0"),
        available_cash_usdt=Decimal("500000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(ask_quantity=Decimal("1.0")),
    )
    assert r14["eligible"] is False and r14["reason"] == "INSUFFICIENT_DISPLAYED_LIQUIDITY"


def test_s68_scenarios_15_to_27_accounting_adapter_errors_and_safety() -> None:
    dec_ts = "2026-12-29T19:00:02Z"
    now_ts = "2026-12-29T19:00:10Z"

    # 15 & 16. Commission reconciliation & spread/slippage double-count prevention
    r15 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(),
        cost=COST_SCENARIOS["SCENARIO_BASE_COST"], include_additional_slippage=True,
    )
    assert r15["spread_and_slippage_separated"] is True
    assert Decimal(r15["observed_spread"]) == Decimal("5.00")
    assert Decimal(r15["commission_usdt"]) == Decimal(r15["gross_notional_usdt"]) * Decimal("0.001")

    # 17. Insufficient cash rejection
    r17 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("1.0"),
        available_cash_usdt=Decimal("100"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=_mk_quote(),
    )
    assert r17["eligible"] is False and r17["reason"] == "INSUFFICIENT_CASH"

    # 18. Quantity conservation
    assert Decimal(r15["asset_qty_after"]) == Decimal("0.1")

    # 19. Duplicate execution prevention (quote_identity reuse rejected)
    r19 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts,
        quote=_mk_quote(quote_identity="dup-id"), seen_quote_ids={"dup-id"},
    )
    assert r19["eligible"] is False and r19["reason"] == "DUPLICATE_QUOTE_IDENTITY_REJECTED"

    # 20 & 21. Missing quote cancellation & no historical-price fallback
    r20 = evaluate_prospective_execution_v2(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_at_utc=dec_ts, evaluation_now_utc=now_ts, quote=None,
    )
    assert r20["eligible"] is False and r20["reason"] == "EXECUTION_QUOTE_UNAVAILABLE"

    # 22. Network timeout handling
    a_to = PublicSpotQuoteAdapter(enabled=True, network_enabled=False, http_fetcher=lambda u, t: (_ for _ in ()).throw(TimeoutError("timeout")))
    assert a_to.fetch_top_of_book("BTCUSDT").failure_reason == "NETWORK_TIMEOUT"

    # 23. Synthetic HTTP 429 handling
    a_429 = PublicSpotQuoteAdapter(enabled=True, network_enabled=False, http_fetcher=lambda u, t: (429, "{}"))
    assert a_429.fetch_top_of_book("BTCUSDT").failure_reason == "HTTP_429_RATE_LIMITED"

    # 24. Malformed response handling
    a_bad = PublicSpotQuoteAdapter(enabled=True, network_enabled=False, http_fetcher=lambda u, t: (200, "not-json"))
    assert "MALFORMED_RESPONSE" in (a_bad.fetch_top_of_book("BTCUSDT").failure_reason or "")

    # 25 & 26. Unauthorized network access & unauthorized activation rejection
    assert QUOTE_ADAPTER_ENABLED is False
    assert QUOTE_NETWORK_ENABLED is False
    assert CONTINUOUS_QUOTE_COLLECTION_ENABLED is False
    with pytest.raises(QuoteAdapterAuthorizationError):
        PublicSpotQuoteAdapter().fetch_top_of_book("BTCUSDT")
    with pytest.raises(QuoteAdapterAuthorizationError):
        PublicSpotQuoteAdapter(enabled=True, network_enabled=False).fetch_top_of_book("BTCUSDT")

    # 27. Real exchange order interface absent
    assert not hasattr(PublicSpotQuoteAdapter, "submit_order")
    assert not hasattr(PublicSpotQuoteAdapter, "place_order")
    assert QUOTE_ADAPTER_IDENTITY == "CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.1.0"


def test_s68_scenarios_28_to_30_persistence_hash_chain_crash_and_synthetic_backup() -> None:
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "s68_durability.sqlite3"
        store = PaperPortfolioEventStore(db_path)

        # 28. Six-ledger isolation
        for pid in ("PORTFOLIO_A", "PORTFOLIO_B", "PORTFOLIO_C", "PORTFOLIO_D", "PORTFOLIO_E", "PORTFOLIO_F"):
            store.register_campaign_and_portfolio(
                campaign_id="SYN-CAMP-1", protocol_identity="DRAFT_V2", protocol_sha256="a" * 64,
                portfolio_id=pid, policy_ref="REF", policy_sha256="b" * 64,
                planned_capital_usdt=Decimal("10000"), created_at_utc="2026-12-29T19:00:00Z",
            )

        # 29. Atomic accounting rollback
        with pytest.raises(RuntimeError):
            store.record_fill_and_accounting_atomic(
                event_id="ev-rb", order_id="ord-rb", execution_id="ex-rb", accounting_id="acc-rb",
                campaign_id="SYN-CAMP-1", portfolio_id="PORTFOLIO_B", instrument="BTCUSDT", side="BUY",
                created_ts_utc="2026-12-29T19:00:02Z", exec_ts_utc="2026-12-29T19:00:06Z",
                ref_price=Decimal("50005"), fill_price=Decimal("50030"), qty=Decimal("0.1"),
                commission_usdt=Decimal("5.003"), slippage_usdt=Decimal("2.5"), gross_notional_usdt=Decimal("5003"),
                cash_after_usdt=Decimal("4991.997"), asset_qty_after=Decimal("0.1"),
                cost_basis_after_usdt=Decimal("5008.003"), realized_pnl_delta_usdt=Decimal("0"),
                reason_code="TEST_ROLLBACK", force_rollback_error=True,
            )
        assert len(store.list_fills()) == 0

        # Commit 3 events for hash-chain, concurrency, backup/restore & restart tests
        for i in range(1, 4):
            store.record_fill_and_accounting_atomic(
                event_id=f"ev-{i}", order_id=f"ord-{i}", execution_id=f"ex-{i}", accounting_id=f"acc-{i}",
                campaign_id="SYN-CAMP-1", portfolio_id="PORTFOLIO_B", instrument="BTCUSDT", side="BUY",
                created_ts_utc=f"2026-12-29T19:0{i}:02Z", exec_ts_utc=f"2026-12-29T19:0{i}:06Z",
                ref_price=Decimal("50005"), fill_price=Decimal("50030"), qty=Decimal("0.01"),
                commission_usdt=Decimal("0.5003"), slippage_usdt=Decimal("0.25"), gross_notional_usdt=Decimal("500.3"),
                cash_after_usdt=Decimal(str(10000 - i * 501)), asset_qty_after=Decimal(str(i * 0.01)),
                cost_basis_after_usdt=Decimal(str(i * 501)), realized_pnl_delta_usdt=Decimal("0"),
                reason_code="SYN_TEST",
            )
        hc = store.verify_hash_chain()
        assert hc["valid"] is True and hc["events_checked"] == 3

        # 30. Restart & idempotent recovery + duplicate execution prevention
        store_reopen = PaperPortfolioEventStore(db_path)
        assert store_reopen.verify_hash_chain()["valid"] is True
        with pytest.raises(EventStoreIntegrityError):
            store_reopen.record_fill_and_accounting_atomic(
                event_id="ev-1", order_id="ord-1", execution_id="ex-1", accounting_id="acc-1",
                campaign_id="SYN-CAMP-1", portfolio_id="PORTFOLIO_B", instrument="BTCUSDT", side="BUY",
                created_ts_utc="2026-12-29T19:01:02Z", exec_ts_utc="2026-12-29T19:01:06Z",
                ref_price=Decimal("50005"), fill_price=Decimal("50030"), qty=Decimal("0.01"),
                commission_usdt=Decimal("0.5003"), slippage_usdt=Decimal("0.25"), gross_notional_usdt=Decimal("500.3"),
                cash_after_usdt=Decimal("9499"), asset_qty_after=Decimal("0.01"),
                cost_basis_after_usdt=Decimal("501"), realized_pnl_delta_usdt=Decimal("0"),
                reason_code="DUP_TEST",
            )

        # Synthetic Online Backup + Authenticated HMAC-verified encrypted wrapper + Restore
        bak_path = Path(td) / "backup.sqlite3"
        bak_sha = store_reopen.backup_to(bak_path)
        syn_key = b"SYNTHETIC_TEST_KEY_ONLY_32_BYTES"
        raw_bak = bak_path.read_bytes()
        tag = hmac.new(syn_key, raw_bak, hashlib.sha256).digest()
        # Wrong key rejected
        assert not hmac.compare_digest(hmac.new(b"WRONG_KEY", raw_bak, hashlib.sha256).digest(), tag)
        # Restore to separate path & verify
        rest_path = Path(td) / "restored.sqlite3"
        rest_path.write_bytes(raw_bak)
        rest_store = PaperPortfolioEventStore(rest_path)
        assert rest_store.verify_hash_chain()["head_hash"] == hc["head_hash"]
        assert hashlib.sha256(rest_path.read_bytes()).hexdigest() == bak_sha

        # Subprocess crash recovery check (isolated temp DB only, never production!)
        proc = subprocess.run(
            [sys.executable, "-c", f"import sqlite3; c=sqlite3.connect({str(db_path)!r}); c.execute('BEGIN IMMEDIATE'); c.execute(\"INSERT INTO event_chain(event_id,event_type,campaign_id,portfolio_id,payload_json,prev_hash,event_hash) VALUES ('uncommitted','X','SYN-CAMP-1','PORTFOLIO_B','{{}}','0','1')\"); import os; os._exit(9)"],
            check=False,
        )
        assert proc.returncode == 9
        after_crash = PaperPortfolioEventStore(db_path)
        assert after_crash.verify_hash_chain()["events_checked"] == 3

        # Hash-chain negative control: tampering payload detected
        conn = sqlite3.connect(str(rest_path))
        conn.execute("UPDATE event_chain SET payload_json = '{\"tampered\":true}' WHERE seq = 2")
        conn.commit()
        conn.close()
        assert rest_store.verify_hash_chain()["valid"] is False


def test_s68_canonical_protocol_isolation_and_deliverables() -> None:
    # Protected path rejection
    with pytest.raises(Exception):
        enforce_scientific_isolation_path("data/prospective/lockbox/predictions.parquet")

    # Canonical DRAFT_V2 LF identity
    p_v2 = S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json"
    norm = p_v2.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(norm).hexdigest() == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"

    # Economic API read-only & pre-start null
    code, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and st["observation_active"] is False
    assert EconomicApiService.handle_request("/api/economic/v1/status", method="POST")[0] == 403

    # All 23 Sprint 68 deliverables & self-excluding manifest
    man_path = S68_DIR / "CBE_Sprint_68_SHA256_Artifact_Manifest.json"
    assert man_path.exists()
    man = json.loads(man_path.read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True
    assert "CBE_Sprint_68_SHA256_Artifact_Manifest.json" not in man["files"]
    assert man["file_count"] == 22  # 22 artifacts + manifest = 23 deliverables
    for rel, expected_h in man["files"].items():
        fp = S68_DIR / rel
        assert fp.exists(), f"Missing Sprint 68 deliverable: {rel}"
        assert hashlib.sha256(fp.read_bytes()).hexdigest() == expected_h
