"""Shared, point-in-time inference used by batch and HTTP serving."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import joblib
import pandas as pd

from mekong_mlops.features import FEATURE_COLUMNS, _features_for_history
from mekong_mlops.schema import DataContractError, normalize_frame


class ForecastInputError(ValueError):
    """Raised when observations cannot support the requested forecast."""


def load_artifact(path: Path) -> dict:
    artifact = joblib.load(path)
    if not isinstance(artifact, dict):
        raise ValueError("Model artifact must be a mapping")
    required = {
        "artifact_schema_version", "model", "model_version", "data_version", "feature_columns",
        "frequency_minutes", "horizon_steps", "unit", "source_type",
    }
    missing = sorted(required - set(artifact))
    if (
        missing
        or artifact.get("artifact_schema_version") != 1
        or artifact.get("feature_columns") != list(FEATURE_COLUMNS)
        or artifact.get("source_type") not in {"fixture", "pilot", "real"}
        or not isinstance(artifact.get("model_version"), str)
        or not hasattr(artifact.get("model"), "predict")
        or not isinstance(artifact.get("frequency_minutes"), int)
        or artifact.get("frequency_minutes", 0) <= 0
        or not isinstance(artifact.get("horizon_steps"), int)
        or artifact.get("horizon_steps", 0) <= 0
    ):
        raise ValueError("Model artifact schema is incomplete or incompatible")
    return artifact


def predict_from_observations(
    *,
    station_id: str,
    forecast_at: datetime | pd.Timestamp,
    observations: list[dict] | pd.DataFrame,
    artifact: dict,
) -> dict:
    if not str(station_id).strip():
        raise ForecastInputError("station_id must not be empty")
    requested_time = pd.Timestamp(forecast_at)
    if requested_time.tzinfo is None:
        raise ForecastInputError("forecast_at must include a timezone")
    requested_time = requested_time.tz_convert("UTC")
    raw = observations.copy() if isinstance(observations, pd.DataFrame) else pd.DataFrame(observations)
    if "station_id" not in raw.columns:
        raw["station_id"] = str(station_id).strip()
    normalized = normalize_frame(raw).frame
    station = normalized.loc[normalized["station_id"].eq(str(station_id).strip())].copy()
    if station.empty:
        raise ForecastInputError("No usable observations for station_id")
    if len(station) != len(normalized):
        raise ForecastInputError("All observations must match the requested station_id")
    if (station["timestamp"] > requested_time).any():
        raise ForecastInputError("Observations after forecast_at are not allowed")
    if station["timestamp"].max() != requested_time:
        raise ForecastInputError("The latest usable observation must equal forecast_at")
    try:
        features = _features_for_history(station, requested_time, int(artifact["frequency_minutes"]))
    except ValueError as exc:
        raise ForecastInputError(str(exc)) from exc
    feature_frame = pd.DataFrame([{name: features[name] for name in FEATURE_COLUMNS}], columns=FEATURE_COLUMNS)
    predicted = float(artifact["model"].predict(feature_frame)[0])
    target_at = requested_time + pd.Timedelta(minutes=int(artifact["frequency_minutes"]) * int(artifact["horizon_steps"]))
    return {
        "station_id": str(station_id).strip(),
        "forecast_at": requested_time.isoformat(),
        "target_at": target_at.isoformat(),
        "predicted_water_level": predicted,
        "unit": artifact["unit"],
        "model_version": artifact["model_version"],
        "data_version": artifact["data_version"],
        "forecast_horizon_minutes": int(artifact["frequency_minutes"]) * int(artifact["horizon_steps"]),
    }
