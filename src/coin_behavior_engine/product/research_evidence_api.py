"""Read-Only Research Evidence Registry & API Service for Dashboard V16 (Sprint 49).

Strictly read-only, allowlisted, checksum-verified presentation layer over immutable
summary artifacts from Sprints 40-48. Zero raw market data, zero protected outcome
reads, zero model inference/training, zero filesystem path inputs from requests.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
from http import HTTPStatus
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EVIDENCE_DIR = Path(__file__).resolve().parent / "research_evidence"
MANIFEST_FILE = EVIDENCE_DIR / "evidence_manifest.json"

ALLOWLISTED_FILES = frozenset({
    "CBE_Sprint_45_Prospective_Protocol.json",
    "CBE_Sprint_45_Amendment_v1.json",
    "CBE_Sprint_47_Candidate_Selection.json",
    "CBE_Sprint_47_Final_Assessment.json",
    "CBE_Sprint_47_Model_Comparison.csv",
    "CBE_Sprint_48_Audit_Findings.json",
    "CBE_Sprint_48_Metric_Reproduction.json",
    "CBE_Sprint_48_Baseline_Fairness.json",
    "CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json",
})

CANONICAL_MODEL_ID = "CBE-0.7.0"
CANONICAL_CHECKSUM = "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9"
CANDIDATE_MODEL_ID = "CBE-NG-0.2.0-RESEARCH-CANDIDATE"
CANDIDATE_ARTIFACT_SHA = "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa"
FEATURE_SCHEMA_ID = "NG-FEAT-1.0.0"
FEATURE_SCHEMA_SHA = "074e942c10627c011fc48c28cc6e2dc2df349f8f17ee4671bbe3f65fb1b51073"

_CACHE: Optional[Dict[str, Any]] = None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_verified_evidence_bundle() -> Dict[str, Any]:
    """Load and SHA-256 verify all allowlisted summary artifacts once (cached immutable)."""
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    if not MANIFEST_FILE.exists():
        raise RuntimeError("Evidence registry manifest missing.")

    manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
    imported = manifest.get("imported_artifacts", {})

    loaded_json: Dict[str, Any] = {}
    loaded_csv: Dict[str, List[Dict[str, str]]] = {}
    verified_checksums: Dict[str, Dict[str, Any]] = {}

    for fname in sorted(ALLOWLISTED_FILES):
        fpath = EVIDENCE_DIR / fname
        if not fpath.exists():
            raise RuntimeError(f"Allowlisted evidence artifact missing: {fname}")
        raw = fpath.read_bytes()
        actual_sha = _sha256_bytes(raw)
        meta = imported.get(fname)
        if not meta or meta.get("sha256") != actual_sha:
            raise RuntimeError(
                f"Evidence checksum mismatch for {fname}: expected={meta.get('sha256') if meta else None}, actual={actual_sha}"
            )
        verified_checksums[fname] = {
            "source_sprint": meta["source_sprint"],
            "source_commit": meta["source_commit"],
            "sha256": actual_sha,
            "size_bytes": len(raw),
            "verified": True,
        }
        if fname.endswith(".json"):
            loaded_json[fname] = json.loads(raw.decode("utf-8"))
        elif fname.endswith(".csv"):
            lines = raw.decode("utf-8").splitlines()
            loaded_csv[fname] = list(csv.DictReader(lines))

    _CACHE = {
        "registry_version": manifest.get("registry_version", "CBE_V16_EVIDENCE_REGISTRY_1.0"),
        "manifest_sha256": _sha256_bytes(MANIFEST_FILE.read_bytes()),
        "verified_checksums": verified_checksums,
        "json": loaded_json,
        "csv": loaded_csv,
    }
    return _CACHE


def _parse_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _calendar_progress_only(start_utc: str, end_utc: str, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Compute strictly calendar-based elapsed time (zero protected data/outcome reads)."""
    now = now_utc or datetime.now(timezone.utc)
    start_dt = _parse_utc(start_utc)
    end_dt = _parse_utc(end_utc)
    total_sec = max((end_dt - start_dt).total_seconds(), 1.0)
    elapsed_sec = max(0.0, min((now - start_dt).total_seconds(), total_sec))
    pct = round((elapsed_sec / total_sec) * 100.0, 2)
    return {
        "as_of_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "start_utc": start_utc,
        "end_utc": end_utc,
        "calendar_days_total": round(total_sec / 86400.0, 1),
        "calendar_days_elapsed": round(elapsed_sec / 86400.0, 1),
        "calendar_progress_pct": pct,
        "calendar_only": True,
        "outcome_dependent": False,
    }


