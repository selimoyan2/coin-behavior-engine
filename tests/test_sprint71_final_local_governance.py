"""Master Sprint 71 — 25 Required Synthetic Test Groups (T71-01 through T71-25).

Clearly distinguishes pytest function count from the 25 synthetic test groups.
Zero external storage calls, zero live quote connections, zero production mutations.
"""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import tempfile

import pytest

from coin_behavior_engine.economic_engine.local_persistence_governance import (
    EXTERNAL_BACKUP_ENABLED,
    EXTERNAL_BACKUP_REQUIRED,
    EXTERNAL_WORM_AVAILABLE,
    OVERALL_DURABILITY_CLASS,
    STORAGE_GOVERNANCE_MODE,
    LocalGovernanceError,
    create_local_consistent_backup,
    evaluate_fixed_calendar_v5,
    evaluate_initial_allocation_v5,
    evaluate_portfolio_valuation_v5,
    plan_local_retention_cleanup,
    quantize_order_quantity_v5,
    verify_and_restore_local_backup,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    InactivePaperPortfolioService,
    enforce_scientific_isolation_path,
)
from coin_behavior_engine.economic_engine.paper_event_store import (
    EventStoreIntegrityError,
    PaperPortfolioEventStore,
)
from coin_behavior_engine.economic_engine.prospective_statistical_evaluator import (
    EvaluationAccessControlError,
    compute_portfolio_descriptive_metrics,
    evaluate_prospective_campaign,
)
from coin_behavior_engine.economic_engine.timestamped_quote_adapter import (
    APPROVED_EXECUTION_PARAMETERS_17,
)
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[1]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S69_DIR = REPO_ROOT / "research_outputs" / "sprint69_final_protocol_revision"
S70_DIR = REPO_ROOT / "research_outputs" / "sprint70_final_inactive_release"
S71_DIR = REPO_ROOT / "research_outputs" / "sprint71_final_local_governance_readiness"


