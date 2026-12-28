"""Batch and Single-Bar Streaming Inference Engine for CBE-NG-0.1.0-DEV.

Guarantees:
- Never requires future targets at inference time.
- Never mutates frozen model weights or silently refits.
- Exact numerical and categorical parity between predict_batch() and sequential predict().
- Explicit provenance on every output (RESEARCH_DEVELOPMENT_ONLY, is_live_prediction=False).
"""

from __future__ import annotations

from typing import List, Optional

import numpy as np
import pandas as pd

from coin_behavior_engine.research.nextgen.contracts import (
    ForecastOutput,
    OutputProvenance,
    RegimeStatus,
)
from coin_behavior_engine.research.nextgen.features import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    compute_causal_features,
    get_feature_schema_checksum,
)
from coin_behavior_engine.research.nextgen.regimes import (
    StreamingRegimeClassifier,
    classify_regimes_batch,
)
from coin_behavior_engine.research.nextgen.training import (
    FittedNextGenModel,
    validate_fitted_model,
)


def _predict_row_raw(model: FittedNextGenModel, x: np.ndarray) -> float:
    if model.estimator_type == "GRADIENT_BOOSTING_TREES":
        te = model.tree_ensemble
        assert te is not None
        pred = float(te["init_pred"])
        lr = float(te["learning_rate"])
        for tr in te["trees"]:
            node = 0
            feat = tr["feature"]
            thresh = tr["threshold"]
            left = tr["children_left"]
            right = tr["children_right"]
            while left[node] != -1:
                if x[feat[node]] <= thresh[node]:
                    node = left[node]
                else:
                    node = right[node]
            pred += lr * float(tr["value"][node])
        return pred
    mean = np.asarray(model.scaler_mean, dtype=np.float64)
    scale = np.asarray(model.scaler_scale, dtype=np.float64)
    coef = np.asarray(model.coefficients, dtype=np.float64)
    x_scaled = (x - mean) / scale
    return float(np.dot(x_scaled, coef) + model.intercept)


def _predict_linear_row(model: FittedNextGenModel, x: np.ndarray) -> float:
    return float(max(0.0, _predict_row_raw(model, x)))


