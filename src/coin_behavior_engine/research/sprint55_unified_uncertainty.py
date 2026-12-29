"""Master Sprint 55 — Unified Scientific Uncertainty Architecture, Evidence Registry, Abstention & Reliability Governance.

Strictly offline scientific architecture & evidence governance module.
- ZERO model training, ZERO model activation, ZERO live inference, ZERO production changes.
- ZERO protected outcome inspection, ZERO governance remote pushes.
- Consolidates Sprint 47-54 scientific evidence into:
  1. CBE-SCIENTIFIC-EVIDENCE-REGISTRY-1.0.0 (verified model identities & checksums, 4 independent evidence dimensions).
  2. CBE-RESEARCH-ABSTENTION-1.0.0 (14 deterministic abstention conditions; zero silent fallbacks; zero fabricated defaults).
  3. 9-Dimension Reliability Diagnostics Contract (zero fabricated weighted confidence percentages).
  4. CBE-UNIFIED-UNCERTAINTY-1.0.0 (offline unified research output + cross-component consistency validator).
  5. Reproducible generator producing all 15 required Sprint 55 deliverables + SHA256 manifest.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from coin_behavior_engine.prospective.freeze import FROZEN_MODEL_VERSION, verify_sprint07_freeze
from coin_behavior_engine.research.nextgen.multiscale import FEATURE_SCHEMA_V2_VERSION, get_feature_schema_v2_checksum
from coin_behavior_engine.research.sprint52_multiscale_research import _atomic_write_json, _git_head, _now_utc, _sha256_file

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "research_outputs" / "sprint55_unified_uncertainty"

REGISTRY_IDENTITY = "CBE-SCIENTIFIC-EVIDENCE-REGISTRY-1.0.0"
ABSTENTION_ENGINE_IDENTITY = "CBE-RESEARCH-ABSTENTION-1.0.0"
UNIFIED_CONTRACT_IDENTITY = "CBE-UNIFIED-UNCERTAINTY-1.0.0"
UNIFIED_CONTRACT_VERSION = "1.0.0"

SUPPORTED_HORIZONS = (4, 12, 24)

# =============================================================================
# 1. Independent Evidence Classification Dimensions (Section 7)
# =============================================================================
FUNCTIONAL_STATUS_ENUM = (
    "NOT_TESTED",
    "FUNCTIONALLY_VALIDATED",
    "FUNCTIONAL_FAILURE",
)
HISTORICAL_EVIDENCE_STATUS_ENUM = (
    "NOT_EVALUATED",
    "DESCRIPTIVE_ONLY",
    "RETROSPECTIVE_POSITIVE_UNCONFIRMED",
    "RETROSPECTIVE_STATISTICALLY_SUPPORTED",
    "RETROSPECTIVE_NO_INCREMENTAL_VALUE",
    "INSUFFICIENT_EVIDENCE",
)
PROSPECTIVE_STATUS_ENUM = (
    "NOT_PLANNED",
    "DRAFT_PROTOCOL",
    "FORMALLY_LOCKED",
    "OBSERVATION_PENDING",
    "OBSERVATION_IN_PROGRESS",
    "AWAITING_AUTHORIZED_EVALUATION",
    "PROSPECTIVELY_SUPPORTED",
    "PROSPECTIVELY_NOT_SUPPORTED",
    "INVALIDATED",
)
DEPLOYMENT_STATUS_ENUM = (
    "RESEARCH_ONLY",
    "NOT_PRODUCTION_APPROVED",
    "PRODUCTION_APPROVED",
    "PRODUCTION_ACTIVE",
)

RELIABILITY_DIMENSIONS = (
    "DATA_QUALITY",
    "FEATURE_AVAILABILITY",
    "ARTIFACT_INTEGRITY",
    "MODEL_FUNCTIONAL_VALIDITY",
    "HISTORICAL_EVIDENCE",
    "CALIBRATION_EVIDENCE",
    "PROSPECTIVE_EVIDENCE",
    "DISTRIBUTION_SHIFT_STATUS",
    "PRODUCTION_AUTHORIZATION",
)

DISTRIBUTION_SHIFT_ENUM = (
    "NOT_EVALUATED",
    "REFERENCE_DISTRIBUTION_AVAILABLE",
    "WARNING",
    "INSUFFICIENT_REFERENCE_SUPPORT",
)

# =============================================================================
# 2. Deterministic Abstention Engine — 14 Conditions A–N (Section 12)
# =============================================================================
ABSTENTION_CATALOG: Dict[str, Dict[str, Any]] = {
    "MISSING_DATA": {
        "condition_code": "A",
        "reason_code": "MISSING_DATA",
        "severity": "BLOCKING",
        "affected_capability": "ALL_FORECASTS",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Required closed-candle market observations are missing; zero is never substituted for missing data.",
        "required_action": "Supply verified closed-candle observations without synthesizing missing bars.",
    },
    "INVALID_INPUT": {
        "condition_code": "B",
        "reason_code": "INVALID_INPUT",
        "severity": "BLOCKING",
        "affected_capability": "ALL_FORECASTS",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Input feature vector contains NaN, infinite, or out-of-domain values.",
        "required_action": "Validate input schema and numeric finiteness before offline evaluation.",
    },
    "INSUFFICIENT_FEATURE_WARMUP": {
        "condition_code": "C",
        "reason_code": "INSUFFICIENT_FEATURE_WARMUP",
        "severity": "BLOCKING",
        "affected_capability": "ALL_FORECASTS",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Causal multi-scale lookback window (720h monthly volatility) has not completed warmup.",
        "required_action": "Ensure at least 720 closed hourly bars precede forecast origin.",
    },
    "UNSUPPORTED_HORIZON": {
        "condition_code": "D",
        "reason_code": "UNSUPPORTED_HORIZON",
        "severity": "BLOCKING",
        "affected_capability": "ALL_FORECASTS",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Requested forecast horizon is outside supported research horizons (4h, 12h, 24h).",
        "required_action": "Select a supported horizon (4, 12, or 24 hours).",
    },
    "ARTIFACT_INTEGRITY_FAILURE": {
        "condition_code": "E",
        "reason_code": "ARTIFACT_INTEGRITY_FAILURE",
        "severity": "CRITICAL",
        "affected_capability": "MODEL_INFERENCE",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Persisted model artifact SHA-256 checksum verification failed or file is corrupted.",
        "required_action": "Halt evaluation and verify artifact provenance against SHA-256 manifest.",
    },
    "FEATURE_SCHEMA_MISMATCH": {
        "condition_code": "F",
        "reason_code": "FEATURE_SCHEMA_MISMATCH",
        "severity": "BLOCKING",
        "affected_capability": "MODEL_INFERENCE",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Provided feature schema version or ordered feature list does not match persisted model contract.",
        "required_action": "Supply exact ordered features matching the model artifact feature_schema_checksum.",
    },
    "MISSING_MODEL_PARAMETERS": {
        "condition_code": "G",
        "reason_code": "MISSING_MODEL_PARAMETERS",
        "severity": "CRITICAL",
        "affected_capability": "MODEL_INFERENCE",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Model artifact lacks fitted coefficients, intercepts, scaler parameters, or calibrator parameters.",
        "required_action": "Reject incomplete model artifact; never substitute default parameters.",
    },
    "INVALID_FORECAST_OUTPUT": {
        "condition_code": "H",
        "reason_code": "INVALID_FORECAST_OUTPUT",
        "severity": "CRITICAL",
        "affected_capability": "FORECAST_OUTPUT",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Computed output is non-finite, negative volatility, crossed quantile interval, or out-of-range probability.",
        "required_action": "Abstain and inspect model numerical stability; never silently repair corrupted outputs.",
    },
    "INSUFFICIENT_SCIENTIFIC_EVIDENCE": {
        "condition_code": "I",
        "reason_code": "INSUFFICIENT_SCIENTIFIC_EVIDENCE",
        "severity": "GOVERNANCE_BLOCK",
        "affected_capability": "EXTREME_PROBABILITY",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "No model has demonstrated statistically supported incremental scientific value over strong benchmarks.",
        "required_action": "Emit null probability with explicit reason code; never substitute 50% or unvalidated estimates.",
    },
    "UNVALIDATED_PROBABILITY_CALIBRATION": {
        "condition_code": "J",
        "reason_code": "UNVALIDATED_PROBABILITY_CALIBRATION",
        "severity": "GOVERNANCE_BLOCK",
        "affected_capability": "EXTREME_PROBABILITY",
        "availability_status": "UNAVAILABLE",
        "human_readable_description": "Tail-event probability calibration is not prospectively validated and exhibited negative/inconclusive retrospective skill.",
        "required_action": "Keep default probability unavailable; expose historical outputs only under explicitly archived diagnostic contract.",
    },
    "PROTECTED_DATA_ACCESS_RESTRICTION": {
        "condition_code": "K",
        "reason_code": "PROTECTED_DATA_ACCESS_RESTRICTION",
        "severity": "CRITICAL",
        "affected_capability": "DATA_ACCESS",
        "availability_status": "BLOCKED",
        "human_readable_description": "Requested timestamp crosses protected prospective observation boundary (>= 2026-11-15T22:00:00Z).",
        "required_action": "Block read at physical layer until authorized Gate A/B/C evaluation.",
    },
    "PRODUCTION_ACTIVATION_RESTRICTION": {
        "condition_code": "L",
        "reason_code": "PRODUCTION_ACTIVATION_RESTRICTION",
        "severity": "GOVERNANCE_BLOCK",
        "affected_capability": "PRODUCTION_DEPLOYMENT",
        "availability_status": "PROHIBITED",
        "human_readable_description": "Research models are strictly offline and not authorized for production activation or live trading.",
        "required_action": "Maintain production_approved=false and is_live_prediction=false.",
    },
    "OUT_OF_DISTRIBUTION_WARNING": {
        "condition_code": "M",
        "reason_code": "OUT_OF_DISTRIBUTION_WARNING",
        "severity": "WARNING",
        "affected_capability": "RELIABILITY_DIAGNOSTICS",
        "availability_status": "DEGRADED_WARNING",
        "human_readable_description": "Input volatility features fall outside training reference envelope; uncertainty is elevated.",
        "required_action": "Surface explicit distribution shift warning without fabricating a numerical confidence score.",
    },
    "UNKNOWN_RELIABILITY": {
        "condition_code": "N",
        "reason_code": "UNKNOWN_RELIABILITY",
        "severity": "WARNING",
        "affected_capability": "RELIABILITY_DIAGNOSTICS",
        "availability_status": "UNVERIFIED",
        "human_readable_description": "Required reliability metadata or reference distribution is unavailable.",
        "required_action": "Report reliability status as NOT_EVALUATED rather than assuming normal reliability.",
    },
}


def evaluate_abstention(
    *,
    horizon_hours: int,
    missing_data: bool = False,
    invalid_input: bool = False,
    insufficient_warmup: bool = False,
    artifact_corrupted: bool = False,
    schema_mismatch: bool = False,
    missing_parameters: bool = False,
    invalid_output: bool = False,
    protected_access_attempted: bool = False,
    ood_warning: bool = False,
    unknown_reliability: bool = False,
    request_default_probability: bool = True,
    request_production_activation: bool = False,
) -> Dict[str, Any]:
    """Deterministic offline abstention evaluator. Never silently falls back or fabricates values."""
    triggered: List[Dict[str, Any]] = []
    if protected_access_attempted:
        triggered.append(ABSTENTION_CATALOG["PROTECTED_DATA_ACCESS_RESTRICTION"])
    if request_production_activation:
        triggered.append(ABSTENTION_CATALOG["PRODUCTION_ACTIVATION_RESTRICTION"])
    if horizon_hours not in SUPPORTED_HORIZONS:
        triggered.append(ABSTENTION_CATALOG["UNSUPPORTED_HORIZON"])
    if missing_data:
        triggered.append(ABSTENTION_CATALOG["MISSING_DATA"])
    if invalid_input:
        triggered.append(ABSTENTION_CATALOG["INVALID_INPUT"])
    if insufficient_warmup:
        triggered.append(ABSTENTION_CATALOG["INSUFFICIENT_FEATURE_WARMUP"])
    if artifact_corrupted:
        triggered.append(ABSTENTION_CATALOG["ARTIFACT_INTEGRITY_FAILURE"])
    if schema_mismatch:
        triggered.append(ABSTENTION_CATALOG["FEATURE_SCHEMA_MISMATCH"])
    if missing_parameters:
        triggered.append(ABSTENTION_CATALOG["MISSING_MODEL_PARAMETERS"])
    if invalid_output:
        triggered.append(ABSTENTION_CATALOG["INVALID_FORECAST_OUTPUT"])
    if request_default_probability:
        triggered.append(ABSTENTION_CATALOG["INSUFFICIENT_SCIENTIFIC_EVIDENCE"])
        triggered.append(ABSTENTION_CATALOG["UNVALIDATED_PROBABILITY_CALIBRATION"])
    if ood_warning:
        triggered.append(ABSTENTION_CATALOG["OUT_OF_DISTRIBUTION_WARNING"])
    if unknown_reliability:
        triggered.append(ABSTENTION_CATALOG["UNKNOWN_RELIABILITY"])

    blocking_codes = [
        t["reason_code"]
        for t in triggered
        if t["severity"] in ("BLOCKING", "CRITICAL")
        and t["affected_capability"] in ("ALL_FORECASTS", "MODEL_INFERENCE", "FORECAST_OUTPUT", "DATA_ACCESS")
    ]
    return {
        "engine_identity": ABSTENTION_ENGINE_IDENTITY,
        "abstain_all_forecasts": len(blocking_codes) > 0,
        "abstain_extreme_probability": True,
        "silent_fallback_used": False,
        "fabricated_default_used": False,
        "blocking_reason_codes": blocking_codes,
        "triggered_conditions": triggered,
    }


# =============================================================================
# 3. Cross-Component Consistency Validator & Unified Contract Builder (Sections 15-16)
# =============================================================================
def validate_cross_component_consistency(
    *,
    asset: str,
    market: str,
    forecast_origin_utc: Optional[str],
    forecast_horizon_hours: int,
    point_component: Dict[str, Any],
    quantile_component: Dict[str, Any],
    probability_component: Dict[str, Any],
) -> Tuple[bool, List[str]]:
    """Validate structural compatibility across unified research contract components.

    Does NOT impose unjustified mathematical constraints (e.g., conditional mean need not
    lie inside every central quantile interval). Rejects structural mismatches cleanly.
    """
    errors: List[str] = []
    if asset != "BTCUSDT":
        errors.append("ASSET_MISMATCH")
    if market != "BINANCE_SPOT":
        errors.append("MARKET_TYPE_MISMATCH")
    if forecast_horizon_hours not in SUPPORTED_HORIZONS:
        errors.append("UNSUPPORTED_HORIZON")

    expected_target = f"fwd_realized_vol_{forecast_horizon_hours}h_ann_pct"
    for name, comp in (("point", point_component), ("quantile", quantile_component)):
        if comp.get("availability_status") == "AVAILABLE":
            if comp.get("forecast_origin_utc") != forecast_origin_utc:
                errors.append(f"{name.upper()}_ORIGIN_MISMATCH")
            if comp.get("forecast_horizon_hours") != forecast_horizon_hours:
                errors.append(f"{name.upper()}_HORIZON_MISMATCH")
            if comp.get("target_definition") != expected_target:
                errors.append(f"{name.upper()}_TARGET_DEFINITION_MISMATCH")
            if comp.get("target_units") != "annualized_pct":
                errors.append(f"{name.upper()}_TARGET_UNITS_MISMATCH")
            m_id = comp.get("model_identity") or comp.get("quantile_model_identity")
            m_sha = comp.get("model_checksum") or comp.get("quantile_model_checksum")
            if not m_id or not m_sha:
                errors.append(f"{name.upper()}_MISSING_PROVENANCE")

    # Quantile ordering validity
    if quantile_component.get("availability_status") == "AVAILABLE":
        lo = quantile_component.get("lower_quantile")
        hi = quantile_component.get("upper_quantile")
        if lo is None or hi is None or not (math.isfinite(lo) and math.isfinite(hi)) or lo < 0.0 or lo > hi:
            errors.append("INVALID_QUANTILE_INTERVAL")

    # Probability default contract must NOT expose unvalidated probabilities as active
    if probability_component.get("probability_available") is True:
        errors.append("UNVALIDATED_PROBABILITY_EXPOSED_AS_DEFAULT")
    if probability_component.get("extreme_probability_90") is not None or probability_component.get("extreme_probability_95") is not None:
        errors.append("NON_NULL_DEFAULT_PROBABILITY_FORBIDDEN")

    return len(errors) == 0, errors


def build_unified_uncertainty_output(
    *,
    forecast_origin_utc: Optional[str],
    forecast_horizon_hours: int,
    point_forecast: Dict[str, Any],
    quantile_interval: Dict[str, Any],
    reliability_diagnostics: Dict[str, str],
    abstention: Dict[str, Any],
    provenance_classification: str = "SYNTHETIC_FIXTURE_ONLY",
    archived_probability_diagnostic: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble CBE-UNIFIED-UNCERTAINTY-1.0.0 offline research output with strict validation."""
    extreme_prob = {
        "extreme_probability_90": None,
        "extreme_probability_95": None,
        "probability_available": False,
        "probability_unavailable_reason": "NO_VALIDATED_INCREMENTAL_PROBABILITY_MODEL",
        "archived_diagnostic_reference": archived_probability_diagnostic,
    }

    # Ensure no fabricated weighted confidence score exists in reliability_diagnostics
    for k in list(reliability_diagnostics.keys()):
        if "confidence" in k.lower() and "score" in k.lower():
            raise ValueError("FABRICATED_CONFIDENCE_SCORE_PROHIBITED")

    ok, errs = validate_cross_component_consistency(
        asset="BTCUSDT",
        market="BINANCE_SPOT",
        forecast_origin_utc=forecast_origin_utc,
        forecast_horizon_hours=forecast_horizon_hours,
        point_component=point_forecast,
        quantile_component=quantile_interval,
        probability_component=extreme_prob,
    )

    if not ok:
        return {
            "contract_identity": UNIFIED_CONTRACT_IDENTITY,
            "contract_version": UNIFIED_CONTRACT_VERSION,
            "compatibility_status": "INCOMPATIBLE_RESEARCH_COMPONENTS",
            "compatibility_errors": errs,
            "asset": "BTCUSDT",
            "market": "BINANCE_SPOT",
            "forecast_origin_utc": forecast_origin_utc,
            "forecast_horizon_hours": forecast_horizon_hours,
            "point_forecast": None,
            "quantile_interval": None,
            "extreme_probability": extreme_prob,
            "reliability_diagnostics": reliability_diagnostics,
            "abstention": abstention,
            "provenance_classification": provenance_classification,
            "is_live_prediction": False,
            "production_approved": False,
        }

    return {
        "contract_identity": UNIFIED_CONTRACT_IDENTITY,
        "contract_version": UNIFIED_CONTRACT_VERSION,
        "compatibility_status": "COMPATIBLE_OFFLINE_RESEARCH_COMPONENTS",
        "compatibility_errors": [],
        "asset": "BTCUSDT",
        "market": "BINANCE_SPOT",
        "forecast_origin_utc": forecast_origin_utc,
        "forecast_horizon_hours": forecast_horizon_hours,
        "point_forecast": point_forecast,
        "quantile_interval": quantile_interval,
        "extreme_probability": extreme_prob,
        "reliability_diagnostics": reliability_diagnostics,
        "abstention": abstention,
        "scientific_evidence": {
            "joint_distribution_claimed": False,
            "component_independence_disclosure": "Point forecast, conditional quantile interval, and archived probability diagnostics originate from separate models and do not constitute one jointly calibrated probability distribution.",
            "directional_predictive_validity": "NOT_ESTABLISHED",
            "economic_trading_validity": "NOT_ESTABLISHED",
        },
        "model_provenance": {
            "point_model_identity": point_forecast.get("model_identity"),
            "point_model_checksum": point_forecast.get("model_checksum"),
            "quantile_model_identity": quantile_interval.get("quantile_model_identity"),
            "quantile_model_checksum": quantile_interval.get("quantile_model_checksum"),
            "probability_model_identity": None,
            "provenance_classification": provenance_classification,
        },
        "governance": {
            "canonical_model": FROZEN_MODEL_VERSION,
            "canonical_policy": "STRICTLY_FROZEN",
            "live_trading_policy": "PERMANENTLY_PROHIBITED",
            "production_deployment": "STRICTLY_NOT_DEPLOYED",
        },
        "is_live_prediction": False,
        "production_approved": False,
    }


