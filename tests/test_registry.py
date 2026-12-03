import asyncio
import hashlib
import json
from pathlib import Path

import httpx
import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from mekong_mlops.api import create_app
from mekong_mlops.features import FEATURE_COLUMNS
from mekong_mlops.registry import RegistryError, promote_model, read_serving_pointer, rollback_model
from mekong_mlops.synthetic import generate_fixture


def artifact_for(version: str, *, valid_schema: bool = True) -> dict:
    x = np.asarray([[i + j / 10 for j in range(len(FEATURE_COLUMNS))] for i in range(12)], dtype=float)
    y = np.linspace(1.0, 1.5, len(x))
    model = make_pipeline(StandardScaler(), Ridge(alpha=1.0)).fit(pd.DataFrame(x, columns=FEATURE_COLUMNS), y)
    columns = list(FEATURE_COLUMNS)
    if not valid_schema:
        columns[-1] = "wrong_feature"
    return {
        "artifact_schema_version": 1,
        "model": model,
        "model_version": version,
        "data_version": f"sha256:{version}",
        "feature_columns": columns,
        "frequency_minutes": 15,
        "horizon_steps": 1,
        "horizon_minutes": 15,
        "unit": "m",
        "source_type": "fixture",
        "pipeline_version": "test",
        "training_sample_count": len(x),
        "sklearn_version": "test",
    }


def get_json(app, path: str) -> dict:
    async def request():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(path)
            return response.status_code, response.json()

    return asyncio.run(request())[1]


def write_bundle(directory, version: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    model_path = directory / "model.joblib"
    joblib.dump(artifact_for(version), model_path)
    file_hash = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    data_version = f"sha256:{version}"
    benchmark = {
        "data": {"data_version": data_version, "source_type": "fixture", "usable_records": 180, "station_count": 2},
        "evaluation": {
            "status": "COMPLETE",
            "overall": {
                "ridge": {"n": 12, "mae": 0.1, "rmse": 0.12},
                "persistence": {"n": 12, "mae": 0.2, "rmse": 0.24},
            },
        },
        "training": {"model_version": version},
    }
    (directory / "benchmark.json").write_text(json.dumps(benchmark), encoding="utf-8")
    data_manifest = {"normalized_data_version": data_version, "source_type": "fixture"}
    (directory / "data_manifest.json").write_text(json.dumps(data_manifest), encoding="utf-8")
    source_manifest = {
        "model_version": version,
        "data_version": data_version,
        "source_type": "fixture",
        "artifact_sha256": file_hash(model_path),
        "benchmark_sha256": file_hash(directory / "benchmark.json"),
        "data_manifest_sha256": file_hash(directory / "data_manifest.json"),
    }
    (directory / "manifest.json").write_text(json.dumps(source_manifest), encoding="utf-8")
    return model_path


def test_promote_reject_invalid_preserve_active_reload_and_rollback(tmp_path, monkeypatch):
    fixture_path = tmp_path / "smoke.csv"
    generate_fixture(fixture_path, stations=2, periods=180)
    registry_dir = tmp_path / "registry"
    monkeypatch.setenv("MEKONG_REGISTRY_DIR", str(registry_dir))
    app = create_app()

    first_path = write_bundle(tmp_path / "v1", "model-v1")
    first = promote_model(first_path, fixture_path, registry_dir)
    assert first["previous_model_version"] is None
    assert get_json(app, "/health")["model_version"] == "model-v1"
    assert get_json(app, "/api/status")["benchmark"]["matches_serving_model"] is True

    invalid_path = tmp_path / "model-invalid.joblib"
    joblib.dump(artifact_for("model-invalid", valid_schema=False), invalid_path)
    with pytest.raises(RegistryError, match="schema loading"):
        promote_model(invalid_path, fixture_path, registry_dir)
    assert read_serving_pointer(registry_dir)["model_version"] == "model-v1"
    assert get_json(app, "/health")["model_version"] == "model-v1"

    second_path = write_bundle(tmp_path / "v2", "model-v2")
    promote_model(second_path, fixture_path, registry_dir)
    second_health = get_json(app, "/health")
    assert second_health["model_version"] == "model-v2"
    assert second_health["api_version"] == "v1"

    rolled_back = rollback_model("model-v1", fixture_path, registry_dir)
    assert rolled_back["previous_model_version"] == "model-v2"
    final_health = get_json(app, "/health")
    assert final_health["model_version"] == "model-v1"
    assert final_health["api_version"] == "v1"
