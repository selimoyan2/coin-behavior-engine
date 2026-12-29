"""Focused acceptance tests for Sprint 49 — Dashboard V16 Research Intelligence Center (Groups A-P)."""

from __future__ import annotations

from datetime import datetime, timezone
from http import HTTPStatus
import json
from pathlib import Path

import pytest

from coin_behavior_engine.product.dashboard_api import ProductDashboardApiService
from coin_behavior_engine.product.dashboard_ui import DASHBOARD_VERSION, render_product_dashboard_html
from coin_behavior_engine.product.intelligence_api import MarketIntelligenceApiService
from coin_behavior_engine.product.navigation_v2 import HASH_ALIASES, get_module_registry
from coin_behavior_engine.product.research_evidence_api import (
    ALLOWLISTED_FILES,
    CANDIDATE_ARTIFACT_SHA,
    CANONICAL_CHECKSUM,
    ResearchEvidenceApiService,
    load_verified_evidence_bundle,
)

EXPECTED_V15_IDS = {
    "overview",
    "predictive-validity",
    "behavior",
    "comparison",
    "drift",
    "regimes",
    "btc-timing",
    "builder",
    "distribution",
    "unified-workspace",
    "research-explorer",
    "patterns",
    "studio",
    "events",
    "scenarios",
    "quality",
    "research",
    "reports",
    "robustness",
    "artifacts",
    "operations",
    "governance",
    "evidence",
}


# Group A — Evidence registry integrity
def test_group_a_evidence_registry_integrity() -> None:
    bundle = load_verified_evidence_bundle()
    assert bundle["registry_version"] == "CBE_V16_EVIDENCE_REGISTRY_1.0"
    assert set(bundle["verified_checksums"].keys()) == ALLOWLISTED_FILES
    assert all(v["verified"] for v in bundle["verified_checksums"].values())


# Group B — Artifact checksum validation
def test_group_b_artifact_checksum_validation() -> None:
    manifest = ResearchEvidenceApiService.get_registry_manifest()
    assert manifest["artifact_count"] == len(ALLOWLISTED_FILES)
    arts = manifest["artifacts"]
    assert arts["CBE_Sprint_45_Prospective_Protocol.json"]["sha256"] == (
        "4e8a1202cb48cc2de015ca49173288370bb09c5c144d3fe86d73a669e7163723"
    )
    assert arts["CBE_Sprint_45_Amendment_v1.json"]["sha256"] == (
        "3aa8668e537f32257b95b380afb81c56fd2876abe4d3768e3c1df7d71080f604"
    )


# Group C — Correct model identity separation
def test_group_c_model_identity_separation() -> None:
    reg = ResearchEvidenceApiService.get_model_registry()
    ids = [m["model_identity"] for m in reg["models"]]
    assert ids == [
        "CBE-0.7.0",
        "DERIVED_RESEARCH_CLASSIFIER_S40",
        "CBE-NG-0.2.0-RESEARCH-CANDIDATE",
    ]
    assert reg["model_switching_allowed"] is False
    assert reg["production_promotion_allowed"] is False
    assert all(m["live_prediction_active"] is False for m in reg["models"])
    assert all(m["activation_controls_present"] is False for m in reg["models"])
    assert reg["models"][0]["artifact_checksum"] == CANONICAL_CHECKSUM
    assert reg["models"][2]["artifact_checksum"] == CANDIDATE_ARTIFACT_SHA


# Group D — Historical metrics match artifacts
def test_group_d_historical_metrics_match_artifacts() -> None:
    hist = ResearchEvidenceApiService.get_historical_evidence()
    by_id = {m["model_id"]: m for m in hist["model_comparison"]}
    assert hist["historical_period"]["eligible_observations"] == 3306
    assert by_id["B0_UNCOND_MEAN"]["rmse"] == pytest.approx(21.8688, abs=1e-4)
    assert by_id["B1_TRAILING_24H"]["rmse"] == pytest.approx(22.6566, abs=1e-4)
    assert by_id["B2_CAUSAL_EWMA"]["rmse"] == pytest.approx(22.3054, abs=1e-4)
    assert by_id["B3_S40_BINARY_REGIME"]["rmse"] == pytest.approx(21.2591, abs=1e-4)
    assert by_id["B4_HAR_RV"]["rmse"] == pytest.approx(18.8894, abs=1e-4)
    assert by_id["CBE_NG_RIDGE"]["rmse"] == pytest.approx(18.5090, abs=1e-4)

    periods = {p["period_id"]: p for p in hist["chronological_performance"]["periods"]}
    assert periods["FOLD_1_2024"]["candidate_rmse"] == pytest.approx(24.9901, abs=1e-4)
    assert periods["FOLD_1_2024"]["ewma_rmse"] == pytest.approx(30.2388, abs=1e-4)
    assert periods["FOLD_2_2025"]["candidate_rmse"] == pytest.approx(21.4251, abs=1e-4)
    assert periods["FOLD_3_H1_2026"]["candidate_rmse"] == pytest.approx(21.8873, abs=1e-4)
    assert periods["FINAL_HISTORICAL_ASSESSMENT"]["candidate_rmse"] == pytest.approx(18.5090, abs=1e-4)


