"""Isolated Next-Generation Research Model Architecture (CBE-NG-0.1.0-DEV).

Strictly isolated development namespace; never modifies frozen canonical CBE-0.7.0,
never exposes production APIs, and enforces protected future holdout boundaries.
"""

from coin_behavior_engine.research.nextgen.baselines import compute_reference_baselines
from coin_behavior_engine.research.nextgen.contracts import (
    ARTIFACT_FORMAT_VERSION,
    ForecastOutput,
    MODEL_IDENTITY,
    MODEL_STATUS,
    MODEL_VERSION,
    MODULE_CAPABILITY_REGISTRY,
    OutputProvenance,
    RegimeStatus,
    SUPPORTED_MARKET,
    TrainingStatus,
    unavailable_module_output,
)
from coin_behavior_engine.research.nextgen.data_guard import (
    DEVELOPMENT_RECOMMENDED_CUTOFF_UTC,
    MAX_ALLOWED_BAR_CLOSE_UTC,
    MAX_ALLOWED_BAR_OPEN_UTC,
    PROTECTED_HOLDOUT_START_UTC,
    ProtectedDataViolationError,
    enforce_protected_data_boundary,
)
from coin_behavior_engine.research.nextgen.features import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    FEATURE_WARMUP_BARS,
    compute_causal_features,
    get_feature_schema_checksum,
)
from coin_behavior_engine.research.nextgen.inference import NextGenInferenceEngine
from coin_behavior_engine.research.nextgen.persistence import (
    ModelArtifactError,
    load_model_artifact,
    save_model_artifact,
)
from coin_behavior_engine.research.nextgen.regimes import (
    FrozenRegimeThresholds,
    StreamingRegimeClassifier,
    calibrate_frozen_thresholds,
    classify_regimes_batch,
)
from coin_behavior_engine.research.nextgen.targets import (
    TARGET_4H_HORIZON_HOURS,
    TARGET_4H_IDENTITY,
    TARGET_4H_UNITS,
    build_forward_volatility_4h_target,
)
from coin_behavior_engine.research.nextgen.training import (
    FittedNextGenModel,
    TrainingConfig,
    TrainingResult,
    fit_volatility_4h_model,
    validate_fitted_model,
)

__all__ = [
    "ARTIFACT_FORMAT_VERSION",
    "DEVELOPMENT_RECOMMENDED_CUTOFF_UTC",
    "FEATURE_COLUMNS",
    "FEATURE_SCHEMA_VERSION",
    "FEATURE_WARMUP_BARS",
    "FittedNextGenModel",
    "ForecastOutput",
    "FrozenRegimeThresholds",
    "MAX_ALLOWED_BAR_CLOSE_UTC",
    "MAX_ALLOWED_BAR_OPEN_UTC",
    "MODEL_IDENTITY",
    "MODEL_STATUS",
    "MODEL_VERSION",
    "MODULE_CAPABILITY_REGISTRY",
    "ModelArtifactError",
    "NextGenInferenceEngine",
    "OutputProvenance",
    "PROTECTED_HOLDOUT_START_UTC",
    "ProtectedDataViolationError",
    "RegimeStatus",
    "SUPPORTED_MARKET",
    "StreamingRegimeClassifier",
    "TARGET_4H_HORIZON_HOURS",
    "TARGET_4H_IDENTITY",
    "TARGET_4H_UNITS",
    "TrainingConfig",
    "TrainingResult",
    "TrainingStatus",
    "build_forward_volatility_4h_target",
    "calibrate_frozen_thresholds",
    "classify_regimes_batch",
    "compute_causal_features",
    "compute_reference_baselines",
    "enforce_protected_data_boundary",
    "fit_volatility_4h_model",
    "get_feature_schema_checksum",
    "load_model_artifact",
    "save_model_artifact",
    "unavailable_module_output",
    "validate_fitted_model",
]
