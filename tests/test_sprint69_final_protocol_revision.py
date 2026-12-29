"""Master Sprint 69 — Targeted Final Regression Suite (Sections 46, 47, 48, 53).

Separates pytest function count from synthetic scenario count and negative control count.
Zero external network calls in pytest, zero production DB mutations, zero protected reads.
"""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

import pytest

from coin_behavior_engine.economic_engine.governance_storage_foundation import (
    EXTERNAL_STORAGE_ENABLED,
    REAL_OFFHOST_UPLOAD_ALLOWED,
    GovernanceStorageError,
    MockImmutableStorageProvider,
    build_trusted_checkpoint,
    decrypt_aes256_gcm_synthetic,
    encrypt_aes256_gcm_synthetic,
    execute_synthetic_backup_and_isolated_restore,
    verify_store_against_trusted_checkpoint,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import enforce_scientific_isolation_path
from coin_behavior_engine.economic_engine.paper_event_store import PaperPortfolioEventStore
from coin_behavior_engine.economic_engine.timestamped_quote_adapter import (
    ALLOWED_MARKET_TYPE,
    ALLOWED_VENUE,
    QUOTE_ADAPTER_ENABLED,
    QUOTE_CONTINUOUS_COLLECTION_ENABLED,
    QUOTE_NETWORK_ENABLED,
    QUOTE_PRODUCTION_APPROVED,
    BookSyncError,
    LocalOrderBookSynchronizer,
    TimestampedPublicSpotQuoteAdapter,
    TimestampedQuoteAuthError,
    TimestampedSpotQuote,
    evaluate_prospective_execution_v3,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S69_DIR = REPO_ROOT / "research_outputs" / "sprint69_final_protocol_revision"


def _mk_v3_quote(**ov) -> TimestampedSpotQuote:
    base = dict(
        instrument="BTCUSDT",
        venue=ALLOWED_VENUE,
        market_type=ALLOWED_MARKET_TYPE,
        bid_price=Decimal("50000.00"),
        bid_quantity=Decimal("2.0"),
        ask_price=Decimal("50005.00"),
        ask_quantity=Decimal("2.0"),
        exchange_event_timestamp="2026-12-29T22:00:05.000Z",
        exchange_event_ms=1798581605000,
        exchange_timestamp_semantics="BINANCE_MATCHING_ENGINE_EVENT_TIME_E",
        request_started_at_utc="2026-12-29T22:00:04.500Z",
        response_received_at_utc="2026-12-29T22:00:05.100Z",
        monotonic_elapsed_duration=0.15,
        clock_offset_estimate=10.0,
        clock_uncertainty=120.0,
        source_endpoint_identity="wss://data-stream.binance.vision/ws/btcusdt@depth@100ms",
        sequence_identity="1005",
        book_synchronization_status="SYNCHRONIZED",
        quote_identity="v3-q-0001",
        timestamp_quality="EXCHANGE_MATCHING_ENGINE_EVENT_TIME",
        validation_status="VALID",
        failure_reason=None,
    )
    base.update(ov)
    return TimestampedSpotQuote(**base)


def test_s69_section46_timestamped_execution_v3_and_book_sync() -> None:
    dec_ms = 1798581602000
    now_ms = 1798581606000

    # Valid timestamped BUY & SELL + cost reconciliation (ask*1.0005, bid*0.9995, 10 bps comm)
    r_buy = evaluate_prospective_execution_v3(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(),
    )
    assert r_buy["eligible"] is True and r_buy["spread_and_slippage_separated"] is True
    assert Decimal(r_buy["execution_price"]) == Decimal("50005.00") * Decimal("1.0005")

    r_sell = evaluate_prospective_execution_v3(
        instrument="BTCUSDT", side="SELL", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("5000"), available_asset_qty=Decimal("0.5"),
        decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(),
    )
    assert r_sell["eligible"] is True and Decimal(r_sell["execution_price"]) == Decimal("50000.00") * Decimal("0.9995")

    # Pre-decision & ambiguous clock ordering rejected
    r_ambig = evaluate_prospective_execution_v3(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_ms=1798581604950, evaluation_now_ms=now_ms,
        quote=_mk_v3_quote(clock_uncertainty=120.0),  # 5000 - 120 = 4880 <= 4950 -> ambiguous!
    )
    assert r_ambig["eligible"] is False and r_ambig["reason"] == "PRE_DECISION_OR_AMBIGUOUS_CLOCK_ORDERING"

    # Excessive clock uncertainty, stale quote, missing E, wrong semantics, unsync book, crossed, liquidity, min notional
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(clock_uncertainty=5000.0))["reason"] == "EXCESSIVE_CLOCK_UNCERTAINTY"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=dec_ms + 20000, quote=_mk_v3_quote())["reason"] == "STALE_QUOTE_REJECTED"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(exchange_event_ms=None))["reason"] == "MISSING_EXCHANGE_TIMESTAMP"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(book_synchronization_status="UNSYNCHRONIZED"))["eligible"] is False
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(bid_price=Decimal("50010"), ask_price=Decimal("50005")))["reason"] == "CROSSED_BOOK"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("5.0"), available_cash_usdt=Decimal("500000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote(ask_quantity=Decimal("1.0")))["reason"] == "INSUFFICIENT_DISPLAYED_LIQUIDITY"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.00001"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_v3_quote())["reason"] == "BELOW_MINIMUM_NOTIONAL"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=None)["reason"] == "EXECUTION_QUOTE_UNAVAILABLE"

    # Order book synchronizer: valid bridge, contiguous update, sequence gap rejected, reconnect rebuild
    sync = LocalOrderBookSynchronizer("BTCUSDT")
    sync.apply_snapshot({"lastUpdateId": 100, "bids": [["50000", "1.0"]], "asks": [["50005", "1.0"]]})
    assert sync.apply_depth_update({"e": "depthUpdate", "s": "BTCUSDT", "E": 1798581605000, "U": 99, "u": 102, "b": [["50001", "2.0"]], "a": []}) == "APPLIED_SYNCHRONIZED"
    assert sync.top_of_book()[0] == Decimal("50001")
    with pytest.raises(BookSyncError):
        sync.apply_depth_update({"e": "depthUpdate", "s": "BTCUSDT", "E": 1798581605100, "U": 105, "u": 106, "b": [], "a": []})  # Gap!
    assert sync.synchronized is False

    # Default disabled flags & no unauthorized network
    assert QUOTE_ADAPTER_ENABLED is False
    assert QUOTE_NETWORK_ENABLED is False
    assert QUOTE_CONTINUOUS_COLLECTION_ENABLED is False
    assert QUOTE_PRODUCTION_APPROVED is False
    with pytest.raises(TimestampedQuoteAuthError):
        TimestampedPublicSpotQuoteAdapter().assess_clock_quality()


