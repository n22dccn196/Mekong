"""Fail-closed recursive forecast paths for engineering and authorized serving."""
from __future__ import annotations
import math
from datetime import datetime
from typing import Any
import pandas as pd
from mekong_mlops.alerts import UNIT_TO_METRES
from mekong_mlops.features import MINIMUM_HISTORY_OBSERVATIONS
from mekong_mlops.inference import ForecastInputError, predict_from_observations
from mekong_mlops.schema import DataContractError, normalize_frame
def _blocked_bands() -> dict[str, dict[str, Any]]:
    return {
        level: {"status": "NOT_CALIBRATED", "display_allowed": False}
        for level in ("80", "95")
    }
def _empty_crossing(status: str, reason: str | None = None) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "forecast_crossing_at": None,
        "forecast_horizon_minutes": None,
        "bracket_start_at": None,
        "bracket_end_at": None,
    }
def _base_result(
    station_id: str,
    origin: pd.Timestamp,
    source_type: str,
    live_proof_verified: bool,
    horizons: list[int],
) -> dict[str, Any]:
    return {
        "status": "INSUFFICIENT_DATA",
        "reason": None,
        "station_id": station_id,
        "forecast_origin_at": origin.isoformat(),
        "source_type": source_type,
        "is_live_telemetry": source_type == "real" and live_proof_verified,
        "method": "recursive_one_step",
        "requested_horizon_steps": horizons,
        "forecast_path": [],
        "missing_data": {
            "status": "NOT_CHECKED",
            "required_observations": MINIMUM_HISTORY_OBSERVATIONS,
            "missing_observation_times_utc": [],
            "imputation": "NONE",
        },
        "observed_threshold_exceedance": "UNKNOWN",
        "first_forecast_crossing": _empty_crossing("NOT_RUN"),
        "threshold_exceedance_probability": {
            "status": "NOT_CALIBRATED",
            "probability": None,
            "display_allowed": False,
        },
    }
