"""Checksum-verified local model registry and atomic serving pointer."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mekong_mlops import __version__

ARTIFACT_SCHEMA_VERSION = 1
API_VERSION = "v1"
SOURCE_TYPES = {"fixture", "pilot", "real"}
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class RegistryError(ValueError):
    """Raised when a model cannot be safely registered or served."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RegistryError(f"Could not read registry metadata ({type(exc).__name__})") from exc
    if not isinstance(value, dict):
        raise RegistryError("Registry metadata must be a JSON object")
    return value


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def read_serving_pointer(registry_dir: Path) -> dict | None:
    pointer_path = registry_dir / "serving.json"
    if not pointer_path.exists():
        return None
    pointer = _read_json(pointer_path)
    version = pointer.get("model_version")
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise RegistryError("Serving pointer has an invalid model_version")
    if not isinstance(pointer.get("artifact_sha256"), str):
        raise RegistryError("Serving pointer has no artifact checksum")
    return pointer


def load_registered_artifact(registry_dir: Path, model_version: str | None = None) -> tuple[dict, dict, str]:
    """Load one immutable version after verifying its manifest and file hash."""
    if model_version is None:
        pointer = read_serving_pointer(registry_dir)
        if pointer is None:
            raise RegistryError("No model is currently promoted")
        model_version = pointer["model_version"]
        expected_pointer_hash = pointer["artifact_sha256"]
    else:
        expected_pointer_hash = None
    if not _VERSION_RE.fullmatch(model_version):
        raise RegistryError("Invalid model version")

    version_dir = registry_dir / "versions" / model_version
    manifest = _read_json(version_dir / "manifest.json")
    model_path = version_dir / "model.joblib"
    if manifest.get("model_version") != model_version:
        raise RegistryError("Version manifest does not match its directory")
    if manifest.get("artifact_schema_version") != ARTIFACT_SCHEMA_VERSION:
        raise RegistryError("Unsupported model artifact schema")
    expected_hash = manifest.get("artifact_sha256")
    if not isinstance(expected_hash, str) or not model_path.is_file():
        raise RegistryError("Registered model file or checksum is missing")
    actual_hash = sha256_file(model_path)
    if actual_hash != expected_hash or (expected_pointer_hash and expected_pointer_hash != actual_hash):
        raise RegistryError("Registered model checksum mismatch")

    from mekong_mlops.inference import load_artifact

    try:
        artifact = load_artifact(model_path)
    except Exception as exc:
        raise RegistryError(f"Registered model failed schema loading ({type(exc).__name__})") from exc
    if artifact.get("model_version") != model_version:
        raise RegistryError("Artifact model_version does not match registry version")
    if artifact.get("source_type") not in SOURCE_TYPES:
        raise RegistryError("Artifact source_type is missing or unsupported")
    if manifest.get("data_version") != artifact.get("data_version"):
        raise RegistryError("Artifact data_version does not match registry manifest")
    benchmark_name = manifest.get("benchmark_file")
    data_manifest_name = manifest.get("data_manifest_file")
    if not isinstance(benchmark_name, str) or Path(benchmark_name).name != benchmark_name:
        raise RegistryError("Registered benchmark report is missing from the version manifest")
    if not isinstance(data_manifest_name, str) or Path(data_manifest_name).name != data_manifest_name:
        raise RegistryError("Registered data manifest is missing from the version manifest")
    benchmark_path = version_dir / benchmark_name
    data_manifest_path = version_dir / data_manifest_name
    if not benchmark_path.is_file() or sha256_file(benchmark_path) != manifest.get("benchmark_sha256"):
        raise RegistryError("Registered benchmark report checksum mismatch")
    if not data_manifest_path.is_file() or sha256_file(data_manifest_path) != manifest.get("data_manifest_sha256"):
        raise RegistryError("Registered data manifest checksum mismatch")
    benchmark = _read_json(benchmark_path)
    data_manifest = _read_json(data_manifest_path)
    if (
        benchmark.get("training", {}).get("model_version") != model_version
        or benchmark.get("data", {}).get("data_version") != artifact.get("data_version")
        or benchmark.get("data", {}).get("source_type") != artifact.get("source_type")
        or data_manifest.get("normalized_data_version") != artifact.get("data_version")
        or data_manifest.get("source_type") != artifact.get("source_type")
    ):
        raise RegistryError("Benchmark or data manifest does not match the registered model")
    return artifact, manifest, actual_hash