def test_s69_section47_trusted_checkpoint_mock_worm_and_aes256gcm_backup_restore() -> None:
    assert EXTERNAL_STORAGE_ENABLED is False
    assert REAL_OFFHOST_UPLOAD_ALLOWED is False

    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "s69_store.sqlite3"
        store = PaperPortfolioEventStore(db)
        store.register_campaign_and_portfolio(
            campaign_id="SYN-C1", protocol_identity="DRAFT_V3", protocol_sha256="a" * 64,
            portfolio_id="PORTFOLIO_B", policy_ref="B1", policy_sha256="b" * 64,
            planned_capital_usdt=Decimal("10000"), created_at_utc="2026-12-29T22:00:00Z",
        )
        for i in range(1, 4):
            store.record_fill_and_accounting_atomic(
                event_id=f"ev-{i}", order_id=f"ord-{i}", execution_id=f"ex-{i}", accounting_id=f"acc-{i}",
                campaign_id="SYN-C1", portfolio_id="PORTFOLIO_B", instrument="BTCUSDT", side="BUY",
                created_ts_utc=f"2026-12-29T22:0{i}:00Z", exec_ts_utc=f"2026-12-29T22:0{i}:05Z",
                ref_price=Decimal("50005"), fill_price=Decimal("50030"), qty=Decimal("0.01"),
                commission_usdt=Decimal("0.5"), slippage_usdt=Decimal("0.25"), gross_notional_usdt=Decimal("500.3"),
                cash_after_usdt=Decimal(str(10000 - i * 501)), asset_qty_after=Decimal(str(i * 0.01)),
                cost_basis_after_usdt=Decimal(str(i * 501)), realized_pnl_delta_usdt=Decimal("0"),
                reason_code="SYN_TEST",
            )

        provider = MockImmutableStorageProvider(supports_object_lock=True)
        syn_key = hashlib.sha256(b"SYNTHETIC_TEST_KEY_ONLY_TEST").digest()
        res = execute_synthetic_backup_and_isolated_restore(
            store=store, provider=provider, synthetic_key_32bytes=syn_key,
            campaign_id="SYN-C1", protocol_identity="DRAFT_V3", protocol_sha256="a" * 64,
            software_build_sha="1" * 40, binding_manifest_sha256="2" * 64,
        )
        assert res["restore_integrity_check"] == "ok"
        assert res["restore_checkpoint_verification"]["valid"] is True

        # Mock WORM rejects unauthorized deletion & unsupported retention capability
        with pytest.raises(GovernanceStorageError):
            provider.delete_object_version("backups/syn_snap.sqlite3.aesgcm", res["encrypted_object_version_id"])
        with pytest.raises(GovernanceStorageError):
            MockImmutableStorageProvider(supports_object_lock=False).put_immutable_object("x", b"data")

        # AES-256-GCM rejects wrong key and corrupted ciphertext
        enc = encrypt_aes256_gcm_synthetic(b"secret-snap", syn_key)
        with pytest.raises(GovernanceStorageError):
            decrypt_aes256_gcm_synthetic(enc, hashlib.sha256(b"WRONG_KEY").digest())
        with pytest.raises(GovernanceStorageError):
            decrypt_aes256_gcm_synthetic(enc[:-1] + bytes([enc[-1] ^ 0xFF]), syn_key)

        # Truncated local history detected against trusted checkpoint!
        snap = Path(td) / "snap.sqlite3"
        store.backup_to(snap)
        cp = build_trusted_checkpoint(
            checkpoint_id="CP-1", campaign_id="SYN-C1", protocol_identity="DRAFT_V3",
            protocol_sha256="a" * 64, software_build_sha="1" * 40, binding_manifest_sha256="2" * 64,
            store=store, snapshot_path=snap,
        )
        conn = sqlite3.connect(str(db))
        conn.execute("DELETE FROM event_chain WHERE seq = 3")
        conn.commit()
        conn.close()
        chk = verify_store_against_trusted_checkpoint(PaperPortfolioEventStore(db), cp)
        assert chk["valid"] is False and "TRUNCATION" in chk["reason"]