def _threshold_in_metres(
    threshold: dict[str, Any] | None,
    station_vertical_datum: str | None,
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(threshold, dict):
        return None, "VERIFIED_THRESHOLD_MISSING"
    raw_value = threshold.get("value")
    if isinstance(raw_value, bool):
        return None, "VERIFIED_THRESHOLD_METADATA_INCOMPLETE"
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None, "VERIFIED_THRESHOLD_METADATA_INCOMPLETE"
    factor = UNIT_TO_METRES.get(str(threshold.get("unit", "")).strip().lower())
    source = str(threshold.get("source", "")).strip()
    version = str(threshold.get("version", "")).strip()
    datum = str(threshold.get("vertical_datum", "")).strip()
    if (
        not math.isfinite(value)
        or factor is None
        or not source
        or not version
        or not datum
        or datum != str(station_vertical_datum or "").strip()
    ):
        return None, "VERIFIED_THRESHOLD_METADATA_INCOMPLETE"
    return {
        "value_m": value * factor,
        "source": source,
        "version": version,
        "vertical_datum": datum,
    }, None
def _first_crossing(
    origin: pd.Timestamp,
    origin_level_m: float,
    path: list[dict[str, Any]],
    threshold_m: dict[str, Any] | None,
    threshold_error: str | None,
) -> dict[str, Any]:
    if threshold_m is None:
        return _empty_crossing("HIDDEN_MISSING_METADATA", threshold_error)
    level = float(threshold_m["value_m"])
    if origin_level_m >= level:
        return {
            **_empty_crossing("NOT_APPLICABLE_ALREADY_ABOVE"),
            "observed_at_origin": origin.isoformat(),
            "observed_threshold_exceedance": "EXCEEDED",
        }
    previous_at = origin
    for point in path:
        if float(point["predicted_water_level"]) >= level:
            return {
                "status": "FORECAST_CROSSING",
                "reason": None,
                "forecast_crossing_at": point["target_at"],
                "forecast_horizon_minutes": point["forecast_horizon_minutes"],
                "bracket_start_at": previous_at.isoformat(),
                "bracket_end_at": point["target_at"],
                "crossing_method": "first discrete forecast step at or above threshold; no interpolation",
                "threshold": threshold_m,
            }
        previous_at = pd.Timestamp(point["target_at"])
    return {
        **_empty_crossing("NO_CROSSING_IN_FORECAST_HORIZON"),
        "threshold": threshold_m,
        "searched_through": path[-1]["target_at"] if path else None,
        "crossing_method": "discrete forecast steps; no interpolation",
    }
def predict_trajectory_from_observations(
    *,
    station_id: str,
    forecast_at: datetime | pd.Timestamp,
    observations: list[dict[str, Any]] | pd.DataFrame,
    artifact: dict[str, Any],
    horizon_steps: list[int],
    threshold: dict[str, Any] | None = None,
    station_vertical_datum: str | None = None,
    live_proof_verified: bool = False,
) -> dict[str, Any]:
    """Generate a recursive one-step path without filling missing observations.
    Real-source paths must separately pass a time-split evaluation before an
    API route may serve them.
    """
    station_id = str(station_id).strip()
    if not station_id:
        raise ForecastInputError("station_id must not be empty")
    origin = pd.Timestamp(forecast_at)
    if origin.tzinfo is None or origin.utcoffset() is None:
        raise ForecastInputError("forecast_at must include a timezone")
    origin = origin.tz_convert("UTC")
    if not horizon_steps or any(
        isinstance(step, bool) or not isinstance(step, int) or step <= 0
        for step in horizon_steps
    ):
        raise ForecastInputError("horizon_steps must contain positive integers")
    if len(set(horizon_steps)) != len(horizon_steps):
        raise ForecastInputError("horizon_steps must not contain duplicates")
    horizons = sorted(horizon_steps)
    if horizons[-1] > 96:
        raise ForecastInputError("horizon_steps must not exceed 96")
    source_type = str(artifact.get("source_type", "UNKNOWN"))
    frequency = artifact.get("frequency_minutes")
    if not isinstance(frequency, int) or frequency <= 0:
        raise ForecastInputError("artifact frequency_minutes must be positive")
    result = _base_result(station_id, origin, source_type, live_proof_verified, horizons)
    if artifact.get("horizon_steps") != 1:
        result.update(status="MODEL_INCOMPATIBLE", reason="RECURSIVE_PATH_REQUIRES_ONE_STEP_ARTIFACT")
        result["missing_data"]["status"] = "NOT_APPLICABLE"
        return result
    raw = observations.copy() if isinstance(observations, pd.DataFrame) else pd.DataFrame(observations)
    if "station_id" not in raw.columns:
        raw["station_id"] = station_id
    try:
        normalized = normalize_frame(raw, expected_cadence_minutes=frequency)
    except DataContractError as exc:
        raise ForecastInputError(str(exc)) from exc
    series = normalized.frame.loc[normalized.frame["station_id"].eq(station_id)].copy()
    if series.empty:
        result.update(reason="NO_USABLE_OBSERVATIONS")
        result["missing_data"]["status"] = "MISSING"
        result["first_forecast_crossing"] = _empty_crossing("BLOCKED_MISSING_DATA", result["reason"])
        result["threshold_exceedance_probability"]["status"] = "BLOCKED_MISSING_DATA"
        return result
    if len(series) != len(normalized.frame):
        raise ForecastInputError("All observations must match the requested station_id")
    if (series["timestamp"] > origin).any():
        raise ForecastInputError("Observations after forecast_at are not allowed")
    if series["timestamp"].max() != origin:
        result.update(reason="LATEST_OBSERVATION_MUST_EQUAL_FORECAST_ORIGIN")
        result["missing_data"]["status"] = "MISSING"
        result["first_forecast_crossing"] = _empty_crossing("BLOCKED_MISSING_DATA", result["reason"])
        result["threshold_exceedance_probability"]["status"] = "BLOCKED_MISSING_DATA"
        return result
    cadence = pd.Timedelta(minutes=frequency)
    observed_times = set(series["timestamp"].tolist())
    required_times = [origin - offset * cadence for offset in range(MINIMUM_HISTORY_OBSERVATIONS)]
    missing_times = sorted(timestamp for timestamp in required_times if timestamp not in observed_times)
    result["missing_data"].update(
        status="COMPLETE" if not missing_times else "MISSING",
        available_required_observations=MINIMUM_HISTORY_OBSERVATIONS - len(missing_times),
        missing_observation_count=len(missing_times),
        missing_observation_times_utc=[timestamp.isoformat() for timestamp in missing_times[:10]],
        cadence_minutes=frequency,
    )
    if missing_times:
        result.update(reason="REQUIRED_POINT_IN_TIME_HISTORY_HAS_GAPS")
        result["first_forecast_crossing"] = _empty_crossing("BLOCKED_MISSING_DATA", result["reason"])
        result["threshold_exceedance_probability"]["status"] = "BLOCKED_MISSING_DATA"
        return result
    origin_level = float(series.loc[series["timestamp"].eq(origin), "water_level"].iloc[-1])
    threshold_m, threshold_error = _threshold_in_metres(threshold, station_vertical_datum)
    if threshold_m is None:
        result["first_forecast_crossing"] = _empty_crossing("HIDDEN_MISSING_METADATA", threshold_error)
        result["threshold_exceedance_probability"]["status"] = "HIDDEN_MISSING_METADATA"
    else:
        result["threshold"] = threshold_m
        result["observed_threshold_exceedance"] = "EXCEEDED" if origin_level >= threshold_m["value_m"] else "BELOW_THRESHOLD"
        result["threshold_exceedance_probability"] = {
            "status": "NOT_CALIBRATED",
            "probability": None,
            "display_allowed": False,
            "method": None,
        }
    working = series.copy()
    maximum = horizons[-1]
    path: list[dict[str, Any]] = []
    current_at = origin
    delta = pd.Timedelta(minutes=frequency)
    for step in range(1, maximum + 1):
        try:
            one_step = predict_from_observations(
                station_id=station_id,
                forecast_at=current_at,
                observations=working,
                artifact=artifact,
            )
        except (DataContractError, ForecastInputError) as exc:
            result.update(status="INSUFFICIENT_DATA", reason=str(exc), forecast_path=path)
            result["first_forecast_crossing"] = _empty_crossing("BLOCKED_MISSING_DATA", "PATH_GENERATION_STOPPED")
            result["threshold_exceedance_probability"]["status"] = "BLOCKED_MISSING_DATA"
            return result
        target_at = pd.Timestamp(one_step["target_at"])
        expected_target = origin + step * delta
        predicted = float(one_step["predicted_water_level"])
        if target_at != expected_target or not math.isfinite(predicted):
            result.update(status="MODEL_OUTPUT_INVALID", reason="NONFINITE_OR_MISALIGNED_MODEL_OUTPUT", forecast_path=path)
            result["first_forecast_crossing"] = _empty_crossing("BLOCKED_MISSING_DATA", result["reason"])
            result["threshold_exceedance_probability"]["status"] = "BLOCKED_MISSING_DATA"
            return result
        point = {
            "forecast_origin_at": origin.isoformat(),
            "target_at": target_at.isoformat(),
            "horizon_steps": step,
            "forecast_horizon_minutes": step * frequency,
            "predicted_water_level": predicted,
            "unit": "m",
            "model_version": artifact.get("model_version"),
            "data_version": artifact.get("data_version"),
            "source_type": source_type,
            "is_live_telemetry": source_type == "real" and live_proof_verified,
            "prediction_intervals": _blocked_bands(),
            "threshold_exceedance_probability": {
                "status": "NOT_CALIBRATED" if threshold_m is not None else "HIDDEN_MISSING_METADATA",
                "probability": None,
                "display_allowed": False,
            },
        }
        point["predicted_threshold_state"] = (
            "EXCEEDED" if predicted >= threshold_m["value_m"] else "BELOW_THRESHOLD"
        ) if threshold_m is not None else "HIDDEN_MISSING_METADATA"
        path.append(point)
        current_at = target_at
        working = pd.concat(
            [
                working,
                pd.DataFrame([{
                    "station_id": station_id,
                    "timestamp": target_at,
                    "water_level": predicted,
                    "unit": "m",
                }]),
            ],
            ignore_index=True,
        )
    result.update(status="READY", reason=None, forecast_path=path)
    if threshold_m is not None:
        result["first_forecast_crossing"] = _first_crossing(
            origin, origin_level, path, threshold_m, None
        )
    return result