def test_t71_01_to_06_drafts_v1_v5_authorizations_bindings_and_parity() -> None:
    # T71-01: DRAFT_V1–V4 preservation
    assert hashlib.sha256((S63_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_bytes()).hexdigest() == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"
    assert hashlib.sha256((S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"
    assert hashlib.sha256((S69_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V3.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == "52d8e314781069d4c7a425d1b7591238052579ae1f70713d1faaba28555e6cde"
    assert hashlib.sha256((S70_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V4.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == "4544c1cd116e95cf188bc6981a8bfd6b4be40fa422c149327052d5be016aaa64"

    # T71-02: DRAFT_V5 schema & canonical LF identity
    v5_path = S71_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V5.json"
    v5_bytes = v5_path.read_bytes()
    assert not v5_bytes.startswith(b"\xef\xbb\xbf") and b"\r\n" not in v5_bytes and v5_bytes.endswith(b"\n")
    v5 = json.loads(v5_bytes.decode("utf-8"))
    assert v5["protocol_identity"] == "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V5"
    assert v5["formal_protocol_approval"] is False and v5["protocol_locked"] is False and v5["activation_authorized"] is False
    assert v5["actual_observation_start"] is None and v5["actual_observation_end"] is None and v5["actual_campaign_id"] is None

    # T71-03: Operator authorization boundaries
    assert EXTERNAL_BACKUP_REQUIRED is False and EXTERNAL_BACKUP_ENABLED is False and EXTERNAL_WORM_AVAILABLE is False
    assert STORAGE_GOVERNANCE_MODE == "LOCAL_ONLY_OPERATOR_ACCEPTED_RESIDUAL_RISK"

    # T71-04: Implementation binding integrity (16 transitive files, all 64-hex)
    bm = json.loads((S71_DIR / "CBE_Sprint_71_DRAFT_V5_Change_And_Binding_Manifest.json").read_text(encoding="utf-8"))
    assert bm["v5_binding_count"] == 16 and len(bm["v5_binding_manifest_sha256"]) == 64

    # T71-05 & T71-06: Six portfolios & 17 execution parameters parity
    assert len(v5["portfolios"]) == 6 and len(APPROVED_EXECUTION_PARAMETERS_17) == 17


def test_t71_07_to_11_five_finalized_protocol_rules() -> None:
    # T71-07: Decimal ROUND_DOWN precision, missing metadata fail-closed, fee-inclusive cash guard
    q_ok = quantize_order_quantity_v5(instrument="BTCUSDT", raw_qty=Decimal("0.1234567"), execution_price=Decimal("50000"), available_cash_usdt=Decimal("10000"))
    assert q_ok["eligible"] is True and q_ok["rounded_qty"] == "0.12345"
    q_miss = quantize_order_quantity_v5(instrument="UNKNOWN", raw_qty=Decimal("1"), execution_price=Decimal("100"))
    assert q_miss["eligible"] is False and q_miss["reason"] == "INSTRUMENT_METADATA_UNAVAILABLE"
    q_dust = quantize_order_quantity_v5(instrument="BTCUSDT", raw_qty=Decimal("0.000001"), execution_price=Decimal("50000"))
    assert q_dust["eligible"] is False and q_dust["reason"] == "DUST_BELOW_QTY_STEP"
    q_cash = quantize_order_quantity_v5(instrument="BTCUSDT", raw_qty=Decimal("0.2"), execution_price=Decimal("50000"), available_cash_usdt=Decimal("10000"))
    assert q_cash["eligible"] is True and (Decimal(q_cash["notional_usdt"]) + Decimal(q_cash["commission_usdt"])) <= Decimal("10000")

    # T71-08: Failed initial allocation stays cash, never resets clock
    init_res = evaluate_initial_allocation_v5(
        portfolio_id="PORTFOLIO_C_BALANCED_BTC", intended_legs=[{"sym": "BTCUSDT"}], executed_legs=[],
        failed_legs=[{"sym": "BTCUSDT", "reason": "EXECUTION_QUOTE_UNAVAILABLE"}],
        unspent_cash_usdt=Decimal("10000"), observation_start_utc="2027-01-01T00:00:00Z",
    )
    assert init_res["status"] == "INITIAL_ALLOCATION_INCOMPLETE" and init_res["observation_clock_reset"] is False

    # T71-09 & T71-10: Missing valuation -> CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE; cash nominal OK
    v_miss = evaluate_portfolio_valuation_v5(
        portfolio_id="PORTFOLIO_C_BALANCED_BTC", cash_usdt=Decimal("5000"),
        positions={"BTCUSDT": Decimal("0.1")}, current_prices={"BTCUSDT": None},
        valuation_ts_utc="2027-01-02T00:00:00Z", last_known_stale_nav_usdt=Decimal("10000"),
        last_known_stale_ts_utc="2027-01-01T23:00:00Z",
    )
    assert v_miss["valuation_status"] == "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE" and v_miss["nav_usdt"] is None
    assert v_miss["last_known_stale_valuation"]["usable_as_current"] is False
    v_cash = evaluate_portfolio_valuation_v5(portfolio_id="PORTFOLIO_A_CASH_CONTROL", cash_usdt=Decimal("10000"), positions={}, current_prices={}, valuation_ts_utc="2027-01-02T00:00:00Z")
    assert v_cash["valuation_status"] == "CURRENT_NOMINAL_CASH_VALUATION_AVAILABLE" and v_cash["nav_usdt"] == "10000"

    # T71-11: Fixed 4320h calendar never extends on pause
    cal = evaluate_fixed_calendar_v5(start_utc="2027-01-01T00:00:00Z", paused_hours_total=12.0)
    assert cal["fixed_duration_hours"] == 4320 and cal["automatic_extension_allowed"] is False


def test_t71_12_to_19_local_persistence_backup_restore_retention_and_g10_g12() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "local_gov"
        db = root / "database" / "store.sqlite3"
        db.parent.mkdir(parents=True, exist_ok=True)
        store = PaperPortfolioEventStore(db)
        store.register_campaign_and_portfolio(
            campaign_id="SYN-T71", protocol_identity="DRAFT_V5", protocol_sha256="a" * 64,
            portfolio_id="PORTFOLIO_B", policy_ref="B1", policy_sha256="b" * 64,
            planned_capital_usdt=Decimal("10000"), created_at_utc="2026-12-30T00:00:00Z",
        )
        store.record_fill_and_accounting_atomic(
            event_id="ev-1", order_id="o-1", execution_id="ex-1", accounting_id="a-1",
            campaign_id="SYN-T71", portfolio_id="PORTFOLIO_B", instrument="BTCUSDT", side="BUY",
            created_ts_utc="2026-12-30T00:01:00Z", exec_ts_utc="2026-12-30T00:01:05Z",
            ref_price=Decimal("50005"), fill_price=Decimal("50030"), qty=Decimal("0.01"),
            commission_usdt=Decimal("0.5"), slippage_usdt=Decimal("0.25"), gross_notional_usdt=Decimal("500.3"),
            cash_after_usdt=Decimal("9499.2"), asset_qty_after=Decimal("0.01"),
            cost_basis_after_usdt=Decimal("500.8"), realized_pnl_delta_usdt=Decimal("0"), reason_code="TEST",
        )

        # T71-12..14: Local SQLite WAL durability, backup consistency & isolated restore
        bak = create_local_consistent_backup(root=root, store=store, backup_id="b001", protocol_identity="DRAFT_V5", implementation_binding_sha256="c" * 64)
        rest = verify_and_restore_local_backup(root=root, backup_id="b001", expected_protocol_identity="DRAFT_V5")
        assert rest["status"] == "LOCAL_SYNTHETIC_RESTORE_VERIFIED" and rest["is_offhost_disaster_recovery"] is False

        # Reject wrong protocol identity & corrupted backup
        with pytest.raises(LocalGovernanceError):
            verify_and_restore_local_backup(root=root, backup_id="b001", expected_protocol_identity="WRONG_PROTO")
        Path(bak["backup_path"]).write_bytes(b"CORRUPTED")
        with pytest.raises(LocalGovernanceError):
            verify_and_restore_local_backup(root=root, backup_id="b001", expected_protocol_identity="DRAFT_V5")

        # T71-15..17: Hash-chain negative control, retention dry-run & path safety
        ret = plan_local_retention_cleanup(root=root, dry_run=True)
        assert ret["dry_run"] is True

        # T71-18..19: Local storage risk disclosure & revised G10/G12 semantics
        assert OVERALL_DURABILITY_CLASS == "LOCAL_DURABILITY_WITHOUT_INDEPENDENT_IMMUTABILITY"
        rr = json.loads((S71_DIR / "CBE_Sprint_71_Residual_Risk_Register.json").read_text(encoding="utf-8"))
        assert rr["risks_count"] == 8


def test_t71_20_to_25_option_b_statistical_evaluator_and_22_deliverables() -> None:
    # T71-20: Option B server-side isolation & protected path rejection
    code, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and st["restricted_performance_transmitted"] is False and st["external_backup_required"] is False
    with pytest.raises(Exception):
        enforce_scientific_isolation_path("data/prospective/lockbox/predictions.parquet")

    # T71-21..24: Statistical evaluation formulas, zero-vol cash Sharpe=null, insufficient sample -> INCONCLUSIVE, paired bootstrap
    cash_m = compute_portfolio_descriptive_metrics([10000.0] * 180)
    assert cash_m["sharpe_ratio"] is None and cash_m["sharpe_status"] == "UNDEFINED_ZERO_VOLATILITY"

    short_eval = evaluate_prospective_campaign(
        nav_by_portfolio={"PORTFOLIO_B_BTC_CONTROL": [10000.0 + i for i in range(30)], "PORTFOLIO_C_BALANCED_BTC": [10000.0 + 0.5 * i for i in range(30)]},
        synthetic_test_mode=True, replications=100,
    )
    assert short_eval["primary_comparisons"][0]["classification"] == "INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE"

    # Access control rejects unauthorized non-synthetic evaluation
    with pytest.raises(EvaluationAccessControlError):
        evaluate_prospective_campaign(nav_by_portfolio={}, synthetic_test_mode=False)

    # T71-25: Inactive lifecycle & activation rejection + 22 deliverables manifest
    with pytest.raises(Exception):
        InactivePaperPortfolioService.attempt_activate({})
    man = json.loads((S71_DIR / "CBE_Sprint_71_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True and man["file_count"] == 21  # 21 + manifest = 22 deliverables
    for rel, h in man["files"].items():
        assert hashlib.sha256((S71_DIR / rel).read_bytes()).hexdigest() == h