# Group E — HAR-RV superiority is not overstated
def test_group_e_har_rv_superiority_not_overstated() -> None:
    hist = ResearchEvidenceApiService.get_historical_evidence()
    har = hist["scientific_evidence_panel"]["har_rv_comparison"]
    assert har["classification"] == "HAR_RV_SUPERIORITY_NOT_ESTABLISHED"
    assert har["hac_95_ci"][0] < 0.0 < har["hac_95_ci"][1]
    assert har["candidate_mae"] == pytest.approx(12.7811, abs=1e-4)
    assert har["har_rv_mae"] == pytest.approx(12.7761, abs=1e-4)

    audit = ResearchEvidenceApiService.get_audit_findings()
    assert audit["finding_counts"]["P0"] == 0
    assert audit["finding_counts"]["P1"] == 0
    assert audit["finding_counts"]["P2"] == 2
    assert audit["finding_counts"]["P3"] == 1
    assert audit["finding_counts"]["blocking"] == 0
    assert [f["finding_id"] for f in audit["findings"]] == ["S48-F01", "S48-F02", "S48-F03"]


# Group F — Missing values remain unavailable (Sprint 44/44.1 truthfulness preserved)
def test_group_f_missing_values_remain_unavailable() -> None:
    status, payload = MarketIntelligenceApiService.handle_request("/api/v1/intelligence/probability-provenance", {})
    assert status == HTTPStatus.OK
    probs = payload["probabilities"]
    assert probs["directional_probability_up"]["value"] is None
    assert probs["directional_probability_up"]["is_live_prediction"] is False
    assert probs["directional_probability_up"]["provenance_type"] == "NOT_AVAILABLE"
    assert probs["expansion_probability_4h"]["value"] is None
    assert probs["expansion_probability_4h"]["is_live_prediction"] is False
    assert probs["expansion_probability_4h"]["provenance_type"] == "NOT_AVAILABLE"


# Group G — No protected data access
def test_group_g_no_protected_data_access() -> None:
    prosp = ResearchEvidenceApiService.get_prospective_status()
    assert prosp["protected_outcome_access"] == "STRICTLY_NONE"
    assert prosp["provisional_metrics_exposed"] is False
    assert prosp["research_a"]["provisional_rmse"] is None
    assert prosp["research_a"]["interim_success_rate"] is None
    assert prosp["research_b"]["provisional_rmse"] is None
    assert prosp["research_b"]["interim_success_rate"] is None
    assert prosp["research_a"]["calendar_progress"]["calendar_only"] is True
    assert prosp["research_b"]["calendar_progress"]["outcome_dependent"] is False


# Group H — No research protocol auto-approval
def test_group_h_no_protocol_auto_approval() -> None:
    prosp = ResearchEvidenceApiService.get_prospective_status()
    assert prosp["auto_approval_enabled"] is False
    assert prosp["research_a"]["current_status"] == "AWAITING_EXPLICIT_OPERATOR_APPROVAL"
    assert prosp["research_b"]["draft_status"] == "DRAFT_PENDING_OPERATOR_APPROVAL"


# Group I — No automatic prospective start (and past-start-date Turkish label check)
def test_group_i_no_automatic_prospective_start() -> None:
    before = ResearchEvidenceApiService.get_prospective_status(
        now_utc=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    )
    assert before["auto_start_enabled"] is False
    assert before["research_b"]["status_label_tr"] == "Taslak - Başlangıç onayı bekleniyor"

    after = ResearchEvidenceApiService.get_prospective_status(
        now_utc=datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc)
    )
    assert after["research_b"]["start_date_passed_without_approval"] is True
    assert after["research_b"]["status_label_tr"] == "Başlangıç tarihi yeniden belirlenmeli"


