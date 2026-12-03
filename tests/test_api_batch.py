import json
from datetime import datetime, timedelta, timezone
import asyncio
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from mekong_mlops.api import create_app
from mekong_mlops.batch import score_file
from mekong_mlops.pipeline import run_training
from mekong_mlops.inference import load_artifact
from mekong_mlops.synthetic import generate_fixture


def post(app, path, payload):
    async def request():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(path, json=payload)

    return asyncio.run(request())


def get(app, path):
    async def request():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(request())


@pytest.fixture(scope="module")
def trained_demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("mekong-demo")
    data_path = root / "fixture.csv"
    model_dir = root / "model"
    frame = generate_fixture(data_path, stations=3, periods=800)
    report = run_training(
        data_path,
        model_dir,
        min_train_samples=60,
        min_station_test_samples=4,
        source_type="fixture",
        mlflow_tracking_uri=f"sqlite:///{root / 'mlflow.db'}",
        mlflow_artifact_root=root / "mlflow-artifacts",
    )
    assert report["training"]["model_trained"]
    return root, frame, model_dir / "model.joblib"


def test_batch_and_api_return_identical_forecast(trained_demo):
    root, frame, model_path = trained_demo
    input_path = root / "batch_input.csv"
    output_path = root / "batch_output.csv"
    frame.to_csv(input_path, index=False)
    batch_results = score_file(input_path, output_path, model_path)
    station = frame.loc[frame.station_id.eq("SYN-01")].sort_values("timestamp").copy()
    latest = station.timestamp.max()
    observation_rows = station.loc[:, ["timestamp", "water_level", "unit"]].tail(100).to_dict("records")
    request_body = {"station_id": "SYN-01", "forecast_at": latest, "observations": observation_rows}
    app = create_app(model_path)
    response = post(app, "/v1/forecast", request_body)
    assert response.status_code == 200, response.text
    api_result = response.json()
    batch_result = next(row for row in batch_results if row["station_id"] == "SYN-01")
    assert api_result["target_at"] == batch_result["target_at"]
    assert api_result["predicted_water_level"] == pytest.approx(batch_result["predicted_water_level"], abs=1e-12)
    assert api_result["api_version"] == batch_result["api_version"] == "v1"
    assert api_result["model_version"] == batch_result["model_version"]
    assert api_result["data_version"] == batch_result["data_version"]
    assert api_result["forecast_at"] == batch_result["forecast_at"]
    assert api_result["forecast_horizon_minutes"] == batch_result["forecast_horizon_minutes"]


def test_api_sorts_observations_and_rejects_future_duplicate_missing_history(trained_demo):
    _, frame, model_path = trained_demo
    station = frame.loc[frame.station_id.eq("SYN-01")].sort_values("timestamp")
    latest = station.timestamp.max()
    rows = station.loc[:, ["timestamp", "water_level", "unit"]].tail(100).to_dict("records")
    app = create_app(model_path)

    shuffled = {"station_id": "SYN-01", "forecast_at": latest, "observations": rows[::-1]}
    assert post(app, "/v1/forecast", shuffled).status_code == 200

    duplicate = dict(shuffled)
    duplicate["observations"] = rows + [rows[-1]]
    response = post(app, "/v1/forecast", duplicate)
    assert response.status_code == 422
    assert "Duplicate" in response.json()["detail"]

    future = dict(shuffled)
    future["observations"] = rows + [{"timestamp": (pd.Timestamp(latest) + pd.Timedelta(minutes=15)).isoformat(), "water_level": 2.0, "unit": "m"}]
    response = post(app, "/v1/forecast", future)
    assert response.status_code == 422
    assert "after forecast_at" in response.json()["detail"]

    short = dict(shuffled)
    short["observations"] = rows[-20:]
    response = post(app, "/v1/forecast", short)
    assert response.status_code == 422
    assert "Missing required lag" in response.json()["detail"] or "Missing observations" in response.json()["detail"]


