"""Read-only MRC recent telemetry collector.

Raw responses and normalized timestamp-keyed observations are written under the
Windows checkout. This module never writes the serving API database and does
not map abbreviated measurement fields to physical units.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

API_ROOT = "https://api.mrcmekong.org/api/v1/time-series/telemetry/recent"
STATIONS_URL = f"{API_ROOT}/stations"
MEASUREMENT_URL = f"{API_ROOT}/measurement"
HISTORY_ROOT = "https://data-services.mrcmekong.org/api/v1/hydromet/station"
DEFAULT_ROOT = Path("artifacts/mrc/telemetry/recent")
EXPECTED_CADENCE_MINUTES = 15
MAX_RESPONSE_BYTES = 20_000_000
MAX_ATTEMPTS = 5
SAFE_HEADERS = ("Content-Type", "ETag", "Last-Modified", "Retry-After", "Content-Length")
TIMESTAMP_FIELD = "d"
VERIFIED_UPSTREAM_STATIONS: dict[str, tuple[str, str, str]] = {
    "010501": ("Chiang Saen", "Mekong", "Thailand"),
    "011201": ("Luang Prabang", "Mekong", "Lao PDR"),
    "011903": ("Chiang Khan", "Mekong", "Thailand"),
    "011901": ("Vientiane KM4", "Mekong", "Lao PDR"),
    "012002": ("Nong Khai 2", "Mekong", "Thailand"),
    "012703": ("Paksane", "Mekong", "Lao PDR"),
    "013101": ("Nakhon Phanom", "Mekong", "Thailand"),
    "013102": ("Thakhek", "Mekong", "Lao PDR"),
    "013401": ("Savannakhet", "Mekong", "Lao PDR"),
    "013402": ("Mukdahan", "Mekong", "Thailand"),
    "013801": ("Khong Chiam", "Mekong", "Thailand"),
    "013901": ("Pakse", "Mekong", "Lao PDR"),
    "014501": ("Stung Treng", "Mekong", "Cambodia"),
    "014901": ("Kratie", "Mekong", "Cambodia"),
    "019802": ("Kompong Cham", "Mekong", "Cambodia"),
    "019806": ("Neak Luong", "Mekong", "Cambodia"),
    "033401": ("Chaktomuk", "Bassac", "Cambodia"),
    "033402": ("Koh Khel", "Bassac", "Cambodia"),
}


class CollectorError(RuntimeError):
    pass


class CollectorBusyError(CollectorError):
    pass


class FetchError(CollectorError):
    def __init__(self, message: str, *, status_code: int | None = None, error_type: str = "FetchError"):
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status_code: int
    raw: bytes
    received_at_utc: str
    headers: dict[str, str]
    payload: Any | None
    json_error_type: str | None
    attempts: int


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("UTC timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_explicit_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("measurement timestamp is missing or not a string")
    raw = value.strip()
    candidate = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("measurement timestamp is not ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("measurement timestamp has no explicit UTC offset")
    return parsed.astimezone(timezone.utc)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".partial")
    temp.write_bytes(payload)
    temp.replace(path)


def _atomic_write_json(path: Path, value: Any) -> None:
    _atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _append_jsonl(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(_canonical_json(value) + "\n")
        stream.flush()


def _retry_after_seconds(headers: Any) -> float | None:
    raw = headers.get("Retry-After") if headers else None
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        try:
            when = parsedate_to_datetime(str(raw))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, (when.astimezone(timezone.utc) - utc_now()).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


class SourceClient:
    """GET-only client; it has no cookie jar and sends no authorization header."""

    def __init__(self, *, timeout_seconds: float = 25.0, min_interval_seconds: float = 2.0, sleep=time.sleep):
        self.timeout_seconds = timeout_seconds
        self.min_interval_seconds = max(0.0, min_interval_seconds)
        self.sleep = sleep
        self.last_request_started: float | None = None

    def _throttle(self) -> None:
        now = time.monotonic()
        if self.last_request_started is not None:
            wait = self.min_interval_seconds - (now - self.last_request_started)
            if wait > 0:
                self.sleep(wait)
        self.last_request_started = time.monotonic()

    def get_json(self, url: str) -> FetchResult:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._throttle()
            request = urllib.request.Request(
                url,
                headers={"Accept": "application/json", "User-Agent": "MekongMLOps-recent-collector/1.0"},
                method="GET",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
                    received = utc_text(utc_now())
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise FetchError("response exceeded local safety limit", status_code=response.status, error_type="ResponseTooLarge")
                    headers = {key: response.headers.get(key) for key in SAFE_HEADERS if response.headers.get(key) is not None}
                    payload = None
                    json_error = None
                    try:
                        payload = json.loads(raw.decode("utf-8-sig"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        json_error = type(exc).__name__
                    return FetchResult(url, response.geturl(), int(response.status), raw, received, headers, payload, json_error, attempt)
            except urllib.error.HTTPError as exc:
                status = int(exc.code)
                retry_after = _retry_after_seconds(exc.headers)
                retryable = status == 429 or 500 <= status < 600
                if retryable and attempt < MAX_ATTEMPTS:
                    delay = retry_after if retry_after is not None else min(60.0, 2.0 ** (attempt - 1))
                    if delay > 1800:
                        raise FetchError("Retry-After exceeds 30 minute collector wait limit", status_code=status, error_type="RetryAfterTooLong") from None
                    self.sleep(delay)
                    continue
                raise FetchError(f"HTTP {status}", status_code=status, error_type="HTTPStatusError") from None
            except (TimeoutError, OSError, urllib.error.URLError) as exc:
                if attempt < MAX_ATTEMPTS:
                    self.sleep(min(60.0, 2.0 ** (attempt - 1)))
                    continue
                raise FetchError("request failed after retries", error_type=type(exc).__name__) from None
        raise FetchError("request exhausted retry loop")


def _is_water_level_station(item: dict[str, Any]) -> bool:
    return item.get("wlSensor") is True and item.get("parsingEnabled") is True and bool(item.get("stationId"))


def select_station_scope(catalog: list[dict[str, Any]]) -> dict[str, Any]:
    vietnam = [item for item in catalog if str(item.get("country", "")).casefold() == "viet nam" and _is_water_level_station(item)]
    max_lat_by_river: dict[str, float] = {}
    for river in {str(item.get("river", "")).strip() for item in vietnam if item.get("river")}:
        latitudes = []
        for item in vietnam:
            if str(item.get("river", "")).strip() == river:
                try:
                    latitudes.append(float(item["latitude"]))
                except (KeyError, TypeError, ValueError):
                    pass
        if latitudes:
            max_lat_by_river[river] = max(latitudes)

    selected: dict[str, dict[str, Any]] = {}
    for item in vietnam:
        station_id = str(item["stationId"])
        selected[station_id] = {"station_id": station_id, "role": "vietnam_target",
            "relation_basis": "MRC telemetry catalog country=Viet Nam and wlSensor/parsingEnabled=true", "river": item.get("river")}

    by_id = {str(item.get("stationId")): item for item in catalog}
    verified, mismatches = [], []
    for station_id, (name, river, country) in VERIFIED_UPSTREAM_STATIONS.items():
        item = by_id.get(station_id)
        if item is None:
            mismatches.append({"station_id": station_id, "reason": "MISSING_FROM_CATALOG"})
            continue
        actual = tuple(str(item.get(k, "")).strip().casefold() for k in ("name", "river", "country"))
        if actual != tuple(x.casefold() for x in (name, river, country)) or not _is_water_level_station(item):
            mismatches.append({"station_id": station_id, "reason": "CATALOG_CROSSWALK_MISMATCH"})
            continue
        try:
            latitude = float(item["latitude"])
            target_latitude = max_lat_by_river[river]
        except (KeyError, TypeError, ValueError):
            mismatches.append({"station_id": station_id, "reason": "MISSING_TOPOLOGY_COORDINATE_OR_TARGET_RIVER"})
            continue
        if latitude <= target_latitude:
            mismatches.append({"station_id": station_id, "reason": "NOT_NORTH_OF_TARGET_ON_SAME_RIVER"})
            continue
        verified.append(item)
        selected[station_id] = {"station_id": station_id, "role": "verified_upstream",
            "relation_basis": "Official MRC RFMMC forecast-station crosswalk plus exact telemetry ID/name/country/river and north-of-target latitude; hydraulic influence and model utility remain unvalidated.",
            "river": item.get("river")}

    candidates = []
    for item in catalog:
        river = str(item.get("river", "")).strip()
        country = str(item.get("country", "")).strip()
        if not country or country.casefold() == "viet nam" or river not in max_lat_by_river or not _is_water_level_station(item):
            continue
        try:
            if float(item["latitude"]) > max_lat_by_river[river]:
                candidates.append(item)
        except (KeyError, TypeError, ValueError):
            pass
    verified_ids = {str(item["stationId"]) for item in verified}
    excluded = [{"station_id": str(item["stationId"]), "name": item.get("name"), "river": item.get("river"),
                 "reason": "OUTSIDE_CURATED_OFFICIAL_RFMMC_FORECAST_CROSSWALK"}
                for item in sorted(candidates, key=lambda row: str(row["stationId"])) if str(item["stationId"]) not in verified_ids]
    matched_rivers = {str(item.get("river", "")).strip() for item in verified}
    target_rivers = {str(item.get("river", "")).strip() for item in vietnam if item.get("river")}
    return {
        "vietnam_target_count": len(vietnam), "verified_upstream_count": len(verified),
        "upstream_candidate_count": len(verified), "excluded_same_river_north_candidate_count": len(excluded),
        "excluded_same_river_north_candidates": excluded, "upstream_catalog_crosswalk_mismatches": mismatches,
        "unmatched_vietnam_river_labels": sorted(target_rivers - matched_rivers),
        "selection_rule": "All eligible Viet Nam water-level stations; upstream collection is limited to the curated official MRC RFMMC forecast network with exact station ID/name/country/river metadata and north-of-target latitude on the same river. This collection scope does not prove hydraulic influence or forecast utility.",
        "station_roles": sorted(selected.values(), key=lambda row: (row["role"], row["station_id"])),
    }

def _parse_station_catalog(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise CollectorError("station catalog JSON root is not an array")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        station_id = str(item.get("stationId", "")).strip()
        if station_id.isdecimal():
            station_id = station_id.zfill(6)
        if not station_id or station_id in seen:
            continue
        seen.add(station_id)
        normalized_item = dict(item)
        normalized_item["stationId"] = station_id
        result.append(normalized_item)
    return result


def _time_metrics(timestamps: list[datetime], *, retrieved_at: datetime) -> dict[str, Any]:
    unique = sorted(set(timestamps))
    counts = Counter(timestamps)
    deltas = [
        (right - left).total_seconds() / 60.0
        for left, right in zip(unique, unique[1:])
        if right > left
    ]
    rounded = [round(delta, 3) for delta in deltas]
    cadence = Counter(rounded).most_common(1)[0][0] if rounded else None
    expected = float(cadence or EXPECTED_CADENCE_MINUTES)
    gaps = []
    for left, right in zip(unique, unique[1:]):
        minutes = (right - left).total_seconds() / 60.0
        if minutes > expected * 1.5:
            gaps.append({
                "from_utc": utc_text(left),
                "to_utc": utc_text(right),
                "gap_minutes": round(minutes, 3),
                "missing_expected_slots": max(0, int(math.floor(minutes / expected + 1e-9)) - 1),
            })
    best_run = current_run = 1 if unique else 0
    for delta in deltas:
        if abs(delta - EXPECTED_CADENCE_MINUTES) < 1e-6:
            current_run += 1
            best_run = max(best_run, current_run)
        else:
            current_run = 1
    latest = unique[-1] if unique else None
    age = (retrieved_at - latest).total_seconds() if latest else None
    return {
        "record_count": len(timestamps),
        "unique_timestamp_count": len(unique),
        "duplicate_timestamp_count": sum(count - 1 for count in counts.values()),
        "missing_timestamp_count": 0,
        "cadence_mode_minutes": cadence,
        "cadence_values_minutes": dict(sorted(Counter(rounded).items())),
        "gap_interval_count": len(gaps),
        "gap_intervals": gaps,
        "longest_contiguous_15m_points": best_run,
        "oldest_observed_at_utc": utc_text(unique[0]) if unique else None,
        "latest_observed_at_utc": utc_text(latest) if latest else None,
        "freshness_seconds_at_receive": round(age, 3) if age is not None else None,
        "future_timestamp": bool(age is not None and age < -60),
    }


def normalize_measurement_payload(
    payload: Any, *, requested_station_id: str, retrieved_at_utc: str
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("station"), dict):
        raise CollectorError("measurement response is missing station metadata")
    station = payload["station"]
    station_id = str(station.get("stationId", "")).strip()
    if station_id != requested_station_id:
        raise CollectorError("measurement response station ID does not match request")
    measurements = payload.get("measurements")
    if not isinstance(measurements, list):
        raise CollectorError("measurement response has no measurements array")
    received = datetime.fromisoformat(retrieved_at_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
    normalized: list[dict[str, Any]] = []
    timestamps: list[datetime] = []
    invalid_timestamp_count = 0
    field_names: set[str] = set()
    field_types: dict[str, set[str]] = {}
    for row in measurements:
        if not isinstance(row, dict):
            invalid_timestamp_count += 1
            continue
        field_names.update(str(key) for key in row)
        for key, value in row.items():
            field_types.setdefault(str(key), set()).add(
                "null" if value is None else "boolean" if isinstance(value, bool) else
                "number" if isinstance(value, (int, float)) else "string" if isinstance(value, str) else
                "array" if isinstance(value, list) else "object"
            )
        try:
            observed = parse_explicit_timestamp(row.get(TIMESTAMP_FIELD))
        except ValueError:
            invalid_timestamp_count += 1
            continue
        canonical = _canonical_json(row)
        normalized.append({
            "station_id": station_id,
            "observed_at_utc": utc_text(observed),
            "fields_json": canonical,
            "row_sha256": _sha256(canonical.encode("utf-8")),
            "fields": row,
        })
        timestamps.append(observed)
    metrics = _time_metrics(timestamps, retrieved_at=received)
    metrics["missing_timestamp_count"] = invalid_timestamp_count
    metrics["field_names"] = sorted(field_names)
    metrics["field_types"] = {key: sorted(value) for key, value in sorted(field_types.items())}
    metrics["timestamp_field"] = TIMESTAMP_FIELD
    metrics["metadata_fields"] = sorted(str(key) for key in station)
    metrics["unit_metadata_present"] = any(re.search(r"unit", str(key), re.I) for key in station)
    metrics["datum_metadata_present"] = any(re.search(r"datum|benchmark", str(key), re.I) for key in station)
    metrics["quality_metadata_present"] = any(re.search(r"quality|flag|qc", str(key), re.I) for key in station) or any(
        re.search(r"quality|flag|qc", key, re.I) for key in field_names
    )
    metrics["timezone_metadata_present"] = any(re.search(r"time.?zone|utc.?offset", str(key), re.I) for key in station)
    return station, normalized, metrics


def initialize_store(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path, timeout=30) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
                station_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                fields_json TEXT NOT NULL,
                row_sha256 TEXT NOT NULL,
                first_received_at_utc TEXT NOT NULL,
                last_received_at_utc TEXT NOT NULL,
                source_url TEXT NOT NULL,
                first_run_id TEXT NOT NULL,
                last_run_id TEXT NOT NULL,
                PRIMARY KEY (station_id, observed_at_utc)
            );
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                station_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                received_at_utc TEXT NOT NULL,
                prior_sha256 TEXT NOT NULL,
                new_sha256 TEXT NOT NULL,
                prior_fields_json TEXT NOT NULL,
                new_fields_json TEXT NOT NULL,
                run_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pulls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                station_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                status TEXT NOT NULL,
                http_status INTEGER,
                latest_observed_at_utc TEXT,
                response_sha256 TEXT,
                error_type TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pulls_station_received
                ON pulls(station_id, retrieved_at_utc DESC, id DESC);
        """)