# Group J — Read-only API contracts
def test_group_j_read_only_api_contracts() -> None:
    for ep in (
        "/api/v1/research/model-registry",
        "/api/v1/research/historical-evidence",
        "/api/v1/research/audit-findings",
        "/api/v1/research/prospective-status",
    ):
        st_get, body_get = ResearchEvidenceApiService.handle_request(ep, method="GET")
        assert st_get == HTTPStatus.OK
        for req_key in (
            "source_sprint",
            "source_commit",
            "artifact_checksum",
            "evidence_classification",
            "model_identity",
            "availability_status",
        ):
            assert req_key in body_get

        st_post, _ = ResearchEvidenceApiService.handle_request(ep, method="POST")
        assert st_post == HTTPStatus.METHOD_NOT_ALLOWED

    st_404, _ = ResearchEvidenceApiService.handle_request("/api/v1/research/../../etc/passwd", method="GET")
    assert st_404 == HTTPStatus.NOT_FOUND


# Group K — Canonical freeze preservation
def test_group_k_canonical_freeze_preservation() -> None:
    audit = ResearchEvidenceApiService.get_audit_findings()
    cf = audit["canonical_freeze_verified"]
    assert cf["status"] == "FREEZE_VERIFIED"
    assert cf["hashes_verified"] == "29/29"
    assert cf["checksum"] == CANONICAL_CHECKSUM


# Group L — Runtime provenance truthfulness
def test_group_l_runtime_provenance_truthfulness() -> None:
    rb = ProductDashboardApiService.get_runtime_build()
    assert "actual_runtime_source_commit" in rb
    assert "static_artifact_source_commit" in rb
    assert "runtime_provenance_status" in rb
    assert rb["runtime_provenance_status"] in ("VERIFIED", "UNVERIFIED")
    assert rb["environment"] in ("UNCONFIGURED", "staging", "production", "development") or isinstance(rb["environment"], str)


# Group M — Existing V15 route preservation + 7-group V16 navigation
def test_group_m_existing_v15_routes_preserved() -> None:
    reg = get_module_registry()
    reg_ids = {m["id"] for m in reg}
    assert EXPECTED_V15_IDS.issubset(reg_ids)
    assert "model-research-center" in reg_ids
    assert "prospective-research" in reg_ids
    assert len(reg) == 25
    groups = {m["group"] for m in reg}
    assert groups == {
        "genel_bakis",
        "piyasa_verileri",
        "piyasa_davranislari",
        "model_arastirma",
        "bilimsel_dogrulama",
        "arastirma_takvimi",
        "sistem_guvenlik",
    }
    assert HASH_ALIASES["coverage"] == "quality"
    assert HASH_ALIASES["models"] == "model-research-center"
    assert HASH_ALIASES["prospective"] == "prospective-research"


# Group N — No live trading controls in V16 UI
def test_group_n_no_live_trading_controls() -> None:
    assert DASHBOARD_VERSION == "V16"
    html = render_product_dashboard_html()
    assert "module-model-research-center" in html
    assert "module-prospective-research" in html
    assert "Canlı tahmin başarısı" not in html
    assert "Yatırım kazancı" not in html
    assert "Fiyat tahmin doğruluğu" not in html


# Group O — No worker activation in code defaults
def test_group_o_no_worker_activation() -> None:
    from coin_behavior_engine.web.server import ACTIVE_WORKER
    assert ACTIVE_WORKER is None


# Group P — Correct Turkish rendering in V16 UI
def test_group_p_correct_turkish_rendering() -> None:
    html = render_product_dashboard_html()
    for term in (
        "Model Araştırma Merkezi",
        "Araştırma Takvimi",
        "Tarihsel Araştırma Kanıtı",
        "Bağımsız Model Denetimi",
        "Volatilite Tahmin Hatası",
        "RMSE Karşılaştırması",
        "Bilimsel Doğrulama",
        "Güven Aralığı",
        "Protokol Onayı Bekleniyor",
        "Doğrulanmış Canlı Tahmin Yok",
        "Küçük Örneklem",
        "İstatistiksel Üstünlük Kanıtlanmadı",
        "Veri Mevcut Değil",
        "A. GENEL BAKIŞ",
        "B. PİYASA VERİLERİ",
        "C. PİYASA DAVRANIŞLARI",
        "D. MODEL ARAŞTIRMA MERKEZİ",
        "E. BİLİMSEL DOĞRULAMA",
        "F. ARAŞTIRMA TAKVİMİ",
        "G. SİSTEM VE GÜVENLİK",
    ):
        assert term in html, f"Missing Turkish label in V16 HTML: {term}"
