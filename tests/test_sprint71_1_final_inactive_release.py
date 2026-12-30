"""Targeted 16-Area Acceptance Tests for Master Sprint 71.1.

Covers all 16 required areas in Section 15 without repeating backup creation or restore exercises.
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from pathlib import Path

import pytest

from coin_behavior_engine.economic_engine.contracts import REAL_TRADING_ENABLED
from coin_behavior_engine.economic_engine.local_persistence_governance import (
    evaluate_initial_allocation_v5,
    evaluate_portfolio_valuation_v5,
    quantize_order_quantity_v5,
)
from coin_behavior_engine.economic_engine.paper_engine_v2 import (
    InactivePaperPortfolioService,
    REAL_EXECUTION_ALLOWED,
    enforce_scientific_isolation_path,
)
from coin_behavior_engine.economic_engine.paper_event_store import PaperPortfolioEventStore
from coin_behavior_engine.economic_engine.prospective_statistical_evaluator import (
    EvaluationAccessControlError,
    compute_portfolio_descriptive_metrics,
    evaluate_portfolio_b_failed_initial_acquisition,
    evaluate_prospective_campaign,
)
from coin_behavior_engine.product.economic_api import EconomicApiService, PORTFOLIO_CATALOG

REPO_ROOT = Path(__file__).resolve().parents[1]
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S69_DIR = REPO_ROOT / "research_outputs" / "sprint69_final_protocol_revision"
S70_DIR = REPO_ROOT / "research_outputs" / "sprint70_final_inactive_release"
S71_DIR = REPO_ROOT / "research_outputs" / "sprint71_final_local_governance_readiness"
S71_1_DIR = REPO_ROOT / "research_outputs" / "sprint71_1_final_inactive_release"


def _lf_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_s71_1_areas_01_to_04_protocols_portfolios_and_execution_params() -> None:
    # 1. Previous protocol preservation (DRAFT_V1..V5)
    assert hashlib.sha256((S63_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_bytes()).hexdigest() == "c447b2dc84e3953d02e0d724f5523526d154257a8655ac1dc1739c1e6c20e56e"
    assert _lf_sha(S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json") == "cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e"
    assert _lf_sha(S69_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V3.json") == "52d8e314781069d4c7a425d1b7591238052579ae1f70713d1faaba28555e6cde"
    assert _lf_sha(S70_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V4.json") == "4544c1cd116e95cf188bc6981a8bfd6b4be40fa422c149327052d5be016aaa64"
    assert _lf_sha(S71_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V5.json") == "9280f716918d2269cf965f1db28d29f4729cc7a2d41e3009c27525450276ef9b"

    # 2. DRAFT_V6 identity & schema (canonical UTF-8 no-BOM LF)
    v6_path = S71_1_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6.json"
    v6_bytes = v6_path.read_bytes()
    assert not v6_bytes.startswith(b"\xef\xbb\xbf") and b"\r\n" not in v6_bytes and v6_bytes.endswith(b"\n")
    v6 = json.loads(v6_bytes.decode("utf-8"))
    assert v6["protocol_status"] == "DRAFT_NOT_LOCKED"
    assert v6["formal_protocol_approval"] is False and v6["protocol_locked"] is False and v6["activation_authorized"] is False
    assert v6["actual_campaign_id"] is None and v6["actual_observation_start"] is None and v6["actual_observation_end"] is None

    # 3. Six portfolio policy parity
    assert len(PORTFOLIO_CATALOG) == 6 and len(v6["portfolios"]["definitions"]) == 6
    assert v6["portfolios"]["planned_total_virtual_capital_usdt"] == 60000.0
    assert v6["portfolios"]["definitions"][-1]["min_contiguous_closed_1h_candles"] == 169

    # 4. Seventeen execution parameter parity
    ec = v6["execution_contract"]
    assert ec["approved_parameters_count"] == 17
    assert ec["commission_bps"] == 10 and ec["additional_modeled_adverse_slippage_bps"] == 5
    assert ec["partial_fills_allowed"] is False and ec["min_notional_usdt"] == 10.0


def test_s71_1_areas_05_to_09_accounting_failed_alloc_valuation_quotes_sqlite(tmp_path: Path) -> None:
    # 5. Accounting & Decimal ROUND_DOWN correctness
    q = quantize_order_quantity_v5(instrument="BTCUSDT", raw_qty=Decimal("0.123456789"), execution_price=Decimal("80000"))
    assert q["eligible"] is True and q["rounded_qty"] == "0.12345"

    # 6. Failed initial allocation behavior (including Portfolio B proposal)
    fa = evaluate_initial_allocation_v5(
        portfolio_id="PORTFOLIO_B_BTC_CONTROL",
        intended_legs=[{"instrument": "BTCUSDT", "notional": "10000"}],
        executed_legs=[],
        failed_legs=[{"instrument": "BTCUSDT", "reason": "QUOTE_UNAVAILABLE"}],
        unspent_cash_usdt=Decimal("10000.00"),
        observation_start_utc="2027-01-01T00:00:00Z",
    )
    assert fa["preserved_unspent_cash_usdt"] == "10000.00" and fa["observation_clock_reset"] is False
    pb = evaluate_portfolio_b_failed_initial_acquisition()
    assert pb["preserved_unspent_cash_usdt"] == 10000.0 and pb["observation_calendar_reset"] is False
    assert pb["affected_comparisons_classification"] == "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE"

    # 7. Missing valuation behavior
    mv = evaluate_portfolio_valuation_v5(
        portfolio_id="PORTFOLIO_B_BTC_CONTROL",
        cash_usdt=Decimal("0"),
        positions={"BTCUSDT": Decimal("0.1")},
        current_prices={"BTCUSDT": None},
        valuation_ts_utc="2027-01-02T00:00:00Z",
    )
    assert mv["valuation_status"] == "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE"

    # 8. Quote causality semantics in DRAFT_V6
    v6 = json.loads((S71_1_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6.json").read_text(encoding="utf-8"))
    assert "NOT an individual price-level submission timestamp" in v6["execution_contract"]["quote_timestamp_semantics"]

    # 9. SQLite persistence & restart recovery (NO backup/restore exercise)
    db_path = tmp_path / "paper_persist_test.sqlite3"
    s1 = PaperPortfolioEventStore(db_path)
    assert s1.get_journal_mode() == "WAL" and s1.get_schema_version() >= 1
    s1.register_campaign_and_portfolio(
        campaign_id="SYNTH_C1",
        protocol_identity="CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6",
        protocol_sha256="0" * 64,
        portfolio_id="PORTFOLIO_A_CASH_CONTROL",
        policy_ref="B0_CASH",
        policy_sha256="1" * 64,
        planned_capital_usdt=Decimal("10000"),
        created_at_utc="2027-01-01T00:00:00Z",
    )
    # Restart simulation: re-open fresh store instance on same SQLite file
    s2 = PaperPortfolioEventStore(db_path)
    assert s2.get_schema_version() == s1.get_schema_version()
    hc = s2.verify_hash_chain()
    assert hc["valid"] is True


def test_s71_1_areas_10_to_16_stats_option_b_disabled_backups_lifecycle_bindings() -> None:
    # 10 & 11. Statistical evaluator synthetic correctness, fixed M=5 multiplicity & calendar-gap non-concatenation
    cash_m = compute_portfolio_descriptive_metrics([10000.0] * 180)
    assert cash_m["sharpe_ratio"] is None and cash_m["sharpe_status"] == "UNDEFINED_ZERO_VOLATILITY"

    # Synthetic 150-day contiguous series for 5-comparison family
    nav_b = [10000.0 * (1.0 + 0.001 * i + 0.005 * math.sin(i)) for i in range(150)]
    nav_c = [10000.0 * (1.0 + 0.0012 * i + 0.002 * math.cos(i)) for i in range(150)]
    nav_d = [10000.0 * (1.0 + 0.0011 * i + 0.003 * math.sin(i + 1)) for i in range(150)]
    nav_e = [10000.0 * (1.0 + 0.0013 * i + 0.0025 * math.cos(i + 2)) for i in range(150)]
    nav_f = [10000.0 * (1.0 + 0.0014 * i + 0.0015 * math.sin(i + 3)) for i in range(150)]
    nav_map = {
        "PORTFOLIO_B_BTC_CONTROL": nav_b,
        "PORTFOLIO_C_BALANCED_BTC": nav_c,
        "PORTFOLIO_D_HIGHER_BTC_EXPOSURE": nav_d,
        "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET": nav_e,
        "PORTFOLIO_F_CONSERVATIVE_INVERSE_VOL": nav_f,
    }
    res = evaluate_prospective_campaign(
        nav_by_portfolio=nav_map,
        synthetic_test_mode=True,
        replications=200,
        use_v6_five_comparison_family=True,
        portfolio_b_initial_acquisition_failed=True,
    )
    assert res["comparison_family_size"] == 5
    by_id = {c["hypothesis_id"]: c for c in res["primary_comparisons"]}
    assert by_id["H1_C_VS_B"]["classification"] == "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE"
    assert by_id["H2_D_VS_B"]["classification"] == "INCONCLUSIVE_EXECUTION_OR_VALUATION_FAILURE"
    assert by_id["H3_D_VS_C"]["family_size_preserved"] == 5

    # Calendar gap must NOT be silently concatenated
    gapped = dict(nav_map)
    gapped["PORTFOLIO_C_BALANCED_BTC"] = [None if i == 75 else v for i, v in enumerate(nav_c)]
    res_gap = evaluate_prospective_campaign(
        nav_by_portfolio=gapped,
        synthetic_test_mode=True,
        replications=100,
        use_v6_five_comparison_family=True,
    )
    gap_by_id = {c["hypothesis_id"]: c for c in res_gap["primary_comparisons"]}
    assert gap_by_id["H3_D_VS_C"]["reason"] == "CALENDAR_GAPS_PREVENT_CONTIGUOUS_CIRCULAR_BLOCK_BOOTSTRAP"

    # Fail-closed access control
    with pytest.raises(EvaluationAccessControlError):
        evaluate_prospective_campaign(nav_by_portfolio={}, synthetic_test_mode=False)

    # 12 & 13. Option B negative controls & disabled backup scheduling in API
    code, st = EconomicApiService.handle_request("/api/economic/v1/status", method="GET")
    assert code == 200 and st["restricted_performance_transmitted"] is False
    assert st["storage_governance_mode"] == "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED"
    assert st["external_backup_required"] is False and st["daily_local_backup_enabled"] is False
    assert st["scheduled_checkpoint_enabled"] is False and st["backup_retention_automation_enabled"] is False
    assert st["governance_labels_tr"]["backup"] == "Yedekleme şu aşamada devre dışı"
    assert st["governance_labels_tr"]["risk"] == "Veri kaybı riski: bağımsız yedekleme bulunmuyor"
    with pytest.raises(Exception):
        enforce_scientific_isolation_path("data/prospective/lockbox/predictions.parquet")

    # 14 & 15. Inactive portfolio lifecycle & real trading rejection
    with pytest.raises(Exception):
        InactivePaperPortfolioService.attempt_activate({})
    assert REAL_TRADING_ENABLED is False and REAL_EXECUTION_ALLOWED is False

    # 16. Implementation binding integrity & 8 minimal deliverables manifest
    bm = json.loads((S71_1_DIR / "CBE_Sprint_71_1_Implementation_Binding_Manifest.json").read_text(encoding="utf-8"))
    assert bm["bound_file_count"] == 16 and bm["self_referential"] is False
    ex_path = REPO_ROOT / "research_outputs" / "sprint72_4_final_dashboard_release" / "CBE_Sprint_72_4_Class_B_Maintenance_Exception.json"
    ex_files = json.loads(ex_path.read_text(encoding="utf-8")).get("permitted_class_b_files", {}) if ex_path.exists() else {}
    for entry in bm["files"]:
        fp = REPO_ROOT / entry["path"]
        assert fp.exists()
        actual_h = _lf_sha(fp)
        if entry["path"] in ex_files:
            # Explicitly authorized Class B read-only maintenance exception (exact new hash required)
            assert actual_h == ex_files[entry["path"]]["new_sha256_lf"]
        else:
            assert actual_h == entry["file_content_lf_sha256"]

    man = json.loads((S71_1_DIR / "CBE_Sprint_71_1_SHA256_Artifact_Manifest.json").read_text(encoding="utf-8"))
    assert man["manifest_excludes_self"] is True and man["file_count"] == 7 and man["total_deliverables_including_manifest"] == 8
    for rel, expected_h in man["files"].items():
        fp = S71_1_DIR / rel
        assert fp.exists() and _lf_sha(fp) == expected_h