def persist_observations(
    path: Path,
    *,
    station_id: str,
    run_id: str,
    retrieved_at_utc: str,
    source_url: str,
    rows: list[dict[str, Any]],
) -> dict[str, int]:
    initialize_store(path)
    stats = {"new_points": 0, "unchanged_points": 0, "corrected_points": 0, "late_points": 0}
    with sqlite3.connect(path, timeout=30) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        previous_latest = db.execute(
            "SELECT MAX(observed_at_utc) FROM observations WHERE station_id=?", (station_id,)
        ).fetchone()[0]
        latest_seen = previous_latest
        for row in rows:
            observed = row["observed_at_utc"]
            existing = db.execute(
                "SELECT * FROM observations WHERE station_id=? AND observed_at_utc=?",
                (station_id, observed),
            ).fetchone()
            if existing is None:
                late = bool(latest_seen and observed < latest_seen)
                stats["late_points"] += int(late)
                db.execute(
                    """INSERT INTO observations
                    (station_id,observed_at_utc,fields_json,row_sha256,first_received_at_utc,last_received_at_utc,source_url,first_run_id,last_run_id)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (station_id, observed, row["fields_json"], row["row_sha256"], retrieved_at_utc,
                     retrieved_at_utc, source_url, run_id, run_id),
                )
                stats["new_points"] += 1
                if latest_seen is None or observed > latest_seen:
                    latest_seen = observed
            elif existing["row_sha256"] == row["row_sha256"]:
                db.execute(
                    "UPDATE observations SET last_received_at_utc=?,last_run_id=? WHERE station_id=? AND observed_at_utc=?",
                    (retrieved_at_utc, run_id, station_id, observed),
                )
                stats["unchanged_points"] += 1
            else:
                db.execute(
                    """INSERT INTO corrections
                    (station_id,observed_at_utc,received_at_utc,prior_sha256,new_sha256,prior_fields_json,new_fields_json,run_id)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    (station_id, observed, retrieved_at_utc, existing["row_sha256"], row["row_sha256"],
                     existing["fields_json"], row["fields_json"], run_id),
                )
                db.execute(
                    """UPDATE observations SET fields_json=?,row_sha256=?,last_received_at_utc=?,source_url=?,last_run_id=?
                    WHERE station_id=? AND observed_at_utc=?""",
                    (row["fields_json"], row["row_sha256"], retrieved_at_utc, source_url, run_id, station_id, observed),
                )
                stats["corrected_points"] += 1
        db.commit()
    return stats