def test_api_exposes_minimum_history_required_by_the_ui(trained_demo):
    _, frame, model_path = trained_demo
    app = create_app(model_path)
    status = get(app, "/api/status").json()
    minimum_history = status["forecast_contract"]["minimum_history_observations"]
    assert minimum_history == 97

    station = frame.loc[frame.station_id.eq("SYN-01")].sort_values("timestamp")
    latest = station.timestamp.max()
    rows = station.loc[:, ["timestamp", "water_level", "unit"]].tail(minimum_history).to_dict("records")
    response = post(app, "/v1/forecast", {"station_id": "SYN-01", "forecast_at": latest, "observations": rows})
    assert response.status_code == 200, response.text


def test_ui_builds_history_from_the_api_forecast_contract():
    page = (Path(__file__).parents[1] / "mekong_mlops" / "web" / "index.html").read_text(encoding="utf-8")
    assert "status.forecast_contract?.minimum_history_observations" in page
    assert "i = minimumHistoryObservations - 1" in page


def test_api_rejects_naive_time_and_missing_observation_fields(trained_demo):
    _, frame, model_path = trained_demo
    station = frame.loc[frame.station_id.eq("SYN-01")].sort_values("timestamp")
    rows = station.loc[:, ["timestamp", "water_level", "unit"]].tail(100).to_dict("records")
    app = create_app(model_path)
    body = {"station_id": "SYN-01", "forecast_at": "2024-01-01T00:00:00", "observations": rows}
    assert post(app, "/v1/forecast", body).status_code == 422
    body["forecast_at"] = pd.Timestamp(station.timestamp.max()).isoformat()
    body["observations"] = [{"timestamp": rows[-1]["timestamp"], "unit": "m"}]
    assert post(app, "/v1/forecast", body).status_code == 422


def test_api_logs_status_and_latency_without_request_payload(trained_demo, caplog):
    _, frame, model_path = trained_demo
    station = frame.loc[frame.station_id.eq("SYN-01")].sort_values("timestamp")
    rows = station.loc[:, ["timestamp", "water_level", "unit"]].tail(100).to_dict("records")
    payload = {
        "station_id": "SYN-01",
        "forecast_at": pd.Timestamp(station.timestamp.max()).isoformat(),
        "observations": rows + [rows[-1]],
    }
    app = create_app(model_path)
    with caplog.at_level("INFO", logger="uvicorn.error"):
        response = post(app, "/v1/forecast", payload)
    assert response.status_code == 422
    assert "request method=POST path=/v1/forecast status=422 latency_ms=" in caplog.text


def test_benchmark_report_has_fixture_provenance_and_metrics(trained_demo):
    root, _, _ = trained_demo
    report = json.loads((root / "model" / "benchmark.json").read_text())
    assert report["data"]["data_version"].startswith("sha256:")
    assert report["evaluation"]["folds_scored"] == 3
    assert report["data"]["source_type"] == "fixture"
    assert report["mlflow"]["status"] == "LOGGED_AND_REGISTERED"
    assert report["evaluation"]["overall"]["ridge"]["mae"] is not None
    assert report["evaluation"]["overall"]["persistence"]["rmse"] is not None