class ResearchEvidenceApiService:
    """Read-only API service for Dashboard V16 Research Intelligence Center."""

    @classmethod
    def get_registry_manifest(cls) -> Dict[str, Any]:
        bundle = load_verified_evidence_bundle()
        return {
            "status": "success",
            "registry_version": bundle["registry_version"],
            "manifest_sha256": bundle["manifest_sha256"],
            "artifact_count": len(bundle["verified_checksums"]),
            "artifacts": bundle["verified_checksums"],
            "availability_status": "AVAILABLE_READ_ONLY",
        }

    @classmethod
    def get_model_registry(cls) -> Dict[str, Any]:
        bundle = load_verified_evidence_bundle()
        s48_find = bundle["json"]["CBE_Sprint_48_Audit_Findings.json"]
        s47_sel = bundle["json"]["CBE_Sprint_47_Candidate_Selection.json"]
        s45_amend = bundle["json"]["CBE_Sprint_45_Amendment_v1.json"]
        s48_draft = bundle["json"]["CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json"]
        ck = bundle["verified_checksums"]

        models = [
            {
                "slot": "MODEL_A",
                "model_identity": CANONICAL_MODEL_ID,
                "display_name_tr": "CBE-0.7.0 — Kanonik Dondurulmuş Model",
                "role": "CANONICAL_FROZEN_MODEL",
                "policy": "STRICTLY_FROZEN",
                "model_provenance": "CANONICAL_LOCKBOX_29_OF_29_VERIFIED",
                "artifact_checksum": CANONICAL_CHECKSUM,
                "evidence_classification": "FROZEN_CANONICAL_REFERENCE",
                "scientific_validation_status": "CANONICAL_PARITY_NOT_ESTABLISHED_NO_LIVE_PREDICTION",
                "deployment_eligibility": "READ_ONLY_FROZEN_NO_LIVE_INFERENCE",
                "live_prediction_active": False,
                "activation_controls_present": False,
                "limitations_tr": [
                    "Tek satırlı rejim çıkarımında atıl (dormant) yüzdelik çökme kusuru (Sprint 42/43).",
                    "Kilitli lockbox paketinde eğitilmiş volatilite/risk alt model ağırlıkları boş (trail fallback).",
                    "Doğrulanmış canlı tahmin üretmiyor (START_WORKER=false).",
                ],
                "source_sprint": "sprint42_sprint43",
                "source_commit": "50a154a7c84b133ed80aa046ed61b8e2992d0c8f",
            },
            {
                "slot": "MODEL_B",
                "model_identity": "DERIVED_RESEARCH_CLASSIFIER_S40",
                "display_name_tr": "Sprint 40 Türetilmiş Rejim Araştırma Sınıflandırıcısı",
                "role": "HISTORICAL_REGIME_RESEARCH_MODEL",
                "policy": "OFFLINE_RESEARCH_ONLY_SEPARATE_FROM_CANONICAL",
                "model_provenance": "DERIVED_CAUSAL_REGIME_CLASSIFIER_S40",
                "artifact_checksum": ck["CBE_Sprint_45_Prospective_Protocol.json"]["sha256"],
                "evidence_classification": "HISTORICAL_TEMPORAL_AND_CROSS_ASSET_RESEARCH",
                "scientific_validation_status": "PROSPECTIVE_PROTOCOL_AWAITING_OPERATOR_LOCK",
                "deployment_eligibility": "NOT_ELIGIBLE_RESEARCH_ONLY",
                "live_prediction_active": False,
                "activation_controls_present": False,
                "evidence_summary_tr": {
                    "sprint40_btc": "BTCUSDT 4s (+%27.02, Holm p=0.0220) ve 12s (+%28.83, Holm p=0.0270) volatilite ilişkisi çoğaltıldı; 24s ve 72s çoğaltılamadı.",
                    "sprint41_cross_asset": "ETH, SOL, BNB ortak takvim holdout testinde yalnızca BNB eşleştirilmiş tahmin üstünlüğü 9-test Holm düzeltmesini geçti.",
                    "sprint45_protocol_status": s45_amend.get("formal_lock_status", "AMENDMENT_PREPARED_PENDING_OPERATOR_APPROVAL"),
                },
                "limitations_tr": [
                    "Kanonik CBE-0.7.0 modeli ile eşdeğer değildir.",
                    "Yönlü fiyat tahmini veya alım-satım kârlılığı kanıtlanmamıştır.",
                    "Sprint 45 prospektif protokol değişikliği henüz operatör onayı beklemektedir.",
                ],
                "source_sprint": "sprint40_sprint41_sprint45",
                "source_commit": ck["CBE_Sprint_45_Prospective_Protocol.json"]["source_commit"],
            },
            {
                "slot": "MODEL_C",
                "model_identity": CANDIDATE_MODEL_ID,
                "display_name_tr": "CBE-NG-0.2.0 — Denetlenmiş Yeni Nesil Araştırma Adayı",
                "role": "AUDITED_HISTORICAL_RESEARCH_CANDIDATE",
                "policy": "OFFLINE_AUDITED_CANDIDATE_NOT_PRODUCTION_APPROVED",
                "model_provenance": "SPRINT47_LOCKED_FIT_SPRINT48_INDEPENDENTLY_AUDITED",
                "artifact_checksum": CANDIDATE_ARTIFACT_SHA,
                "estimator": "RIDGE_STANDARDIZED",
                "ridge_alpha": s47_sel["selected_candidate"]["params"]["ridge_alpha"],
                "feature_count": 7,
                "feature_schema": FEATURE_SCHEMA_ID,
                "feature_schema_checksum": FEATURE_SCHEMA_SHA,
                "target": "4h forward realized volatility (annualized %)",
                "evidence_classification": "AUDITED_HISTORICAL_RESEARCH_CANDIDATE",
                "scientific_validation_status": s48_find["candidate_audit_decision"],
                "deployment_eligibility": "NOT_ELIGIBLE_PROSPECTIVE_VALIDATION_REQUIRED",
                "live_prediction_active": False,
                "activation_controls_present": False,
                "prospective_draft_status": s48_draft["status"],
                "limitations_tr": [
                    "Tarihsel geliştirme kanıtıdır; bağımsız prospektif doğrulama yerine geçmez.",
                    "HAR-RV kıyaslamasında istatistiksel üstünlük kanıtlanmadı (S48-F02, HAC %95 GA [-0.4389, +28.8939]).",
                    "Kalibrasyon dağılım daralması ve +1.9795 puanlık ortalama işaretli hata gözlendi (S48-F01).",
                ],
                "source_sprint": "sprint47_sprint48",
                "source_commit": ck["CBE_Sprint_48_Audit_Findings.json"]["source_commit"],
            },
        ]

        return {
            "status": "success",
            "source_sprint": "sprint48",
            "source_commit": ck["CBE_Sprint_48_Audit_Findings.json"]["source_commit"],
            "artifact_checksum": ck["CBE_Sprint_48_Audit_Findings.json"]["sha256"],
            "evidence_classification": "READ_ONLY_MODEL_REGISTRY",
            "model_identity": "ALL_REGISTERED_MODELS_SEPARATED",
            "historical_period": "2022-01-01T00:00:00Z to 2026-11-15T22:00:00Z",
            "availability_status": "AVAILABLE_READ_ONLY",
            "live_trading_policy": "PERMANENTLY_PROHIBITED",
            "model_switching_allowed": False,
            "production_promotion_allowed": False,
            "models": models,
        }

    @classmethod
    def get_historical_evidence(cls) -> Dict[str, Any]:
        bundle = load_verified_evidence_bundle()
        s47_final = bundle["json"]["CBE_Sprint_47_Final_Assessment.json"]
        s48_repro = bundle["json"]["CBE_Sprint_48_Metric_Reproduction.json"]
        s48_fair = bundle["json"]["CBE_Sprint_48_Baseline_Fairness.json"]
        s47_csv = bundle["csv"]["CBE_Sprint_47_Model_Comparison.csv"]
        ck = bundle["verified_checksums"]

        # Extract chronological folds directly from imported Sprint 47 CSV
        csv_by_id = {row["model_id"]: row for row in s47_csv}
        cand_row = csv_by_id["M1_RIDGE_A100"]
        ewma_row = csv_by_id["B2_CAUSAL_EWMA"]
        final_models = s47_final["models"]

        chronological_periods = [
            {
                "period_id": "FOLD_1_2024",
                "label": "2024 (Geliştirme Katmanı 1)",
                "period_type": "DEVELOPMENT_FOLD",
                "candidate_rmse": float(cand_row["fold_1_rmse"]),
                "ewma_rmse": float(ewma_row["fold_1_rmse"]),
            },
            {
                "period_id": "FOLD_2_2025",
                "label": "2025 (Geliştirme Katmanı 2)",
                "period_type": "DEVELOPMENT_FOLD",
                "candidate_rmse": float(cand_row["fold_2_rmse"]),
                "ewma_rmse": float(ewma_row["fold_2_rmse"]),
            },
            {
                "period_id": "FOLD_3_H1_2026",
                "label": "2026 İlk Yarı (Geliştirme Katmanı 3)",
                "period_type": "DEVELOPMENT_FOLD",
                "candidate_rmse": float(cand_row["fold_3_rmse"]),
                "ewma_rmse": float(ewma_row["fold_3_rmse"]),
            },
            {
                "period_id": "FINAL_HISTORICAL_ASSESSMENT",
                "label": "Kilitli Tarihsel Değerlendirme (Tem–Kas 2026)",
                "period_type": "LOCKED_HISTORICAL_ASSESSMENT",
                "candidate_rmse": float(final_models["LOCKED_CANDIDATE_M1_RIDGE_A100"]["rmse"]),
                "ewma_rmse": float(final_models["B2_CAUSAL_EWMA"]["rmse"]),
            },
        ]

        model_comparison = [
            {
                "model_id": "B0_UNCOND_MEAN",
                "label": "B0 Koşulsuz Ortalama",
                "rmse": final_models["B0_UNCOND_MEAN"]["rmse"],
                "mae": final_models["B0_UNCOND_MEAN"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["B0_UNCOND_MEAN"]["relative_rmse_improvement_vs_ewma_pct"],
            },
            {
                "model_id": "B1_TRAILING_24H",
                "label": "B1 Son 24s Gerçekleşen Volatilite",
                "rmse": final_models["B1_TRAILING_24H"]["rmse"],
                "mae": final_models["B1_TRAILING_24H"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["B1_TRAILING_24H"]["relative_rmse_improvement_vs_ewma_pct"],
            },
            {
                "model_id": "B2_CAUSAL_EWMA",
                "label": "B2 Nedensel EWMA (λ=0.94)",
                "rmse": final_models["B2_CAUSAL_EWMA"]["rmse"],
                "mae": final_models["B2_CAUSAL_EWMA"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["B2_CAUSAL_EWMA"]["relative_rmse_improvement_vs_ewma_pct"],
            },
            {
                "model_id": "B3_S40_BINARY_REGIME",
                "label": "B3 S40 İkili Rejim Koşullu",
                "rmse": final_models["B3_S40_BINARY_REGIME"]["rmse"],
                "mae": final_models["B3_S40_BINARY_REGIME"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["B3_S40_BINARY_REGIME"]["relative_rmse_improvement_vs_ewma_pct"],
            },
            {
                "model_id": "B4_HAR_RV",
                "label": "B4 Nedensel HAR-RV (24s/168s/720s)",
                "rmse": final_models["B4_HAR_RV"]["rmse"],
                "mae": final_models["B4_HAR_RV"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["B4_HAR_RV"]["relative_rmse_improvement_vs_ewma_pct"],
            },
            {
                "model_id": "CBE_NG_RIDGE",
                "label": "CBE-NG-0.2.0 Ridge (α=100)",
                "rmse": final_models["LOCKED_CANDIDATE_M1_RIDGE_A100"]["rmse"],
                "mae": final_models["LOCKED_CANDIDATE_M1_RIDGE_A100"]["mae"],
                "relative_rmse_improvement_vs_ewma_pct": final_models["LOCKED_CANDIDATE_M1_RIDGE_A100"]["relative_rmse_improvement_vs_ewma_pct"],
            },
        ]

        ewma_unc = s48_repro["reproduced_uncertainty_vs_ewma"]
        har_comp = s48_fair["har_rv_fairness"]["post_hoc_exploratory_paired_comparison_vs_candidate"]

        return {
            "status": "success",
            "source_sprint": "sprint47_sprint48",
            "source_commit": ck["CBE_Sprint_48_Metric_Reproduction.json"]["source_commit"],
            "artifact_checksum": ck["CBE_Sprint_48_Metric_Reproduction.json"]["sha256"],
            "evidence_classification": "HISTORICAL_RESEARCH_EVIDENCE_EXPLORATORY",
            "model_identity": CANDIDATE_MODEL_ID,
            "historical_period": {
                "start_utc": s47_final["eval_interval_utc"][0],
                "end_utc_exclusive": s47_final["eval_interval_utc"][1],
                "eligible_observations": s47_final["eval_eligible_samples"],
            },
            "availability_status": "AVAILABLE_READ_ONLY",
            "display_label_tr": "Tarihsel araştırma sonuçları",
            "model_comparison": model_comparison,
            "chronological_performance": {
                "periods": chronological_periods,
                "independence_warning_tr": (
                    "Bu dört dönem dört bağımsız prospektif test değildir: ilk üçü tarihsel geliştirme katmanı, "
                    "dördüncüsü kilitli tarihsel değerlendirmedir. Bağımsız prospektif doğrulama henüz gerçekleştirilmemiştir."
                ),
            },
            "scientific_evidence_panel": {
                "ewma_comparison": {
                    "relative_rmse_reduction_pct": s48_repro["reproduced_final_metrics"]["candidate"]["relative_rmse_improvement_vs_ewma_pct"],
                    "paired_squared_error_diff": ewma_unc["hac"]["mean_paired_loss_diff"],
                    "hac_95_ci": ewma_unc["hac"]["hac_95_ci"],
                    "block_bootstrap_95_ci": ewma_unc["bootstrap"]["ci_95"],
                    "effective_sample_size_n_eff": ewma_unc["hac"]["effective_sample_size_n_eff"],
                    "classification": "HISTORICAL_INCREMENTAL_VALUE_SUPPORTED",
                    "classification_tr": "Tarihsel Artımlı Değer Desteklendi (EWMA Karşısında)",
                },
                "har_rv_comparison": {
                    "relative_rmse_reduction_pct": s48_repro["reproduced_final_metrics"]["candidate_vs_har_rv_rel_rmse_imp_pct"],
                    "paired_squared_error_diff": har_comp["hac"]["mean_paired_loss_diff"],
                    "hac_95_ci": har_comp["hac"]["hac_95_ci"],
                    "block_bootstrap_95_ci": har_comp["bootstrap"]["ci_95"],
                    "effective_sample_size_n_eff": har_comp["hac"]["effective_sample_size_n_eff"],
                    "candidate_mae": s48_repro["reproduced_final_metrics"]["candidate"]["mae"],
                    "har_rv_mae": s48_repro["reproduced_final_metrics"]["har_rv"]["mae"],
                    "classification": "HAR_RV_SUPERIORITY_NOT_ESTABLISHED",
                    "classification_tr": "İstatistiksel Üstünlük Kanıtlanmadı (HAR-RV Karşısında)",
                },
            },
            "regime_robustness": s47_final["regime_robustness"],
            "historical_research_lineage": {
                "sprint37_38_hypotheses": {
                    "total": 30,
                    "supported": 4,
                    "not_supported": 25,
                    "inconclusive": 1,
                    "model_identity": "DERIVED_RESEARCH_CLASSIFIER_S37",
                    "note_tr": "Yalnızca kısa ufuk volatilite ilişkileri desteklendi; yönlü fiyat tahmini desteklenmedi.",
                },
                "sprint40_temporal_replication": {
                    "model_identity": "DERIVED_RESEARCH_CLASSIFIER_S40",
                    "replicated": ["H_HIGH_VOLATILITY_4h (+27.02%, Holm p=0.0220)", "H_HIGH_VOLATILITY_12h (+28.83%, Holm p=0.0270)"],
                    "not_replicated": ["H_HIGH_VOLATILITY_24h", "H_HIGH_VOLATILITY_72h"],
                },
                "sprint41_cross_asset": {
                    "model_identity": "DERIVED_RESEARCH_CLASSIFIER_S40",
                    "summary_tr": "ETH, SOL, BNB ortak takvim holdout testinde 2/6 ilişki hipotezi (BNB 4s & 12s) ve yalnızca BNB 4s tahmin üstünlüğü Holm düzeltmesini geçti.",
                },
                "sprint42_43_canonical_forensics": {
                    "model_identity": CANONICAL_MODEL_ID,
                    "summary_tr": "Kanonik parite kurulmadı; tek-satır çökme ve boş lockbox alt modelleri üretimde atıl (dormant) bulundu.",
                },
            },
        }

    @classmethod
    def get_audit_findings(cls) -> Dict[str, Any]:
        bundle = load_verified_evidence_bundle()
        s48_find = bundle["json"]["CBE_Sprint_48_Audit_Findings.json"]
        s48_repro = bundle["json"]["CBE_Sprint_48_Metric_Reproduction.json"]
        ck = bundle["verified_checksums"]

        return {
            "status": "success",
            "source_sprint": "sprint48",
            "source_commit": ck["CBE_Sprint_48_Audit_Findings.json"]["source_commit"],
            "artifact_checksum": ck["CBE_Sprint_48_Audit_Findings.json"]["sha256"],
            "evidence_classification": "INDEPENDENT_MODEL_AUDIT_EVIDENCE",
            "model_identity": s48_find["candidate_model_identity"],
            "historical_period": "2026-07-01T00:00:00Z to 2026-11-15T22:00:00Z",
            "availability_status": "AVAILABLE_READ_ONLY",
            "candidate_artifact_checksum": s48_find["candidate_artifact_checksum"],
            "candidate_audit_decision": s48_find["candidate_audit_decision"],
            "finding_counts": s48_find["finding_counts"],
            "findings": s48_find["findings"],
            "calibration_and_bias": s48_repro["calibration_and_bias_audit"],
            "raw_negative_predictions": s48_repro["reproduced_final_metrics"]["raw_negative_predictions"],
            "dispersion_explanation_tr": (
                "L2 düzenlileştirilmiş (Ridge) doğrusal modeller aşırı uç değerleri ortalamaya çektiği için tahmin standart sapması "
                "(8.9123) gerçekleşen standart sapmadan (19.8529) dar kalır. Bu durum tek başına model başarısızlığı kanıtı değildir; "
                "prospektif dönemde tarihsel yeniden kalibrasyon yapılmadan izlenmelidir."
            ),
            "stress_and_failure_checks": s48_find["stress_and_failure_checks"],
            "canonical_freeze_verified": s48_find["canonical_freeze_verified"],
        }

    @classmethod
    def get_prospective_status(cls, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        bundle = load_verified_evidence_bundle()
        s45_amend = bundle["json"]["CBE_Sprint_45_Amendment_v1.json"]
        s48_draft = bundle["json"]["CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json"]
        ck = bundle["verified_checksums"]

        now = now_utc or datetime.now(timezone.utc)
        res_a_cal = _calendar_progress_only("2026-12-14T20:00:00Z", "2027-06-12T20:00:00Z", now_utc=now)

        res_b_start = s48_draft["evaluation_window_and_sampling"]["window_start_utc"]
        res_b_end = s48_draft["evaluation_window_and_sampling"]["window_end_utc_exclusive"]
        res_b_approved = s48_draft["status"] not in ("DRAFT_PENDING_OPERATOR_APPROVAL", "AWAITING_EXPLICIT_OPERATOR_APPROVAL")
        res_b_start_passed = now >= _parse_utc(res_b_start)

        if res_b_approved:
            res_b_label_tr = "Onaylı — Takvim İlerlemesi İzleniyor"
        elif res_b_start_passed:
            res_b_label_tr = "Başlangıç tarihi yeniden belirlenmeli"
        else:
            res_b_label_tr = "Taslak - Başlangıç onayı bekleniyor"

        res_b_cal = _calendar_progress_only(res_b_start, res_b_end, now_utc=now)

        return {
            "status": "success",
            "source_sprint": "sprint45_sprint47_sprint48",
            "source_commit": ck["CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json"]["source_commit"],
            "artifact_checksum": ck["CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json"]["sha256"],
            "evidence_classification": "PROSPECTIVE_GOVERNANCE_CALENDAR_ONLY",
            "model_identity": "DUAL_PROSPECTIVE_PROTOCOLS_ISOLATED",
            "historical_period": None,
            "availability_status": "AVAILABLE_READ_ONLY",
            "protected_outcome_access": "STRICTLY_NONE",
            "provisional_metrics_exposed": False,
            "auto_approval_enabled": False,
            "auto_start_enabled": False,
            "calendar_overlap_disclosure_tr": (
                "Araştırma A (2026-12-14 – 2027-06-12) ile Araştırma B (2027-01-01 – 2027-07-01) takvim zamanında örtüşmektedir. "
                "Her iki protokol çalıştırılırsa ortak BTCUSDT piyasa şoklarını paylaşacakları için birbirinden bağımsız zamansal doğrulamalar olarak raporlanamaz."
            ),
            "research_a": {
                "research_id": "SPRINT45_S40_REGIME_VALIDATION",
                "model_identity": "DERIVED_RESEARCH_CLASSIFIER_S40",
                "protected_start_utc": "2026-12-14T20:00:00Z",
                "look_1_utc": "2027-03-14T20:00:00Z",
                "look_2_utc": "2027-06-12T20:00:00Z",
                "original_protocol_checksum": s45_amend["original_protocol_sha256"],
                "amendment_checksum": ck["CBE_Sprint_45_Amendment_v1.json"]["sha256"],
                "proposed_amendment_policy": s45_amend["operative_sequential_policy"]["policy_name"],
                "look_1_alpha": s45_amend["operative_sequential_policy"]["look_1_90d_alpha_one_sided"],
                "look_2_alpha": s45_amend["operative_sequential_policy"]["look_2_180d_alpha_one_sided"],
                "current_status": "AWAITING_EXPLICIT_OPERATOR_APPROVAL",
                "status_label_tr": "Protokol Onayı Bekleniyor",
                "calendar_progress": res_a_cal,
                "provisional_rmse": None,
                "interim_success_rate": None,
            },
            "research_b": {
                "research_id": "CBE_NG_020_PROSPECTIVE_VALIDATION",
                "model_identity": CANDIDATE_MODEL_ID,
                "proposed_start_utc": res_b_start,
                "proposed_end_utc": res_b_end,
                "planned_duration_days": 181,
                "planned_raw_hourly_bars": s48_draft["evaluation_window_and_sampling"]["total_calendar_hours"],
                "raw_bars_note_tr": "Planlanan 4.344 ham saatlik mum, uygun tahmin başlangıç sayısına (sınır sansürleme sonrası) eşit değildir.",
                "interim_looks": s48_draft["evaluation_window_and_sampling"]["interim_looks"],
                "benchmarks": ["CAUSAL_EWMA_LAMBDA_0_94", "CAUSAL_HAR_RV_24_168_720"],
                "draft_protocol_checksum": ck["CBE_Sprint_48_Candidate_Prospective_Protocol_Draft.json"]["sha256"],
                "draft_status": s48_draft["status"],
                "status_label_tr": res_b_label_tr,
                "start_date_passed_without_approval": bool(res_b_start_passed and not res_b_approved),
                "calendar_progress": res_b_cal,
                "provisional_rmse": None,
                "interim_success_rate": None,
            },
        }

    @classmethod
    def handle_request(cls, path: str, method: str = "GET") -> Tuple[int, Dict[str, Any]]:
        """Dispatch strictly read-only GET requests for /api/v1/research/*."""
        if method.upper() != "GET":
            return HTTPStatus.METHOD_NOT_ALLOWED, {
                "status": "error",
                "error_code": "READ_ONLY_RESEARCH_ENDPOINT",
                "message": "Research evidence endpoints are strictly read-only (GET only).",
            }

        clean = path.rstrip("/")
        if clean == "/api/v1/research/model-registry":
            return HTTPStatus.OK, cls.get_model_registry()
        if clean == "/api/v1/research/historical-evidence":
            return HTTPStatus.OK, cls.get_historical_evidence()
        if clean == "/api/v1/research/audit-findings":
            return HTTPStatus.OK, cls.get_audit_findings()
        if clean == "/api/v1/research/prospective-status":
            return HTTPStatus.OK, cls.get_prospective_status()
        if clean == "/api/v1/research/evidence-manifest":
            return HTTPStatus.OK, cls.get_registry_manifest()

        return HTTPStatus.NOT_FOUND, {
            "status": "error",
            "error_code": "RESEARCH_ENDPOINT_NOT_FOUND",
            "message": "Unknown read-only research endpoint.",
        }