def record_pull(
    path: Path, *, station_id: str, run_id: str, retrieved_at_utc: str, status: str,
    http_status: int | None, latest_observed_at_utc: str | None, response_sha256: str | None,
    error_type: str | None,
) -> None:
    initialize_store(path)
    with sqlite3.connect(path, timeout=30) as db:
        db.execute(
            """INSERT INTO pulls
            (station_id,run_id,retrieved_at_utc,status,http_status,latest_observed_at_utc,response_sha256,error_type)
            VALUES (?,?,?,?,?,?,?,?)""",
            (station_id, run_id, retrieved_at_utc, status, http_status,
             latest_observed_at_utc, response_sha256, error_type),
        )


def recent_update_proof(path: Path, station_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    if not path.exists():
        return {"verified": False, "reason": "NO_NORMALIZED_STORE"}
    with sqlite3.connect(path, timeout=30) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT * FROM pulls WHERE station_id=? ORDER BY retrieved_at_utc DESC,id DESC LIMIT 3",
            (station_id,),
        ).fetchall()
    if len(rows) < 3:
        return {"verified": False, "reason": "THREE_PULLS_REQUIRED"}
    newer, middle, older = rows
    if any(row["status"] != "OK" for row in rows):
        return {"verified": False, "reason": "LATEST_THREE_PULLS_NOT_SUCCESSFUL"}
    if any(not row["latest_observed_at_utc"] for row in rows):
        return {"verified": False, "reason": "MEASUREMENT_TIMESTAMP_MISSING"}
    if len({row["run_id"] for row in rows}) != 3:
        return {"verified": False, "reason": "PULLS_NOT_FROM_DISTINCT_RUNS"}
    if not (newer["retrieved_at_utc"] > middle["retrieved_at_utc"] > older["retrieved_at_utc"]):
        return {"verified": False, "reason": "RECEIVE_TIME_NOT_INCREASING"}
    if not (newer["latest_observed_at_utc"] > middle["latest_observed_at_utc"] > older["latest_observed_at_utc"]):
        return {"verified": False, "reason": "TWO_CONSECUTIVE_MEASUREMENT_ADVANCES_REQUIRED"}
    current = now or utc_now()
    received = datetime.fromisoformat(newer["retrieved_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    measured = datetime.fromisoformat(newer["latest_observed_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    if (current - received).total_seconds() > EXPECTED_CADENCE_MINUTES * 2 * 60:
        return {"verified": False, "reason": "LATEST_PULL_STALE"}
    if (current - measured).total_seconds() > EXPECTED_CADENCE_MINUTES * 2 * 60:
        return {"verified": False, "reason": "LATEST_MEASUREMENT_STALE"}
    return {
        "verified": True,
        "reason": None,
        "older_received_at_utc": older["retrieved_at_utc"],
        "middle_received_at_utc": middle["retrieved_at_utc"],
        "newer_received_at_utc": newer["retrieved_at_utc"],
        "older_observed_at_utc": older["latest_observed_at_utc"],
        "middle_observed_at_utc": middle["latest_observed_at_utc"],
        "newer_observed_at_utc": newer["latest_observed_at_utc"],
    }


def _write_station_csv(path: Path, catalog: list[dict[str, Any]]) -> None:
    columns = ("stationId", "name", "river", "country", "latitude", "longitude", "stationType",
               "wlSensor", "wlSensorType", "parsingEnabled", "showOnWebsite", "lastStatus")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for item in catalog:
            writer.writerow({key: item.get(key) for key in columns})


def summarize_history_payload(payload: Any) -> dict[str, Any]:
    keys: set[str] = set()
    arrays: list[tuple[str, int]] = []
    timestamp_strings: list[datetime] = []

    def visit(value: Any, path: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                name = str(key)
                child_path = f"{path}.{name}" if path else name
                keys.add(child_path)
                if isinstance(child, list):
                    arrays.append((child_path, len(child)))
                if isinstance(child, str) and (name == "d" or re.search(r"time|date|timestamp", name, re.I)):
                    try:
                        timestamp_strings.append(parse_explicit_timestamp(child))
                    except ValueError:
                        pass
                visit(child, child_path)
        elif isinstance(value, list):
            for child in value:
                visit(child, path)

    visit(payload)
    deltas = [(b - a).total_seconds() / 60 for a, b in zip(sorted(set(timestamp_strings)), sorted(set(timestamp_strings))[1:])]
    return {
        "field_paths": sorted(keys),
        "array_counts": [{"path": name, "count": count} for name, count in arrays],
        "timestamp_count_with_explicit_zone": len(timestamp_strings),
        "oldest_timestamp_utc": utc_text(min(timestamp_strings)) if timestamp_strings else None,
        "latest_timestamp_utc": utc_text(max(timestamp_strings)) if timestamp_strings else None,
        "cadence_values_minutes": dict(sorted(Counter(round(value, 3) for value in deltas).items())),
    }


_RUN_LOCK_GUARD = threading.Lock()
_ACTIVE_RUN_LOCKS: set[str] = set()


@contextmanager
def collector_run_lock(root: Path):
    """Single writer lock for manual runs and a future Windows scheduled task."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".collector.lock"
    key = str(lock_path.resolve())
    with _RUN_LOCK_GUARD:
        if key in _ACTIVE_RUN_LOCKS:
            raise CollectorBusyError("another collector run is active for this root")
        _ACTIVE_RUN_LOCKS.add(key)
    handle = None
    lock_kind = None
    try:
        handle = lock_path.open("a+b")
        if os.name == "nt":
            import msvcrt
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise CollectorBusyError("another collector process holds the run lock") from None
            lock_kind = "windows"
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise CollectorBusyError("another collector process holds the run lock") from None
            lock_kind = "posix"
        yield
    finally:
        try:
            if handle is not None:
                try:
                    if lock_kind == "windows":
                        import msvcrt
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    elif lock_kind == "posix":
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                finally:
                    handle.close()
        finally:
            with _RUN_LOCK_GUARD:
                _ACTIVE_RUN_LOCKS.discard(key)


class RecentTelemetryCollector:
    def __init__(
        self, root: Path = DEFAULT_ROOT, *, min_interval_seconds: float = 2.0,
        timeout_seconds: float = 25.0, sleep=time.sleep,
    ):
        self.root = root
        self.client = SourceClient(timeout_seconds=timeout_seconds, min_interval_seconds=min_interval_seconds, sleep=sleep)
        self.logger = logging.getLogger("mekong.mrc.recent")
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            log_dir = root / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(log_dir / "collector.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            formatter = logging.Formatter("%(asctime)sZ %(levelname)s %(message)s")
            formatter.converter = time.gmtime
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)

    def run_once(self, station_ids: list[str] | None = None) -> dict[str, Any]:
        with collector_run_lock(self.root):
            return self._run_once_unlocked(station_ids)

    def _run_once_unlocked(self, station_ids: list[str] | None = None) -> dict[str, Any]:
        started = utc_now()
        run_id = started.strftime("%Y%m%dT%H%M%S") + "Z"
        run_dir = self.root / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "run_id": run_id,
            "started_at_utc": utc_text(started),
            "source_type": "mrc_recent_telemetry",
            "training_eligible": False,
            "forecast_display_allowed": False,
            "model_promotion_allowed": False,
            "usage_rights": "NOT_ASSESSED",
            "authentication_used": False,
            "request_method": "GET",
            "requests": [],
            "stations": [],
        }
        try:
            catalog_fetch = self.client.get_json(STATIONS_URL)
            catalog_path = run_dir / "stations.json"
            _atomic_write(catalog_path, catalog_fetch.raw)
            if catalog_fetch.status_code != 200 or catalog_fetch.payload is None:
                raise CollectorError(f"station catalog unavailable: HTTP {catalog_fetch.status_code}")
            catalog = _parse_station_catalog(catalog_fetch.payload)
            scope = select_station_scope(catalog)
            _write_station_csv(run_dir / "station_catalog.csv", catalog)
            catalog_record = {
                "kind": "station_catalog",
                "url": catalog_fetch.requested_url,
                "final_url": catalog_fetch.final_url,
                "http_status": catalog_fetch.status_code,
                "received_at_utc": catalog_fetch.received_at_utc,
                "raw_path": str(catalog_path.relative_to(self.root)).replace("\\", "/"),
                "raw_sha256": _sha256(catalog_fetch.raw),
                "raw_bytes": len(catalog_fetch.raw),
                "station_count": len(catalog),
                "expected_station_count_reference": 79,
                "attempts": catalog_fetch.attempts,
                "response_headers": catalog_fetch.headers,
                "field_names": sorted({str(key) for item in catalog for key in item}),
            }
            manifest["requests"].append(catalog_record)
            manifest["catalog_count"] = len(catalog)
            manifest["station_scope"] = scope
            if station_ids:
                requested = set(station_ids)
                known = {str(item["stationId"]) for item in catalog}
                missing = sorted(requested - known)
                if missing:
                    raise CollectorError("requested station IDs not present in catalog: " + ",".join(missing))
                selected = [row for row in scope["station_roles"] if row["station_id"] in requested]
                already = {row["station_id"] for row in selected}
                for station_id in sorted(requested - already):
                    selected.append({"station_id": station_id, "role": "explicit_pilot", "relation_basis": "explicit operator pilot"})
            else:
                selected = list(scope["station_roles"])
            store_path = self.root / "normalized_observations.sqlite3"
            initialize_store(store_path)
            for index, item in enumerate(selected):
                station_id = item["station_id"]
                url = f"{MEASUREMENT_URL}/{station_id}"
                raw_path = run_dir / "measurements" / f"{station_id}.json"
                record: dict[str, Any] = {
                    "kind": "measurement",
                    "station_id": station_id,
                    "role": item["role"],
                    "river": item.get("river"),
                    "url": url,
                    "received_at_utc": utc_text(utc_now()),
                }
                try:
                    fetched = self.client.get_json(url)
                    _atomic_write(raw_path, fetched.raw)
                    record.update({
                        "final_url": fetched.final_url,
                        "http_status": fetched.status_code,
                        "received_at_utc": fetched.received_at_utc,
                        "raw_path": str(raw_path.relative_to(self.root)).replace("\\", "/"),
                        "raw_sha256": _sha256(fetched.raw),
                        "raw_bytes": len(fetched.raw),
                        "attempts": fetched.attempts,
                        "response_headers": fetched.headers,
                        "json_error_type": fetched.json_error_type,
                    })
                    if fetched.status_code != 200 or fetched.payload is None:
                        raise CollectorError(f"measurement response is not valid JSON HTTP 200 for {station_id}")
                    station_meta, normalized, metrics = normalize_measurement_payload(
                        fetched.payload, requested_station_id=station_id, retrieved_at_utc=fetched.received_at_utc
                    )
                    persistence = persist_observations(
                        store_path, station_id=station_id, run_id=run_id,
                        retrieved_at_utc=fetched.received_at_utc, source_url=url, rows=normalized,
                    )
                    latest = metrics["latest_observed_at_utc"]
                    record.update({
                        "status": "OK",
                        "measurement_summary": metrics,
                        "store": persistence,
                        "station_metadata_summary": {
                            "station_id": station_id,
                            "name": station_meta.get("name"),
                            "river": station_meta.get("river"),
                            "country": station_meta.get("country"),
                            "station_type": station_meta.get("stationType"),
                            "public_status": station_meta.get("lastStatus"),
                            "water_level_sensor": station_meta.get("wlSensor"),
                            "water_level_sensor_type": station_meta.get("wlSensorType"),
                        },
                    })
                    record_pull(
                        store_path, station_id=station_id, run_id=run_id,
                        retrieved_at_utc=fetched.received_at_utc, status="OK",
                        http_status=fetched.status_code, latest_observed_at_utc=latest,
                        response_sha256=record["raw_sha256"], error_type=None,
                    )
                    self.logger.info(
                        "station=%s status=OK http=200 rows=%d new=%d unchanged=%d corrected=%d",
                        station_id, metrics["record_count"], persistence["new_points"],
                        persistence["unchanged_points"], persistence["corrected_points"],
                    )
                except FetchError as exc:
                    record.update({"status": "FAILED", "http_status": exc.status_code, "error_type": exc.error_type})
                    record_pull(
                        store_path, station_id=station_id, run_id=run_id,
                        retrieved_at_utc=utc_text(utc_now()), status="FAILED",
                        http_status=exc.status_code, latest_observed_at_utc=None,
                        response_sha256=None, error_type=exc.error_type,
                    )
                    self.logger.warning("station=%s status=FAILED http=%s error=%s", station_id, exc.status_code, exc.error_type)
                except Exception as exc:
                    record.update({"status": "FAILED", "error_type": type(exc).__name__})
                    record_pull(
                        store_path, station_id=station_id, run_id=run_id,
                        retrieved_at_utc=utc_text(utc_now()), status="FAILED",
                        http_status=record.get("http_status"), latest_observed_at_utc=None,
                        response_sha256=record.get("raw_sha256"), error_type=type(exc).__name__,
                    )
                    self.logger.warning("station=%s status=FAILED error=%s", station_id, type(exc).__name__)
                proof = recent_update_proof(store_path, station_id)
                record["recent_update_proof"] = proof
                record["operational_live_enabled"] = False
                manifest["stations"].append(record)
            manifest["finished_at_utc"] = utc_text(utc_now())
            manifest["summary"] = {
                "selected_station_count": len(selected),
                "successful_station_count": sum(row.get("status") == "OK" for row in manifest["stations"]),
                "failed_station_count": sum(row.get("status") != "OK" for row in manifest["stations"]),
                "new_points": sum(row.get("store", {}).get("new_points", 0) for row in manifest["stations"]),
                "unchanged_points": sum(row.get("store", {}).get("unchanged_points", 0) for row in manifest["stations"]),
                "corrected_points": sum(row.get("store", {}).get("corrected_points", 0) for row in manifest["stations"]),
                "duplicate_rows_in_payloads": sum(row.get("measurement_summary", {}).get("duplicate_timestamp_count", 0) for row in manifest["stations"]),
                "missing_timestamp_rows": sum(row.get("measurement_summary", {}).get("missing_timestamp_count", 0) for row in manifest["stations"]),
                "live_updates_verified_station_count": sum(row.get("recent_update_proof", {}).get("verified", False) for row in manifest["stations"]),
            }
            _atomic_write_json(run_dir / "manifest.json", manifest)
            _append_jsonl(self.root / "runs.jsonl", {
                "run_id": run_id, "manifest_path": str((run_dir / "manifest.json").relative_to(self.root)).replace("\\", "/"),
                "summary": manifest["summary"],
            })
            return manifest
        except Exception:
            manifest["finished_at_utc"] = utc_text(utc_now())
            manifest["fatal_error_type"] = "CollectorError"
            _atomic_write_json(run_dir / "manifest.json", manifest)
            raise

    def history_probe(self, *, station_id: str, start_date: str, end_date: str) -> dict[str, Any]:
        if not re.fullmatch(r"\d{6}", station_id):
            raise ValueError("station_id must be six digits")
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if end <= start:
            raise ValueError("end_date must be after start_date")
        probe_id = utc_now().strftime("%Y%m%dT%H%M%S") + "Z"
        probe_dir = self.root / "history_probes" / probe_id
        probe_dir.mkdir(parents=True, exist_ok=False)
        url = f"{HISTORY_ROOT}/{station_id}/{start.isoformat()}/{end.isoformat()}"
        manifest: dict[str, Any] = {
            "probe_id": probe_id,
            "source_type": "mrc_hydromet_history_probe",
            "station_id": station_id,
            "requested_start_date": start.isoformat(),
            "requested_end_date_exclusive_or_inclusive": end.isoformat(),
            "url": url,
            "request_method": "GET",
            "authentication_used": False,
            "usage_rights": "NOT_ASSESSED",
            "status": "NOT_RUN",
        }
        try:
            fetched = self.client.get_json(url)
            manifest.update({
                "http_status": fetched.status_code,
                "received_at_utc": fetched.received_at_utc,
                "raw_sha256": _sha256(fetched.raw),
                "raw_bytes": len(fetched.raw),
                "attempts": fetched.attempts,
                "response_headers": fetched.headers,
                "json_error_type": fetched.json_error_type,
            })
            if fetched.status_code == 200:
                raw_path = probe_dir / "response.json"
                _atomic_write(raw_path, fetched.raw)
                manifest["raw_path"] = str(raw_path.relative_to(self.root)).replace("\\", "/")
                if fetched.payload is not None:
                    manifest["response_shape_summary"] = summarize_history_payload(fetched.payload)
                    manifest["status"] = "HTTP_200_REVIEW_SCHEMA_AND_RIGHTS"
                else:
                    manifest["status"] = "HTTP_200_INVALID_JSON"
            else:
                manifest["status"] = f"HTTP_{fetched.status_code}"
        except FetchError as exc:
            manifest.update({"status": "REQUEST_FAILED", "http_status": exc.status_code, "error_type": exc.error_type})
        manifest["finished_at_utc"] = utc_text(utc_now())
        _atomic_write_json(probe_dir / "manifest.json", manifest)
        return manifest


def configure_logging(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect public MRC recent telemetry on the Windows host.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--station-ids", help="Optional comma-separated pilot IDs; default collects eligible Viet Nam targets and curated official MRC upstream stations.")
    parser.add_argument("--min-interval-seconds", type=float, default=2.0)
    parser.add_argument("--timeout-seconds", type=float, default=25.0)
    parser.add_argument("--history-probe", action="store_true")
    parser.add_argument("--station-id", default="039812")
    parser.add_argument("--start-date", default="2026-11-20")
    parser.add_argument("--end-date", default="2026-11-21")
    args = parser.parse_args()
    collector = RecentTelemetryCollector(
        args.root,
        min_interval_seconds=args.min_interval_seconds,
        timeout_seconds=args.timeout_seconds,
    )
    if args.history_probe:
        result = collector.history_probe(
            station_id=args.station_id, start_date=args.start_date, end_date=args.end_date
        )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    ids = [item.strip() for item in args.station_ids.split(",") if item.strip()] if args.station_ids else None
    result = collector.run_once(ids)
    print(json.dumps({"run_id": result["run_id"], "summary": result["summary"], "catalog_count": result.get("catalog_count")}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
