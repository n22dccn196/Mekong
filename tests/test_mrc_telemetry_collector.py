from datetime import datetime, timezone

import pytest

from mekong_mlops.mrc_telemetry_collector import (
    CollectorBusyError,
    FetchResult,
    RecentTelemetryCollector,
    _parse_station_catalog,
    collector_run_lock,
    initialize_store,
    normalize_measurement_payload,
    parse_explicit_timestamp,
    persist_observations,
    record_pull,
    recent_update_proof,
    select_station_scope,
)


def test_explicit_timestamp_is_normalized_to_utc_and_naive_is_rejected():
    value = parse_explicit_timestamp("2026-11-22T07:00:00+07:00")
    assert value == datetime(2026, 11, 22, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="explicit UTC offset"):
        parse_explicit_timestamp("2026-11-22T00:00:00")


def test_recent_payload_normalizes_station_and_timestamp_without_mapping_abbreviations():
    payload = {
        "station": {"stationId": "039812", "name": "Dai Ngai", "river": "Bassac"},
        "measurements": [
            {"d": "2026-11-22T00:15:00Z", "w": 2.0, "r": 0.0, "b": 12.0, "t": 28.0},
            {"d": "2026-11-22T00:00:00Z", "w": 1.9, "r": 0.0, "b": 12.0, "t": 28.0},
        ],
    }
    station, rows, summary = normalize_measurement_payload(
        payload, requested_station_id="039812", retrieved_at_utc="2026-11-22T00:16:00Z"
    )
    assert station["stationId"] == "039812"
    assert rows[0]["observed_at_utc"] == "2026-11-22T00:15:00.000000Z"
    assert rows[0]["fields"] == payload["measurements"][0]
    assert summary["cadence_mode_minutes"] == 15.0
    assert summary["unit_metadata_present"] is False
    assert summary["datum_metadata_present"] is False
    assert summary["quality_metadata_present"] is False



def test_numeric_catalog_station_ids_are_padded_without_changing_raw_capture():
    parsed = _parse_station_catalog([
        {"stationId": 39801, "country": "Viet Nam"},
        {"stationId": "039812", "country": "Viet Nam"},
    ])
    assert [row["stationId"] for row in parsed] == ["039801", "039812"]



def test_scope_selects_all_vietnam_targets_and_only_curated_official_upstream_stations():
    catalog = [
        {"stationId": "039812", "name": "Dai Ngai", "country": "Viet Nam", "river": "Bassac", "latitude": 9.6, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "039801", "name": "Chau Doc", "country": "Viet Nam", "river": "Bassac", "latitude": 10.7, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "019803", "name": "Tan Chau", "country": "Viet Nam", "river": "Mekong", "latitude": 10.8, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "033401", "name": "Chaktomuk", "country": "Cambodia", "river": "Bassac", "latitude": 11.56, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "033402", "name": "Koh Khel", "country": "Cambodia", "river": "Bassac", "latitude": 11.24, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "010501", "name": "Chiang Saen", "country": "Thailand", "river": "Mekong", "latitude": 20.0, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "010701", "name": "Ban Xanghai", "country": "Lao PDR", "river": "Mekong", "latitude": 20.1, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "020106", "name": "Kompong Luong", "country": "Cambodia", "river": "Tonlesap", "latitude": 12.0, "wlSensor": True, "parsingEnabled": True},
        {"stationId": "099999", "name": "Unknown", "country": "Cambodia", "river": "Bassac", "latitude": 10.6, "wlSensor": True, "parsingEnabled": True},
    ]
    scope = select_station_scope(catalog)
    roles = {item["station_id"]: item["role"] for item in scope["station_roles"]}
    assert scope["vietnam_target_count"] == 3
    assert scope["verified_upstream_count"] == 3
    assert roles["033401"] == "verified_upstream"
    assert roles["033402"] == "verified_upstream"
    assert roles["010501"] == "verified_upstream"
    assert "010701" not in roles
    assert "020106" not in roles
    assert "099999" not in roles
    assert {item["station_id"] for item in scope["excluded_same_river_north_candidates"]} == {"010701"}