def smoke_forecast(model_path: Path, smoke_data: Path) -> dict:
    """Run one finite forecast using the supplied local smoke snapshot."""
    import pandas as pd

    from mekong_mlops.inference import ForecastInputError, load_artifact, predict_from_observations
    from mekong_mlops.schema import DataContractError, normalize_frame

    try:
        artifact = load_artifact(model_path)
        snapshot = normalize_frame(pd.read_csv(smoke_data)).frame
    except (OSError, ValueError, DataContractError, pd.errors.ParserError) as exc:
        raise RegistryError(f"Smoke input or artifact validation failed ({type(exc).__name__})") from exc

    failures = 0
    groups = sorted(
        snapshot.groupby("station_id", sort=True),
        key=lambda item: len(item[1]),
        reverse=True,
    )
    for station_id, station in groups:
        forecast_at = station["timestamp"].max()
        try:
            result = predict_from_observations(
                station_id=station_id,
                forecast_at=forecast_at,
                observations=station.loc[:, ["station_id", "timestamp", "water_level", "unit"]],
                artifact=artifact,
            )
            if not pd.notna(result["predicted_water_level"]):
                failures += 1
                continue
            return {
                "status": "PASSED",
                "finite_prediction": True,
                "forecast_horizon_minutes": result["forecast_horizon_minutes"],
                "input_data_version": normalize_frame(pd.read_csv(smoke_data)).audit["data_version"],
                "stations_checked": int(len(groups)),
            }
        except (ForecastInputError, DataContractError):
            failures += 1
    raise RegistryError(f"Smoke forecast failed for all {failures} station candidate(s)")


def _record_event(registry_dir: Path, event: dict) -> None:
    path = registry_dir / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")


def _current_version(registry_dir: Path) -> str | None:
    pointer = read_serving_pointer(registry_dir)
    return pointer["model_version"] if pointer else None


