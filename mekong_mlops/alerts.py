"""Fail-closed riverine warning gates and source-layer classification.

This module never treats a bulletin, replay, or fixture as live telemetry.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LIVE_SOURCE_TYPE = "mrc_authorized_telemetry"
VN_COUNTRY_CODE = "VNM"
REQUIRED_FORECAST_RIGHTS = ("telemetry_read", "forecast_training", "forecast_display")
UNIT_TO_METRES = {"m": 1.0, "meter": 1.0, "meters": 1.0, "cm": 0.01, "mm": 0.001}


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _metres(value: Any, unit: Any) -> float | None:
    number = _finite(value)
    factor = UNIT_TO_METRES.get(str(unit or "").strip().lower())
    return number * factor if number is not None and factor is not None else None


def canonical_bulletin_source_type(value: Any) -> str:
    source_type = str(value or "UNKNOWN")
    return "public_bulletin_fetch" if source_type == "public_bulletin_live" else source_type


def load_vn_station_scope(path: Path) -> dict[str, Any]:
    empty = {
        "authorization_status": "NOT_AUTHORIZED",
        "station_ids": [],
        "stations": [],
        "reason": "MRC_RIGHTS_OR_SCOPE_NOT_VERIFIED",
    }
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {**empty, "reason": "VN_STATION_SCOPE_MISSING_OR_INVALID"}
    if not isinstance(document, dict) or document.get("authorization_status") != "AUTHORIZED":
        return empty
    evidence = document.get("evidence_file")
    if not isinstance(evidence, str) or not Path(evidence).is_absolute() or not Path(evidence).is_file():
        return {**empty, "reason": "MRC_RIGHTS_EVIDENCE_MISSING"}
    rights = document.get("rights")
    if not isinstance(rights, dict) or not all(rights.get(name) is True for name in REQUIRED_FORECAST_RIGHTS):
        return {**empty, "reason": "MRC_TELEMETRY_OR_MODEL_RIGHTS_INCOMPLETE"}
    raw_stations = document.get("stations")
    if not isinstance(raw_stations, list):
        return {**empty, "reason": "VN_STATION_SCOPE_INVALID"}
    stations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_stations:
        if not isinstance(row, dict):
            continue
        station_id = str(row.get("station_id", "")).strip()
        if (
            not station_id
            or station_id in seen
            or row.get("country_code") != VN_COUNTRY_CODE
            or row.get("authorization_status") != "AUTHORIZED"
        ):
            continue
        seen.add(station_id)
        stations.append(row)
    if not stations:
        return {**empty, "reason": "NO_AUTHORIZED_VIETNAM_STATIONS"}
    return {
        "authorization_status": "AUTHORIZED",
        "station_ids": sorted(seen),
        "stations": stations,
        "rights": rights,
        "evidence_status": "PRESENT",
        "reason": None,
    }


def _visible_prediction_intervals(forecast: dict[str, Any] | None) -> dict[str, dict[str, float]]:
    if not isinstance(forecast, dict):
        return {}
    result: dict[str, dict[str, float]] = {}
    intervals = forecast.get("prediction_intervals")
    if not isinstance(intervals, dict):
        return result
    for level in ("80", "95"):
        band = intervals.get(level)
        if not isinstance(band, dict) or band.get("status") != "VERIFIED" or band.get("display_allowed") is not True:
            continue
        lower = _finite(band.get("lower_m"))
        upper = _finite(band.get("upper_m"))
        if lower is not None and upper is not None and lower <= upper:
            result[level] = {"lower_m": lower, "upper_m": upper}
    return result


def evaluate_project_riverine_signal(
    station: dict[str, Any],
    observation: dict[str, Any] | None,
    threshold: dict[str, Any] | None,
    *,
    authorized_station_ids: set[str],
    live_proof_verified: bool,
    now: datetime | None = None,
    forecast: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate observed and forecast crossings only after scoped live proof."""
    station_id = str(station.get("station_id", "")) if isinstance(station, dict) else ""
    blocked = {
        "station_id": station_id or None,
        "status": "LIVE_BLOCKED",
        "reason": "STATION_RIGHTS_OR_MULTI_UPDATE_LIVE_PROOF_MISSING",
        "signals": [],
        "prediction_intervals": {},
    }
    if (
        not isinstance(station, dict)
        or station.get("country_code") != VN_COUNTRY_CODE
        or station.get("authorization_status") != "AUTHORIZED"
        or station_id not in authorized_station_ids
        or not live_proof_verified
    ):
        return blocked
    required_station_fields = ("river_name", "branch", "timezone", "vertical_datum")
    if any(not str(station.get(name, "")).strip() for name in required_station_fields):
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "STATION_TOPOLOGY_OR_DATUM_MISSING"}
    if not isinstance(threshold, dict):
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "VERIFIED_THRESHOLD_MISSING"}
    threshold_m = _metres(threshold.get("value"), threshold.get("unit"))
    threshold_source = str(threshold.get("source", "")).strip()
    threshold_version = str(threshold.get("version", "")).strip()
    threshold_datum = str(threshold.get("vertical_datum", "")).strip()
    if (
        threshold_m is None
        or not threshold_source
        or not threshold_version
        or threshold_datum != str(station.get("vertical_datum"))
    ):
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "VERIFIED_THRESHOLD_METADATA_INCOMPLETE"}
    if not isinstance(observation, dict) or observation.get("source_type") != LIVE_SOURCE_TYPE:
        return blocked
    if observation.get("station_id") != station_id:
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "OBSERVATION_STATION_MISMATCH"}
    if str(observation.get("vertical_datum", "")) != str(station.get("vertical_datum")):
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "OBSERVATION_DATUM_MISMATCH"}
    observed_at = _parse_time(observation.get("observed_at_utc"))
    received_at = _parse_time(observation.get("received_at_utc"))
    observed_m = _metres(observation.get("water_level"), observation.get("unit"))
    cadence = _finite(station.get("cadence_minutes"))
    current_time = _parse_time(now or datetime.now(timezone.utc))
    if observed_at is None or received_at is None or observed_m is None or cadence is None or cadence <= 0 or current_time is None:
        return {**blocked, "status": "HIDDEN_MISSING_METADATA", "reason": "OBSERVATION_TIME_UNIT_OR_CADENCE_INVALID"}
    max_age = timedelta(minutes=cadence * 2)
    age = current_time - observed_at
    if age < timedelta(seconds=-60) or age > max_age or received_at < observed_at - timedelta(seconds=60):
        return {**blocked, "status": "HIDDEN_STALE_DATA", "reason": "OBSERVATION_STALE_OR_TIME_INCONSISTENT"}
    observed_crossed = observed_m >= threshold_m
    result: dict[str, Any] = {
        "station_id": station_id,
        "status": "READY",
        "observed_at_utc": observed_at.isoformat(),
        "received_at_utc": received_at.isoformat(),
        "threshold": {
            "value_m": threshold_m,
            "source": threshold_source,
            "version": threshold_version,
            "vertical_datum": threshold_datum,
        },
        "observed_threshold_exceedance": "EXCEEDED" if observed_crossed else "BELOW_THRESHOLD",
        "forecast_threshold_exceedance": "NOT_RUN",
        "signals": [],
        "prediction_intervals": {},
    }
    if observed_crossed:
        result["signals"].append({
            "type": "observed_threshold_exceedance",
            "source_type": LIVE_SOURCE_TYPE,
            "observed_at_utc": observed_at.isoformat(),
            "threshold_source": threshold_source,
            "threshold_version": threshold_version,
        })
    if forecast is None:
        return result
    issue_at = _parse_time(forecast.get("issued_at_utc"))
    target_at = _parse_time(forecast.get("target_at_utc"))
    available_at = _parse_time(forecast.get("data_available_at_utc"))
    forecast_input_at = _parse_time(forecast.get("latest_observation_at_utc"))
    forecast_m = _metres(forecast.get("water_level"), forecast.get("unit"))
    forecast_datum = str(forecast.get("vertical_datum", ""))
    valid_forecast = bool(
        forecast.get("model_status") == "VERIFIED"
        and forecast.get("trained_on_authorized_data") is True
        and str(forecast.get("model_version", "")).strip()
        and issue_at is not None
        and target_at is not None
        and available_at is not None
        and forecast_input_at is not None
        and forecast_m is not None
        and forecast_datum == threshold_datum
        and issue_at <= current_time
        and target_at > issue_at
        and available_at <= issue_at
        and forecast_input_at <= issue_at
        and issue_at - forecast_input_at <= max_age
        and current_time - issue_at <= max_age
    )
    if not valid_forecast:
        result["forecast_threshold_exceedance"] = "HIDDEN_UNVERIFIED_OR_STALE_FORECAST"
        return result
    forecast_crossed = forecast_m >= threshold_m
    result["forecast_threshold_exceedance"] = "EXCEEDED" if forecast_crossed else "BELOW_THRESHOLD"
    result["prediction_intervals"] = _visible_prediction_intervals(forecast)
    if forecast_crossed:
        result["signals"].append({
            "type": "forecast_threshold_exceedance",
            "source_type": "verified_project_model",
            "issued_at_utc": issue_at.isoformat(),
            "target_at_utc": target_at.isoformat(),
            "model_version": str(forecast["model_version"]),
            "threshold_source": threshold_source,
            "threshold_version": threshold_version,
        })
    return result


def classify_official_ffg(
    *,
    access_authorized: bool,
    issue_time_utc: Any,
    now: datetime | None = None,
    max_age: timedelta = timedelta(hours=6),
) -> dict[str, Any]:
    if not access_authorized:
        return {"status": "ACCESS_BLOCKED", "issue_time_utc": None}
    issue_at = _parse_time(issue_time_utc)
    current_time = _parse_time(now or datetime.now(timezone.utc))
    if issue_at is None or current_time is None:
        return {"status": "HIDDEN_NO_ISSUE_TIME", "issue_time_utc": None}
    age = current_time - issue_at
    if age < timedelta(seconds=-60) or age > max_age:
        return {"status": "HIDDEN_STALE_OR_INVALID", "issue_time_utc": issue_at.isoformat()}
    return {"status": "AVAILABLE", "issue_time_utc": issue_at.isoformat()}
