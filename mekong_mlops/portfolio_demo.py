"""Read-only portfolio API and live forecast snapshot builder for real MRC telemetry."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import mimetypes
import os
import sqlite3
import statistics
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import joblib
import pandas as pd

from mekong_mlops.features import FEATURE_COLUMNS, _features_for_history
from mekong_mlops.mrc_telemetry_collector import parse_explicit_timestamp, recent_update_proof
from mekong_mlops.mrc_official_forecast import build_public_station_forecast

LOGGER = logging.getLogger("mekong.portfolio")
DEFAULT_ORIGIN = "https://n22dccn196.github.io"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8100
CADENCE_MINUTES = 15
MAX_AGE_MINUTES = CADENCE_MINUTES * 2
HISTORY_LIMIT = 3000
DASHBOARD_HISTORY_LIMIT = 20000
DASHBOARD_MAX_HISTORY_DAYS = 180
STATION_META = {
    "019803": {
        "name": "Tan Chau", "river": "Mekong", "country": "Viet Nam",
        "latitude": 10.80062, "longitude": 105.24802,
        "vertical_datum": "MRC PMFM zero gauge 0 m MSL; Viet Nam datum Hondau",
        "metadata_source": "MRC telemetry catalog; MRC PMFM Hydrological Stations",
    },
    "039801": {
        "name": "Chau Doc", "river": "Bassac", "country": "Viet Nam",
        "latitude": 10.70528, "longitude": 105.13351,
        "vertical_datum": "MRC PMFM zero gauge 0 m MSL; Viet Nam datum Hondau",
        "metadata_source": "MRC telemetry catalog; MRC PMFM Hydrological Stations",
    },
}


def _resolve_benchmark_manifest(rights_path: Path, explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    candidate = rights_path.with_name("benchmark_rights_manifest.json")
    return candidate if candidate.is_file() else rights_path


def _station_scope_metadata(repo_root: Path) -> dict[str, dict[str, Any]]:
    catalog = {station_id: dict(meta) for station_id, meta in STATION_META.items()}
    run_root = repo_root / "artifacts" / "mrc" / "telemetry" / "recent" / "runs"
    try:
        catalog_paths = sorted(
            run_root.glob("*/station_catalog.csv"),
            key=lambda path: path.parent.name,
            reverse=True,
        )
    except OSError:
        catalog_paths = []
    for catalog_path in catalog_paths:
        loaded_rows = 0
        try:
            with catalog_path.open("r", encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    station_id = str(row.get("stationId", "")).strip()
                    if station_id.isdecimal():
                        station_id = station_id.zfill(6)
                    if not station_id:
                        continue
                    previous = catalog.get(station_id, {})
                    country = str(row.get("country") or previous.get("country") or "").strip()
                    role = previous.get("station_role") or (
                        "vietnam_target" if country.casefold() == "viet nam" else "catalog_station"
                    )
                    def number(field: str) -> float | None:
                        try:
                            return float(row.get(field, ""))
                        except (TypeError, ValueError):
                            return previous.get("latitude" if field == "latitude" else "longitude")
                    catalog[station_id] = {
                        **previous,
                        "name": str(row.get("name") or previous.get("name") or station_id),
                        "river": str(row.get("river") or previous.get("river") or "Unknown river"),
                        "country": country or None,
                        "latitude": number("latitude"),
                        "longitude": number("longitude"),
                        "station_role": role,
                        "metadata_source": previous.get("metadata_source") or "MRC recent telemetry station catalog",
                        "catalog_station_type": str(row.get("stationType") or ""),
                        "water_level_sensor": str(row.get("wlSensor", "")).casefold() == "true",
                        "water_level_sensor_type": str(row.get("wlSensorType") or ""),
                        "catalog_parsing_enabled": str(row.get("parsingEnabled", "")).casefold() == "true",
                        "catalog_show_on_website": str(row.get("showOnWebsite", "")).casefold() == "true",
                    }
                    loaded_rows += 1
            if loaded_rows:
                break
        except (OSError, csv.Error):
            continue

    scope_path = repo_root / "reports" / "CURRENT_STATION_SCOPE_AND_RIGHTS_2026-11-22.csv"
    try:
        with scope_path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            for row in rows:
                role = str(row.get("role", ""))
                if role not in {"vietnam_target", "verified_upstream"}:
                    continue
                station_id = str(row.get("station_id", "")).strip()
                if not station_id:
                    continue
                previous = catalog.get(station_id, {})
                def number(field: str) -> float | None:
                    try:
                        value = float(row.get(field, ""))
                    except (TypeError, ValueError):
                        return previous.get("latitude" if field == "latitude" else "longitude")
                    return value
                datum_reference = str(row.get("datum_reference", "")).strip()
                has_datum = bool(datum_reference and not datum_reference.lower().startswith("not "))
                catalog[station_id] = {
                    **previous,
                    "name": str(row.get("name") or previous.get("name") or station_id),
                    "river": str(row.get("river") or previous.get("river") or "Unknown river"),
                    "country": str(row.get("country") or previous.get("country") or "Unknown country"),
                    "latitude": number("latitude"),
                    "longitude": number("longitude"),
                    "vertical_datum": datum_reference if has_datum else previous.get("vertical_datum"),
                    "metadata_source": previous.get("metadata_source") or
                        "MRC station-scope audit using telemetry catalog and official RFMMC crosswalk",
                    "station_role": role,
                    "unit_reference": str(row.get("observed_unit_reference", "")),
                    "unit_metadata_available": str(row.get("unit_metadata", "")).lower() == "true",
                    "datum_metadata_available": str(row.get("datum_metadata", "")).lower() == "true" or has_datum,
                    "timezone_metadata_available": str(row.get("timezone_metadata", "")).lower() == "true",
                    "quality_flags_available": str(row.get("quality_flags", "")).lower() == "true",
                }
    except (OSError, csv.Error):
        return catalog
    return catalog


def _observation_metadata(meta: dict[str, Any], rights: dict[str, Any], db_info: dict[str, Any]) -> dict[str, Any]:
    gaps = []
    if not meta.get("unit_metadata_available"):
        gaps.append("Telemetry JSON omits unit; m is based on the official MRC water-level display reference.")
    if not meta.get("vertical_datum"):
        gaps.append("Vertical datum is not present in the telemetry payload or verified catalog evidence.")
    if not meta.get("timezone_metadata_available"):
        gaps.append("Station-local timezone is not provided; source timestamps are retained in UTC.")
    if not db_info.get("quality_flags_available"):
        gaps.append("Telemetry response does not provide quality flags.")
    return {
        "unit": rights.get("unit"),
        "unit_reference": meta.get("unit_reference") or "Unit source not verified.",
        "unit_present_in_telemetry": bool(meta.get("unit_metadata_available")),
        "vertical_datum": meta.get("vertical_datum"),
        "vertical_datum_status": "VERIFIED_SOURCE" if meta.get("vertical_datum") else "NOT_AVAILABLE",
        "station_timezone": rights.get("station_timezones", {}).get(str(meta.get("station_id", ""))),
        "measurement_timezone": "UTC (source timestamps carry Z)",
        "station_timezone_metadata_available": bool(meta.get("timezone_metadata_available")),
        "quality_flags_available": bool(db_info.get("quality_flags_available")),
        "metadata_source": meta.get("metadata_source"),
        "gaps": gaps,
    }



def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _load_json(path: Path) -> dict[str, Any]:
    for attempt in range(8):
        try:
            raw = path.read_text(encoding="utf-8-sig")
            break
        except (FileNotFoundError, PermissionError):
            if attempt == 7:
                raise
            time.sleep(min(0.005 * (2 ** attempt), 0.05))
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return value


def _atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(10):
            try:
                os.replace(temporary_path, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(min(0.005 * (2 ** attempt), 0.05))
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_station_records(db_path: Path, station_id: str, limit: int = HISTORY_LIMIT) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not db_path.is_file():
        return [], {"status": "NO_DATABASE", "latest_pull": None}
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=10) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        rows = db.execute(
            """SELECT observed_at_utc,fields_json,last_received_at_utc,source_url
               FROM observations WHERE station_id=?
               ORDER BY observed_at_utc DESC LIMIT ?""",
            (station_id, int(limit)),
        ).fetchall()
        pull = db.execute(
            """SELECT retrieved_at_utc,status,http_status,latest_observed_at_utc,error_type
               FROM pulls WHERE station_id=?
               ORDER BY retrieved_at_utc DESC,id DESC LIMIT 1""",
            (station_id,),
        ).fetchone()
    output: list[dict[str, Any]] = []
    metadata_ok = True
    quality_flags_available = False
    for row in reversed(rows):
        try:
            fields = json.loads(row["fields_json"])
            observed = _parse_utc(row["observed_at_utc"])
            source_timestamp = fields.get("d")
            if not source_timestamp or _parse_utc(str(source_timestamp)) != observed:
                metadata_ok = False
                continue
            value = fields.get("w")
            if isinstance(value, bool) or value is None or not math.isfinite(float(value)):
                metadata_ok = False
                continue
            reported_unit = fields.get("unit")
            if reported_unit is not None and str(reported_unit).strip().casefold() not in {"m", "meter", "metre", "meters", "metres"}:
                metadata_ok = False
                continue
            quality_flags_available = quality_flags_available or any(
                any(token in str(key).casefold() for token in ("quality", "flag", "qc"))
                for key in fields
            )
            output.append({
                "timestamp": observed,
                "water_level": float(value),
                "received_at_utc": row["last_received_at_utc"],
                "source_url": row["source_url"],
            })
        except (TypeError, ValueError, json.JSONDecodeError):
            metadata_ok = False
    pull_info = None
    if pull:
        pull_info = {
            "retrieved_at_utc": pull["retrieved_at_utc"],
            "status": pull["status"],
            "http_status": pull["http_status"],
            "latest_observed_at_utc": pull["latest_observed_at_utc"],
            "error_type": pull["error_type"],
        }
    return output, {
        "status": "OK" if metadata_ok and output else "METADATA_INCOMPLETE",
        "latest_pull": pull_info,
        "quality_flags_available": quality_flags_available,
    }


def _report_horizons(report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    if report.get("source_type") != "real" or report.get("rights_status") != "AUTHORIZED":
        raise ValueError("Only authorized real MRC benchmark reports can back the portfolio demo")
    allowed = set(map(str, report.get("data_manifest", {}).get("stations", [])))
    horizons: dict[int, dict[str, Any]] = {}
    for entry in report.get("horizons", []):
        result = entry.get("result", {})
        if result.get("status") != "SCORED" or result.get("promotion_candidate") is not True:
            continue
        if result.get("point_forecast_criteria_passed") is not True:
            continue
        per_station = {str(row.get("station_id")): row for row in result.get("point_criteria_by_station", [])}
        if not allowed or not allowed.issubset(per_station) or any(not per_station[sid].get("passed") for sid in allowed):
            continue
        artifact = entry.get("artifact", {})
        if not artifact.get("file") or not artifact.get("sha256"):
            continue
        horizons[int(result["horizon_steps"])] = {"entry": entry, "result": result, "artifact": artifact}
    return horizons


def _interval_status(result: dict[str, Any], station_id: str, observed_at: datetime, timezone_name: str) -> dict[str, dict[str, Any]]:
    local = observed_at.astimezone(ZoneInfo(timezone_name))
    period = "wet_jun_oct" if 6 <= local.month <= 10 else "dry_nov_may"
    output = {}
    for level in (80, 95):
        item = next(
            (row for row in result.get("intervals", [])
             if str(row.get("station_id")) == station_id
             and str(row.get("period")) == period
             and int(row.get("level", 0)) == level),
            None,
        )
        output[str(level)] = {
            "status": item.get("status", "NOT_CALIBRATED") if item else "NOT_CALIBRATED",
            "display_allowed": bool(item and item.get("status") == "VERIFIED" and item.get("display_allowed") is True),
            "nominal_coverage": level / 100,
        }
    return output


def _station_metrics(result: dict[str, Any], station_id: str) -> dict[str, Any]:
    item = next((row for row in result.get("holdout", {}).get("per_station", [])
                 if str(row.get("station_id")) == station_id), None)
    if not item:
        return {"status": "NOT_AVAILABLE"}
    return {
        "status": "SCORED", "n": item.get("n"),
        "selected_model": item.get("selected_model", {}),
        "persistence": item.get("persistence", {}),
    }


def _load_verified_artifact(repo_root: Path, report: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "models" / candidate["artifact"]["file"]
    if _sha256(path) != candidate["artifact"]["sha256"]:
        raise ValueError("candidate artifact checksum does not match its benchmark report")
    artifact = joblib.load(path)
    if artifact.get("source_type") != "real" or artifact.get("promotion_candidate") is not True:
        raise ValueError("candidate artifact is not a real-data point-forecast candidate")
    if artifact.get("model_version") != candidate["artifact"].get("model_version"):
        raise ValueError("candidate artifact version does not match its benchmark report")
    if artifact.get("data_version") != report.get("data_manifest", {}).get("data_version"):
        raise ValueError("candidate artifact data version does not match its benchmark report")
    if artifact.get("feature_columns") != list(FEATURE_COLUMNS):
        raise ValueError("candidate artifact feature schema is unsupported")
    return artifact


def _make_station_forecasts(
    repo_root: Path, station_id: str, records: list[dict[str, Any]],
    report: dict[str, Any], candidates: dict[int, dict[str, Any]],
    rights: dict[str, Any], observed_at: datetime,
) -> list[dict[str, Any]]:
    recent = records[-97:]
    if len(recent) < 97:
        raise ValueError("forecast requires 97 exact-cadence observations")
    delta = timedelta(minutes=CADENCE_MINUTES)
    if any((b["timestamp"] - a["timestamp"]) != delta for a, b in zip(recent, recent[1:])):
        raise ValueError("forecast history contains a cadence gap")
    frame = pd.DataFrame({
        "timestamp": [row["timestamp"] for row in recent],
        "water_level": [row["water_level"] for row in recent],
    })
    features = _features_for_history(frame, observed_at, CADENCE_MINUTES)
    feature_frame = pd.DataFrame([{name: features[name] for name in FEATURE_COLUMNS}], columns=FEATURE_COLUMNS)
    output = []
    for steps, candidate in sorted(candidates.items()):
        result = candidate["result"]
        gate = next((item for item in result.get("point_criteria_by_station", [])
                     if str(item.get("station_id")) == station_id), None)
        if not gate or gate.get("passed") is not True:
            continue
        artifact = _load_verified_artifact(repo_root, report, candidate)
        if int(artifact.get("horizon_steps", 0)) != steps or artifact.get("unit") != "m":
            continue
        prediction = float(artifact["model"].predict(feature_frame)[0])
        if not math.isfinite(prediction):
            continue
        timezone_name = str(rights["station_timezones"][station_id])
        output.append({
            "horizon_steps": steps,
            "horizon_minutes": steps * CADENCE_MINUTES,
            "target_at_utc": _utc_text(observed_at + steps * delta),
            "predicted_water_level_m": prediction,
            "model_type": artifact["model_type"],
            "model_version": artifact["model_version"],
            "data_version": artifact["data_version"],
            "benchmark_status": "POINT_FORECAST_VERIFIED",
            "holdout": _station_metrics(result, station_id),
            "prediction_intervals": _interval_status(result, station_id, observed_at, timezone_name),
            "exceedance_probability": {"status": "NOT_AVAILABLE_NO_VERIFIED_STATION_THRESHOLD"},
        })
    return output


def refresh_forecast_snapshot(
    repo_root: Path, *, now: datetime | None = None,
    db_path: Path | None = None, rights_path: Path | None = None,
    report_path: Path | None = None, snapshot_path: Path | None = None,
    benchmark_rights_path: Path | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    db_path = db_path or repo_root / "artifacts" / "mrc" / "telemetry" / "recent" / "normalized_observations.sqlite3"
    rights_path = rights_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    benchmark_rights_path = _resolve_benchmark_manifest(rights_path, benchmark_rights_path)
    report_path = report_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "models" / "research_report.json"
    snapshot_path = snapshot_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "live" / "forecast_snapshot.json"
    rights = _load_json(rights_path)
    if rights.get("status") != "AUTHORIZED" or int(rights.get("cadence_minutes", 0)) != CADENCE_MINUTES or rights.get("unit") != "m":
        raise ValueError("MRC rights or measurement metadata does not satisfy the demo contract")
    report: dict[str, Any] = {}
    candidates: dict[int, dict[str, Any]] = {}
    report_ready = False
    report_station_ids: set[str] = set()
    try:
        report = _load_json(report_path)
        if report.get("rights_manifest_sha256") == _sha256(benchmark_rights_path):
            candidates = _report_horizons(report)
            report_station_ids = set(map(str, report.get("data_manifest", {}).get("stations", [])))
            report_ready = True
    except (OSError, TypeError, ValueError, KeyError):
        report = {}
    previous = {}
    if snapshot_path.is_file():
        try:
            previous = _load_json(snapshot_path)
        except (OSError, ValueError, json.JSONDecodeError):
            previous = {}
    prior_stations = previous.get("stations", {}) if isinstance(previous.get("stations"), dict) else {}
    stations: dict[str, Any] = {}
    for station_id in map(str, rights.get("station_ids", [])):
        if station_id not in STATION_META:
            continue
        forecast_block_reason: str | None = None
        records, db_info = _read_station_records(db_path, station_id)
        if not records:
            stations[station_id] = {"status": "LIVE_BLOCKED", "reason": db_info.get("status", "NO_MEASUREMENTS"), "observed_at_utc": None, "forecasts": []}
            continue
        latest = records[-1]
        observed_at = latest["timestamp"]
        received_at = _parse_utc(latest["received_at_utc"])
        age_seconds = (current - observed_at).total_seconds()
        prior = prior_stations.get(station_id, {})
        proof = recent_update_proof(db_path, station_id, now=current)
        proof_verified = proof.get("verified") is True
        previous_live_at = prior.get("live_verified_at_utc")
        previous_origin = prior.get("observed_at_utc")
        metadata_ok = db_info["status"] == "OK" and rights["unit"] == "m"
        last_pull = db_info.get("latest_pull") or {}
        if age_seconds < -60:
            status, forecasts = "BLOCKED_FUTURE_TIMESTAMP", []
        elif age_seconds > MAX_AGE_MINUTES * 60 or (current - received_at).total_seconds() > MAX_AGE_MINUTES * 60:
            status, forecasts = "STALE", []
        elif not metadata_ok:
            status, forecasts = "METADATA_INCOMPLETE", []
        elif last_pull.get("status") != "OK":
            status, forecasts = "SOURCE_ERROR", []
        elif proof_verified:
            status = "LIVE_VERIFIED"
            if not report_ready:
                forecasts = []
                forecast_block_reason = "no current authorized benchmark report"
            elif station_id not in report_station_ids:
                forecasts = []
                forecast_block_reason = "no station-specific verified benchmark"
            elif previous_origin == _utc_text(observed_at) and prior.get("forecasts"):
                forecasts = prior["forecasts"]
            else:
                try:
                    forecasts = _make_station_forecasts(
                        repo_root, station_id, records, report, candidates, rights, observed_at
                    )
                    if not forecasts:
                        forecast_block_reason = "no station-specific verified forecast horizon"
                except ValueError as exc:
                    if str(exc) not in {
                        "forecast requires 97 exact-cadence observations",
                        "forecast history contains a cadence gap",
                    }:
                        raise
                    forecasts = []
                    forecast_block_reason = str(exc)
        elif previous_live_at and previous_origin == _utc_text(observed_at):
            status = "LIVE_AWAITING_NEXT_MEASUREMENT"
            if report_ready and station_id in report_station_ids:
                forecasts = prior.get("forecasts", [])
            else:
                forecasts = []
                forecast_block_reason = "no current station-specific verified benchmark"
        else:
            status, forecasts = "LIVE_BLOCKED", []
        live_verified_at = _utc_text(current) if proof_verified else previous_live_at
        stations[station_id] = {
            "status": status,
            "reason": proof.get("reason") if not proof_verified else None,
            "observed_at_utc": _utc_text(observed_at),
            "received_at_utc": _utc_text(received_at),
            "age_seconds": round(max(0.0, age_seconds), 1),
            "unit": rights["unit"],
            "source_url": latest["source_url"],
            "cadence_minutes": CADENCE_MINUTES,
            "quality_flags_available": db_info.get("quality_flags_available", False),
            "live_verified_at_utc": live_verified_at,
            "live_update_proof": proof,
            "forecasts": forecasts,
            "forecast_generated_at_utc": (
                prior.get("forecast_generated_at_utc")
                if previous_origin == _utc_text(observed_at) and forecasts
                else _utc_text(current) if forecasts else None
            ),
            "forecast_status": (
                "READY" if forecasts
                else "BLOCKED_INPUT" if forecast_block_reason in {
                    "forecast requires 97 exact-cadence observations",
                    "forecast history contains a cadence gap",
                }
                else "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK" if forecast_block_reason
                else "STALE" if status == "STALE"
                else "BLOCKED_OR_STALE"
            ),
            "forecast_reason": forecast_block_reason,
            "vertical_datum": STATION_META[station_id]["vertical_datum"],
            "metadata_source": STATION_META[station_id]["metadata_source"],
        }
    snapshot = {
        "schema_version": 1, "source_type": "mrc_telemetry",
        "source_name": "MRC Near-real-time Hydrometeorological Monitoring",
        "updated_at_utc": _utc_text(current), "cadence_minutes": CADENCE_MINUTES,
        "freshness_limit_minutes": MAX_AGE_MINUTES,
        "benchmark_data_version": report.get("data_manifest", {}).get("data_version") if report_ready else None,
        "protocol_version": report.get("protocol_lock", {}).get("protocol_version") if report_ready else None,
        "protocol_sha256": report.get("protocol_lock", {}).get("protocol_sha256") if report_ready else None,
        "rights_manifest_sha256": _sha256(rights_path),
        "stations": stations,
    }
    _atomic_write_json(snapshot_path, snapshot)
    return {
        "status": "COMPLETE",
        "stations": {sid: {"status": row["status"], "observed_at_utc": row.get("observed_at_utc"), "forecast_count": len(row.get("forecasts", []))} for sid, row in stations.items()},
        "snapshot": str(snapshot_path),
    }


def _benchmark_summary(report: dict[str, Any]) -> dict[str, Any]:
    horizons = []
    for entry in report.get("horizons", []):
        result = entry.get("result", {})
        if result.get("status") != "SCORED":
            continue
        horizons.append({
            "horizon_id": entry.get("horizon_id"),
            "horizon_minutes": result.get("horizon_minutes"),
            "selected_model": result.get("selected_model"),
            "point_forecast_criteria_passed": result.get("point_forecast_criteria_passed"),
            "holdout": result.get("holdout"),
            "intervals": [
                {"station_id": item.get("station_id"), "period": item.get("period"),
                 "level": item.get("level"), "status": item.get("status"),
                 "display_allowed": item.get("display_allowed", False)}
                for item in result.get("intervals", [])
            ],
        })
    return {
        "source_type": report.get("source_type"),
        "data_version": report.get("data_manifest", {}).get("data_version"),
        "stations": report.get("data_manifest", {}).get("stations", []),
        "protocol_version": report.get("protocol_lock", {}).get("protocol_version"),
        "protocol_sha256": report.get("protocol_lock", {}).get("protocol_sha256"),
        "horizons": horizons,
    }


def build_public_overview(
    repo_root: Path, *, now: datetime | None = None,
    rights_path: Path | None = None, benchmark_rights_path: Path | None = None,
    station_id: str | None = None, include_history: bool = True,
    include_forecast: bool = True, record_limit: int = HISTORY_LIMIT,
) -> dict[str, Any]:
    if isinstance(record_limit, bool) or int(record_limit) < 1:
        raise ValueError("record_limit must be a positive integer")
    record_limit = int(record_limit)
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rights_path = rights_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    benchmark_rights_path = _resolve_benchmark_manifest(rights_path, benchmark_rights_path)
    report_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "models" / "research_report.json"
    snapshot_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "live" / "forecast_snapshot.json"
    db_path = repo_root / "artifacts" / "mrc" / "telemetry" / "recent" / "normalized_observations.sqlite3"
    rights = _load_json(rights_path)
    station_catalog = _station_scope_metadata(repo_root)
    report: dict[str, Any] = {}
    report_ready = False
    report_candidates: dict[int, dict[str, Any]] = {}
    try:
        report = _load_json(report_path)
        if report.get("rights_manifest_sha256") == _sha256(benchmark_rights_path):
            report_candidates = _report_horizons(report)
            report_ready = bool(report_candidates)
    except (OSError, TypeError, ValueError, KeyError):
        report = {}
    forecast_station_ids = eligible_station_ids(report) if report_ready else set()
    snapshot = _load_json(snapshot_path) if snapshot_path.is_file() else {}
    stored_stations = snapshot.get("stations", {}) if isinstance(snapshot.get("stations"), dict) else {}
    station_payloads = []
    observation_station_ids = map(str, rights.get("station_ids", [])) if rights.get("status") == "AUTHORIZED" else ()
    observation_station_ids = sorted(
        observation_station_ids,
        key=lambda station_id: (
            0 if station_catalog.get(station_id, {}).get("station_role") == "vietnam_target" else 1,
            0 if station_id == "039812" else 1,
            station_catalog.get(station_id, {}).get("name", station_id).casefold(),
        ),
    )
    if station_id is not None:
        observation_station_ids = [candidate for candidate in observation_station_ids if candidate == station_id]
    for station_id in observation_station_ids:
        meta = station_catalog.get(station_id)
        if meta is None:
            station_payloads.append({
                "station_id": station_id, "name": station_id, "country": None, "river": None,
                "latitude": None, "longitude": None, "station_role": None,
                "status": "METADATA_INCOMPLETE", "observation_reason": "Station metadata is missing from the approved scope crosswalk.",
                "observation_metadata": {"gaps": ["Name, river, country, and coordinates are not verified."]},
                "latest_measurement": None, "history_24h": [], "forecast": [],
                "forecast_status": "BLOCKED_METADATA", "forecast_reason": "Required station metadata is missing.",
            })
            continue
        if record_limit == HISTORY_LIMIT:
            records, db_info = _read_station_records(db_path, station_id)
        else:
            records, db_info = _read_station_records(db_path, station_id, limit=record_limit)
        observation_metadata = _observation_metadata(meta, rights, db_info)
        stored = stored_stations.get(station_id, {})
        if not records:
            last_pull = db_info.get("latest_pull") or {}
            if not last_pull:
                status = "NOT_COLLECTED"
                observation_reason = "This station is in the MRC catalog, but no telemetry result has been collected locally yet."
            elif last_pull.get("status") != "OK":
                status = "SOURCE_ERROR"
                error_type = str(last_pull.get("error_type") or "request or payload validation failed")
                observation_reason = f"The latest MRC request did not yield a valid measurement ({error_type})."
            else:
                status = "LIVE_BLOCKED"
                observation_reason = (
                    "Latest MRC response was HTTP 200 but contained no measurements."
                    if last_pull.get("http_status") == 200
                    else "The latest MRC response did not contain a usable measurement."
                )
            station_payloads.append({
                "station_id": station_id, **meta, "status": status,
                "observation_reason": observation_reason,
                "observation_metadata": observation_metadata,
                "source_poll_status": last_pull.get("status"),
                "source_poll_at_utc": last_pull.get("retrieved_at_utc"),
                "source_poll_http_status": last_pull.get("http_status"),
                "source_poll_error_type": last_pull.get("error_type"),
                "latest_measurement": None, "history_24h": [], "forecast": [],
                "forecast_status": "BLOCKED_NO_MEASUREMENT",
                "forecast_reason": "No measurement is available for a point forecast.",
            })
            continue
        latest = records[-1]
        observed_at, received_at = latest["timestamp"], _parse_utc(latest["received_at_utc"])
        age_seconds = (current - observed_at).total_seconds()
        last_pull = db_info.get("latest_pull") or {}
        proof = recent_update_proof(db_path, station_id, now=current)
        accepted = bool(stored.get("live_verified_at_utc"))
        fresh = 0 <= age_seconds <= MAX_AGE_MINUTES * 60 and (current - received_at).total_seconds() <= MAX_AGE_MINUTES * 60
        if not fresh:
            status = "STALE"
            observation_reason = "The latest measured or received timestamp is older than the 30-minute freshness limit."
        elif db_info.get("status") != "OK":
            status = "METADATA_INCOMPLETE"
            observation_reason = "The stored observation did not pass normalized metadata validation."
        elif last_pull.get("status") != "OK":
            status = "SOURCE_ERROR"
            observation_reason = "The latest MRC source poll did not succeed."
        elif proof.get("verified"):
            status = "LIVE_VERIFIED"
            observation_reason = None
        elif accepted and stored.get("observed_at_utc") == _utc_text(observed_at):
            status = "LIVE_AWAITING_NEXT_MEASUREMENT"
            observation_reason = proof.get("reason") or "Waiting for the next new measured timestamp."
        else:
            status = "LIVE_BLOCKED"
            observation_reason = proof.get("reason") or "Two successive new measured timestamps are not yet verified."
        eligible_status = status in {"LIVE_VERIFIED", "LIVE_AWAITING_NEXT_MEASUREMENT"}
        verified_forecasts = []
        if isinstance(stored.get("forecasts"), list):
            for item in stored["forecasts"]:
                try:
                    steps = int(item.get("horizon_steps", 0))
                    horizon_minutes = int(item.get("horizon_minutes", 0))
                    prediction = float(item.get("predicted_water_level_m"))
                    _parse_utc(str(item.get("target_at_utc", "")))
                except (TypeError, ValueError):
                    continue
                candidate = report_candidates.get(steps)
                if not candidate or horizon_minutes != steps * CADENCE_MINUTES or horizon_minutes not in {15, 60, 360}:
                    continue
                result = candidate.get("result", {})
                gate = next((row for row in result.get("point_criteria_by_station", [])
                             if str(row.get("station_id")) == station_id), None)
                if (
                    item.get("benchmark_status") == "POINT_FORECAST_VERIFIED"
                    and result.get("status") == "SCORED"
                    and result.get("point_forecast_criteria_passed") is True
                    and gate and gate.get("passed") is True
                    and item.get("model_version") == candidate.get("artifact", {}).get("model_version")
                    and item.get("data_version") == report.get("data_manifest", {}).get("data_version")
                    and math.isfinite(prediction)
                ):
                    verified_forecasts.append(item)
        snapshot_matches = stored.get("observed_at_utc") == _utc_text(observed_at)
        forecast_refresh_expected_at = None
        try:
            previous_generated = stored.get("forecast_generated_at_utc")
            if previous_generated:
                forecast_refresh_expected_at = _utc_text(
                    _parse_utc(str(previous_generated)) + timedelta(minutes=CADENCE_MINUTES)
                )
        except (TypeError, ValueError):
            forecast_refresh_expected_at = None
        show_forecast = bool(
            fresh and eligible_status and report_ready and station_id in forecast_station_ids
            and snapshot_matches and stored.get("forecast_status") == "READY" and verified_forecasts
        )
        if not fresh:
            forecast_status = "STALE"
            forecast_reason = "Forecast hidden because the latest observation or receipt is stale."
        elif not report_ready or station_id not in forecast_station_ids:
            forecast_status = "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK"
            forecast_reason = "No station-specific verified benchmark is available."
        elif not eligible_status:
            forecast_status = "WAITING_FOR_LIVE_VERIFICATION"
            forecast_reason = "Forecast hidden until observation freshness and update checks pass."
        elif not snapshot_matches:
            forecast_status = "WAITING_FOR_FORECAST_REFRESH"
            forecast_reason = "Forecast snapshot does not match the latest measured timestamp yet."
        elif stored.get("forecast_status") == "READY" and not verified_forecasts:
            forecast_status = "BLOCKED_EMPTY_FORECAST"
            forecast_reason = "Snapshot says ready but has no verified point-forecast horizon."
        else:
            forecast_status = stored.get("forecast_status") or "BLOCKED_OR_STALE"
            forecast_reason = stored.get("forecast_reason") or "No verified point forecast is currently available."
        series_start = current - timedelta(hours=24)
        history = [
            {"measured_at_utc": _utc_text(row["timestamp"]), "water_level_m": row["water_level"]}
            for row in records if row["timestamp"] >= series_start
        ]
        station_payloads.append({
            "station_id": station_id, **meta, "status": status,
            "observation_reason": observation_reason,
            "observation_metadata": observation_metadata,
            "source_poll_status": last_pull.get("status"),
            "source_poll_at_utc": last_pull.get("retrieved_at_utc"),
            "source_poll_http_status": last_pull.get("http_status"),
            "source_poll_error_type": last_pull.get("error_type"),
            "latest_measurement": {
                "water_level_m": latest["water_level"],
                "measured_at_utc": _utc_text(observed_at),
                "received_at_utc": _utc_text(received_at),
                "age_minutes": round(max(0.0, age_seconds) / 60.0, 1),
                "unit": rights.get("unit", "m"), "source": "MRC recent telemetry",
                "quality_flags_available": db_info.get("quality_flags_available", False),
            },
            "history_24h": history,
            "forecast_status": "READY" if show_forecast else forecast_status,
            "forecast_reason": None if show_forecast else forecast_reason,
            "forecast_refresh_expected_at_utc": (
                forecast_refresh_expected_at if forecast_status == "WAITING_FOR_FORECAST_REFRESH" else None
            ),
            "forecast_generated_at_utc": stored.get("forecast_generated_at_utc") if show_forecast else None,
            "model_version": verified_forecasts[0].get("model_version") if show_forecast else None,
            "forecast": verified_forecasts if show_forecast else [],
            "live_update_proof": proof,
        })
    if not include_history or not include_forecast:
        for item in station_payloads:
            if not include_history:
                item.pop("history_24h", None)
            if not include_forecast:
                rows = item.pop("forecast", [])
                item["forecast_available"] = bool(rows)
                item["forecast_horizons_minutes"] = sorted({int(row["horizon_minutes"]) for row in rows})
                item.pop("live_update_proof", None)
    return {
        "service": "Mekong MRC Portfolio Demo", "source_type": "mrc_telemetry",
        "status": "LIVE" if any(item["status"] in {"LIVE_VERIFIED", "LIVE_AWAITING_NEXT_MEASUREMENT"} for item in station_payloads) else "STALE_OR_BLOCKED",
        "server_time_utc": _utc_text(current), "cadence_minutes": CADENCE_MINUTES,
        "freshness_limit_minutes": MAX_AGE_MINUTES, "stations": station_payloads,
        "benchmark": _benchmark_summary(report),
        "policy": {
            "official_bulletins": "NOT_INTEGRATED",
            "research_signal": "POINT_FORECAST_ONLY",
            "official_ffg": "NOT_INTEGRATED",
            "threshold_crossing": "NOT_AVAILABLE_NO_VERIFIED_STATION_THRESHOLD",
        },
    }


def eligible_station_ids(report: dict[str, Any]) -> set[str]:
    return set(map(str, report.get("data_manifest", {}).get("stations", []))) & set(STATION_META)


def build_public_station_list(
    repo_root: Path, *, now: datetime | None = None,
    rights_path: Path | None = None, benchmark_rights_path: Path | None = None,
) -> dict[str, Any]:
    payload = build_public_overview(
        repo_root, now=now, rights_path=rights_path,
        benchmark_rights_path=benchmark_rights_path,
        include_history=False, include_forecast=False, record_limit=1,
    )
    payload["view"] = "station_list"
    return payload


def build_public_station_detail(
    repo_root: Path, station_id: str, *, now: datetime | None = None,
    rights_path: Path | None = None, benchmark_rights_path: Path | None = None,
) -> dict[str, Any] | None:
    rights_path = rights_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    rights = _load_json(rights_path)
    allowed_ids = set(map(str, rights.get("station_ids", []))) if rights.get("status") == "AUTHORIZED" else set()
    if station_id not in allowed_ids:
        return None
    overview = build_public_overview(
        repo_root, now=now, rights_path=rights_path,
        benchmark_rights_path=benchmark_rights_path, station_id=station_id,
    )
    stations = overview.get("stations", [])
    if len(stations) != 1 or stations[0].get("station_id") != station_id:
        return None
    stations[0]["threshold_status"] = _threshold_status()
    return {
        "service": overview["service"], "source_type": overview["source_type"],
        "status": overview["status"], "server_time_utc": overview["server_time_utc"],
        "cadence_minutes": overview["cadence_minutes"],
        "freshness_limit_minutes": overview["freshness_limit_minutes"],
        "station": stations[0], "benchmark": overview["benchmark"],
        "policy": overview["policy"], "view": "station_detail",
    }


def _history_window(
    period: str, *, now: datetime, start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str, datetime, datetime]:
    current = now.astimezone(timezone.utc)
    if period in {"24h", "7d", "season"}:
        if start_date is not None or end_date is not None:
            raise ValueError("Custom dates require period=custom")
        days = {"24h": 1, "7d": 7, "season": DASHBOARD_MAX_HISTORY_DAYS}[period]
        return period, current - timedelta(days=days), current
    if period != "custom" or not start_date or not end_date:
        raise ValueError("Choose 24h, 7d, season, or a custom start and end date")
    try:
        first = date.fromisoformat(start_date)
        last = date.fromisoformat(end_date)
    except (TypeError, ValueError) as exc:
        raise ValueError("Custom dates must use YYYY-MM-DD") from exc
    if last < first:
        raise ValueError("Custom end date must be on or after the start date")
    if first > current.date():
        raise ValueError("Custom start date cannot be in the future")
    if (last - first).days + 1 > DASHBOARD_MAX_HISTORY_DAYS:
        raise ValueError(f"The dashboard history archive is limited to {DASHBOARD_MAX_HISTORY_DAYS} days per request")
    start = datetime.combine(first, datetime.min.time(), tzinfo=timezone.utc)
    end = min(datetime.combine(last + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc), current)
    return period, start, end


def build_public_station_history(
    repo_root: Path, station_id: str, *, period: str = "24h",
    start_date: str | None = None, end_date: str | None = None,
    now: datetime | None = None, rights_path: Path | None = None,
) -> dict[str, Any] | None:
    if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal():
        return None
    rights_path = rights_path or repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    rights = _load_json(rights_path)
    allowed = set(map(str, rights.get("station_ids", []))) if rights.get("status") == "AUTHORIZED" else set()
    if station_id not in allowed:
        return None
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    selected_period, requested_start, requested_end = _history_window(
        period, now=current, start_date=start_date, end_date=end_date,
    )
    db_path = repo_root / "artifacts" / "mrc" / "telemetry" / "recent" / "normalized_observations.sqlite3"
    records, db_info = _read_station_records(db_path, station_id, limit=DASHBOARD_HISTORY_LIMIT)
    selected = [row for row in records if requested_start <= row["timestamp"] < requested_end]
    meta = _station_scope_metadata(repo_root).get(station_id, {})
    unit = str(rights.get("unit") or "m")
    if not selected:
        return {
            "station_id": station_id, "period": selected_period, "status": "NO_POINTS_IN_PERIOD",
            "reason": "No normalized MRC measurements fall inside this requested window.",
            "requested_start_utc": _utc_text(requested_start),
            "requested_end_utc": _utc_text(requested_end),
            "coverage_start_utc": None, "coverage_end_utc": None,
            "coverage_days": 0, "point_count": 0, "chart_point_count": 0,
            "cadence_minutes": None, "coverage_percent": 0.0,
            "gap_count": 0, "longest_gap_minutes": None,
            "history_read_capped": len(records) >= DASHBOARD_HISTORY_LIMIT,
            "archive_limit_days": DASHBOARD_MAX_HISTORY_DAYS,
            "quality_status": db_info.get("status"), "unit": unit,
            "vertical_datum": meta.get("vertical_datum"), "points": [],
        }
    selected.sort(key=lambda row: row["timestamp"])
    deltas = [(b["timestamp"] - a["timestamp"]).total_seconds() for a, b in zip(selected, selected[1:])]
    positive = [delta for delta in deltas if delta > 0]
    cadence_seconds = CADENCE_MINUTES * 60
    actual_cadence = round(statistics.median(positive) / 60, 1) if positive else None
    requested_seconds = max(1.0, (requested_end - requested_start).total_seconds())
    expected_intervals = max(1, math.ceil(requested_seconds / cadence_seconds))
    coverage_percent = min(100.0, round(len(selected) / expected_intervals * 100, 1))
    gaps = [delta for delta in deltas if delta > cadence_seconds * 1.5]
    points: list[dict[str, Any]] = []
    segment = 0
    previous = None
    for row in selected:
        if previous is not None and (row["timestamp"] - previous).total_seconds() > cadence_seconds * 1.5:
            segment += 1
        points.append({
            "measured_at_utc": _utc_text(row["timestamp"]),
            "received_at_utc": row["received_at_utc"],
            "water_level_m": row["water_level"], "segment": segment,
        })
        previous = row["timestamp"]
    history_read_capped = len(records) >= DASHBOARD_HISTORY_LIMIT
    actual_start, actual_end = selected[0]["timestamp"], selected[-1]["timestamp"]
    start_covered = (actual_start - requested_start).total_seconds() <= cadence_seconds * 1.5
    end_covered = (requested_end - actual_end).total_seconds() <= MAX_AGE_MINUTES * 60
    partial_reasons = []
    if history_read_capped:
        partial_reasons.append("The history read cap was reached; older records may be omitted.")
    if not start_covered:
        partial_reasons.append("The local archive begins after the requested start date.")
    if not end_covered:
        partial_reasons.append("The newest measurement does not reach the requested end window.")
    if gaps:
        partial_reasons.append(f"{len(gaps)} telemetry gap(s) exceed 1.5 times the 15-minute cadence.")
    return {
        "station_id": station_id, "period": selected_period,
        "status": "PARTIAL_COVERAGE" if partial_reasons else "AVAILABLE",
        "reason": ("Partial coverage. " + " ".join(partial_reasons)) if partial_reasons else None,
        "requested_start_utc": _utc_text(requested_start),
        "requested_end_utc": _utc_text(requested_end),
        "coverage_start_utc": _utc_text(actual_start),
        "coverage_end_utc": _utc_text(actual_end),
        "coverage_days": round((actual_end - actual_start).total_seconds() / 86400, 2),
        "point_count": len(points), "chart_point_count": len(points),
        "cadence_minutes": actual_cadence,
        "coverage_percent": coverage_percent, "gap_count": len(gaps),
        "longest_gap_minutes": round(max(gaps) / 60, 1) if gaps else 0,
        "history_read_capped": history_read_capped,
        "archive_limit_days": DASHBOARD_MAX_HISTORY_DAYS,
        "quality_status": db_info.get("status"), "unit": unit,
        "vertical_datum": meta.get("vertical_datum"), "points": points,
    }


def _threshold_status() -> dict[str, str]:
    return {
        "status": "BLOCKED_EFFECTIVE_DATE_UNKNOWN",
        "reason": "No verified station threshold manifest provides confirmed station mapping, unit, vertical datum, and effective date; no exceedance is calculated.",
    }


def build_public_dashboard_health(repo_root: Path, *, now: datetime | None = None) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    source = build_public_station_list(repo_root, now=current)
    threshold_status = _threshold_status()
    rows = []
    for station in source.get("stations", []):
        measurement = station.get("latest_measurement") or {}
        poll_at = station.get("source_poll_at_utc")
        poll_status = station.get("source_poll_status") or "UNKNOWN"
        poll_age_minutes = None
        if poll_at:
            try:
                poll_age_minutes = max(0, round((current - _parse_utc(str(poll_at))).total_seconds() / 60, 1))
            except ValueError:
                poll_status = "INVALID_TIMESTAMP"
        source_status = "OK" if poll_status == "OK" else "ERROR" if poll_status != "UNKNOWN" else "UNKNOWN"
        if poll_status == "OK" and poll_age_minutes is not None and poll_age_minutes <= MAX_AGE_MINUTES:
            collector = {"status": "RECENT", "reason": None}
        elif source_status == "ERROR":
            collector = {"status": "ERROR", "reason": station.get("observation_reason") or "The latest collector result did not succeed."}
        elif poll_age_minutes is not None and poll_age_minutes > MAX_AGE_MINUTES:
            collector = {"status": "STALE", "reason": station.get("observation_reason") or "The last collector result is not recent."}
        else:
            collector = {"status": "UNKNOWN", "reason": "No recent collector result is available."}
        rows.append({
            "station_id": str(station.get("station_id", "")),
            "name": station.get("name"), "river": station.get("river"),
            "country": station.get("country"), "status": station.get("status"),
            "last_checked_at_utc": _utc_text(current),
            "source_poll_at_utc": poll_at,
            "components": {
                "source": {
                    "status": source_status,
                    "last_poll_at_utc": poll_at,
                    "http_status": station.get("source_poll_http_status"),
                    "reason": station.get("source_poll_error_type") or station.get("observation_reason"),
                },
                "collector": collector,
                "history": {
                    "status": "AVAILABLE" if measurement else "NO_MEASUREMENT",
                    "reason": None if measurement else station.get("observation_reason"),
                    "latest_measurement_at_utc": measurement.get("measured_at_utc"),
                },
                "forecast": {
                    "status": station.get("forecast_status") or "UNKNOWN",
                    "reason": station.get("forecast_reason"),
                },
                "model": {
                    "status": "READY" if station.get("forecast_available") else station.get("forecast_status") or "UNKNOWN",
                    "reason": station.get("forecast_reason"),
                },
                "thresholds": dict(threshold_status),
            },
        })
    return {
        "source_type": "mrc_telemetry", "server_time_utc": _utc_text(current),
        "cadence_minutes": source.get("cadence_minutes", CADENCE_MINUTES),
        "freshness_limit_minutes": source.get("freshness_limit_minutes", MAX_AGE_MINUTES),
        "thresholds": threshold_status, "station_count": len(rows), "stations": rows,
    }


def build_public_dashboard_references(*, now: datetime | None = None) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {
        "source": {
            "name": "Mekong River Commission telemetry",
            "url": "https://ffw.mrcmekong.org/stations.php?StCode=TCH&StName=Tan%20Chau",
            "cadence_minutes": CADENCE_MINUTES,
            "freshness_limit_minutes": MAX_AGE_MINUTES,
        },
        "cross_section": {
            "status": "ILLUSTRATIVE_ONLY",
            "reason": "Surveyed channel geometry and bank elevations are not verified for this station.",
        },
        "thresholds": _threshold_status(),
        "history": {
            "periods": ["24h", "7d", "season", "custom"],
            "archive_limit_days": DASHBOARD_MAX_HISTORY_DAYS,
            "custom_range_max_days": DASHBOARD_MAX_HISTORY_DAYS,
        },
        "server_time_utc": _utc_text(current),
    }


def build_public_dashboard_comparison(
    repo_root: Path, station_ids: list[str], *, period: str = "24h",
    start_date: str | None = None, end_date: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized = [str(value) for value in station_ids]
    if not normalized or len(normalized) > 6 or len(set(normalized)) != len(normalized):
        raise ValueError("Choose between one and six unique stations")
    if any(len(value) != 6 or not value.isascii() or not value.isdecimal() for value in normalized):
        raise ValueError("Station IDs must contain six digits")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    comparisons = []
    for station_id in normalized:
        history = build_public_station_history(
            repo_root, station_id, period=period, start_date=start_date,
            end_date=end_date, now=current,
        )
        detail = build_public_station_detail(repo_root, station_id, now=current)
        if history is None or detail is None:
            raise PermissionError("Station is not in the approved public display scope")
        station = detail["station"]
        comparisons.append({
            "station_id": station_id,
            "station": station,
            "history": history,
            "forecast": station.get("forecast", []),
            "forecast_status": station.get("forecast_status"),
            "forecast_reason": station.get("forecast_reason"),
            "unit": station.get("observation_metadata", {}).get("unit") or history.get("unit"),
            "vertical_datum": station.get("observation_metadata", {}).get("vertical_datum") or station.get("vertical_datum"),
            "unit_reference": station.get("observation_metadata", {}).get("unit_reference"),
            "unit_metadata_available": station.get("observation_metadata", {}).get("unit_present_in_telemetry"),
            "vertical_datum_status": station.get("observation_metadata", {}).get("vertical_datum_status"),
        })
    return {
        "source_type": "mrc_telemetry", "server_time_utc": _utc_text(current),
        "period": period, "stations": comparisons,
        "warning": "Values use each station's own reported gauge reference. No datum conversion is applied.",
    }


def _is_public_data_path(path: str) -> bool:
    if path in {
        "/v1/public/overview", "/v1/public/stations", "/v1/public/health",
        "/v1/public/compare", "/v1/public/dashboard/references",
    }:
        return True
    prefix = "/v1/public/stations/"
    if not path.startswith(prefix):
        return False
    parts = path[len(prefix):].split("/")
    station_id = parts[0] if parts else ""
    if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal():
        return False
    return len(parts) == 1 or parts in ([station_id, "history"], [station_id, "mrc-forecast"])


def make_handler(repo_root: Path, allowed_origins: set[str]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MekongPortfolioReadOnly/1"

        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", str(len(body)))
            origin = self.headers.get("Origin")
            if origin and origin in allowed_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            origin = self.headers.get("Origin")
            if not _is_public_data_path(urlsplit(self.path).path) or origin not in allowed_origins:
                self._send(b'{"error":"origin_not_allowed"}', "application/json", 403)
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/healthz":
                self._send(b'{"status":"UP","source_type":"mrc_telemetry"}', "application/json; charset=utf-8")
                return
            if path == "/v1/public/overview":
                try:
                    body = json.dumps(build_public_overview(repo_root), ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.exception("overview read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","source_type":"mrc_telemetry","stations":[]}', "application/json; charset=utf-8", 503)
                return
            if path == "/v1/public/stations":
                try:
                    body = json.dumps(build_public_station_list(repo_root), ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.exception("station list read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","source_type":"mrc_telemetry","stations":[]}', "application/json; charset=utf-8", 503)
                return
            if path == "/v1/public/health":
                try:
                    payload = build_public_dashboard_health(repo_root)
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.exception("dashboard health read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","stations":[]}', "application/json; charset=utf-8", 503)
                return
            if path == "/v1/public/dashboard/references":
                body = json.dumps(build_public_dashboard_references(), ensure_ascii=False, allow_nan=False).encode("utf-8")
                self._send(body, "application/json; charset=utf-8")
                return
            if path == "/v1/public/compare":
                query = parse_qs(urlsplit(self.path).query)
                station_ids = [value for value in query.get("stations", [""])[0].split(",") if value]
                period = query.get("period", ["24h"])[0]
                try:
                    payload = build_public_dashboard_comparison(
                        repo_root, station_ids, period=period,
                        start_date=query.get("start", [None])[0],
                        end_date=query.get("end", [None])[0],
                    )
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except ValueError as exc:
                    self._send(json.dumps({"error": "invalid_comparison", "reason": str(exc)}).encode(), "application/json; charset=utf-8", 400)
                except PermissionError:
                    self._send(b'{"error":"station_not_found_or_out_of_scope"}', "application/json; charset=utf-8", 404)
                except Exception as exc:
                    LOGGER.exception("dashboard comparison failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","stations":[]}', "application/json; charset=utf-8", 503)
                return
            detail_prefix = "/v1/public/stations/"
            history_suffix = "/history"
            if path.startswith(detail_prefix) and path.endswith(history_suffix):
                station_id = path[len(detail_prefix):-len(history_suffix)].rstrip("/")
                query = parse_qs(urlsplit(self.path).query)
                try:
                    payload = build_public_station_history(
                        repo_root, station_id, period=query.get("period", ["24h"])[0],
                        start_date=query.get("start", [None])[0],
                        end_date=query.get("end", [None])[0],
                    )
                    if payload is None:
                        self._send(b'{"error":"station_not_found_or_out_of_scope"}', "application/json", 404)
                    else:
                        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                        self._send(body, "application/json; charset=utf-8")
                except ValueError as exc:
                    self._send(json.dumps({"error": "invalid_history_request", "reason": str(exc)}).encode(), "application/json; charset=utf-8", 400)
                except Exception as exc:
                    LOGGER.exception("station history read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","points":[]}', "application/json; charset=utf-8", 503)
                return
            mrc_forecast_suffix = "/mrc-forecast"
            if path.startswith(detail_prefix) and path.endswith(mrc_forecast_suffix):
                station_id = path[len(detail_prefix):-len(mrc_forecast_suffix)].rstrip("/")
                if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal():
                    self._send(b'{"error":"station_not_found"}', "application/json", 404)
                    return
                try:
                    payload = build_public_station_forecast(repo_root, station_id)
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.exception("MRC official forecast read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","source_type":"mrc_official_forecast","forecast":[]}', "application/json; charset=utf-8", 503)
                return
            if path.startswith(detail_prefix):
                station_id = path[len(detail_prefix):]
                if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal():
                    self._send(b'{"error":"station_not_found"}', "application/json", 404)
                    return
                try:
                    detail = build_public_station_detail(repo_root, station_id)
                    if detail is None:
                        self._send(b'{"error":"station_not_found"}', "application/json", 404)
                    else:
                        body = json.dumps(detail, ensure_ascii=False, allow_nan=False).encode("utf-8")
                        self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.exception("station detail read failed: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","source_type":"mrc_telemetry","station":null}', "application/json; charset=utf-8", 503)
                return
            static = {
                "/": repo_root / "portfolio_ui" / "index.html",
                "/config.js": repo_root / "portfolio_ui" / "config.js",
                "/assets/app.css": repo_root / "portfolio_ui" / "assets" / "app.css",
                "/assets/app.js": repo_root / "portfolio_ui" / "assets" / "app.js",
                "/assets/station-basemap.svg": repo_root / "mekong_mlops" / "web" / "preview" / "station-basemap.svg",
                "/assets/station-basemap-manifest.json": repo_root / "mekong_mlops" / "web" / "preview" / "station-basemap-manifest.json",
            }
            target = static.get(path)
            if target and target.is_file():
                content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                self._send(target.read_bytes(), f"{content_type}; charset=utf-8")
                return
            self._send(b'{"error":"not_found"}', "application/json", 404)

        def do_HEAD(self) -> None:
            self.do_GET()

        def _method_not_allowed(self) -> None:
            self._send(b'{"error":"method_not_allowed"}', "application/json", 405)

        do_POST = do_PUT = do_PATCH = do_DELETE = _method_not_allowed

        def log_message(self, fmt: str, *args: Any) -> None:
            LOGGER.info("client=%s request=%s", self.client_address[0], fmt % args)

    return Handler


def run_server(repo_root: Path, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, origins: set[str] | None = None) -> None:
    if host != DEFAULT_HOST:
        raise ValueError("The portfolio API may bind only to 127.0.0.1")
    allow = origins or {DEFAULT_ORIGIN}
    if not allow or any(origin != DEFAULT_ORIGIN for origin in allow):
        raise ValueError("CORS origins must be the approved GitHub Pages origin only")
    log_dir = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_dir / "readonly-api.log", maxBytes=2097152, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[file_handler], force=True)
    server = ThreadingHTTPServer((host, port), make_handler(repo_root, allow))
    server.daemon_threads = True
    LOGGER.info("read-only portfolio server listening on %s:%d", host, port)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mekong read-only portfolio demo")
    sub = parser.add_subparsers(dest="action", required=True)
    refresh = sub.add_parser("refresh")
    refresh.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    serve = sub.add_parser("serve")
    serve.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    serve.add_argument("--host", choices=(DEFAULT_HOST,), default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--origin", action="append", default=[DEFAULT_ORIGIN])
    args = parser.parse_args(argv)
    if args.action == "refresh":
        result = refresh_forecast_snapshot(args.repo_root.resolve())
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    run_server(args.repo_root.resolve(), host=args.host, port=args.port, origins=set(args.origin))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
