"""Fail-Closed Training Contract for CBE-NG-0.1.0-DEV (Fixes Defect B by Design).

Guarantees:
- Missing target -> FAILED_MISSING_REQUIRED_TARGET (never silently skips fitting).
- Empty or non-finite fitted parameters -> FAILED_EMPTY_MODEL_ARTIFACT.
- Protected holdout timestamps rejected before training.
- Deterministic Ridge regression (fixed alpha=100.0, StandardScaler) with explicit
  inspectable numerical parameters (coefficients, intercept, scaler_mean, scaler_scale).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import platform
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import ElasticNet, Ridge
from sklearn.preprocessing import StandardScaler

from coin_behavior_engine.research.nextgen.contracts import (
    ARTIFACT_FORMAT_VERSION,
    MODEL_IDENTITY,
    MODEL_STATUS,
    MODEL_VERSION,
    TrainingStatus,
)
from coin_behavior_engine.research.nextgen.data_guard import (
    MAX_ALLOWED_BAR_OPEN_UTC,
    ProtectedDataViolationError,
    enforce_protected_data_boundary,
)
from coin_behavior_engine.research.nextgen.features import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    get_feature_schema_checksum,
)
from coin_behavior_engine.research.nextgen.regimes import (
    FrozenRegimeThresholds,
    calibrate_frozen_thresholds,
)
from coin_behavior_engine.research.nextgen.targets import (
    SUPPORTED_HORIZONS,
    TARGET_4H_HORIZON_HOURS,
    TARGET_4H_IDENTITY,
    TARGET_4H_UNITS,
)

MIN_TRAINING_SAMPLES = 100


SUPPORTED_ESTIMATOR_TYPES = (
    "RIDGE_STANDARDIZED",
    "ELASTIC_NET_STANDARDIZED",
    "GRADIENT_BOOSTING_TREES",
)


@dataclass(frozen=True)
class TrainingConfig:
    estimator_type: str = "RIDGE_STANDARDIZED"
    ridge_alpha: float = 100.0
    estimator_params: Optional[Dict[str, Any]] = None
    model_identity: str = MODEL_IDENTITY
    model_status: str = MODEL_STATUS
    random_seed: int = 42
    min_samples: int = MIN_TRAINING_SAMPLES
    training_dataset_identity: str = "UNSPECIFIED_DEV_DATASET"
    training_cutoff_utc: str = "2026-11-15T21:00:00Z"
    source_commit: str = "DEVELOPMENT_WORKTREE"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FittedNextGenModel:
    """Immutable fitted model parameter bundle (strictly separate from training config)."""
    artifact_format_version: str
    model_identity: str
    model_version: str
    model_status: str
    estimator_type: str
    estimator_params: Dict[str, Any]
    feature_names: Tuple[str, ...]
    feature_schema_version: str
    feature_schema_checksum: str
    target_identity: str
    target_units: str
    forecast_horizon_hours: int
    scaler_mean: Tuple[float, ...]
    scaler_scale: Tuple[float, ...]
    coefficients: Tuple[float, ...]
    intercept: float
    frozen_regime_thresholds: FrozenRegimeThresholds
    training_dataset_identity: str
    training_cutoff_utc: str
    max_training_feature_timestamp_utc: str
    max_training_outcome_timestamp_utc: str
    training_sample_count: int
    random_seed: int
    software_versions: Dict[str, str]
    source_commit: str
    created_at_utc: str
    tree_ensemble: Optional[Dict[str, Any]] = None
    artifact_checksum: Optional[str] = None


@dataclass(frozen=True)
class TrainingResult:
    status: TrainingStatus
    model: Optional[FittedNextGenModel]
    reason: str
    sample_count: int = 0


def validate_fitted_model(model: Optional[FittedNextGenModel]) -> Tuple[bool, str]:
    """Strict validation of fitted parameters (rejects empty/NaN/mismatched models)."""
    if model is None:
        return False, "FAILED_EMPTY_MODEL_ARTIFACT: model is None"
    if not model.feature_names or len(model.feature_names) != len(FEATURE_COLUMNS):
        return False, "FAILED_EMPTY_MODEL_ARTIFACT: feature_names missing or wrong length"
    if tuple(model.feature_names) != FEATURE_COLUMNS:
        return False, "FEATURE_ORDERING_MISMATCH"
    if model.feature_schema_version != FEATURE_SCHEMA_VERSION:
        return False, "FEATURE_SCHEMA_VERSION_MISMATCH"
    if model.feature_schema_checksum != get_feature_schema_checksum():
        return False, "FEATURE_SCHEMA_CHECKSUM_MISMATCH"
    if model.estimator_type not in SUPPORTED_ESTIMATOR_TYPES:
        return False, f"UNSUPPORTED_ESTIMATOR_TYPE: {model.estimator_type}"
    expected_target = SUPPORTED_HORIZONS.get(model.forecast_horizon_hours)
    if expected_target is None or model.target_identity != expected_target or model.target_units != TARGET_4H_UNITS:
        return False, "INCOMPATIBLE_TARGET_SPECIFICATION"

    k = len(model.feature_names)
    if model.estimator_type == "GRADIENT_BOOSTING_TREES":
        te = model.tree_ensemble
        if not isinstance(te, dict) or not te.get("trees") or not np.isfinite(te.get("init_pred", np.nan)):
            return False, "FAILED_EMPTY_MODEL_ARTIFACT: missing tree_ensemble"
    else:
        if len(model.coefficients) != k or len(model.scaler_mean) != k or len(model.scaler_scale) != k:
            return False, "FAILED_EMPTY_MODEL_ARTIFACT: coefficient/scaler dimension mismatch"

        arrs = [
            np.asarray(model.coefficients, dtype=np.float64),
            np.asarray(model.scaler_mean, dtype=np.float64),
            np.asarray(model.scaler_scale, dtype=np.float64),
        ]
        if not all(np.all(np.isfinite(a)) for a in arrs) or not np.isfinite(model.intercept):
            return False, "INVALID_NUMERICAL_PARAMETERS"
        if np.any(arrs[2] <= 0.0):
            return False, "INVALID_SCALER_SCALE_NONPOSITIVE"
    if model.training_sample_count < MIN_TRAINING_SAMPLES:
        return False, "INSUFFICIENT_TRAINING_SAMPLES"
    return True, "VALID"


def fit_volatility_model(
    feature_df: pd.DataFrame,
    target_df: Optional[pd.DataFrame],
    config: TrainingConfig,
    *,
    horizon_hours: int = TARGET_4H_HORIZON_HOURS,
) -> TrainingResult:
    """Fail-closed training pipeline for CBE-NG multi-horizon (4h/12h/24h) volatility estimators."""
    if horizon_hours not in SUPPORTED_HORIZONS:
        return TrainingResult(
            TrainingStatus.FAILED_INVALID_INPUT,
            None,
            f"Unsupported horizon_hours={horizon_hours}; supported={sorted(SUPPORTED_HORIZONS)}",
        )
    target_col = SUPPORTED_HORIZONS[horizon_hours]

    # 1. Protected data boundary check
    try:
        enforce_protected_data_boundary(
            feature_df,
            max_allowed_open_utc=min(MAX_ALLOWED_BAR_OPEN_UTC, config.training_cutoff_utc),
            context=f"fit_volatility_model:h={horizon_hours}:features",
        )
    except ProtectedDataViolationError as exc:
        return TrainingResult(TrainingStatus.FAILED_PROTECTED_DATA_VIOLATION, None, str(exc))

    # 2. Target presence & alignment checks (Fixes Defect B by design)
    if target_df is None or len(target_df) == 0 or target_col not in target_df.columns:
        return TrainingResult(
            TrainingStatus.FAILED_MISSING_REQUIRED_TARGET,
            None,
            f"Required target column '{target_col}' missing or empty.",
        )

    for col in FEATURE_COLUMNS:
        if col not in feature_df.columns:
            return TrainingResult(
                TrainingStatus.FAILED_INVALID_INPUT,
                None,
                f"Required feature column '{col}' missing.",
            )

    if len(feature_df) != len(target_df) or not np.array_equal(
        feature_df["open_time"].to_numpy(), target_df["open_time"].to_numpy()
    ):
        return TrainingResult(
            TrainingStatus.FAILED_INVALID_INPUT,
            None,
            "Feature and target DataFrames are not 1-to-1 aligned on open_time.",
        )

    # 3. Verify all training outcomes complete at or before training_cutoff_utc
    cutoff_ts = pd.Timestamp(config.training_cutoff_utc)
    eligible = (
        feature_df["feature_available"].to_numpy(dtype=bool)
        & target_df["target_available"].to_numpy(dtype=bool)
    )
    if "outcome_completion_utc" in target_df.columns:
        comp_ts = pd.to_datetime(target_df["outcome_completion_utc"], utc=True, errors="coerce")
        eligible &= comp_ts.notna().to_numpy() & (comp_ts <= cutoff_ts).to_numpy()

    n_valid = int(np.sum(eligible))
    if n_valid < config.min_samples:
        return TrainingResult(
            TrainingStatus.FAILED_INSUFFICIENT_SAMPLES,
            None,
            f"Only {n_valid} eligible aligned samples; minimum required is {config.min_samples}.",
            sample_count=n_valid,
        )

    X = feature_df.loc[eligible, list(FEATURE_COLUMNS)].to_numpy(dtype=np.float64)
    y = target_df.loc[eligible, target_col].to_numpy(dtype=np.float64)
    if not (np.all(np.isfinite(X)) and np.all(np.isfinite(y))):
        return TrainingResult(
            TrainingStatus.FAILED_INVALID_INPUT,
            None,
            "Non-finite feature or target values in eligible training rows.",
        )

    ep = dict(config.estimator_params or {})
    tree_ensemble: Optional[Dict[str, Any]] = None

    if config.estimator_type == "RIDGE_STANDARDIZED":
        alpha = float(ep.get("ridge_alpha", config.ridge_alpha))
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        scales = np.where(scaler.scale_ > 0.0, scaler.scale_, 1.0)
        est = Ridge(alpha=alpha, random_state=int(config.random_seed))
        est.fit(X_scaled, y)
        s_mean = tuple(float(v) for v in scaler.mean_)
        s_scale = tuple(float(v) for v in scales)
        coefs = tuple(float(v) for v in est.coef_)
        intercept = float(est.intercept_)
        ep_recorded = {"ridge_alpha": alpha}
    elif config.estimator_type == "ELASTIC_NET_STANDARDIZED":
        alpha = float(ep.get("alpha", 0.01))
        l1_ratio = float(ep.get("l1_ratio", 0.5))
        max_iter = int(ep.get("max_iter", 5000))
        tol = float(ep.get("tol", 1e-6))
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        scales = np.where(scaler.scale_ > 0.0, scaler.scale_, 1.0)
        est = ElasticNet(alpha=alpha, l1_ratio=l1_ratio, max_iter=max_iter, tol=tol, random_state=int(config.random_seed))
        est.fit(X_scaled, y)
        s_mean = tuple(float(v) for v in scaler.mean_)
        s_scale = tuple(float(v) for v in scales)
        coefs = tuple(float(v) for v in est.coef_)
        intercept = float(est.intercept_)
        ep_recorded = {"alpha": alpha, "l1_ratio": l1_ratio, "max_iter": max_iter, "tol": tol}
    elif config.estimator_type == "GRADIENT_BOOSTING_TREES":
        n_est = int(ep.get("n_estimators", 50))
        max_d = int(ep.get("max_depth", 2))
        lr = float(ep.get("learning_rate", 0.05))
        est = GradientBoostingRegressor(
            n_estimators=n_est,
            max_depth=max_d,
            learning_rate=lr,
            random_state=int(config.random_seed),
        )
        est.fit(X, y)
        init_pred = float(est.init_.constant_[0][0])
        trees_json = []
        for stage in est.estimators_:
            tr = stage[0].tree_
            trees_json.append({
                "feature": [int(v) for v in tr.feature.tolist()],
                "threshold": [float(v) for v in tr.threshold.tolist()],
                "children_left": [int(v) for v in tr.children_left.tolist()],
                "children_right": [int(v) for v in tr.children_right.tolist()],
                "value": [float(v[0][0]) for v in tr.value.tolist()],
            })
        tree_ensemble = {"init_pred": init_pred, "learning_rate": lr, "trees": trees_json}
        s_mean = tuple(0.0 for _ in FEATURE_COLUMNS)
        s_scale = tuple(1.0 for _ in FEATURE_COLUMNS)
        coefs = tuple(0.0 for _ in FEATURE_COLUMNS)
        intercept = init_pred
        ep_recorded = {"n_estimators": n_est, "max_depth": max_d, "learning_rate": lr}
    else:
        return TrainingResult(
            TrainingStatus.FAILED_INVALID_INPUT,
            None,
            f"Unsupported estimator_type: {config.estimator_type}",
            sample_count=n_valid,
        )

    # Calibrate frozen regime thresholds on the exact eligible training prefix
    frozen_thresholds = calibrate_frozen_thresholds(feature_df.loc[eligible])

    max_feat_ts = pd.to_datetime(feature_df.loc[eligible, "open_time"], unit="ms", utc=True).max()
    if "outcome_completion_utc" in target_df.columns:
        max_out_ts = pd.to_datetime(target_df.loc[eligible, "outcome_completion_utc"], utc=True).max()
    else:
        max_out_ts = max_feat_ts + pd.Timedelta(hours=horizon_hours + 1)

    model = FittedNextGenModel(
        artifact_format_version=ARTIFACT_FORMAT_VERSION,
        model_identity=config.model_identity,
        model_version=MODEL_VERSION,
        model_status=config.model_status,
        estimator_type=config.estimator_type,
        estimator_params=ep_recorded,
        feature_names=tuple(FEATURE_COLUMNS),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_schema_checksum=get_feature_schema_checksum(),
        target_identity=target_col,
        target_units=TARGET_4H_UNITS,
        forecast_horizon_hours=int(horizon_hours),
        scaler_mean=s_mean,
        scaler_scale=s_scale,
        coefficients=coefs,
        intercept=intercept,
        frozen_regime_thresholds=frozen_thresholds,
        training_dataset_identity=config.training_dataset_identity,
        training_cutoff_utc=config.training_cutoff_utc,
        max_training_feature_timestamp_utc=max_feat_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        max_training_outcome_timestamp_utc=max_out_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        training_sample_count=n_valid,
        random_seed=int(config.random_seed),
        software_versions={
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
        },
        source_commit=config.source_commit,
        created_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        tree_ensemble=tree_ensemble,
    )

    ok, msg = validate_fitted_model(model)
    if not ok:
        return TrainingResult(TrainingStatus.FAILED_EMPTY_MODEL_ARTIFACT, None, msg, sample_count=n_valid)

    return TrainingResult(TrainingStatus.SUCCESS, model, "TRAINING_VERIFIED", sample_count=n_valid)


def fit_volatility_4h_model(
    feature_df: pd.DataFrame,
    target_df: Optional[pd.DataFrame],
    config: TrainingConfig,
) -> TrainingResult:
    """Fail-closed training pipeline for CBE-NG 4h volatility estimator — preserved unchanged."""
    return fit_volatility_model(feature_df, target_df, config, horizon_hours=TARGET_4H_HORIZON_HOURS)
