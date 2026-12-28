"""Contracts, identity, provenance vocabulary, and capability registry for CBE-NG-0.1.0-DEV."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, Optional

MODEL_IDENTITY = "CBE-NG-0.1.0-DEV"
MODEL_VERSION = "0.1.0-dev"
MODEL_STATUS = "ARCHITECTURE_DEVELOPMENT_ONLY"
SUPPORTED_MARKET = "BINANCE_SPOT_BTCUSDT_1H"
ARTIFACT_FORMAT_VERSION = "CBE-NG-ARTIFACT-V1.0"


class OutputProvenance(str, Enum):
    FITTED_RESEARCH_MODEL_OUTPUT = "FITTED_RESEARCH_MODEL_OUTPUT"
    RULE_BASED_RESEARCH_OUTPUT = "RULE_BASED_RESEARCH_OUTPUT"
    REALIZED_HISTORICAL_STATISTIC = "REALIZED_HISTORICAL_STATISTIC"
    BASELINE_FORECAST = "BASELINE_FORECAST"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class TrainingStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED_MISSING_REQUIRED_TARGET = "FAILED_MISSING_REQUIRED_TARGET"
    FAILED_EMPTY_MODEL_ARTIFACT = "FAILED_EMPTY_MODEL_ARTIFACT"
    FAILED_INSUFFICIENT_SAMPLES = "FAILED_INSUFFICIENT_SAMPLES"
    FAILED_PROTECTED_DATA_VIOLATION = "FAILED_PROTECTED_DATA_VIOLATION"
    FAILED_INVALID_INPUT = "FAILED_INVALID_INPUT"


class RegimeStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE_INSUFFICIENT_CONTEXT = "NOT_AVAILABLE_INSUFFICIENT_CONTEXT"
    NOT_AVAILABLE_INVALID_INPUT = "NOT_AVAILABLE_INVALID_INPUT"


MODULE_CAPABILITY_REGISTRY: Dict[str, Dict[str, Any]] = {
    "VOLATILITY_4H": {
        "status": "FUNCTIONAL_DEVELOPMENT_ESTIMATOR",
        "target_identity": "fwd_realized_vol_4h_ann_pct",
        "horizon_hours": 4,
        "fitted_required": True,
        "production_approved": False,
    },
    "VOLATILITY_12H": {
        "status": "NOT_IMPLEMENTED_INTERFACE_ONLY",
        "target_identity": "fwd_realized_vol_12h_ann_pct",
        "horizon_hours": 12,
        "fitted_required": True,
        "production_approved": False,
    },
    "TAIL_RISK": {
        "status": "NOT_IMPLEMENTED_TARGET_DEFINITION_PENDING",
        "target_identity": None,
        "horizon_hours": None,
        "fitted_required": True,
        "production_approved": False,
    },
    "JUMP_RISK": {
        "status": "NOT_IMPLEMENTED_TARGET_DEFINITION_PENDING",
        "target_identity": None,
        "horizon_hours": None,
        "fitted_required": True,
        "production_approved": False,
    },
    "DIRECTIONAL_PROBABILITY": {
        "status": "NOT_AVAILABLE_NOT_VALIDATED",
        "target_identity": None,
        "horizon_hours": None,
        "fitted_required": False,
        "production_approved": False,
    },
    "ECONOMIC_TRADING_SIGNAL": {
        "status": "PERMANENTLY_DISABLED",
        "target_identity": None,
        "horizon_hours": None,
        "fitted_required": False,
        "production_approved": False,
    },
}


@dataclass(frozen=True)
class ForecastOutput:
    """Explicit provenance-bearing inference record (never a live production signal)."""
    model_identity: str
    model_artifact_checksum: Optional[str]
    target_identity: Optional[str]
    target_units: Optional[str]
    forecast_horizon_hours: Optional[int]
    observation_timestamp_utc: str
    forecast_origin_utc: str
    data_availability_status: str
    feature_schema_version: str
    feature_schema_checksum: str
    output_provenance: str
    validation_status: str
    available: bool
    value: Optional[float]
    regime_label: Optional[str]
    regime_status: str
    reason_code: Optional[str] = None
    research_label: str = "RESEARCH_DEVELOPMENT_ONLY"
    is_live_prediction: bool = False
    production_approved: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def unavailable_module_output(
    module_name: str,
    observation_timestamp_utc: str,
    forecast_origin_utc: str,
    feature_schema_version: str,
    feature_schema_checksum: str,
) -> Dict[str, Any]:
    """Return explicit NOT_AVAILABLE provenance for unimplemented or disabled modules."""
    cap = MODULE_CAPABILITY_REGISTRY.get(module_name, {"status": "NOT_AVAILABLE"})
    return {
        "module_name": module_name,
        "module_status": cap["status"],
        "model_identity": MODEL_IDENTITY,
        "value": None,
        "available": False,
        "output_provenance": OutputProvenance.NOT_AVAILABLE.value,
        "reason_code": cap["status"],
        "observation_timestamp_utc": observation_timestamp_utc,
        "forecast_origin_utc": forecast_origin_utc,
        "feature_schema_version": feature_schema_version,
        "feature_schema_checksum": feature_schema_checksum,
        "research_label": "RESEARCH_DEVELOPMENT_ONLY",
        "is_live_prediction": False,
        "production_approved": False,
    }
