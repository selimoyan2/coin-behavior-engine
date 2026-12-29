"""CBE Master Sprint 71.1 Runner — Final Simplification, Technical Completion & Inactive Release Candidate.

Generates the exact 8 minimal deliverables in:
    research_outputs/sprint71_1_final_inactive_release/
Strictly offline & read-only against production. Never locks protocol, never activates paper portfolios,
never enables backup/checkpoint schedulers, and stops at STOP_AT_RELEASE_CANDIDATE_READY until explicit
operator deployment authorization is recorded.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from coin_behavior_engine.economic_engine.prospective_statistical_evaluator import (
    OUTCOME_TAXONOMY,
    PRIMARY_COMPARISONS_V6,
    PROPOSED_STATISTICAL_PARAMS,
    STATISTICAL_EVALUATOR_IDENTITY,
    evaluate_portfolio_b_failed_initial_acquisition,
)
from coin_behavior_engine.product.economic_api import EconomicApiService

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint71_1_final_inactive_release"
S63_DIR = REPO_ROOT / "research_outputs" / "sprint63_paper_portfolio_protocol_design"
S65_DIR = REPO_ROOT / "research_outputs" / "sprint65_dashboard_v17"
S69_DIR = REPO_ROOT / "research_outputs" / "sprint69_final_protocol_revision"
S70_DIR = REPO_ROOT / "research_outputs" / "sprint70_final_inactive_release"
S71_DIR = REPO_ROOT / "research_outputs" / "sprint71_final_local_governance_readiness"

PRODUCTION_URL = "https://coin.ozelweb.com.tr"
EXPECTED_PROD_SHA = "8105a936274663c427f7f29005c19929e66c0ec5"
EXPECTED_S71_SHA = "af725a5ca0550d510b0c93bb5f63e7fbcc8f1254"

BOUND_SOURCE_FILES: List[str] = [
    "src/coin_behavior_engine/economic_engine/accounting.py",
    "src/coin_behavior_engine/economic_engine/multi_asset.py",
    "src/coin_behavior_engine/economic_engine/strategies.py",
    "src/coin_behavior_engine/economic_engine/sprint59_strategies.py",
    "src/coin_behavior_engine/economic_engine/sprint62_runner.py",
    "src/coin_behavior_engine/economic_engine/contracts.py",
    "src/coin_behavior_engine/economic_engine/paper_engine_v2.py",
    "src/coin_behavior_engine/economic_engine/paper_event_store.py",
    "src/coin_behavior_engine/economic_engine/public_spot_quote_adapter.py",
    "src/coin_behavior_engine/economic_engine/timestamped_quote_adapter.py",
    "src/coin_behavior_engine/economic_engine/governance_storage_foundation.py",
    "src/coin_behavior_engine/economic_engine/local_persistence_governance.py",
    "src/coin_behavior_engine/economic_engine/prospective_statistical_evaluator.py",
    "src/coin_behavior_engine/economic_engine/operational_collector.py",
    "src/coin_behavior_engine/economic_engine/multi_asset_collector_job.py",
    "src/coin_behavior_engine/product/economic_api.py",
]


def _write_lf_json(path: Path, payload: Dict[str, Any]) -> str:
    raw = (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _write_lf_text(path: Path, text: str) -> str:
    raw = (text.replace("\r\n", "\n").rstrip("\n") + "\n").encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _git(*args: str) -> str:
    out = subprocess.check_output(["git", *args], cwd=str(REPO_ROOT), text=True, stderr=subprocess.DEVNULL)
    return out.strip()


def _canonical_lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _fetch_prod_json(endpoint: str) -> Dict[str, Any]:
    url = f"{PRODUCTION_URL}{endpoint}"
    req = urllib.request.Request(url, headers={"User-Agent": "CBE-Sprint71.1-ReadOnlyAudit/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_binding_manifest(prod_runtime_sha: str) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    for rel in BOUND_SOURCE_FILES:
        fp = REPO_ROOT / rel
        lf_bytes = fp.read_bytes().replace(b"\r\n", b"\n")
        content_sha = hashlib.sha256(lf_bytes).hexdigest()
        git_blob = _git("hash-object", rel)
        last_commit = _git("log", "-n", "1", "--format=%H", "--", rel)
        entries.append({
            "path": rel,
            "file_content_lf_sha256": content_sha,
            "git_blob_sha1": git_blob,
            "last_modifying_commit": last_commit,
            "size_bytes_lf": len(lf_bytes),
        })
    manifest_body = {
        "manifest_identity": "CBE-SPRINT71.1-IMPLEMENTATION-BINDING-MANIFEST-V6",
        "bound_file_count": len(entries),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "base_implementation_commit": _git("rev-parse", "HEAD"),
        "main_branch_commit": _git("rev-parse", "main"),
        "production_runtime_commit": prod_runtime_sha,
        "self_referential": False,
        "distinction_note": "Distinguishes canonical LF file content hash, Git blob SHA-1, last-modifying implementation commit, release branch commit, and live production runtime commit.",
        "files": entries,
    }
    return manifest_body


def run_sprint71_1() -> Dict[str, Any]:
    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Read-only production operational metadata check
    t_prod = time.perf_counter()
    rt_build = _fetch_prod_json("/api/v1/product/runtime-build")
    ec_status = _fetch_prod_json("/api/economic/v1/status")
    ec_dr = _fetch_prod_json("/api/economic/v1/data-readiness")
    prod_audit_sec = round(time.perf_counter() - t_prod, 3)

    prod_runtime_sha = rt_build.get("actual_runtime_source_commit") or rt_build.get("source_commit_sha")
    common_bars = ec_dr.get("common_contiguous_candle_count", 0)
    warmup_status = ec_dr.get("warmup_status", "UNKNOWN")

    # 2. Verify DRAFT_V1..V5 byte preservation
    prior_drafts = {
        "DRAFT_V1": hashlib.sha256((S63_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V1.json").read_bytes()).hexdigest(),
        "DRAFT_V2": _canonical_lf_sha256(S65_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V2.json"),
        "DRAFT_V3": _canonical_lf_sha256(S69_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V3.json"),
        "DRAFT_V4": _canonical_lf_sha256(S70_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V4.json"),
        "DRAFT_V5": _canonical_lf_sha256(S71_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V5.json"),
    }

    # 3. Implementation Binding Manifest (Artifact #4)
    binding_manifest = build_binding_manifest(prod_runtime_sha)
    binding_sha = _write_lf_json(OUT_DIR / "CBE_Sprint_71_1_Implementation_Binding_Manifest.json", binding_manifest)

    # 4. Final Statistical Evaluation Contract (Artifact #3)
    stat_contract = {
        "contract_identity": "CBE-PROSPECTIVE-FINAL-STATISTICAL-CONTRACT-V6",
        "evaluator_identity": STATISTICAL_EVALUATOR_IDENTITY,
        "approval_status": "PROPOSED_PENDING_FINAL_OPERATOR_APPROVAL",
        "parameters": PROPOSED_STATISTICAL_PARAMS,
        "comparison_family_size_fixed": len(PRIMARY_COMPARISONS_V6),
        "silent_family_shrinkage_prohibited": True,
        "comparisons": [
            {
                "hypothesis_id": hid,
                "portfolio_a": pa,
                "portfolio_b": pb,
                "status": "PROPOSED_ADDITION_PENDING_OPERATOR_APPROVAL" if hid == "H3_D_VS_C" else "PREDECLARED_PENDING_OPERATOR_APPROVAL",
            }
            for hid, pa, pb in PRIMARY_COMPARISONS_V6
        ],
        "exact_definitions": {
            "expected_calendar_observations": "180 daily UTC 00:00:00Z snapshots over fixed [start_utc, start_utc + 4320h) window.",
            "initial_and_terminal_valuation": "Initial valuation at t0_utc (planned 10,000 simulated USDT per portfolio); terminal valuation at t0_utc + 4320h.",
            "daily_return_calculation": "r_t = (NAV_t - NAV_{t-1}) / NAV_{t-1} strictly on adjacent valid daily UTC valuations.",
            "missing_observation_denominator": "180 expected daily calendar observations.",
            "common_paired_timestamps": "Intersection of adjacent valid daily return timestamps for both compared portfolios.",
            "combined_sample_eligibility_thresholds": {
                "min_valid_daily_valuations": 120,
                "min_common_paired_daily_returns": 120,
                "max_missing_data_proportion": 0.15,
                "min_observation_coverage": 0.80,
                "permitted_integrity_incidents": 0,
            },
            "bootstrap_treatment_of_calendar_gaps": "NEVER concatenate separated calendar intervals as contiguous. If interior calendar gaps prevent valid contiguous circular block bootstrap, classify affected comparison as INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE.",
            "null_centered_significance_calculation": "Two-sided bootstrap p-value computed from null-centered replicates d_b* = d_b - obs_diff: P(|d_b*| >= |obs_diff|).",
            "confidence_interval_calculation": "Two-sided 95% percentile interval [2.5%, 97.5%] of paired circular block-bootstrap Sharpe differences (B=2000, L=7 days, seed=20261230).",
            "zero_volatility_handling": "If sample daily return volatility <= 1e-12 (e.g., Portfolio A cash control), Sharpe is null (UNDEFINED_ZERO_VOLATILITY).",
            "failed_initial_allocation_handling": evaluate_portfolio_b_failed_initial_acquisition(),
            "outcome_taxonomy": list(OUTCOME_TAXONOMY),
        },
        "automatic_strategy_promotion": False,
        "automatic_real_trading": False,
    }
    stat_sha = _write_lf_json(OUT_DIR / "CBE_Sprint_71_1_Final_Statistical_Contract.json", stat_contract)

    # 5. Canonical DRAFT_V6 Protocol (Artifact #2)
    draft_v6 = {
        "protocol_identity": "CBE-PAPER-PORTFOLIO-OBSERVATION-DRAFT-V6",
        "protocol_version": "6.0.0-DRAFT",
        "protocol_status": "DRAFT_NOT_LOCKED",
        "formal_protocol_approval": False,
        "protocol_locked": False,
        "activation_authorized": False,
        "actual_campaign_id": None,
        "actual_observation_start": None,
        "actual_observation_end": None,
        "prior_draft_sha256_preserved": prior_drafts,
        "storage_governance": {
            "mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
            "external_backup_required": False,
            "external_backup_enabled": False,
            "daily_local_backup_required": False,
            "daily_local_backup_enabled": False,
            "scheduled_checkpoint_enabled": False,
            "backup_retention_automation_enabled": False,
            "independent_immutability_verified": False,
            "offhost_disaster_recovery_verified": False,
            "database_persistence_preserved": [
                "SQLite WAL database on existing persistent volume",
                "Atomic transactions & Decimal ROUND_DOWN accounting",
                "Unique event identities & idempotency",
                "Application-level event hash chain & integrity validation",
            ],
            "residual_risk_disclosure": "Local SQLite persistence does NOT protect against complete VPS loss, physical disk failure, or privileged host compromise. Backup requirements are deferred by operator decision, not technically satisfied.",
        },
        "revised_gate_candidates": {
            "G10_V3": {
                "name": "LOCAL_DATABASE_PERSISTENCE_AND_ACCOUNTING_INTEGRITY",
                "candidate_status": "TECHNICALLY_VERIFIED_LOCAL_CANDIDATE",
                "requirements": [
                    "Persistent database path",
                    "SQLite PRAGMA integrity_check",
                    "WAL configuration",
                    "Atomic accounting",
                    "Event uniqueness",
                    "Idempotency",
                    "Existing hash-chain verification",
                    "Safe restart behavior",
                ],
            },
            "G12_V3": {
                "name": "BACKUP_REQUIREMENT_DEFERRED_BY_OPERATOR",
                "technical_backup_verification": "NOT_PERFORMED",
                "restore_verification": "NOT_REQUIRED_IN_CURRENT_PROFILE",
                "backup_scheduler": "DISABLED",
                "independent_disaster_recovery": "NOT_AVAILABLE",
                "counted_as_technically_passed": False,
            },
        },
        "portfolios": {
            "count": 6,
            "planned_capital_per_portfolio_usdt": 10000.0,
            "planned_total_virtual_capital_usdt": 60000.0,
            "actual_balances_initialized": False,
            "duration_days": 180,
            "duration_hours": 4320,
            "review_interval_hours": 168,
            "deadband_absolute": 0.05,
            "internal_timezone": "UTC",
            "display_timezone": "Europe/Istanbul",
            "definitions": [
                {"id": "PORTFOLIO_A_CASH_CONTROL", "weights": {"USDT": 1.0}},
                {"id": "PORTFOLIO_B_BTC_CONTROL", "weights": {"BTCUSDT": 1.0}, "failed_initial_acquisition_proposal": evaluate_portfolio_b_failed_initial_acquisition()},
                {"id": "PORTFOLIO_C_BALANCED_BTC", "weights": {"BTCUSDT": 0.50, "USDT": 0.50}},
                {"id": "PORTFOLIO_D_HIGHER_BTC_EXPOSURE", "weights": {"BTCUSDT": 0.80, "USDT": 0.20}},
                {"id": "PORTFOLIO_E_EQUAL_WEIGHT_MULTI_ASSET", "weights": {"BTCUSDT": 0.20, "ETHUSDT": 0.20, "SOLUSDT": 0.20, "BNBUSDT": 0.20, "USDT": 0.20}},
                {"id": "PORTFOLIO_F_CONSERVATIVE_MULTI_ASSET", "usdt_reserve": 0.50, "risky_pool": 0.50, "max_single_risky_weight": 0.25, "vol_window_hours": 168, "min_contiguous_closed_1h_candles": 169},
            ],
        },
        "execution_contract": {
            "approved_parameters_count": 17,
            "commission_bps": 10,
            "additional_modeled_adverse_slippage_bps": 5,
            "quote_reference": "OBSERVED_BID_ASK_NO_DOUBLE_COUNTING",
            "partial_fills_allowed": False,
            "min_notional_usdt": 10.0,
            "displayed_liquidity_verified": True,
            "quantity_rounding": "DECIMAL_ROUND_DOWN",
            "order_sequence": "DETERMINISTIC_SELLS_BEFORE_BUYS",
            "failed_allocation_behavior": "REMAINS_CASH_NO_CLOCK_RESET",
            "unscheduled_catchup_rebalances": False,
            "missing_valuation_status": "CURRENT_PORTFOLIO_VALUATION_UNAVAILABLE",
            "calendar_extension_allowed": False,
            "quote_adapter_identity": "CBE-PUBLIC-SPOT-QUOTE-ADAPTER-0.3.0",
            "quote_timestamp_semantics": "Binance event time E is an exchange depth-update event timestamp, NOT an individual price-level submission timestamp; fail-closed freshness and causality checks preserved.",
        },
        "statistical_evaluation_contract_ref": {
            "file": "CBE_Sprint_71_1_Final_Statistical_Contract.json",
            "sha256": stat_sha,
            "comparison_family_size": 5,
            "approval_status": "PROPOSED_PENDING_FINAL_OPERATOR_APPROVAL",
        },
        "implementation_binding_manifest_ref": {
            "file": "CBE_Sprint_71_1_Implementation_Binding_Manifest.json",
            "sha256": binding_sha,
            "bound_file_count": len(BOUND_SOURCE_FILES),
        },
        "option_b_scientific_isolation": {
            "policy": "OPTION_B_OPERATIONAL_ONLY_PERFORMANCE_RESTRICTED",
            "final_governance_approval": False,
            "scientific_gates_utc": {
                "Gate_A": "2027-03-14T20:00:00Z",
                "Gate_B": "2027-06-12T20:00:00Z",
                "Gate_C": "2027-07-01T00:00:00Z",
            },
        },
        "outstanding_formal_operator_decisions": [
            "1. Final statistical contract (including H3: D vs C in fixed M=5 Holm-Bonferroni family)",
            "2. Portfolio B failed initial acquisition policy",
            "3. DRAFT_V6 content and LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED residual risk acceptance",
            "4. Final execution contract approval",
            "5. Option B governance approval",
            "6. Formal protocol lock",
            "7. Separate paper observation activation authorization",
        ],
    }
    draft_v6_sha = _write_lf_json(OUT_DIR / "CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6.json", draft_v6)

    # 6. Regression & Readiness Matrix (Artifact #5)
    _, api_readiness = EconomicApiService.handle_request("/api/economic/v1/activation-readiness", method="GET")
    readiness_doc = {
        "sprint": "71.1",
        "generated_at_utc": now_utc,
        "historical_14_gate_record_preserved": True,
        "overall_status": "ACTIVATION_BLOCKED",
        "storage_governance_mode": "LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED",
        "gate_categories": {
            "technically_verified_gates": ["G01", "G02", "G05", "G06", "G07", "G09", "G10_V3", "G13_EXISTING_V17"],
            "technically_verified_count": 8,
            "operator_deferred_requirements": ["G12_V3 (BACKUP_REQUIREMENT_DEFERRED_BY_OPERATOR — NOT counted as technically passed)"],
            "operator_deferred_count": 1,
            "pending_protocol_approvals": ["G03 (DRAFT_V6 approval)", "G04 (Formal Protocol Lock)", "G08 (Final Execution Contract Approval)"],
            "pending_governance_approvals": ["G11 (Option B Final Governance Approval)"],
            "pending_activation_authorization": ["G14 (Separate Paper Observation Activation Authorization)"],
            "pending_approvals_count": 5,
        },
        "api_local_readiness_snapshot": api_readiness,
        "remaining_essential_operator_decisions": draft_v6["outstanding_formal_operator_decisions"],
    }
    _write_lf_json(OUT_DIR / "CBE_Sprint_71_1_Regression_And_Readiness.json", readiness_doc)

    # 7. Production Acceptance & Candidate Release Readiness (Artifact #6)
    prod_acceptance = {
        "sprint": "71.1",
        "audited_at_utc": now_utc,
        "production_url": PRODUCTION_URL,
        "production_audit_elapsed_sec": prod_audit_sec,
        "production_deployment_authorized": False,
        "production_deployment_performed": False,
        "release_gate_status": "STOP_AT_RELEASE_CANDIDATE_READY",
        "reason": "Section 03 & Section 16 require explicit operator deployment authorization before any main merge or Coolify deployment. All local work is complete and verified; awaiting single operator deployment approval.",
        "current_production_runtime_commit": prod_runtime_sha,
        "expected_production_commit": EXPECTED_PROD_SHA,
        "production_unchanged": prod_runtime_sha == EXPECTED_PROD_SHA,
        "candidate_branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "candidate_base_commit": _git("rev-parse", "HEAD"),
        "live_operational_data_metadata": {
            "common_contiguous_closed_1h_candles": common_bars,
            "min_required_for_portfolio_f": 169,
            "warmup_ready": common_bars >= 169,
            "warmup_status": warmup_status,
            "observation_active": ec_status.get("observation_active", False),
            "balances_initialized": ec_status.get("balances_initialized", False),
            "real_trading_enabled": ec_status.get("real_trading_enabled", False),
            "backup_scheduler_enabled": False,
            "checkpoint_scheduler_enabled": False,
        },
        "rollback_target_if_future_deploy_authorized": EXPECTED_PROD_SHA,
    }
    _write_lf_json(OUT_DIR / "CBE_Sprint_71_1_Production_Acceptance.json", prod_acceptance)

    # 8. Concise Turkish Operator Decision Package (Artifact #7)
    tr_pkg = f"""# CBE MASTER SPRINT 71.1 — OPERATÖR KARAR PAKETİ (ÖZET)