def test_fixture_trajectory_api_is_explicitly_not_live(trained_demo):
    root, _, model_path = trained_demo
    artifact = load_artifact(model_path)
    assert artifact["horizon_steps"] == 1
    app = create_app(model_path, mrc_db_path=root / "trajectory.sqlite3")
    app.state.artifact = artifact
    now = datetime.now(timezone.utc)
    interval = int(artifact["frequency_minutes"])
    origin = now.replace(minute=(now.minute // interval) * interval, second=0, microsecond=0)
    observations = []
    for index in range(120):
        timestamp = origin - timedelta(minutes=interval * (119 - index))
        observations.append({
            "timestamp": timestamp.isoformat(),
            "water_level": 2.0 + 0.01 * np.sin(index / 8),
            "unit": "m",
        })
    response = post(app, "/v1/forecast/trajectory", {
        "station_id": "039812",
        "forecast_at": origin.isoformat(),
        "observations": observations,
        "horizon_steps": [1, 4, 24],
        "threshold": {
            "value": 3.0,
            "unit": "m",
            "vertical_datum": "FIXTURE-DATUM",
            "source": "fixture only",
            "version": "fixture-v1",
        },
        "station_vertical_datum": "FIXTURE-DATUM",
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["source_type"] == "fixture"
    assert result["is_live_telemetry"] is False
    assert result["method"] == "recursive_one_step"
    assert result["requested_horizon_steps"] == [1, 4, 24]
    assert len(result["forecast_path"]) == 24
    assert result["threshold_exceedance_probability"]["status"] == "NOT_CALIBRATED"
    assert result["threshold_exceedance_probability"]["probability"] is None
def test_real_api_requires_fresh_mrc_telemetry_and_scores_when_target_arrives(trained_demo):
    root, _, model_path = trained_demo
    artifact = load_artifact(model_path)
    artifact["source_type"] = "real"
    artifact["model_version"] = "mekong-test-real-v1"
    rights_evidence = root / "rights-fixture.txt"
    rights_evidence.write_text("fixture-only rights test", encoding="utf-8")
    scope_path = root / "vn-station-scope.json"
    scope_path.write_text(json.dumps({
        "schema_version": 1,
        "authorization_status": "AUTHORIZED",
        "evidence_file": str(rights_evidence.resolve()),
        "rights": {
            "telemetry_read": True,
            "forecast_training": True,
            "forecast_display": True,
        },
        "stations": [{
            "station_id": "VN-TEST",
            "country_code": "VNM",
            "authorization_status": "AUTHORIZED",
            "river_name": "Test River",
            "branch": "Main",
            "timezone": "Asia/Ho_Chi_Minh",
            "cadence_minutes": int(artifact["frequency_minutes"]),
            "vertical_datum": "DATUM-TEST",
        }],
    }), encoding="utf-8")
    app = create_app(
        model_path,
        mrc_db_path=root / "mrc-score.sqlite3",
        vn_station_scope_path=scope_path,
    )
    app.state.artifact = artifact
    now = datetime.now(timezone.utc)
    interval = int(artifact["frequency_minutes"])
    origin = now.replace(minute=(now.minute // interval) * interval, second=0, microsecond=0)
    history_size = 120
    observations = []
    for index in range(history_size):
        timestamp = origin - timedelta(minutes=interval * (history_size - index - 1))
        observations.append({
            "timestamp": timestamp.isoformat(),
            "water_level": 3.0 + 0.01 * __import__("math").sin(index / 8),
            "unit": "m",
        })
    latest_level = observations[-1]["water_level"]
    body = {"station_id": "VN-TEST", "forecast_at": origin.isoformat(), "observations": observations}
    assert post(app, "/v1/forecast", body).status_code == 503

    store = app.state.mrc_store
    older = origin - timedelta(minutes=interval)
    older_level = observations[-2]["water_level"]
    store.ingest_timestamped_observation(
        station_id="VN-TEST", observed_at=older, water_level=older_level, unit="m",
        received_at_utc=older + timedelta(seconds=30), allowed_station_ids={"VN-TEST"},
    )
    store.record_telemetry_sync(
        status="OK", station_id="VN-TEST", latest_observed_at_utc=older,
        retrieved_at_utc=older + timedelta(minutes=1),
    )
    assert post(app, "/v1/forecast", body).status_code == 503

    store.ingest_timestamped_observation(
        station_id="VN-TEST", observed_at=origin, water_level=latest_level, unit="m",
        received_at_utc=now, allowed_station_ids={"VN-TEST"},
    )
    store.record_telemetry_sync(
        status="OK", station_id="VN-TEST", latest_observed_at_utc=origin,
        retrieved_at_utc=now,
    )
    response = post(app, "/v1/forecast", body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["prediction_intervals"]["80"]["status"] == "NOT_VERIFIED"
    target_at = datetime.fromisoformat(result["target_at"])
    scored = store.ingest_timestamped_observation(
        station_id="VN-TEST", observed_at=target_at, water_level=result["predicted_water_level"] + 0.1,
        unit="m", received_at_utc=target_at + timedelta(minutes=1), allowed_station_ids={"VN-TEST"},
    )
    assert scored["forecasts_scored"] == 1
    report = get(app, "/api/mrc/scores").json()
    assert report["source_type"] == "real_timestamped_mrc_telemetry_only"
    assert report["scores"][0]["n"] == 1
    assert report["scores"][0]["mae_m"] == pytest.approx(0.1)

def test_synthetic_trajectory_reads_real_path_history_only_from_server_store(trained_demo):
    # This temporary synthetic authorization fixture exercises API guardrails only.
    # It is not MRC evidence and does not establish live telemetry.
    root, _, model_path = trained_demo
    artifact = load_artifact(model_path)
    artifact.update(
        source_type="real",
        model_version="synthetic-authorization-test",
        forecast_path_evaluation={"status": "VERIFIED", "method": "recursive_one_step"},
    )
    rights_evidence = root / "synthetic-rights-test.txt"
    rights_evidence.write_text("synthetic test only", encoding="utf-8")
    scope_path = root / "synthetic-vn-station-scope.json"
    scope_path.write_text(json.dumps({
        "schema_version": 1,
        "authorization_status": "AUTHORIZED",
        "evidence_file": str(rights_evidence.resolve()),
        "rights": {
            "telemetry_read": True,
            "forecast_training": True,
            "forecast_display": True,
        },
        "stations": [{
            "station_id": "VN-TEST",
            "country_code": "VNM",
            "authorization_status": "AUTHORIZED",
            "river_name": "Test River",
            "branch": "Main",
            "timezone": "Asia/Ho_Chi_Minh",
            "cadence_minutes": int(artifact["frequency_minutes"]),
            "vertical_datum": "TEST-DATUM",
        }],
    }), encoding="utf-8")
    app = create_app(
        model_path,
        mrc_db_path=root / "synthetic-trajectory.sqlite3",
        vn_station_scope_path=scope_path,
    )
    app.state.artifact = artifact
    now = datetime.now(timezone.utc)
    interval = int(artifact["frequency_minutes"])
    origin = now.replace(minute=(now.minute // interval) * interval, second=0, microsecond=0)
    store = app.state.mrc_store
    history_size = 120
    for index in range(history_size):
        observed_at = origin - timedelta(minutes=interval * (history_size - index - 1))
        store.ingest_timestamped_observation(
            station_id="VN-TEST",
            observed_at=observed_at,
            water_level=2.0 + 0.01 * np.sin(index / 8),
            unit="m",
            received_at_utc=now,
            source_url="test://synthetic",
            allowed_station_ids={"VN-TEST"},
        )
    store.record_telemetry_sync(
        status="OK",
        station_id="VN-TEST",
        latest_observed_at_utc=origin - timedelta(minutes=interval),
        retrieved_at_utc=now - timedelta(minutes=1),
        source_url="test://synthetic",
    )
    store.record_telemetry_sync(
        status="OK",
        station_id="VN-TEST",
        latest_observed_at_utc=origin,
        retrieved_at_utc=now,
        source_url="test://synthetic",
    )

    malicious = post(app, "/v1/forecast/trajectory", {
        "station_id": "VN-TEST",
        "forecast_at": origin.isoformat(),
        "observations": [{
            "timestamp": origin.isoformat(),
            "water_level": 999.0,
            "unit": "m",
        }],
        "horizon_steps": [1, 4],
    })
    assert malicious.status_code == 422
    assert "server-side telemetry store" in malicious.json()["detail"]

    response = post(app, "/v1/forecast/trajectory", {
        "station_id": "VN-TEST",
        "forecast_at": origin.isoformat(),
        "horizon_steps": [1, 4],
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["source_type"] == "real"
    assert result["forecast_origin_at"] == origin.isoformat()
    assert result["missing_data"]["status"] == "COMPLETE"
    assert len(result["forecast_path"]) == 4
