"""Non-Executable Atomic Model Persistence and Strict Loading for CBE-NG-0.1.0-DEV.

Uses inspectable JSON metadata + numeric arrays (zero pickle/joblib execution risk),
atomic write-and-replace, and strict SHA-256 + schema + parameter integrity checks.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict

from coin_behavior_engine.research.nextgen.contracts import (
    ARTIFACT_FORMAT_VERSION,
    MODEL_IDENTITY,
)
from coin_behavior_engine.research.nextgen.regimes import FrozenRegimeThresholds
from coin_behavior_engine.research.nextgen.training import (
    FittedNextGenModel,
    validate_fitted_model,
)


class ModelArtifactError(ValueError):
    """Raised whenever saving or loading a model artifact fails integrity validation."""


def _model_to_canonical_payload(model: FittedNextGenModel) -> Dict[str, Any]:
    return {
        "artifact_format_version": model.artifact_format_version,
        "model_identity": model.model_identity,
        "model_version": model.model_version,
        "model_status": model.model_status,
        "estimator_type": model.estimator_type,
        "estimator_params": model.estimator_params,
        "feature_names": list(model.feature_names),
        "feature_schema_version": model.feature_schema_version,
        "feature_schema_checksum": model.feature_schema_checksum,
        "target_identity": model.target_identity,
        "target_units": model.target_units,
        "forecast_horizon_hours": model.forecast_horizon_hours,
        "parameters": {
            "scaler_mean": list(model.scaler_mean),
            "scaler_scale": list(model.scaler_scale),
            "coefficients": list(model.coefficients),
            "intercept": model.intercept,
            "tree_ensemble": model.tree_ensemble,
        },
        "frozen_regime_thresholds": model.frozen_regime_thresholds.to_dict(),
        "training_provenance": {
            "training_dataset_identity": model.training_dataset_identity,
            "training_cutoff_utc": model.training_cutoff_utc,
            "max_training_feature_timestamp_utc": model.max_training_feature_timestamp_utc,
            "max_training_outcome_timestamp_utc": model.max_training_outcome_timestamp_utc,
            "training_sample_count": model.training_sample_count,
            "random_seed": model.random_seed,
            "software_versions": model.software_versions,
            "source_commit": model.source_commit,
            "created_at_utc": model.created_at_utc,
        },
    }


def compute_payload_checksum(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def save_model_artifact(model: FittedNextGenModel, artifact_dir: Path) -> Path:
    """Atomically write validated model artifact JSON + checksum to artifact_dir."""
    ok, msg = validate_fitted_model(model)
    if not ok:
        raise ModelArtifactError(f"Cannot save invalid model: {msg}")

    out_dir = Path(artifact_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target_path = out_dir / "cbe_ng_model_artifact.json"

    payload = _model_to_canonical_payload(model)
    checksum = compute_payload_checksum(payload)
    envelope = {
        "artifact_checksum_sha256": checksum,
        "payload": payload,
    }
    serialized = json.dumps(envelope, indent=2, sort_keys=True)

    # Atomic write via temporary file in the same directory
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_cbe_ng_", suffix=".json", dir=str(out_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(serialized)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise

    return target_path


def load_model_artifact(
    artifact_path: Path,
    *,
    expected_horizon_hours: int | None = None,
) -> FittedNextGenModel:
    """Strictly validate and load a persisted CBE-NG model artifact (zero silent fallback)."""
    path = Path(artifact_path)
    if path.is_dir():
        path = path / "cbe_ng_model_artifact.json"
    if not path.exists():
        raise ModelArtifactError(f"MISSING_ARTIFACT: {path}")

    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ModelArtifactError(f"CORRUPTED_JSON_ARTIFACT: {exc}") from exc

    if not isinstance(envelope, dict) or "artifact_checksum_sha256" not in envelope or "payload" not in envelope:
        raise ModelArtifactError("INCOMPLETE_ARTIFACT_ENVELOPE")

    payload = envelope["payload"]
    expected_sha = envelope["artifact_checksum_sha256"]
    actual_sha = compute_payload_checksum(payload)
    if actual_sha != expected_sha:
        raise ModelArtifactError(
            f"ARTIFACT_CHECKSUM_MISMATCH: expected={expected_sha}, actual={actual_sha}"
        )

    if payload.get("artifact_format_version") != ARTIFACT_FORMAT_VERSION:
        raise ModelArtifactError(f"UNSUPPORTED_ARTIFACT_VERSION: {payload.get('artifact_format_version')}")
    allowed_identities = (
        MODEL_IDENTITY,
        "CBE-NG-0.2.0-RESEARCH-CANDIDATE",
        "CBE-NG-H12-0.1.0-RESEARCH",
        "CBE-NG-H24-0.1.0-RESEARCH",
    )
    if payload.get("model_identity") not in allowed_identities:
        raise ModelArtifactError(f"UNSUPPORTED_MODEL_IDENTITY: {payload.get('model_identity')}")

    params = payload.get("parameters") or {}
    prov = payload.get("training_provenance") or {}
    th = payload.get("frozen_regime_thresholds") or {}
    if not params or (not params.get("coefficients") and not params.get("tree_ensemble")):
        raise ModelArtifactError("EMPTY_FITTED_MODEL_PARAMETERS")

    try:
        model = FittedNextGenModel(
            artifact_format_version=payload["artifact_format_version"],
            model_identity=payload["model_identity"],
            model_version=payload["model_version"],
            model_status=payload["model_status"],
            estimator_type=payload["estimator_type"],
            estimator_params=dict(payload["estimator_params"]),
            feature_names=tuple(payload["feature_names"]),
            feature_schema_version=payload["feature_schema_version"],
            feature_schema_checksum=payload["feature_schema_checksum"],
            target_identity=payload["target_identity"],
            target_units=payload["target_units"],
            forecast_horizon_hours=int(payload["forecast_horizon_hours"]),
            scaler_mean=tuple(float(x) for x in params["scaler_mean"]),
            scaler_scale=tuple(float(x) for x in params["scaler_scale"]),
            coefficients=tuple(float(x) for x in params["coefficients"]),
            intercept=float(params["intercept"]),
            frozen_regime_thresholds=FrozenRegimeThresholds(**th),
            training_dataset_identity=prov["training_dataset_identity"],
            training_cutoff_utc=prov["training_cutoff_utc"],
            max_training_feature_timestamp_utc=prov["max_training_feature_timestamp_utc"],
            max_training_outcome_timestamp_utc=prov["max_training_outcome_timestamp_utc"],
            training_sample_count=int(prov["training_sample_count"]),
            random_seed=int(prov["random_seed"]),
            software_versions=dict(prov["software_versions"]),
            source_commit=prov["source_commit"],
            created_at_utc=prov["created_at_utc"],
            tree_ensemble=params.get("tree_ensemble"),
            artifact_checksum=actual_sha,
        )
    except Exception as exc:
        raise ModelArtifactError(f"MALFORMED_ARTIFACT_FIELDS: {exc}") from exc

    ok, msg = validate_fitted_model(model)
    if not ok:
        raise ModelArtifactError(f"LOADED_MODEL_VALIDATION_FAILED: {msg}")
    if expected_horizon_hours is not None and model.forecast_horizon_hours != int(expected_horizon_hours):
        raise ModelArtifactError(
            f"HORIZON_MISMATCH: expected={expected_horizon_hours}h, actual={model.forecast_horizon_hours}h"
        )

    return model