def test_collector_run_lock_rejects_a_concurrent_process(tmp_path):
    import subprocess
    import sys

    child_code = "\n".join([
        "from pathlib import Path",
        "import sys",
        "from mekong_mlops.mrc_telemetry_collector import collector_run_lock, CollectorBusyError",
        "try:",
        "    with collector_run_lock(Path(sys.argv[1])):",
        "        raise SystemExit(4)",
        "except CollectorBusyError:",
        "    raise SystemExit(0)",
    ])
    with collector_run_lock(tmp_path):
        result = subprocess.run([sys.executable, "-c", child_code, str(tmp_path)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_http_200_without_measurements_does_not_overwrite_good_observation(tmp_path):
    import json
    import sqlite3

    root = tmp_path / "collection"
    store = root / "normalized_observations.sqlite3"
    original = {
        "station_id": "039812",
        "observed_at_utc": "2026-11-22T00:00:00.000000Z",
        "fields_json": '{"d":"2026-11-22T00:00:00Z","w":1.25}',
        "row_sha256": "a" * 64,
        "fields": {"d": "2026-11-22T00:00:00Z", "w": 1.25},
    }
    initialize_store(store)
    persist_observations(
        store, station_id="039812", run_id="seed", retrieved_at_utc="2026-11-22T00:01:00Z",
        source_url="https://api.mrcmekong.org/example", rows=[original],
    )
    catalog_payload = [{
        "stationId": "039812", "name": "Dai Ngai", "country": "Viet Nam", "river": "Bassac",
        "latitude": 9.734, "longitude": 106.074, "wlSensor": True, "parsingEnabled": True,
    }]
    bad_payload = {"station": catalog_payload[0]}
    received = "2026-11-22T00:16:00Z"

    class FakeClient:
        def get_json(self, url):
            payload = catalog_payload if url.endswith("/stations") else bad_payload
            raw = json.dumps(payload, separators=(",", ":")).encode()
            return FetchResult(
                requested_url=url, final_url=url, status_code=200, raw=raw,
                received_at_utc=received, headers={"Content-Type": "application/json"},
                payload=payload, json_error_type=None, attempts=1,
            )

    collector = RecentTelemetryCollector(root, min_interval_seconds=0)
    collector.client = FakeClient()
    result = collector.run_once(["039812"])
    assert result["summary"]["failed_station_count"] == 1
    assert result["summary"]["new_points"] == 0
    with sqlite3.connect(store) as db:
        stored = db.execute(
            "SELECT fields_json,row_sha256 FROM observations WHERE station_id=? AND observed_at_utc=?",
            ("039812", original["observed_at_utc"]),
        ).fetchone()
        assert stored == (original["fields_json"], original["row_sha256"])
        assert db.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 0
        assert db.execute("SELECT status,http_status FROM pulls WHERE station_id=? ORDER BY id DESC LIMIT 1", ("039812",)).fetchone() == ("FAILED", 200)
    raw_path = root / result["stations"][0]["raw_path"]
    assert json.loads(raw_path.read_text(encoding="utf-8")) == bad_payload


def test_normalized_store_is_idempotent_and_records_corrections(tmp_path):
    path = tmp_path / "pilot.sqlite3"
    rows = [
        {
            "station_id": "039812",
            "observed_at_utc": "2026-11-22T00:00:00.000000Z",
            "fields_json": '{"d":"2026-11-22T00:00:00Z","w":1.0}',
            "row_sha256": "a" * 64,
            "fields": {"d": "2026-11-22T00:00:00Z", "w": 1.0},
        },
        {
            "station_id": "039812",
            "observed_at_utc": "2026-11-22T00:15:00.000000Z",
            "fields_json": '{"d":"2026-11-22T00:15:00Z","w":1.1}',
            "row_sha256": "b" * 64,
            "fields": {"d": "2026-11-22T00:15:00Z", "w": 1.1},
        },
    ]
    first = persist_observations(
        path, station_id="039812", run_id="run-1",
        retrieved_at_utc="2026-11-22T00:16:00Z", source_url="https://example.invalid/data", rows=rows,
    )
    assert first == {"new_points": 2, "unchanged_points": 0, "corrected_points": 0, "late_points": 0}
    repeated = persist_observations(
        path, station_id="039812", run_id="run-2",
        retrieved_at_utc="2026-11-22T00:31:00Z", source_url="https://example.invalid/data", rows=rows,
    )
    assert repeated["new_points"] == 0
    assert repeated["unchanged_points"] == 2
    corrected_rows = [dict(rows[0], fields_json='{"d":"2026-11-22T00:00:00Z","w":1.2}', row_sha256="c" * 64), rows[1]]
    corrected = persist_observations(
        path, station_id="039812", run_id="run-3",
        retrieved_at_utc="2026-11-22T00:46:00Z", source_url="https://example.invalid/data", rows=corrected_rows,
    )
    assert corrected["corrected_points"] == 1
    import sqlite3
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 1
def test_recent_update_proof_requires_two_consecutive_advances_across_three_distinct_pulls(tmp_path):
    path = tmp_path / "pilot.sqlite3"
    record_pull(
        path, station_id="039812", run_id="run-1",
        retrieved_at_utc="2026-11-22T00:16:00Z", status="OK", http_status=200,
        latest_observed_at_utc="2026-11-22T00:15:00Z", response_sha256="a" * 64, error_type=None,
    )
    assert recent_update_proof(path, "039812", now=datetime.fromisoformat("2026-11-22T00:16:00+00:00"))["verified"] is False
    record_pull(
        path, station_id="039812", run_id="run-2",
        retrieved_at_utc="2026-11-22T00:31:00Z", status="OK", http_status=200,
        latest_observed_at_utc="2026-11-22T00:30:00Z", response_sha256="b" * 64, error_type=None,
    )
    proof = recent_update_proof(path, "039812", now=datetime.fromisoformat("2026-11-22T00:32:00+00:00"))
    assert proof["verified"] is False
    assert proof["reason"] == "THREE_PULLS_REQUIRED"
    record_pull(
        path, station_id="039812", run_id="run-3",
        retrieved_at_utc="2026-11-22T00:46:00Z", status="OK", http_status=200,
        latest_observed_at_utc="2026-11-22T00:45:00Z", response_sha256="c" * 64, error_type=None,
    )
    proof = recent_update_proof(path, "039812", now=datetime.fromisoformat("2026-11-22T00:47:00+00:00"))
    assert proof["verified"] is True
    assert proof["older_observed_at_utc"] < proof["middle_observed_at_utc"] < proof["newer_observed_at_utc"]