class NextGenInferenceEngine:
    """Read-only inference wrapper around a validated FittedNextGenModel."""

    def __init__(self, model: FittedNextGenModel) -> None:
        ok, msg = validate_fitted_model(model)
        if not ok:
            raise ValueError(f"Cannot initialize inference with invalid model: {msg}")
        self.model = model
        self._schema_checksum = get_feature_schema_checksum()

    def predict_batch(
        self,
        df_ohlcv: pd.DataFrame,
        *,
        enforce_guard: bool = True,
    ) -> List[ForecastOutput]:
        """Run deterministic batch inference over an OHLCV DataFrame (zero targets required)."""
        feat_df = compute_causal_features(df_ohlcv, enforce_guard=enforce_guard)
        reg_df = classify_regimes_batch(feat_df, frozen_thresholds=self.model.frozen_regime_thresholds)

        outputs: List[ForecastOutput] = []
        X_mat = reg_df[list(FEATURE_COLUMNS)].to_numpy(dtype=np.float64)
        avail = reg_df["feature_available"].to_numpy(dtype=bool)

        for i in range(len(reg_df)):
            obs_ts = str(reg_df["observation_timestamp_utc"].iloc[i])
            orig_ts = str(reg_df["forecast_origin_utc"].iloc[i])
            reg_lbl = reg_df["regime_label"].iloc[i]
            reg_stat = str(reg_df["regime_status"].iloc[i])

            if not avail[i] or not np.all(np.isfinite(X_mat[i])):
                outputs.append(
                    ForecastOutput(
                        model_identity=self.model.model_identity,
                        model_artifact_checksum=self.model.artifact_checksum,
                        target_identity=self.model.target_identity,
                        target_units=self.model.target_units,
                        forecast_horizon_hours=self.model.forecast_horizon_hours,
                        observation_timestamp_utc=obs_ts,
                        forecast_origin_utc=orig_ts,
                        data_availability_status="INSUFFICIENT_CONTEXT_OR_MISSING_DATA",
                        feature_schema_version=FEATURE_SCHEMA_VERSION,
                        feature_schema_checksum=self._schema_checksum,
                        output_provenance=OutputProvenance.NOT_AVAILABLE.value,
                        validation_status=self.model.model_status,
                        available=False,
                        value=None,
                        regime_label=None,
                        regime_status=RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value,
                        reason_code="INSUFFICIENT_CAUSAL_CONTEXT",
                    )
                )
                continue

            pred_val = _predict_linear_row(self.model, X_mat[i])
            outputs.append(
                ForecastOutput(
                    model_identity=self.model.model_identity,
                    model_artifact_checksum=self.model.artifact_checksum,
                    target_identity=self.model.target_identity,
                    target_units=self.model.target_units,
                    forecast_horizon_hours=self.model.forecast_horizon_hours,
                    observation_timestamp_utc=obs_ts,
                    forecast_origin_utc=orig_ts,
                    data_availability_status="AVAILABLE",
                    feature_schema_version=FEATURE_SCHEMA_VERSION,
                    feature_schema_checksum=self._schema_checksum,
                    output_provenance=OutputProvenance.FITTED_RESEARCH_MODEL_OUTPUT.value,
                    validation_status=self.model.model_status,
                    available=True,
                    value=pred_val,
                    regime_label=str(reg_lbl) if reg_lbl is not None else None,
                    regime_status=reg_stat,
                    reason_code=None,
                )
            )
        return outputs

    def predict(
        self,
        history_window_ohlcv: pd.DataFrame,
        *,
        enforce_guard: bool = True,
    ) -> ForecastOutput:
        """Context-aware single-bar inference for the latest closed bar in history_window_ohlcv."""
        if history_window_ohlcv is None or len(history_window_ohlcv) == 0:
            raise ValueError("history_window_ohlcv must contain at least 1 closed bar.")
        # Slice only the bounded causal window needed (last 26 bars >= 24h warmup + 1)
        tail_df = history_window_ohlcv.sort_values("open_time").tail(26).reset_index(drop=True)
        feat_df = compute_causal_features(tail_df, enforce_guard=enforce_guard)
        last = feat_df.iloc[-1]
        obs_ts = str(last["observation_timestamp_utc"])
        orig_ts = str(last["forecast_origin_utc"])
        is_avail = bool(last["feature_available"])

        streamer = StreamingRegimeClassifier(frozen_thresholds=self.model.frozen_regime_thresholds)
        reg_dec = streamer.classify_observation(
            vol_24h_pct=None if pd.isna(last["realized_vol_24h_ann_pct"]) else float(last["realized_vol_24h_ann_pct"]),
            mom_24h_pct=None if pd.isna(last["momentum_24h_pct"]) else float(last["momentum_24h_pct"]),
            feature_available=is_avail,
        )

        x = np.array([last[c] for c in FEATURE_COLUMNS], dtype=np.float64)
        if not is_avail or not np.all(np.isfinite(x)):
            return ForecastOutput(
                model_identity=self.model.model_identity,
                model_artifact_checksum=self.model.artifact_checksum,
                target_identity=self.model.target_identity,
                target_units=self.model.target_units,
                forecast_horizon_hours=self.model.forecast_horizon_hours,
                observation_timestamp_utc=obs_ts,
                forecast_origin_utc=orig_ts,
                data_availability_status="INSUFFICIENT_CONTEXT_OR_MISSING_DATA",
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                feature_schema_checksum=self._schema_checksum,
                output_provenance=OutputProvenance.NOT_AVAILABLE.value,
                validation_status=self.model.model_status,
                available=False,
                value=None,
                regime_label=None,
                regime_status=RegimeStatus.NOT_AVAILABLE_INSUFFICIENT_CONTEXT.value,
                reason_code="INSUFFICIENT_CAUSAL_CONTEXT",
            )

        pred_val = _predict_linear_row(self.model, x)
        return ForecastOutput(
            model_identity=self.model.model_identity,
            model_artifact_checksum=self.model.artifact_checksum,
            target_identity=self.model.target_identity,
            target_units=self.model.target_units,
            forecast_horizon_hours=self.model.forecast_horizon_hours,
            observation_timestamp_utc=obs_ts,
            forecast_origin_utc=orig_ts,
            data_availability_status="AVAILABLE",
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            feature_schema_checksum=self._schema_checksum,
            output_provenance=OutputProvenance.FITTED_RESEARCH_MODEL_OUTPUT.value,
            validation_status=self.model.model_status,
            available=True,
            value=pred_val,
            regime_label=reg_dec.regime_label,
            regime_status=reg_dec.regime_status,
            reason_code=None,
        )