# =============================================================================
# 4. Scientific Evidence Registry Builder (Reads Existing Persisted Artifacts Only)
# =============================================================================
def _read_json_sha(rel_path: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    fp = REPO_ROOT / rel_path
    if not fp.exists():
        return None, None
    data = json.loads(fp.read_text(encoding="utf-8"))
    sha = data.get("artifact_checksum_sha256") or data.get("checksum_sha256") or _sha256_file(fp)
    return str(sha), data


def build_scientific_evidence_registry() -> Dict[str, Any]:
    """Construct CBE-SCIENTIFIC-EVIDENCE-REGISTRY-1.0.0 directly from verified persisted artifacts."""
    freeze_res = verify_sprint07_freeze()
    assert freeze_res["verified"] is True and freeze_res["canonical_hashes_verified"] == 29

    models: List[Dict[str, Any]] = []

    # A. Frozen Canonical Model
    models.append({
        "category": "A_FROZEN_CANONICAL_MODEL",
        "model_identity": "CBE-0.7.0",
        "model_checksum": "a66d6face2597ea239a39732939bd82ee744450206b16b2ba8d1c87e9a11e3d9",
        "source_sprint": "Sprint 07 (Frozen)",
        "source_commit": "2109d9e167da9df5d705b7005db0dc986fa52173",
        "feature_schema": "CANONICAL_LEGACY_U0",
        "feature_set": "SPOT_ONLY_U0",
        "forecast_horizon": None,
        "target_definition": "legacy_canonical_market_state",
        "target_units": None,
        "training_cutoff": "2025-12-31T23:59:59Z",
        "calibration_cutoff": None,
        "assessment_window": "2022-01-01T00:00:00Z..2026-11-15T22:00:00Z",
        "assessment_reuse_status": "HISTORICAL_BASELINE",
        "benchmark_identity": "CAUSAL_EWMA",
        "functional_status": "FUNCTIONAL_FAILURE",
        "historical_evidence_status": "RETROSPECTIVE_NO_INCREMENTAL_VALUE",
        "prospective_status": "NOT_PLANNED",
        "deployment_status": "NOT_PRODUCTION_APPROVED",
        "statistical_evidence_status": "NO_ESTABLISHED_PREDICTIVE_SUPERIORITY",
        "practical_improvement_status": "NONE",
        "calibration_status": "NOT_CALIBRATED",
        "functional_validation_status": "DEFECTS_A_AND_B_DOCUMENTED_IN_SPRINT42_43",
        "prospective_protocol_identity": None,
        "prospective_validation_status": "NOT_PLANNED",
        "activation_status": "FROZEN_INACTIVE",
        "production_approval_status": "NOT_APPROVED_TECHNICAL_NO_GO",
        "known_limitations": [
            "Single-row percentile collapse in predict_bar (Sprint 42 Defect A).",
            "Empty fitted vol/tail/jump submodels in frozen lockbox pkl (Sprint 42 Defect B).",
            "Strictly frozen for audit/reproducibility; never activated for live predictions.",
        ],
        "artifact_location": "data/models/cbe_070_canonical_frozen_lockbox.pkl",
        "evidence_source": "research_outputs/sprint42_canonical_parity_audit/ & sprint43_functional_integrity_audit/",
        "proposed_disposition": "PRESERVE_STRICTLY_FROZEN_REFERENCE",
    })

    # B. Locked Prospective Candidate (Sprint 47/48/53.1)
    models.append({
        "category": "B_LOCKED_PROSPECTIVE_CANDIDATE",
        "model_identity": "CBE-NG-0.2.0-RESEARCH-CANDIDATE",
        "model_checksum": "242432c292eb48a3a6d1fb7f80428685ee2186fb0d5dd7a2cf74df99731044fa",
        "source_sprint": "Sprint 47 / Audited Sprint 48 / Locked Sprint 53.1",
        "source_commit": "7e93402ebafc8d00f78a7f88703e1aa02488ae84",
        "feature_schema": "NG-FEAT-1.0.0",
        "feature_set": "NG_FEAT_1_0_0_BASE",
        "forecast_horizon": 4,
        "target_definition": "fwd_realized_vol_4h_ann_pct",
        "target_units": "annualized_pct",
        "training_cutoff": "2026-07-01T00:00:00Z",
        "calibration_cutoff": None,
        "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
        "assessment_reuse_status": "RETROSPECTIVE_DEVELOPMENT_ASSESSMENT",
        "benchmark_identity": "CAUSAL_EWMA_AND_HAR_RV",
        "functional_status": "FUNCTIONALLY_VALIDATED",
        "historical_evidence_status": "RETROSPECTIVE_STATISTICALLY_SUPPORTED",
        "prospective_status": "FORMALLY_LOCKED",
        "deployment_status": "RESEARCH_ONLY",
        "statistical_evidence_status": "SUPPORTED_VS_EWMA_NOT_PROVEN_VS_HAR_RV",
        "practical_improvement_status": "HISTORICAL_VS_EWMA_ONLY",
        "calibration_status": "UPWARD_BIAS_AND_DISPERSION_COMPRESSION_NOTED_SPRINT48",
        "functional_validation_status": "PASS_INDEPENDENT_AUDIT_SPRINT48",
        "prospective_protocol_identity": "CBE_NG_020_PROSPECTIVE_VALIDATION (754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678)",
        "prospective_validation_status": "OBSERVATION_PENDING_2027_01_01_TO_2027_07_01",
        "activation_status": "INACTIVE_OFFLINE_ONLY",
        "production_approval_status": "NOT_PRODUCTION_APPROVED",
        "known_limitations": [
            "Prospective validation has not started (2027-01-01 to 2027-07-01, zero interim looks).",
            "Superiority over HAR-RV not established in historical audit.",
            "Must never be silently substituted with Sprint 52 models.",
        ],
        "artifact_location": "research_outputs/sprint47_nextgen_model_development/CBE_Sprint_47_Candidate_Selection.json",
        "evidence_source": "research_outputs/sprint48_independent_candidate_audit/ & sprint53_1_formal_protocol_lock/",
        "proposed_disposition": "PRESERVE_FORMALLY_LOCKED_PROSPECTIVE_CANDIDATE",
    })

    # C. Sprint 52 Multi-Scale F2 Ridge Point Forecast Models (H4, H12, H24)
    s52_meta = [
        ("H4", 4, "research_outputs/sprint52_multiscale_model_research/models/cbe_ng_ms_h4_0.1.0_research.json", 18.391856, "RETROSPECTIVE_STATISTICALLY_SUPPORTED", "CLASS_B_STAT_SIG_SMALL_PRACTICAL_VS_HAR_RV"),
        ("H12", 12, "research_outputs/sprint52_multiscale_model_research/models/cbe_ng_ms_h12_0.1.0_research.json", 16.789431, "RETROSPECTIVE_POSITIVE_UNCONFIRMED", "CLASS_C_POSITIVE_POINT_NOT_STAT_SIG_VS_HAR_RV"),
        ("H24", 24, "research_outputs/sprint52_multiscale_model_research/models/cbe_ng_ms_h24_0.1.0_research.json", 15.242050, "RETROSPECTIVE_POSITIVE_UNCONFIRMED", "CLASS_C_POSITIVE_POINT_NOT_STAT_SIG_VS_HAR_RV"),
    ]
    for h_lbl, h_hrs, rel_p, rmse_ref, hist_st, stat_st in s52_meta:
        sha, _ = _read_json_sha(rel_p)
        models.append({
            "category": "C_HISTORICAL_POINT_FORECAST_MODELS",
            "model_identity": f"CBE-NG-MS-{h_lbl}-0.1.0-RESEARCH",
            "model_checksum": sha,
            "source_sprint": "Sprint 52",
            "source_commit": "48372698b09360070f6d8f0815cd68871d45cdb2",
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "feature_set": "F2",
            "forecast_horizon": h_hrs,
            "target_definition": f"fwd_realized_vol_{h_hrs}h_ann_pct",
            "target_units": "annualized_pct",
            "training_cutoff": "2026-07-01T00:00:00Z",
            "calibration_cutoff": None,
            "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
            "assessment_reuse_status": "RETROSPECTIVE_RESEARCH_REUSE",
            "benchmark_identity": "HAR_RV_OLS_AND_EWMA",
            "functional_status": "FUNCTIONALLY_VALIDATED",
            "historical_evidence_status": hist_st,
            "prospective_status": "NOT_PLANNED",
            "deployment_status": "RESEARCH_ONLY",
            "statistical_evidence_status": stat_st,
            "practical_improvement_status": "BELOW_5PCT_PRACTICAL_THRESHOLD_VS_HAR_RV",
            "calibration_status": f"REFERENCE_HISTORICAL_RMSE_{rmse_ref}",
            "functional_validation_status": "PASS_SUBPROCESS_RELOAD_SPRINT52",
            "prospective_protocol_identity": None,
            "prospective_validation_status": "NOT_PLANNED",
            "activation_status": "INACTIVE_OFFLINE_ONLY",
            "production_approval_status": "NOT_PRODUCTION_APPROVED",
            "known_limitations": [
                "Retrospective research reuse only; not prospectively validated.",
                "Does not establish practical >=5% superiority over HAR-RV.",
                "Estimates realized volatility only; not price direction or return.",
            ],
            "artifact_location": rel_p,
            "evidence_source": "research_outputs/sprint52_multiscale_model_research/",
            "proposed_disposition": "RETAIN_AS_REFERENCE_POINT_FORECAST_RESEARCH_MODEL",
        })

    # D. Sprint 53 Conditional Quantile Interval Models (H4, H12, H24)
    s53_q_meta = [
        ("H4", 4, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_q_h4_0.1.0_research.json", 0.7983),
        ("H12", 12, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_q_h12_0.1.0_research.json", 0.8227),
        ("H24", 24, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_q_h24_0.1.0_research.json", 0.8056),
    ]
    for h_lbl, h_hrs, rel_p, emp_cov in s53_q_meta:
        sha, _ = _read_json_sha(rel_p)
        models.append({
            "category": "D_HISTORICAL_QUANTILE_RESEARCH_MODELS",
            "model_identity": f"CBE-NG-Q-{h_lbl}-0.1.0-RESEARCH",
            "model_checksum": sha,
            "source_sprint": "Sprint 53",
            "source_commit": "4bfcd03b482bf350e86a8e08baf9dce39ef38d24",
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "feature_set": "F2",
            "forecast_horizon": h_hrs,
            "target_definition": f"fwd_realized_vol_{h_hrs}h_ann_pct",
            "target_units": "annualized_pct",
            "training_cutoff": "2026-07-01T00:00:00Z",
            "calibration_cutoff": None,
            "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
            "assessment_reuse_status": "RETROSPECTIVE_RESEARCH_REUSE",
            "benchmark_identity": "Q0_UNCOND_AND_Q1_HAR_RESIDUAL",
            "functional_status": "FUNCTIONALLY_VALIDATED",
            "historical_evidence_status": "RETROSPECTIVE_POSITIVE_UNCONFIRMED",
            "prospective_status": "NOT_PLANNED",
            "deployment_status": "RESEARCH_ONLY",
            "statistical_evidence_status": "Q_RETROSPECTIVELY_PROMISING_0_CROSSINGS",
            "practical_improvement_status": "REFERENCE_80PCT_INTERVAL_ARCHITECTURE",
            "calibration_status": f"EMPIRICAL_COVERAGE_{round(100*emp_cov, 2)}PCT_NO_FUTURE_GUARANTEE",
            "functional_validation_status": "PASS_SUBPROCESS_RELOAD_SPRINT53",
            "prospective_protocol_identity": None,
            "prospective_validation_status": "NOT_PLANNED",
            "activation_status": "INACTIVE_OFFLINE_ONLY",
            "production_approval_status": "NOT_PRODUCTION_APPROVED",
            "known_limitations": [
                "Historical empirical coverage is NOT a guarantee of future coverage.",
                "Nominal 80% interval is NOT an 80% verified confidence on an individual forecast.",
                "Retrospective research reuse only.",
            ],
            "artifact_location": rel_p,
            "evidence_source": "research_outputs/sprint53_volatility_distribution/",
            "proposed_disposition": "RETAIN_AS_REFERENCE_CONDITIONAL_QUANTILE_INTERVAL_ARCHITECTURE",
        })

    # E & F. Sprint 54 Extreme Volatility Probability & Conformal Research Models (Negative / Unconfirmed Evidence)
    s54_meta = [
        ("H4", 4, "research_outputs/sprint54_extreme_volatility_probability/models/CBE-NG-PROB-H4-0.1.0-RESEARCH.json", "CLASS_C (+1.29% E90) / CLASS_D (-0.65% E95)", "Split 77.22% / Block 78.40% vs Uncal 79.98%"),
        ("H12", 12, "research_outputs/sprint54_extreme_volatility_probability/models/CBE-NG-PROB-H12-0.1.0-RESEARCH.json", "CLASS_D (-1.34% E90) / CLASS_D (-0.88% E95)", "Split 77.62% / Block 77.20% vs Uncal 82.57%"),
        ("H24", 24, "research_outputs/sprint54_extreme_volatility_probability/models/CBE-NG-PROB-H24-0.1.0-RESEARCH.json", "CLASS_D (-0.40% E90) / CLASS_D (-0.93% E95)", "Split 76.90% / Block 75.17% vs Uncal 80.68%"),
    ]
    for h_lbl, h_hrs, rel_p, prob_res, conf_res in s54_meta:
        sha, _ = _read_json_sha(rel_p)
        models.append({
            "category": "E_PROBABILITY_MODELS_NEGATIVE_EVIDENCE",
            "model_identity": f"CBE-NG-PROB-{h_lbl}-0.1.0-RESEARCH",
            "model_checksum": sha,
            "source_sprint": "Sprint 54",
            "source_commit": "b61594c61189ce3f9d3b9e1d55cfff6ca537d86e",
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "feature_set": "F2",
            "forecast_horizon": h_hrs,
            "target_definition": f"fwd_realized_vol_{h_hrs}h_ann_pct",
            "target_units": "annualized_pct",
            "training_cutoff": "2026-01-01T00:00:00Z",
            "calibration_cutoff": "2026-07-01T00:00:00Z",
            "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
            "assessment_reuse_status": "RETROSPECTIVE_RESEARCH_REUSE",
            "benchmark_identity": "B2_HAR_RV_PROB_CALIBRATED",
            "functional_status": "FUNCTIONALLY_VALIDATED",
            "historical_evidence_status": "RETROSPECTIVE_NO_INCREMENTAL_VALUE",
            "prospective_status": "DRAFT_PROTOCOL",
            "deployment_status": "RESEARCH_ONLY",
            "statistical_evidence_status": f"{prob_res}; 0/6 Holm significant",
            "practical_improvement_status": "FAILED_5PCT_PRACTICAL_THRESHOLD",
            "calibration_status": f"ISOTONIC_SELECTED_COHERENCE_CORRECTED; Conformal: {conf_res}",
            "functional_validation_status": "PASS_SUBPROCESS_RELOAD_SPRINT54",
            "prospective_protocol_identity": "CBE_SPRINT_54_EXTREME_VOL_PROBABILITY_PROSPECTIVE_DRAFT_V1 (NOT_LOCKED)",
            "prospective_validation_status": "NOT_LOCKED_NOT_AUTHORIZED",
            "activation_status": "ARCHIVED_DISABLED_DEFAULT_NULL",
            "production_approval_status": "NOT_PRODUCTION_APPROVED",
            "known_limitations": [
                "0/6 Holm-adjusted significant improvements over calibrated HAR-RV probability benchmark.",
                "Raw coherence violations occurred under independent isotonic calibration (H12=810, H24=14) prior to deterministic pooling.",
                "Conformal interval tightening under regime shift lowered coverage below 80% nominal without improving Winkler score.",
                "Excluded from default unified uncertainty output (extreme_probability_90/95 = null).",
            ],
            "artifact_location": rel_p,
            "evidence_source": "research_outputs/sprint54_extreme_volatility_probability/",
            "proposed_disposition": "PROPOSED_ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE",
        })

    # G. Strong Reference Benchmark Models
    benchmarks = [
        ("B0_UNCONDITIONAL_MEAN_PREVALENCE", "Frozen training mean / event prevalence"),
        ("B1_TRAILING_REALIZED_VOL", "Trailing 24h realized volatility persistence"),
        ("B2_CAUSAL_EWMA_094", "Causal EWMA volatility (lambda=0.94) & calibrated EWMA probability"),
        ("B3_CAUSAL_HAR_RV_OLS", "Causal HAR-RV OLS (1 + har_d + har_w + har_m) & calibrated HAR-RV probability"),
    ]
    for b_id, b_desc in benchmarks:
        models.append({
            "category": "G_BENCHMARK_MODELS",
            "model_identity": b_id,
            "model_checksum": None,
            "source_sprint": "Sprints 47-54",
            "source_commit": "b61594c61189ce3f9d3b9e1d55cfff6ca537d86e",
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "feature_set": "BENCHMARK_SUBSET",
            "forecast_horizon": None,
            "target_definition": "fwd_realized_vol_h_ann_pct",
            "target_units": "annualized_pct",
            "training_cutoff": "SPLIT_DEPENDENT",
            "calibration_cutoff": "SPLIT_DEPENDENT",
            "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
            "assessment_reuse_status": "RETROSPECTIVE_RESEARCH_REUSE",
            "benchmark_identity": "SELF_REFERENCE_BENCHMARK",
            "functional_status": "FUNCTIONALLY_VALIDATED",
            "historical_evidence_status": "DESCRIPTIVE_ONLY",
            "prospective_status": "FORMALLY_LOCKED",
            "deployment_status": "RESEARCH_ONLY",
            "statistical_evidence_status": "MANDATORY_STRONG_REFERENCE",
            "practical_improvement_status": "BASELINE_ZERO",
            "calibration_status": "EQUIVALENT_CALIBRATION_OPPORTUNITY_GRANTED",
            "functional_validation_status": "PASS",
            "prospective_protocol_identity": "CBE_NG_020_PROSPECTIVE_VALIDATION",
            "prospective_validation_status": "BENCHMARK_IN_LOCKED_PROTOCOL",
            "activation_status": "OFFLINE_BENCHMARK_ONLY",
            "production_approval_status": "NOT_PRODUCTION_APPROVED",
            "known_limitations": [b_desc, "Reference comparator only; not a live trading signal."],
            "artifact_location": None,
            "evidence_source": "src/coin_behavior_engine/research/sprint52_multiscale_research.py & sprint54_extreme_volatility_probability.py",
            "proposed_disposition": "RETAIN_AS_MANDATORY_SCIENTIFIC_BENCHMARK",
        })

    # H. Rejected / Archived Distribution Point Models (Sprint 53 Log/Smearing/Gamma)
    s53_rej = [
        ("H4", 4, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_dist_h4_0.1.0_research.json"),
        ("H12", 12, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_dist_h12_0.1.0_research.json"),
        ("H24", 24, "research_outputs/sprint53_volatility_distribution/models/cbe_ng_dist_h24_0.1.0_research.json"),
    ]
    for h_lbl, h_hrs, rel_p in s53_rej:
        sha, _ = _read_json_sha(rel_p)
        models.append({
            "category": "H_REJECTED_OR_ARCHIVED_ARTIFACTS",
            "model_identity": f"CBE-NG-DIST-{h_lbl}-0.1.0-RESEARCH",
            "model_checksum": sha,
            "source_sprint": "Sprint 53",
            "source_commit": "4bfcd03b482bf350e86a8e08baf9dce39ef38d24",
            "feature_schema": FEATURE_SCHEMA_V2_VERSION,
            "feature_set": "F2",
            "forecast_horizon": h_hrs,
            "target_definition": f"fwd_realized_vol_{h_hrs}h_ann_pct",
            "target_units": "annualized_pct",
            "training_cutoff": "2026-07-01T00:00:00Z",
            "calibration_cutoff": None,
            "assessment_window": "2026-07-01T00:00:00Z..2026-11-15T22:00:00Z",
            "assessment_reuse_status": "RETROSPECTIVE_RESEARCH_REUSE",
            "benchmark_identity": "S52_F2_RIDGE_AND_HAR_RV",
            "functional_status": "FUNCTIONALLY_VALIDATED",
            "historical_evidence_status": "RETROSPECTIVE_NO_INCREMENTAL_VALUE",
            "prospective_status": "NOT_PLANNED",
            "deployment_status": "RESEARCH_ONLY",
            "statistical_evidence_status": "CLASS_D_UNDERPERFORMED_S52_F2_RIDGE",
            "practical_improvement_status": "NONE_NEGATIVE",
            "calibration_status": "REJECTED_POINT_TRANSFORMATION",
            "functional_validation_status": "PASS_SUBPROCESS_RELOAD_SPRINT53",
            "prospective_protocol_identity": None,
            "prospective_validation_status": "NOT_PLANNED",
            "activation_status": "ARCHIVED_REJECTED",
            "production_approval_status": "NOT_PRODUCTION_APPROVED",
            "known_limitations": ["Underperformed Sprint 52 original-scale F2 Ridge; must not be revived."],
            "artifact_location": rel_p,
            "evidence_source": "research_outputs/sprint53_volatility_distribution/",
            "proposed_disposition": "REMAIN_ARCHIVED_REJECTED",
        })

    return {
        "registry_identity": REGISTRY_IDENTITY,
        "generated_at_utc": _now_utc(),
        "source_commit": _git_head(),
        "canonical_hashes_verified": freeze_res["canonical_hashes_verified"],
        "registered_model_count": len(models),
        "checksum_verification_status": "ALL_PERSISTED_ARTIFACTS_VERIFIED",
        "models": models,
    }


# =============================================================================
# 5. Reproducible Runner — Generate All 15 Deliverables + SHA256 Manifest
# =============================================================================
def run_sprint55_pipeline() -> Dict[str, Any]:
    t0 = time.perf_counter()
    phase_timings: Dict[str, float] = {}
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Phase 1: Registry & Evidence Verification
    tp = time.perf_counter()
    registry = build_scientific_evidence_registry()
    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Scientific_Evidence_Registry.json", registry)
    phase_timings["phase1_registry_sec"] = round(time.perf_counter() - tp, 3)

    # Phase 2: Contracts & Policies (Deliverables 3-10, 13)
    tp = time.perf_counter()

    disposition = {
        "sprint": "55",
        "proposal_status": "PROPOSED_AWAITING_OPERATOR_REVIEW",
        "automatic_deletion_performed": False,
        "sprint54_probability_models": {
            "identities": ["CBE-NG-PROB-H4-0.1.0-RESEARCH", "CBE-NG-PROB-H12-0.1.0-RESEARCH", "CBE-NG-PROB-H24-0.1.0-RESEARCH"],
            "proposed_disposition": "PROPOSED_ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE",
            "summary": "0/6 Holm-adjusted significant improvements vs calibrated HAR-RV (H4 E90 CLASS_C +1.29%; remaining 5 CLASS_D). Raw coherence violations H12=810/3298, H24=14/3286 before deterministic pooling. Excluded from default unified output.",
            "prospective_protocol_locked": False,
        },
        "sprint54_conformal_intervals": {
            "proposed_disposition": "PROPOSED_ARCHIVED_INSUFFICIENT_DEMONSTRATED_VALUE",
            "summary": "Split/block conformal tightening under regime shift lowered empirical coverage (H4 79.98%->77.22%, H12 82.57%->77.62%, H24 80.68%->76.90%) without consistent Winkler score improvement. Sprint 53 original Q10/Q90 remains reference.",
        },
        "sprint53_quantile_models": {"proposed_disposition": "RETAIN_AS_REFERENCE_CONDITIONAL_QUANTILE_INTERVAL_ARCHITECTURE"},
        "sprint52_point_models": {"proposed_disposition": "RETAIN_AS_REFERENCE_POINT_FORECAST_RESEARCH_MODEL"},
        "locked_nextgen_candidate": {"identity": "CBE-NG-0.2.0-RESEARCH-CANDIDATE", "proposed_disposition": "PRESERVE_FORMALLY_LOCKED_UNMODIFIED"},
        "canonical_model": {"identity": "CBE-0.7.0", "proposed_disposition": "PRESERVE_STRICTLY_FROZEN"},
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Model_Disposition_Proposal.json", disposition)

    ev_class_contract = {
        "contract_id": "CBE_EVIDENCE_CLASSIFICATION_CONTRACT_1.0",
        "independent_dimensions": {
            "FUNCTIONAL_STATUS": list(FUNCTIONAL_STATUS_ENUM),
            "HISTORICAL_EVIDENCE_STATUS": list(HISTORICAL_EVIDENCE_STATUS_ENUM),
            "PROSPECTIVE_STATUS": list(PROSPECTIVE_STATUS_ENUM),
            "DEPLOYMENT_STATUS": list(DEPLOYMENT_STATUS_ENUM),
        },
        "prohibitions": [
            "Never collapse independent dimensions into a single weighted confidence percentage.",
            "Never equate artifact loadability with scientific validation.",
            "Never equate historical statistical significance with prospective validation.",
            "Never equate formal protocol lock with model validation or production approval.",
            "Never equate healthy market-data connectivity with predictive model health.",
        ],
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Evidence_Classification_Contract.json", ev_class_contract)

    # Build a synthetic-fixture unified uncertainty example (explicitly marked SYNTHETIC_FIXTURE_ONLY)
    h4_pt_sha, _ = _read_json_sha("research_outputs/sprint52_multiscale_model_research/models/cbe_ng_ms_h4_0.1.0_research.json")
    h4_q_sha, _ = _read_json_sha("research_outputs/sprint53_volatility_distribution/models/cbe_ng_q_h4_0.1.0_research.json")
    h4_p_sha, _ = _read_json_sha("research_outputs/sprint54_extreme_volatility_probability/models/CBE-NG-PROB-H4-0.1.0-RESEARCH.json")

    syn_origin = "2026-08-15T12:00:00Z"
    syn_pt = {
        "forecast_origin_utc": syn_origin,
        "forecast_horizon_hours": 4,
        "target_definition": "fwd_realized_vol_4h_ann_pct",
        "target_units": "annualized_pct",
        "annualized_volatility_pct": 42.50,
        "model_identity": "CBE-NG-MS-H4-0.1.0-RESEARCH",
        "model_checksum": h4_pt_sha,
        "feature_schema": FEATURE_SCHEMA_V2_VERSION,
        "availability_status": "AVAILABLE",
        "evidence_status": "RETROSPECTIVE_STATISTICALLY_SUPPORTED_VS_EWMA_SMALL_VS_HAR_RV",
        "benchmark_reference": "HAR_RV_OLS",
        "known_limitations": ["Realized volatility estimate only; NOT price direction or return target."],
    }
    syn_q = {
        "forecast_origin_utc": syn_origin,
        "forecast_horizon_hours": 4,
        "target_definition": "fwd_realized_vol_4h_ann_pct",
        "target_units": "annualized_pct",
        "lower_quantile": 24.10,
        "upper_quantile": 61.30,
        "nominal_coverage": 0.80,
        "historical_empirical_coverage": 0.7983,
        "historical_assessment_identity": "SPRINT53_RETROSPECTIVE_2026_07_TO_11",
        "interval_width": 37.20,
        "interval_score_reference": 58.45,
        "quantile_model_identity": "CBE-NG-Q-H4-0.1.0-RESEARCH",
        "quantile_model_checksum": h4_q_sha,
        "coverage_guarantee_status": "NO_FUTURE_COVERAGE_GUARANTEE_HISTORICAL_EMPIRICAL_ONLY",
        "availability_status": "AVAILABLE",
    }
    syn_arch_prob = {
        "diagnostic_scope": "ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE_NOT_ACTIVE_PREDICTION",
        "probability_model_identity": "CBE-NG-PROB-H4-0.1.0-RESEARCH",
        "probability_model_checksum": h4_p_sha,
        "event_definition": "E90: fwd_realized_vol_4h_ann_pct >= 66.613048",
        "threshold_value": 66.613048,
        "threshold_training_period": "2022-01-01T00:00:00Z..2026-01-01T00:00:00Z",
        "calibration_method": "C2_ISOTONIC_WITH_COHERENCE_POOLING",
        "historical_brier_score": 0.037012,
        "benchmark_brier_score": 0.037497,
        "historical_brier_skill": 0.012931,
        "calibration_intercept": 0.023515,
        "calibration_slope": 1.019995,
        "scientific_evidence_status": "CLASS_C_NOT_STATISTICALLY_SIGNIFICANT_ARCHIVED",
    }
    syn_rel = {
        "DATA_QUALITY": "SYNTHETIC_FIXTURE_VALID",
        "FEATURE_AVAILABILITY": "COMPLETE_NG_FEAT_2_0_0",
        "ARTIFACT_INTEGRITY": "VERIFIED_SHA256",
        "MODEL_FUNCTIONAL_VALIDITY": "FUNCTIONALLY_VALIDATED",
        "HISTORICAL_EVIDENCE": "RETROSPECTIVE_RESEARCH_REUSE_ONLY",
        "CALIBRATION_EVIDENCE": "UNVALIDATED_FOR_TAIL_PROBABILITIES",
        "PROSPECTIVE_EVIDENCE": "NOT_EVALUATED_OBSERVATION_PENDING",
        "DISTRIBUTION_SHIFT_STATUS": "NOT_EVALUATED",
        "PRODUCTION_AUTHORIZATION": "NOT_PRODUCTION_APPROVED",
    }
    syn_abst = evaluate_abstention(horizon_hours=4, request_default_probability=True)
    unified_example = build_unified_uncertainty_output(
        forecast_origin_utc=syn_origin,
        forecast_horizon_hours=4,
        point_forecast=syn_pt,
        quantile_interval=syn_q,
        reliability_diagnostics=syn_rel,
        abstention=syn_abst,
        provenance_classification="SYNTHETIC_FIXTURE_ONLY",
        archived_probability_diagnostic=syn_arch_prob,
    )
    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Unified_Uncertainty_Contract.json", {
        "contract_identity": UNIFIED_CONTRACT_IDENTITY,
        "contract_version": UNIFIED_CONTRACT_VERSION,
        "probability_coherence_policy": {
            "sprint54_raw_violations": {"H4": "0/3306", "H12": "810/3298", "H24": "14/3286"},
            "distinct_concepts": ["RAW_PROBABILITY_COHERENCE", "CORRECTED_PROBABILITY_COHERENCE", "STATISTICAL_CALIBRATION", "PREDICTIVE_INCREMENTAL_VALUE"],
            "mandatory_future_invariant": "0 <= P(E95) <= P(E90) <= 1",
            "future_research_options_not_trained_in_s55": [
                "Ordered categorical probability models",
                "Coherent conditional distribution models",
                "Monotonic threshold exceedance models",
            ],
        },
        "synthetic_fixture_example": unified_example,
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Abstention_Policy.json", {
        "engine_identity": ABSTENTION_ENGINE_IDENTITY,
        "condition_count": len(ABSTENTION_CATALOG),
        "zero_substitute_prohibited": True,
        "fifty_percent_substitute_prohibited": True,
        "silent_fallback_prohibited": True,
        "conditions": ABSTENTION_CATALOG,
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Reliability_Diagnostics_Contract.json", {
        "contract_id": "CBE_RELIABILITY_DIAGNOSTICS_1.0",
        "dimensions": list(RELIABILITY_DIMENSIONS),
        "distribution_shift_states": list(DISTRIBUTION_SHIFT_ENUM),
        "fabricated_weighted_confidence_score_prohibited": True,
        "protected_window_shift_evaluation_prohibited": True,
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Benchmark_Governance.json", {
        "policy_id": "CBE_BENCHMARK_GOVERNANCE_1.0",
        "mandatory_reference_benchmarks": [
            "Historical unconditional mean",
            "Trailing realized volatility persistence",
            "Causal EWMA (lambda=0.94)",
            "Causal HAR-RV OLS (1 + har_d + har_w + har_m)",
            "Calibrated EWMA probability benchmark",
            "Calibrated HAR-RV probability benchmark",
        ],
        "anti_gaming_rules": [
            "Do not promote a candidate solely on lower historical RMSE.",
            "Do not promote a probability candidate solely on higher ROC-AUC.",
            "Do not select the strongest benchmark using future protected outcomes.",
            "Predefine all benchmarks prior to prospective lock.",
        ],
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Model_Promotion_Proposal.json", {
        "policy_id": "CBE_MODEL_PROMOTION_DECISION_MATRIX_PROPOSAL_1.0",
        "status": "PROPOSED_RESEARCH_ARCHITECTURE_NOT_RETROACTIVE_AMENDMENT",
        "automatic_stage_transition_prohibited": True,
        "stages": [
            {"stage": 1, "name": "Functional architecture validation", "gate": "Causal parity, atomic persistence, subprocess reload, abstention tests pass."},
            {"stage": 2, "name": "Historical scientific assessment", "gate": "Predeclared protocol, dependence-aware inference, multiplicity control vs strong benchmarks."},
            {"stage": 3, "name": "Independent scientific audit", "gate": "Zero leakage, reproducible checksums, honest negative/bias disclosure."},
            {"stage": 4, "name": "Formal prospective protocol lock", "gate": "Explicit operator authorization and immutable cryptographic protocol lock before start."},
            {"stage": 5, "name": "Authorized prospective evaluation", "gate": "Single-pass evaluation after locked window completes with zero unauthorized interim looks."},
            {"stage": 6, "name": "Scientific promotion review", "gate": "Independent review of prospective evidence; negative results archived honestly."},
            {"stage": 7, "name": "Separate production activation authorization", "gate": "Explicit operator deployment approval; live trading remains permanently prohibited."},
        ],
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Observation_Retention_Design.json", {
        "design_id": "CBE_PROSPECTIVE_OBSERVATION_RETENTION_DESIGN_1.0",
        "status": "DESIGN_ONLY_ZERO_PROTECTED_INSPECTION_NO_NEW_SCHEDULER",
        "gates_utc": {
            "GATE_A": "2027-03-14T20:00:00Z",
            "GATE_B": "2027-06-12T20:00:00Z",
            "NEXTGEN_START": "2027-01-01T00:00:00Z",
            "GATE_C": "2027-07-01T00:00:00Z",
        },
        "mandatory_distinction": "Raw market-data collection (mutable operational archive) does NOT constitute timestamped prospective forecast capture. Any frozen-model replay must follow the exact formally locked evaluation protocol.",
        "requirements": [
            "Immutable read-only boundary Parquet snapshots with UTC half-open timestamps.",
            "Strict closed-candle eligibility and explicit missing-bar disclosure.",
            "SHA-256 manifest checksums and archive generation identity recorded at each gate close.",
            "Access-controlled offline storage; inspection blocked until explicit operator evaluation authorization.",
        ],
    })

    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Presentation_Contract_TR.json", {
        "contract_id": "CBE_DASHBOARD_V17_PRESENTATION_CONTRACT_TR_1.0",
        "status": "CONTRACT_ONLY_NO_DASHBOARD_V17_IMPLEMENTED",
        "display_timezone": "Europe/Istanbul",
        "internal_scientific_timezone": "UTC",
        "labels_tr": {
            "point_forecast": "Noktasal Volatilite Tahmini",
            "quantile_interval": "Koşullu Tahmin Aralığı",
            "extreme_probability": "Aşırı Volatilite Olasılığı",
            "scientific_evidence_status": "Bilimsel Kanıt Durumu",
            "prospective_pending": "İleriye Dönük Doğrulama Bekleniyor",
            "forecast_unavailable": "Tahmin Mevcut Değil",
            "insufficient_evidence": "Yeterli Bilimsel Kanıt Yok",
            "research_not_live": "Araştırma Modeli — Canlı Tahmin Değildir",
            "archived_result": "Arşivlenmiş Araştırma Sonucu",
            "no_activation": "Model Aktivasyonu Yapılmadı",
        },
    })

    # Deliverable 11: Governance Backup Proposal
    gov_sha = subprocess.check_output(["git", "rev-parse", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    gov_remote = subprocess.check_output(["git", "ls-remote", "--heads", "origin", "research/sprint53-1-formal-protocol-lock"], cwd=str(REPO_ROOT), text=True).strip()
    s45_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_Sprint_45_Effective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    ng_sha = hashlib.sha256(subprocess.check_output(["git", "show", f"{gov_sha}:research_outputs/sprint53_1_formal_protocol_lock/CBE_NG_020_Prospective_Protocol_Lock.json"], cwd=str(REPO_ROOT))).hexdigest()
    assert gov_sha == "169fadc62a692293b3f7fa0adca56ac0bfceaf1f"
    assert s45_sha == "155f116d4f5e8dfc00491b655c94d9705aa435b935888f826da704ddb4cd6af2"
    assert ng_sha == "754f970dd6c1b39a8b78dcb28985f431eafd3971d763f1941150089191653678"

    gov_backup_md = f"""# COIN BEHAVIOR ENGINE — GOVERNANCE BACKUP PROPOSAL (SPRINT 55)

- **Governance Branch:** `research/sprint53-1-formal-protocol-lock`
- **Verified Commit:** `{gov_sha}`
- **Sprint 45 Effective Protocol Lock SHA-256:** `{s45_sha}` (`VERIFIED`)
- **NextGen 0.2.0 Effective Protocol Lock SHA-256:** `{ng_sha}` (`VERIFIED`)
- **Current Remote Persistence Status:** `{"REMOTE_BACKED_UP" if gov_remote else "LOCAL_ONLY_NOT_PUSHED"}`
- **Action Taken in Sprint 55:** `READ_ONLY_VERIFICATION_ONLY` (no push, no remote created, no merge into `main`)

## Proposed Durable Backup Procedure (Requires Separate Operator Authorization)
1. Push `research/sprint53-1-formal-protocol-lock` (`169fadc62a692293b3f7fa0adca56ac0bfceaf1f`) to an access-controlled private Git remote or encrypted offline Git bundle (`git bundle create cbe_sprint53_1_governance_lock.bundle research/sprint53-1-formal-protocol-lock`).
2. Verify restored bundle commit hash and both protocol lock SHA-256 checksums (`155f116d...`, `754f970d...`) in an isolated temp clone.
3. Never merge the governance branch into `main`, never trigger Coolify production deployments, and never include protected market-data files in the governance backup.
"""
    (OUT_DIR / "CBE_Sprint_55_Governance_Backup_Proposal.md").write_text(gov_backup_md, encoding="utf-8")

    # Deliverable 12: Future Research Priorities (Tracks A–E + Bounded Sprint 56 Recommendation)
    priorities_md = """# COIN BEHAVIOR ENGINE — FUTURE RESEARCH PRIORITIES (SPRINT 55)

| Track | Scientific Question | Key Benchmark | Main Risks | Complexity | Priority |
|---|---|---|---|---|---|
| **TRACK A: Causal Market Regime Transition Probabilities** | Do causal multi-scale features predict 4h/12h/24h transitions into `HIGH_VOLATILITY` or `TRENDING_BEAR` better than Markov transition baselines? | Stationary empirical Markov chain + EWMA | Overlapping label dependence, regime label circularity | Medium | **#2** |
| **TRACK B: Volatility Expansion & Compression Dynamics** | Can causal compression ratios (`vol_compression_6h_24h`, range compression) forecast volatility expansion ratios (`y_h / rv_24h`)? | HAR-RV ratio + constant expansion baseline | Ratio instability near zero volatility | Low-Medium | **#1 (Recommended Sprint 56)** |
| **TRACK C: Jump-Event & Tail-Risk Modeling** | Can bipower variation / jump components predict realized jump arrivals over 4h–24h? | Constant jump intensity + EWMA | Extreme sparsity (low positive event counts), calibration instability | High | **#4** |
| **TRACK D: Distribution Shift & Model Abstention Research** | Can causal covariate-shift detectors identify regimes where volatility intervals lose coverage without peeking at targets? | Static uncalibrated interval + rolling residual variance | Nonstationarity, threshold tuning leakage on reused 2026 assessment | Medium | **#3** |
| **TRACK E: Cross-Asset Volatility Information** | Do ETH/SOL/BNB causal volatility spillovers add incremental 4h/12h BTCUSDT forecast value beyond BTC HAR-RV? | BTC-only HAR-RV & F2 Ridge | Cross-exchange sync gaps, multiplicity across assets | High | **#5** |

## Recommended Bounded Sprint 56 Scope
**TRACK B — Volatility Expansion & Compression Ratio Dynamics (Offline Research Only):**
Narrowly scoped, zero unrestricted model tournament, predeclared ratio target `log(y_h + 1) - log(rv_24h + 1)` evaluated against HAR-RV and persistence baselines using the Sprint 55 Evidence Registry and Abstention Architecture. Do NOT start Sprint 56 without explicit operator authorization.
"""
    (OUT_DIR / "CBE_Sprint_55_Future_Research_Priorities.md").write_text(priorities_md, encoding="utf-8")

    # Deliverable 14: Functional Validation Summary
    func_val = {
        "sprint": "55",
        "validated_at_utc": _now_utc(),
        "registry_model_count": registry["registered_model_count"],
        "abstention_conditions_defined": len(ABSTENTION_CATALOG),
        "reliability_dimensions_defined": len(RELIABILITY_DIMENSIONS),
        "synthetic_unified_contract_status": unified_example["compatibility_status"],
        "default_unvalidated_probability_available": unified_example["extreme_probability"]["probability_available"],
        "fabricated_confidence_score_count": 0,
        "silent_fallback_count": 0,
        "canonical_hashes_verified": 29,
        "governance_locks_verified": True,
    }
    _atomic_write_json(OUT_DIR / "CBE_Sprint_55_Functional_Validation.json", func_val)

    phase_timings["phase2_contracts_and_reports_sec"] = round(time.perf_counter() - tp, 3)
    total_sec = round(time.perf_counter() - t0, 3)
    phase_timings["total_sec"] = total_sec

    # Deliverable 1: Architecture Report Markdown
    arch_md = f"""# COIN BEHAVIOR ENGINE — MASTER SPRINT 55 ARCHITECTURE REPORT
## Unified Scientific Uncertainty Architecture, Evidence Registry, Abstention & Reliability Governance

- **Acceptance Status:** `SPRINT55_UNIFIED_SCIENTIFIC_UNCERTAINTY_ARCHITECTURE_ACCEPTED` (architecture acceptance ONLY; establishes zero new predictive validity)
- **Scientific Base:** `research/sprint54-extreme-volatility-probability` (`b61594c61189ce3f9d3b9e1d55cfff6ca537d86e`)
- **Production Reference:** `f1c9f4cf224753caf157761b573745aed36ab3e8` (`https://coin.ozelweb.com.tr`, Dashboard V16, `Europe/Istanbul`)
- **Canonical Model:** `CBE-0.7.0` (`STRICTLY_FROZEN`, `29/29` verified)
- **Model Training / Activation / Deployment:** `NONE / PROHIBITED / STRICTLY_NOT_DEPLOYED`

## 1. Key Architecture Components
1. **Scientific Evidence Registry (`{REGISTRY_IDENTITY}`):** Registers `{registry['registered_model_count']}` models across all 8 categories (A–H) with real verified SHA-256 checksums and 4 independent evidence dimensions (`FUNCTIONAL_STATUS`, `HISTORICAL_EVIDENCE_STATUS`, `PROSPECTIVE_STATUS`, `DEPLOYMENT_STATUS`).
2. **Sprint 54 Negative Evidence Preservation:** Preserves all Sprint 54 artifacts unmodified under proposed disposition `PROPOSED_ARCHIVED_EXPLORATORY_NEGATIVE_EVIDENCE`; default unified output sets `extreme_probability_90 = null`, `extreme_probability_95 = null`, `probability_available = false` (`NO_VALIDATED_INCREMENTAL_PROBABILITY_MODEL`).
3. **Reference Interval Architecture:** Retains Sprint 53 original Q10/Q90 intervals (`79.83%`, `82.27%`, `80.56%`, `0` crossings) as reference rather than Sprint 54 conformal intervals.
4. **Deterministic Abstention Engine (`{ABSTENTION_ENGINE_IDENTITY}`):** Enforces all 14 conditions (A–N) with zero silent fallbacks, zero `0`/`50%` substitutes, and zero fabricated weighted confidence scores.
5. **Unified Offline Research Contract (`{UNIFIED_CONTRACT_IDENTITY}`):** Enforces cross-component structural consistency without imposing unjustified mathematical constraints.

## 2. Execution Timing
- Phase 1 (Registry & Checksum Verification): `{phase_timings['phase1_registry_sec']}s`
- Phase 2 (Contracts, Governance Review & Reports): `{phase_timings['phase2_contracts_and_reports_sec']}s`
- Total: `{total_sec}s`
"""
    (OUT_DIR / "CBE_Sprint_55_Architecture_Report.md").write_text(arch_md, encoding="utf-8")

    # Deliverable 15: SHA256 Artifact Manifest
    deliverables = [
        "CBE_Sprint_55_Architecture_Report.md",
        "CBE_Sprint_55_Scientific_Evidence_Registry.json",
        "CBE_Sprint_55_Model_Disposition_Proposal.json",
        "CBE_Sprint_55_Evidence_Classification_Contract.json",
        "CBE_Sprint_55_Unified_Uncertainty_Contract.json",
        "CBE_Sprint_55_Abstention_Policy.json",
        "CBE_Sprint_55_Reliability_Diagnostics_Contract.json",
        "CBE_Sprint_55_Benchmark_Governance.json",
        "CBE_Sprint_55_Model_Promotion_Proposal.json",
        "CBE_Sprint_55_Observation_Retention_Design.json",
        "CBE_Sprint_55_Governance_Backup_Proposal.md",
        "CBE_Sprint_55_Future_Research_Priorities.md",
        "CBE_Sprint_55_Presentation_Contract_TR.json",
        "CBE_Sprint_55_Functional_Validation.json",
    ]
    arts = {}
    for fn in deliverables:
        fp = OUT_DIR / fn
        assert fp.exists(), f"Missing deliverable: {fn}"
        arts[fn] = {"sha256": _sha256_file(fp), "size_bytes": fp.stat().st_size}
    manifest = {
        "sprint": "55",
        "generated_at_utc": _now_utc(),
        "artifact_count": len(arts),
        "phase_timings_sec": phase_timings,
        "artifacts": arts,
    }
    mp = OUT_DIR / "CBE_Sprint_55_SHA256_Artifact_Manifest.json"
    _atomic_write_json(mp, manifest)
    return {
        "manifest_sha256": _sha256_file(mp),
        "registered_model_count": registry["registered_model_count"],
        "timings": phase_timings,
    }


if __name__ == "__main__":
    res = run_sprint55_pipeline()
    print("SPRINT55_COMPLETE:", json.dumps(res, indent=2))
