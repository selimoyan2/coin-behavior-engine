"""Master Sprint 70 — Focused Local Execution, Storage, Protocol & Option B Regression Suite."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import tempfile

import pytest

from coin_behavior_engine.economic_engine.governance_storage_foundation import (
    BACKUP_LIFECYCLE_STATES,
    BackupCompletionStateMachine,
    GovernanceStorageError,
    decrypt_private_key_envelope,
    encrypt_public_key_envelope,
    generate_synthetic_x25519_keypair,
)
from coin_behavior_engine.economic_engine.timestamped_quote_adapter import (
    ALLOWED_MARKET_TYPE,
    ALLOWED_VENUE,
    APPROVED_EXECUTION_PARAMETERS_17,
    TimestampedSpotQuote,
    evaluate_multi_asset_rebalance_v3,
    evaluate_prospective_execution_v3,
)
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[1]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S69_DIR = REPO_ROOT / "research_outputs" / "sprint69_final_protocol_revision"
S70_DIR = REPO_ROOT / "research_outputs" / "sprint70_final_inactive_release"


def _mk_q(sym="BTCUSDT", bid="50000.00", ask="50005.00", bq="2.0", aq="2.0", **ov) -> TimestampedSpotQuote:
    base = dict(
        instrument=sym, venue=ALLOWED_VENUE, market_type=ALLOWED_MARKET_TYPE,
        bid_price=Decimal(bid), bid_quantity=Decimal(bq),
        ask_price=Decimal(ask), ask_quantity=Decimal(aq),
        exchange_event_timestamp="2026-12-29T22:45:05.000Z", exchange_event_ms=1798584305000,
        exchange_timestamp_semantics="BINANCE_MATCHING_ENGINE_EVENT_TIME_E",
        request_started_at_utc="2026-12-29T22:45:04.500Z", response_received_at_utc="2026-12-29T22:45:05.100Z",
        monotonic_elapsed_duration=0.45, clock_offset_estimate=10.0, clock_uncertainty=100.0,
        source_endpoint_identity="wss://data-stream.binance.vision/ws", sequence_identity="2005",
        book_synchronization_status="SYNCHRONIZED", quote_identity=f"q-{sym}",
        timestamp_quality="EXCHANGE_MATCHING_ENGINE_EVENT_TIME", validation_status="VALID",
        ws_buffer_established_before_snapshot=True, book_sync_completed_ms=1798584305000,
    )
    base.update(ov)
    return TimestampedSpotQuote(**base)


def test_s70_17_approved_params_timing_spread_and_incomplete_rebalance() -> None:
    assert len(APPROVED_EXECUTION_PARAMETERS_17) == 17
    dec_ms = 1798584302000
    now_ms = 1798584306000

    # Spread > 50 bps rejected
    wide = _mk_q(bid="50000.00", ask="50300.00")  # ~59.8 bps > 50 bps
    r_wide = evaluate_prospective_execution_v3(
        instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"),
        available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"),
        decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=wide,
    )
    assert r_wide["eligible"] is False and r_wide["reason"] == "SPREAD_EXCEEDS_50_BPS_LIMIT"

    # Strict acquisition delay (>30s), acquisition duration (>10s), execution window (>60s)
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, acquisition_started_ms=dec_ms + 35000, quote=_mk_q())["reason"] == "DECISION_TO_ACQUISITION_DELAY_EXCEEDED"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=now_ms, quote=_mk_q(monotonic_elapsed_duration=11.0))["reason"] == "ACQUISITION_DURATION_EXCEEDED"
    assert evaluate_prospective_execution_v3(instrument="BTCUSDT", side="BUY", requested_qty=Decimal("0.1"), available_cash_usdt=Decimal("10000"), available_asset_qty=Decimal("0"), decision_completed_ms=dec_ms, evaluation_now_ms=dec_ms + 65000, quote=_mk_q())["reason"] == "EXECUTION_ELIGIBILITY_WINDOW_EXCEEDED"

    # Decision D incomplete rebalance: deterministic SELLS before BUYS, cancel ineligible leg, preserve cash, no redistribution
    reb = evaluate_multi_asset_rebalance_v3(
        decision_id="DEC-S70-001",
        planned_legs=[
            {"instrument": "ETHUSDT", "side": "BUY", "requested_qty": "1.0"},     # Eligible
            {"instrument": "SOLUSDT", "side": "BUY", "requested_qty": "500.0"},   # Exceeds displayed qty -> CANCELLED
            {"instrument": "BTCUSDT", "side": "SELL", "requested_qty": "0.1"},    # SELL evaluated FIRST!
        ],
        cash_usdt=Decimal("1000"),
        positions={"BTCUSDT": Decimal("0.2"), "ETHUSDT": Decimal("0"), "SOLUSDT": Decimal("0")},
        quotes_by_instrument={
            "BTCUSDT": _mk_q("BTCUSDT", "50000.00", "50005.00", "2.0", "2.0"),
            "ETHUSDT": _mk_q("ETHUSDT", "2500.00", "2500.50", "10.0", "10.0"),
            "SOLUSDT": _mk_q("SOLUSDT", "150.00", "150.05", "5.0", "5.0"),
        },
        decision_completed_ms=dec_ms,
        evaluation_now_ms=now_ms,
    )
    assert reb["status"] == "INCOMPLETE_REBALANCE"
    assert reb["redistribution_applied"] is False
    assert [x["side"] for x in reb["executed_legs"]] == ["SELL", "BUY"]
    assert len(reb["cancelled_legs"]) == 1 and reb["cancelled_legs"][0]["instrument"] == "SOLUSDT"
    assert Decimal(reb["remaining_cash_usdt"]) > Decimal("0")


def test_s70_asymmetric_x25519_envelope_and_12_state_backup_machine() -> None:
    pub, priv = generate_synthetic_x25519_keypair()
    _, wrong_priv = generate_synthetic_x25519_keypair()
    pt = b"CBE_SYNTHETIC_SNAPSHOT_PAYLOAD_V4"
    env = encrypt_public_key_envelope(pt, pub)
    assert decrypt_private_key_envelope(env, priv) == pt
    with pytest.raises(GovernanceStorageError):
        decrypt_private_key_envelope(env, wrong_priv)
    with pytest.raises(GovernanceStorageError):
        decrypt_private_key_envelope(env[:-1] + bytes([env[-1] ^ 0xFF]), priv)

    sm = BackupCompletionStateMachine()
    assert len(BACKUP_LIFECYCLE_STATES) == 12
    sm.transition("SNAPSHOT_CREATED")
    assert sm.state == "SNAPSHOT_CREATED"


def test_s70_option_b_server_side_guard_draft_v4_and_18_deliverables() -> None:
    code, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and st["visibility_policy"] == "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED"
    assert st["restricted_performance_transmitted"] is False
    code, pf = EconomicApiService.handle_request("/api/economic/v1/performance", method="GET")
    assert code == 200 and pf["restricted_performance_transmitted"] is False

    # Preserve V1, V2, V3
    assert hashlib.sha256((S63_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_bytes()).hexdigest() == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"
    assert hashlib.sha256((S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"
    assert hashlib.sha256((S69_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V3.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == "52d8e314781069d4c7a425d1b7591238052579ae1f70713d1faaba28555e6cde"

    # DRAFT_V4 canonical UTF-8 no-BOM LF & 18 deliverables manifest
    v4 = S70_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V4.json"
    v4_bytes = v4.read_bytes()
    assert b"\r\n" not in v4_bytes and not v4_bytes.startswith(b"\xef\xbb\xbf") and v4_bytes.endswith(b"\n")
    v4_obj = json.loads(v4_bytes.decode("utf-8"))
    assert v4_obj["formal_protocol_approval"] is False and v4_obj["protocol_locked"] is False and v4_obj["activation_authorized"] is False

    man = json.loads((S70_DIR / "CBE_Sprint_70_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True and man["file_count"] == 17  # 17 + manifest = 18 deliverables
    for rel, h in man["files"].items():
        assert hashlib.sha256((S70_DIR / rel).read_bytes()).hexdigest() == h