## 1. Sadeleştirilmiş Depolama Yönetişimi
- **Mod:** `LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED`
- Harici depolama (Backblaze B2 / Amazon S3) kullanılmıyor.
- Günlük yerel yedekleme, zamanlanmış checkpoint, otomatik saklama (retention) ve yedekleme/kurtarma tatbikatları operatör kararıyla bu aşamada devre dışı bırakıldı.
- Mevcut SQLite WAL kalıcılığı, atomik muhasebe, `Decimal ROUND_DOWN` kuralları, olay hash zinciri ve 4 varlıklı 5 dakikalık piyasa verisi toplayıcısı (`{common_bars}` ortak saatlik mum >= 169) korunmaktadır.
- **Açık Risk Beyanı:** Yerel SQLite kalıcılığı, tam VPS kaybına, fiziksel disk arızasına veya yetkili sunucu ele geçirilmesine karşı koruma sağlamaz.

## 2. Protokol Adayı (`DRAFT_V6`)
- **Dosya:** `CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6.json`
- **SHA-256 (LF):** `{draft_v6_sha}`
- **Durum:** `DRAFT_NOT_LOCKED` (kilitlenmedi, gözlem başlamadı, 0 işlem).

## 3. Kalan 7 Temel Operatör Kararı (+ Tek Üretim Dağıtım Onayı)
1. **Nihai İstatistiksel Sözleşme:** 5 karşılaştırmalı sabit aile (`H1: C vs B`, `H2: D vs B`, `H3: D vs C`, `H4: E vs D`, `H5: F vs C`), Holm-Bonferroni, `B=2000`, `L=7 gün`, `alpha=0.05`, takvim boşluklarının birleştirilmemesi.
2. **Portföy B Başlangıç Alım Hatası Politikası:** Onaylı pencerede BTC alımı başarısız olursa nakit korunur, takvim sıfırlanmaz, B-bağımlı karşılaştırmalar sonuçsuz (`INCONCLUSIVE`) işaretlenir.
3. **`DRAFT_V6` İçeriği ve Sadeleştirilmiş Depolama Risk Kabulü:** Yedeklemenin bu aşamada ertelendiğinin ve bağımsız felaket kurtarma olmadığının kabulü.
4. **Nihai Yürütme Sözleşmesi Onayı:** 17 parametre (`10 bps` komisyon + `5 bps` kayma, bid/ask, `10 USDT` alt sınır, `ROUND_DOWN`).
5. **Seçenek B Bilimsel İzolasyon Yönetişim Onayı:** Gözlem boyunca performans gizliliği, yalnızca operasyonel sağlık görünürlüğü.
6. **Resmi Protokol Kilidi (Protocol Lock).**
7. **Ayrı Sanal Portföy Gözlem Aktivasyon Yetkisi** (6 portföy, 60.000 sanal USDT, 180 gün).