def _install_immutable_version(registry_dir: Path, source_model: Path, artifact: dict, checksum: str) -> Path:
    source_manifest_path = source_model.parent / "manifest.json"
    source_benchmark_path = source_model.parent / "benchmark.json"
    source_data_manifest_path = source_model.parent / "data_manifest.json"
    try:
        source_manifest = _read_json(source_manifest_path)
    except RegistryError as exc:
        raise RegistryError("Training manifest is required before promotion") from exc
    for path in (source_benchmark_path, source_data_manifest_path):
        if not path.is_file():
            raise RegistryError(f"Required promotion sidecar is missing: {path.name}")
    if (
        source_manifest.get("model_version") != artifact.get("model_version")
        or source_manifest.get("data_version") != artifact.get("data_version")
        or source_manifest.get("source_type") != artifact.get("source_type")
        or source_manifest.get("artifact_sha256") != checksum
        or source_manifest.get("benchmark_sha256") != sha256_file(source_benchmark_path)
        or source_manifest.get("data_manifest_sha256") != sha256_file(source_data_manifest_path)
    ):
        raise RegistryError("Training manifest checksum or version does not match promotion inputs")
    source_benchmark = _read_json(source_benchmark_path)
    source_data_manifest = _read_json(source_data_manifest_path)
    if (
        source_benchmark.get("training", {}).get("model_version") != artifact.get("model_version")
        or source_benchmark.get("data", {}).get("data_version") != artifact.get("data_version")
        or source_benchmark.get("data", {}).get("source_type") != artifact.get("source_type")
        or source_data_manifest.get("normalized_data_version") != artifact.get("data_version")
        or source_data_manifest.get("source_type") != artifact.get("source_type")
    ):
        raise RegistryError("Training benchmark or data manifest does not match model artifact")

    versions_dir = registry_dir / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    final_dir = versions_dir / artifact["model_version"]
    if final_dir.exists():
        _, existing_manifest, existing_checksum = load_registered_artifact(registry_dir, artifact["model_version"])
        if existing_checksum != checksum:
            raise RegistryError("This model_version is already registered with a different checksum")
        return final_dir

    stage_dir = versions_dir / f".register-{uuid.uuid4().hex}"
    stage_dir.mkdir()
    try:
        staged_model = stage_dir / "model.joblib"
        shutil.copyfile(source_model, staged_model)
        staged_benchmark = stage_dir / "benchmark.json"
        shutil.copyfile(source_benchmark_path, staged_benchmark)
        staged_data_manifest = stage_dir / "data_manifest.json"
        shutil.copyfile(source_data_manifest_path, staged_data_manifest)
        staged_hash = sha256_file(staged_model)
        if staged_hash != checksum:
            raise RegistryError("Model checksum changed while it was being registered")
        manifest = {
            "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
            "model_version": artifact["model_version"],
            "data_version": artifact["data_version"],
            "source_type": artifact["source_type"],
            "artifact_sha256": checksum,
            "model_file": "model.joblib",
            "benchmark_file": "benchmark.json",
            "benchmark_sha256": sha256_file(staged_benchmark),
            "data_manifest_file": "data_manifest.json",
            "data_manifest_sha256": sha256_file(staged_data_manifest),
            "pipeline_version": artifact.get("pipeline_version"),
            "registered_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_json(stage_dir / "manifest.json", manifest)
        os.replace(stage_dir, final_dir)
    except FileExistsError:
        shutil.rmtree(stage_dir, ignore_errors=True)
        _, _, existing_hash = load_registered_artifact(registry_dir, artifact["model_version"])
        if existing_hash != checksum:
            raise RegistryError("Concurrent registration stored a different artifact")
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
    return final_dir


def _activate(registry_dir: Path, model_version: str, checksum: str, source_type: str) -> str | None:
    previous = _current_version(registry_dir)
    _atomic_json(
        registry_dir / "serving.json",
        {
            "api_version": API_VERSION,
            "model_version": model_version,
            "artifact_sha256": checksum,
            "source_type": source_type,
            "activated_at_utc": datetime.now(timezone.utc).isoformat(),
        },
    )
    return previous


def promote_model(model_path: Path, smoke_data: Path, registry_dir: Path) -> dict:
    from mekong_mlops.inference import load_artifact

    model_path = model_path.resolve()
    if not model_path.is_file():
        raise RegistryError("Model artifact does not exist")
    try:
        artifact = load_artifact(model_path)
    except Exception as exc:
        raise RegistryError(f"Model artifact failed schema loading ({type(exc).__name__})") from exc
    if artifact.get("artifact_schema_version") != ARTIFACT_SCHEMA_VERSION:
        raise RegistryError("Model artifact schema version is missing or unsupported")
    if artifact.get("source_type") not in SOURCE_TYPES:
        raise RegistryError("Model artifact source_type is missing or unsupported")
    if not isinstance(artifact.get("model_version"), str) or not _VERSION_RE.fullmatch(artifact["model_version"]):
        raise RegistryError("Model artifact model_version is invalid")
    checksum = sha256_file(model_path)
    smoke = smoke_forecast(model_path, smoke_data)
    _install_immutable_version(registry_dir, model_path, artifact, checksum)
    previous = _activate(registry_dir, artifact["model_version"], checksum, artifact["source_type"])
    event = {
        "event": "promote",
        "status": "PASSED",
        "previous_model_version": previous,
        "model_version": artifact["model_version"],
        "artifact_sha256": checksum,
        "source_type": artifact["source_type"],
        "smoke": smoke,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    _record_event(registry_dir, event)
    return event


def rollback_model(model_version: str, smoke_data: Path, registry_dir: Path) -> dict:
    artifact, manifest, checksum = load_registered_artifact(registry_dir, model_version)
    version_model = registry_dir / "versions" / model_version / "model.joblib"
    smoke = smoke_forecast(version_model, smoke_data)
    previous = _activate(registry_dir, model_version, checksum, artifact["source_type"])
    event = {
        "event": "rollback",
        "status": "PASSED",
        "previous_model_version": previous,
        "model_version": model_version,
        "artifact_sha256": checksum,
        "source_type": manifest["source_type"],
        "smoke": smoke,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    _record_event(registry_dir, event)
    return event


def registry_status(registry_dir: Path) -> dict:
    pointer = read_serving_pointer(registry_dir)
    if pointer is None:
        return {"api_version": API_VERSION, "serving_model_version": None, "registered_versions": []}
    versions = sorted(path.name for path in (registry_dir / "versions").glob("*") if path.is_dir())
    return {
        "api_version": API_VERSION,
        "serving_model_version": pointer["model_version"],
        "source_type": pointer.get("source_type"),
        "artifact_sha256": pointer["artifact_sha256"],
        "registered_versions": versions,
    }
