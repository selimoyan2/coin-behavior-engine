"""Multi-Scale Causal Feature Architecture NG-FEAT-2.0.0 (Sprint 51)."""

from coin_behavior_engine.research.nextgen.multiscale.engine import (
    MultiScaleCausalFeatureEngine,
    MultiScaleStreamingState,
)
from coin_behavior_engine.research.nextgen.multiscale.schema import (
    ABLATION_SETS_V2,
    FEATURE_COLUMNS_V2,
    FEATURE_DEFINITIONS_V2,
    FEATURE_GROUPS_V2,
    FEATURE_SCHEMA_V2_VERSION,
    HARD_READ_LAYER_BOUNDARY_UTC,
    HOUR_MS,
    MAX_ALLOWED_DEV_BAR_OPEN_UTC,
    MINIMUM_WARMUP_BARS_V2,
    PRE_ASSESSMENT_CUTOFF_UTC,
    get_feature_schema_v2_checksum,
    get_feature_schema_v2_manifest,
)

__all__ = [
    "ABLATION_SETS_V2",
    "FEATURE_COLUMNS_V2",
    "FEATURE_DEFINITIONS_V2",
    "FEATURE_GROUPS_V2",
    "FEATURE_SCHEMA_V2_VERSION",
    "HARD_READ_LAYER_BOUNDARY_UTC",
    "HOUR_MS",
    "MAX_ALLOWED_DEV_BAR_OPEN_UTC",
    "MINIMUM_WARMUP_BARS_V2",
    "PRE_ASSESSMENT_CUTOFF_UTC",
    "MultiScaleCausalFeatureEngine",
    "MultiScaleStreamingState",
    "get_feature_schema_v2_checksum",
    "get_feature_schema_v2_manifest",
]
