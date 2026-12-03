from datetime import datetime, timedelta

from mekong_mlops.alerts import (
    canonical_bulletin_source_type,
    classify_official_ffg,
    evaluate_project_riverine_signal,
    load_vn_station_scope,
)
from mekong_mlops.mrc_ingest import BulletinStore


NOW = datetime.fromisoformat("2026-11-21T12:00:00+00:00")


def _station():
    return {
        "station_id": "VN-TEST",
        "country_code": "VNM",
        "authorization_status": "AUTHORIZED",
        "river_name": "Test River",
        "branch": "Main",
        "timezone": "Asia/Ho_Chi_Minh",
        "cadence_minutes": 15,
        "vertical_datum": "DATUM-1",
    }


def _threshold():
    return {"value": 10, "unit": "m", "vertical_datum": "DATUM-1", "source": "authorized-levels", "version": "v1"}


def _observation(at=NOW - timedelta(minutes=5), level=10.5):
    return {
        "station_id": "VN-TEST",
        "source_type": "mrc_authorized_telemetry",
        "observed_at_utc": at.isoformat(),
        "received_at_utc": (at + timedelta(seconds=30)).isoformat(),
        "water_level": level,
        "unit": "m",
        "vertical_datum": "DATUM-1",
    }


def test_live_proof_is_required_even_for_vietnam_station():
    result = evaluate_project_riverine_signal(
        _station(), _observation(), _threshold(),
        authorized_station_ids={"VN-TEST"}, live_proof_verified=False, now=NOW,
    )
    assert result["status"] == "LIVE_BLOCKED"
    assert result["signals"] == []


def test_fixture_or_bulletin_cannot_create_live_signal():
    observation = _observation()
    observation["source_type"] = "public_bulletin_fetch"
    result = evaluate_project_riverine_signal(
        _station(), observation, _threshold(),
        authorized_station_ids={"VN-TEST"}, live_proof_verified=True, now=NOW,
    )
    assert result["status"] == "LIVE_BLOCKED"
    assert result["signals"] == []


def test_stale_observation_hides_signal():
    result = evaluate_project_riverine_signal(
        _station(), _observation(at=NOW - timedelta(minutes=40)), _threshold(),
        authorized_station_ids={"VN-TEST"}, live_proof_verified=True, now=NOW,
    )
    assert result["status"] == "HIDDEN_STALE_DATA"
    assert result["signals"] == []


def test_missing_threshold_metadata_hides_signal():
    threshold = _threshold()
    threshold["version"] = ""
    result = evaluate_project_riverine_signal(
        _station(), _observation(), threshold,
        authorized_station_ids={"VN-TEST"}, live_proof_verified=True, now=NOW,
    )
    assert result["status"] == "HIDDEN_MISSING_METADATA"
    assert result["signals"] == []


def test_observed_and_forecast_threshold_crossings_are_distinct_and_bands_fail_closed():
    issue = NOW - timedelta(minutes=2)
    forecast = {
        "model_status": "VERIFIED",
        "trained_on_authorized_data": True,
        "model_version": "ridge-v1",
        "issued_at_utc": issue.isoformat(),
        "target_at_utc": (NOW + timedelta(hours=1)).isoformat(),
        "data_available_at_utc": (issue - timedelta(minutes=1)).isoformat(),
        "latest_observation_at_utc": (issue - timedelta(minutes=1)).isoformat(),
        "water_level": 11.0,
        "unit": "m",
        "vertical_datum": "DATUM-1",
        "prediction_intervals": {
            "80": {"status": "VERIFIED", "display_allowed": True, "lower_m": 10.2, "upper_m": 11.2},
            "95": {"status": "UNVERIFIED", "display_allowed": True, "lower_m": 9.9, "upper_m": 11.8},
        },
    }
    result = evaluate_project_riverine_signal(
        _station(), _observation(), _threshold(),
        authorized_station_ids={"VN-TEST"}, live_proof_verified=True, now=NOW, forecast=forecast,
    )
    assert result["status"] == "READY"
    assert result["observed_threshold_exceedance"] == "EXCEEDED"
    assert result["forecast_threshold_exceedance"] == "EXCEEDED"
    assert {row["type"] for row in result["signals"]} == {
        "observed_threshold_exceedance", "forecast_threshold_exceedance",
    }
    assert list(result["prediction_intervals"]) == ["80"]


def test_vn_scope_requires_rights_evidence_and_station_mapping(tmp_path):
    path = tmp_path / "scope.json"
    path.write_text(
        '{"authorization_status":"NOT_AUTHORIZED","stations":[]}',
        encoding="utf-8",
    )
    assert load_vn_station_scope(path)["station_ids"] == []


def test_public_bulletin_legacy_label_is_not_live():
    assert canonical_bulletin_source_type("public_bulletin_live") == "public_bulletin_fetch"


def test_successful_pulls_without_new_measurements_do_not_prove_live(tmp_path):
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    observed = NOW - timedelta(minutes=5)
    store.ingest_timestamped_observation(
        station_id="CSA", observed_at=observed, water_level=3.2, unit="m",
        received_at_utc=observed + timedelta(seconds=30),
    )
    for received in (NOW - timedelta(minutes=4), NOW - timedelta(minutes=3)):
        store.record_telemetry_sync(
            status="OK", station_id="CSA", latest_observed_at_utc=observed,
            retrieved_at_utc=received, http_status=200,
        )
    proof = store.telemetry_live_proof("CSA", frequency_minutes=15, now=NOW)
    assert proof["live_verified"] is False
    assert proof["reason"] == "NO_NEW_MEASUREMENT_ACROSS_PULLS"


def test_live_proof_requires_two_new_timestamped_measurements(tmp_path):
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    older = NOW - timedelta(minutes=20)
    newer = NOW - timedelta(minutes=5)
    store.ingest_timestamped_observation(
        station_id="CSA", observed_at=older, water_level=3.1, unit="m",
        received_at_utc=older + timedelta(seconds=30),
    )
    store.record_telemetry_sync(
        status="OK", station_id="CSA", latest_observed_at_utc=older,
        retrieved_at_utc=older + timedelta(minutes=1), http_status=200,
    )
    store.ingest_timestamped_observation(
        station_id="CSA", observed_at=newer, water_level=3.2, unit="m",
        received_at_utc=newer + timedelta(seconds=30),
    )
    store.record_telemetry_sync(
        status="OK", station_id="CSA", latest_observed_at_utc=newer,
        retrieved_at_utc=newer + timedelta(minutes=1), http_status=200,
    )
    proof = store.telemetry_live_proof("CSA", frequency_minutes=15, now=NOW)
    assert proof["live_verified"] is True
    assert proof["successful_pulls"] == 2


def test_official_ffg_requires_access_and_issue_time():
    assert classify_official_ffg(access_authorized=False, issue_time_utc=NOW)["status"] == "ACCESS_BLOCKED"
    assert classify_official_ffg(access_authorized=True, issue_time_utc=None, now=NOW)["status"] == "HIDDEN_NO_ISSUE_TIME"
    assert classify_official_ffg(
        access_authorized=True, issue_time_utc=(NOW - timedelta(hours=1)).isoformat(), now=NOW,
    )["status"] == "AVAILABLE"