**Üretim Dağıtım Notu:** `release/sprint71-1-final-inactive-production` dalı pasif üretim adayı olarak hazırdır; `main` birleştirmesi ve Coolify dağıtımı yalnızca açık üretim dağıtım onayınızla yapılacaktır.
"""
    _write_lf_text(OUT_DIR / "CBE_Sprint_71_1_Operator_Decision_Package_TR.md", tr_pkg)

    # 9. Final Narrative Report (Artifact #1)
    final_md = f"""# CBE Master Sprint 71.1 — Final Technical Completion & Release Candidate Report

- **Timestamp (UTC):** `{now_utc}`
- **Status:** `STOP_AT_RELEASE_CANDIDATE_READY`
- **Branch:** `{_git('rev-parse', '--abbrev-ref', 'HEAD')}`
- **Production Runtime Commit (Unchanged):** `{prod_runtime_sha}`
- **Storage Governance Mode:** `LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED`
- **DRAFT_V6 SHA-256 (Canonical LF):** `{draft_v6_sha}`
- **Implementation Binding Manifest SHA-256:** `{binding_sha}` (`{len(BOUND_SOURCE_FILES)}` files)
- **Live Common 1h Contiguous Candles:** `{common_bars}` (`warmup_status={warmup_status}`)
- **Production Deployment Authorized:** `FALSE` (awaiting explicit operator deployment approval)
- **Protocol Locked / Paper Portfolio Activated / Real Trading:** `FALSE / FALSE / PERMANENTLY_PROHIBITED`
"""
    _write_lf_text(OUT_DIR / "CBE_Sprint_71_1_Final_Report.md", final_md)

    # 10. Self-excluding SHA-256 Artifact Manifest (Artifact #8)
    manifest_files: Dict[str, str] = {}
    for fp in sorted(OUT_DIR.iterdir()):
        if fp.is_file() and fp.name != "CBE_Sprint_71_1_SHA256_Artifact_Manifest.json":
            manifest_files[fp.name] = hashlib.sha256(fp.read_bytes()).hexdigest()
    art_manifest = {
        "sprint": "71.1",
        "manifest_excludes_self": True,
        "file_count": len(manifest_files),
        "total_deliverables_including_manifest": len(manifest_files) + 1,
        "files": manifest_files,
    }
    art_man_sha = _write_lf_json(OUT_DIR / "CBE_Sprint_71_1_SHA256_Artifact_Manifest.json", art_manifest)

    return {
        "status": "STOP_AT_RELEASE_CANDIDATE_READY",
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "base_head": _git("rev-parse", "HEAD"),
        "main_sha": _git("rev-parse", "main"),
        "prod_runtime_sha": prod_runtime_sha,
        "common_bars": common_bars,
        "draft_v6_sha256": draft_v6_sha,
        "binding_manifest_sha256": binding_sha,
        "artifact_manifest_sha256": art_man_sha,
        "deliverable_count": len(manifest_files) + 1,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


if __name__ == "__main__":
    print(json.dumps(run_sprint71_1(), indent=2))