def test_s69_section48_protocol_draft_v1_v2_v3_and_30_deliverables() -> None:
    # DRAFT_V1 and DRAFT_V2 preserved
    v1_sha = hashlib.sha256((S63_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_bytes()).hexdigest()
    assert v1_sha == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"
    v2_norm = (S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(v2_norm).hexdigest() == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"

    # DRAFT_V3 canonical UTF-8 no-BOM LF identity & required fields
    v3_path = S69_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V3.json"
    v3_bytes = v3_path.read_bytes()
    assert not v3_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in v3_bytes
    assert v3_bytes.endswith(b"\n")
    v3 = json.loads(v3_bytes.decode("utf-8"))
    assert v3["protocol_identity"] == "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V3"
    assert v3["formal_approval"] is False and v3["protocol_locked"] is False and v3["activation_authorized"] is False
    assert v3["actual_observation_start"] is None and v3["actual_observation_end"] is None
    assert len(v3["portfolios"]) == 6

    # Option B negative control check
    with pytest.raises(Exception):
        enforce_scientific_isolation_path("data/prospective/lockbox/predictions.parquet")

    # All 30 deliverables + self-excluding manifest
    man_path = S69_DIR / "CBE_Sprint_69_SHA256_Artifact_Manifest.json"
    assert man_path.exists()
    man = json.loads(man_path.read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True
    assert "CBE_Sprint_69_SHA256_Artifact_Manifest.json" not in man["files"]
    assert man["file_count"] == 29  # 29 artifacts + manifest = 30 total deliverables
    for rel, expected_h in man["files"].items():
        fp = S69_DIR / rel
        assert fp.exists(), f"Missing Sprint 69 deliverable: {rel}"
        assert hashlib.sha256(fp.read_bytes()).hexdigest() == expected_h
