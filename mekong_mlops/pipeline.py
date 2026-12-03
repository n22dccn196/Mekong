"""Train, evaluate, and version the local forecasting artifact."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from mekong_mlops import __version__
from mekong_mlops.features import FEATURE_COLUMNS, build_supervised_samples, make_temporal_folds
from mekong_mlops.registry import ARTIFACT_SCHEMA_VERSION, SOURCE_TYPES, sha256_file
from mekong_mlops.schema import DataContractError, normalize_frame, stable_config_hash

RIDGE_ALPHA = 1.0
MLFLOW_EXPERIMENT_NAME = "mekong-water-level-local"
MLFLOW_REGISTERED_MODEL_NAME = "MekongWaterLevelRidge"


def _metric_values(actual: np.ndarray, predicted: np.ndarray) -> dict:
    if len(actual) == 0:
        return {"n": 0, "mae": None, "rmse": None}
    error = np.asarray(predicted, dtype=float) - np.asarray(actual, dtype=float)
    return {
        "n": int(len(error)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(np.square(error)))),
    }


def _estimator():
    # StandardScaler is inside the fitted Pipeline, so each fold learns its
    # preprocessing parameters from that fold's training rows only.
    return make_pipeline(StandardScaler(), Ridge(alpha=RIDGE_ALPHA))


def _cadence_summary(frame: pd.DataFrame) -> dict:
    values = []
    per_station = {}
    for station_id, station in frame.groupby("station_id", sort=True):
        diffs = station["timestamp"].sort_values().diff().dropna().dt.total_seconds().div(60)
        if len(diffs):
            median = float(diffs.median())
            per_station[str(station_id)] = median
            values.extend(diffs.tolist())
    unique = sorted({round(float(value), 6) for value in values})
    return {
        "median_minutes": float(np.median(values)) if values else None,
        "observed_unique_minute_steps": unique[:100],
        "truncated_unique_steps": len(unique) > 100,
        "per_station_median_minutes": per_station,
    }


def _log_mlflow(
    report: dict,
    output_dir: Path,
    model_path: Path,
    estimator,
    *,
    tracking_uri_override: str | None = None,
    artifact_root_override: Path | None = None,
) -> dict:
    """Log the run and register its fitted estimator using a local SQLite backend."""
    import mlflow
    import mlflow.sklearn
    from mlflow.tracking import MlflowClient

    local_root = Path(os.environ.get("MEKONG_MLFLOW_DIR", "artifacts/mlflow")).resolve()
    local_root.mkdir(parents=True, exist_ok=True)
    artifact_root = Path(
        artifact_root_override
        or os.environ.get("MEKONG_MLFLOW_ARTIFACT_ROOT", str(local_root / "experiments"))
    ).resolve()
    artifact_root.mkdir(parents=True, exist_ok=True)
    tracking_uri = tracking_uri_override or os.environ.get("MLFLOW_TRACKING_URI", "http://localhost:5000")
    if tracking_uri == "sqlite-local":
        tracking_uri = f"sqlite:///{local_root / 'mlflow.db'}"
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_registry_uri(os.environ.get("MLFLOW_REGISTRY_URI", tracking_uri))
    client = MlflowClient(tracking_uri=tracking_uri, registry_uri=os.environ.get("MLFLOW_REGISTRY_URI", tracking_uri))
    experiment = client.get_experiment_by_name(MLFLOW_EXPERIMENT_NAME)
    if experiment is None:
        experiment_id = client.create_experiment(
            MLFLOW_EXPERIMENT_NAME,
            artifact_location=artifact_root.as_uri(),
        )
    else:
        experiment_id = experiment.experiment_id

    data = report["data"]
    evaluation = report["evaluation"]
    metrics = {
        "usable_records": float(data["usable_records"]),
        "station_count": float(data["station_count"]),
        "supervised_samples": float(report["sample_build"]["supervised_samples"]),
        "folds_scored": float(evaluation["folds_scored"]),
    }
    for name in ("ridge", "persistence"):
        values = evaluation["overall"][name]
        for metric_name in ("mae", "rmse"):
            if values.get(metric_name) is not None:
                metrics[f"{name}_{metric_name}"] = float(values[metric_name])

    with mlflow.start_run(experiment_id=experiment_id) as run:
        mlflow.log_params(
            {
                "pipeline_version": report["pipeline_version"],
                "source_type": data["source_type"],
                "data_version": data["data_version"],
                "model_version": report["training"]["model_version"],
                "frequency_minutes": report["forecast"]["frequency_minutes"],
                "horizon_steps": report["forecast"]["horizon_steps"],
                "ridge_alpha": RIDGE_ALPHA,
                "feature_count": len(FEATURE_COLUMNS),
            }
        )
        mlflow.set_tags(
            {
                "source_type": data["source_type"],
                "data_version": data["data_version"],
                "model_version": report["training"]["model_version"],
                "benchmark_status": evaluation["status"],
                "artifact_sha256": report["training"]["artifact_sha256"],
            }
        )
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(str(output_dir / "benchmark.json"), artifact_path="reports")
        if (output_dir / "data_manifest.json").is_file():
            mlflow.log_artifact(str(output_dir / "data_manifest.json"), artifact_path="provenance")
        mlflow.log_artifact(str(model_path), artifact_path="versioned-artifact")
        model_info = mlflow.sklearn.log_model(
            sk_model=estimator,
            name="sklearn-model",
            registered_model_name=MLFLOW_REGISTERED_MODEL_NAME,
        )
        versions = client.search_model_versions(f"name='{MLFLOW_REGISTERED_MODEL_NAME}'")
        registered = [version for version in versions if version.run_id == run.info.run_id]
        registered_version = max((int(version.version) for version in registered), default=None)
        if registered_version is not None:
            for key in ("source_type", "data_version", "model_version", "artifact_sha256"):
                client.set_model_version_tag(
                    MLFLOW_REGISTERED_MODEL_NAME,
                    str(registered_version),
                    key,
                    str(report["data"][key] if key in report["data"] else report["training"][key]),
                )
        return {
            "status": "LOGGED_AND_REGISTERED",
            "tracking_uri_kind": "http" if tracking_uri.startswith(("http://", "https://")) else "local_sqlite",
            "experiment_name": MLFLOW_EXPERIMENT_NAME,
            "run_id": run.info.run_id,
            "registered_model_name": MLFLOW_REGISTERED_MODEL_NAME,
            "registered_model_version": str(registered_version) if registered_version is not None else "UNKNOWN",
            "artifact_uri": getattr(model_info, "model_uri", "UNKNOWN"),
        }


def evaluate_samples(
    samples: pd.DataFrame,
    requested_folds: int,
    min_train_samples: int,
    min_station_test_samples: int,
) -> dict:
    folds = make_temporal_folds(samples, requested_folds)
    per_station: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {"actual": [], "ridge": [], "persistence": [], "folds": []}
    )
    fold_results = []
    scored_fold_count = 0
    station_fold_scored_count = 0

    for fold in folds:
        record = {
            "fold": fold.fold,
            "train_samples": int(len(fold.train)),
            "train_origin_start": fold.train["origin_time"].min().isoformat() if len(fold.train) else None,
            "train_origin_end": fold.train["origin_time"].max().isoformat() if len(fold.train) else None,
            "train_target_end": fold.train["target_time"].max().isoformat() if len(fold.train) else None,
            "test_origin_start": fold.test_start.isoformat(),
            "test_origin_end": fold.test_end.isoformat(),
            "test_samples_available": int(len(fold.test)),
            "status": "NOT_SCORED",
            "station_coverage": [],
        }
        if len(fold.train) < min_train_samples:
            record["reason"] = f"insufficient_training_samples<{min_train_samples}"
            fold_results.append(record)
            continue

        model = _estimator()
        model.fit(fold.train.loc[:, FEATURE_COLUMNS], fold.train["target"].to_numpy(dtype=float))
        scored_parts = []
        for station_id, station_test in fold.test.groupby("station_id", sort=True):
            if len(station_test) < min_station_test_samples:
                record["station_coverage"].append(
                    {"station_id": station_id, "status": "INSUFFICIENT_DATA", "test_samples": int(len(station_test)),
                     "reason": f"test_samples<{min_station_test_samples}"}
                )
                continue
            predicted = model.predict(station_test.loc[:, FEATURE_COLUMNS])
            actual = station_test["target"].to_numpy(dtype=float)
            persistence = station_test["level_lag_0"].to_numpy(dtype=float)
            per_station[station_id]["actual"].extend(actual.tolist())
            per_station[station_id]["ridge"].extend(predicted.tolist())
            per_station[station_id]["persistence"].extend(persistence.tolist())
            per_station[station_id]["folds"].append(fold.fold)
            scored_parts.append((actual, predicted, persistence))
            station_fold_scored_count += 1
            record["station_coverage"].append(
                {"station_id": station_id, "status": "SCORED", "test_samples": int(len(station_test))}
            )
        if scored_parts:
            scored_fold_count += 1
            actual = np.concatenate([part[0] for part in scored_parts])
            ridge = np.concatenate([part[1] for part in scored_parts])
            persistence = np.concatenate([part[2] for part in scored_parts])
            record["status"] = "SCORED"
            record["metrics"] = {
                "ridge": _metric_values(actual, ridge),
                "persistence": _metric_values(actual, persistence),
            }
        else:
            record["reason"] = "no_station_met_minimum_test_samples"
        fold_results.append(record)

    station_metrics = []
    for station_id in sorted(per_station):
        values = per_station[station_id]
        station_metrics.append(
            {
                "station_id": station_id,
                "folds_scored": len(values["folds"]),
                "fold_ids": values["folds"],
                "ridge": _metric_values(np.asarray(values["actual"]), np.asarray(values["ridge"])),
                "persistence": _metric_values(np.asarray(values["actual"]), np.asarray(values["persistence"])),
            }
        )
    all_actual = np.asarray([v for s in per_station.values() for v in s["actual"]], dtype=float)
    all_ridge = np.asarray([v for s in per_station.values() for v in s["ridge"]], dtype=float)
    all_persistence = np.asarray([v for s in per_station.values() for v in s["persistence"]], dtype=float)
    expected_station_folds = requested_folds * int(samples["station_id"].nunique())
    if not len(folds):
        status = "INSUFFICIENT_DATA"
    elif scored_fold_count < requested_folds or station_fold_scored_count < expected_station_folds:
        status = "PARTIAL"
    else:
        status = "COMPLETE"
    return {
        "status": status,
        "requested_folds": requested_folds,
        "folds_generated": len(folds),
        "folds_scored": scored_fold_count,
        "scored_station_count": len(station_metrics),
        "station_count_in_samples": int(samples["station_id"].nunique()),
        "scored_station_fold_pairs": station_fold_scored_count,
        "expected_station_fold_pairs": expected_station_folds,
        "fold_generation_reason": None if folds else "unique_origin_times_not_greater_than_requested_fold_count",
        "overall": {
            "ridge": _metric_values(all_actual, all_ridge),
            "persistence": _metric_values(all_actual, all_persistence),
        },
        "per_station": station_metrics,
        "folds": fold_results,
    }


def run_training(
    input_path: Path,
    output_dir: Path,
    *,
    frequency_minutes: int = 15,
    horizon_steps: int = 1,
    folds: int = 3,
    min_train_samples: int = 100,
    min_station_test_samples: int = 8,
    column_map: dict[str, str] | None = None,
    source_type: str,
    mlflow_tracking_uri: str | None = None,
    mlflow_artifact_root: Path | None = None,
) -> dict:
    if source_type not in SOURCE_TYPES:
        raise DataContractError(f"source_type must be one of: {', '.join(sorted(SOURCE_TYPES))}")
    raw = pd.read_csv(input_path)
    snapshot = normalize_frame(raw, column_map)
    snapshot.audit["source_type"] = source_type
    snapshot.audit["source_type_basis"] = "explicit training argument"
    snapshot.audit["source_file_sha256"] = sha256_file(input_path)
    snapshot.audit["timestamp_cadence"] = _cadence_summary(snapshot.frame)
    snapshot.audit["timezone_normalization"] = "timezone-aware input converted to UTC; timezone-naive values rejected"
    snapshot.audit["transforms"] = [
        "map configured source columns to station_id,timestamp,water_level,unit",
        "convert supported water-level units to meters",
        "convert timestamps to UTC",
        "sort by station_id and timestamp",
        "omit rows with missing water_level without imputation",
        "reject duplicate station_id/timestamp pairs",
        "do not interpolate or fill timestamp gaps",
    ]
    sample_build = build_supervised_samples(snapshot.frame, frequency_minutes, horizon_steps)
    samples = sample_build.samples
    evaluation = evaluate_samples(samples, folds, min_train_samples, min_station_test_samples) if len(samples) else {
        "status": "INSUFFICIENT_DATA", "requested_folds": folds, "folds_generated": 0,
        "folds_scored": 0, "scored_station_count": 0, "station_count_in_samples": 0,
        "scored_station_fold_pairs": 0, "expected_station_fold_pairs": 0,
        "fold_generation_reason": "no_supervised_samples",
        "overall": {"ridge": _metric_values(np.array([]), np.array([])),
                    "persistence": _metric_values(np.array([]), np.array([]))},
        "per_station": [], "folds": [],
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    config = {
        "pipeline_version": __version__,
        "data_version": snapshot.audit["data_version"],
        "source_type": source_type,
        "frequency_minutes": frequency_minutes,
        "horizon_steps": horizon_steps,
        "features": list(FEATURE_COLUMNS),
        "ridge_alpha": RIDGE_ALPHA,
        "sklearn_version": sklearn.__version__,
        "python_version": sys.version.split()[0],
    }
    model_version = "mekong-ridge-" + stable_config_hash(config)[:16]
    report = {
        "pipeline_version": __version__,
        "data": snapshot.audit,
        "data_manifest": {
            "manifest_version": 1,
            "source_type": source_type,
            "source_type_basis": "explicit training argument",
            "source_file_sha256": snapshot.audit["source_file_sha256"],
            "normalized_data_version": snapshot.audit["data_version"],
            "input_records": snapshot.audit["input_records"],
            "usable_records": snapshot.audit["usable_records"],
            "missing_water_level_records": snapshot.audit["missing_water_level_records"],
            "station_count": snapshot.audit["station_count"],
            "timestamp_start_utc": snapshot.audit["timestamp_start"],
            "timestamp_end_utc": snapshot.audit["timestamp_end"],
            "timestamp_cadence": snapshot.audit["timestamp_cadence"],
            "source_units": snapshot.audit["source_units"],
            "canonical_unit": "m",
            "schema": ["station_id", "timestamp", "water_level", "unit"],
            "timezone_normalization": snapshot.audit["timezone_normalization"],
            "transforms": snapshot.audit["transforms"],
            "data_in_git": False,
            "data_in_container_image": False,
        },
        "forecast": {
            "frequency_minutes": frequency_minutes,
            "horizon_steps": horizon_steps,
            "horizon_minutes": frequency_minutes * horizon_steps,
            "unit": "m",
            "feature_columns": list(FEATURE_COLUMNS),
            "point_in_time_rule": "All features are observations at or before origin_time; labels are at origin_time + horizon.",
        },
        "sample_build": {
            "supervised_samples": int(len(samples)),
            "station_eligibility": sample_build.stations,
        },
        "evaluation": evaluation,
        "training": {
            "minimum_train_samples": min_train_samples,
            "minimum_station_test_samples_per_fold": min_station_test_samples,
            "preprocessing": "StandardScaler fit inside each training fold; Ridge(alpha=1.0).",
            "python_version": sys.version.split()[0],
            "model_version": model_version,
            "model_trained": False,
        },
        "mlflow": {"status": "NOT_RUN"},
    }

    final_model = None
    artifact_path = output_dir / "model.joblib"
    if len(samples) >= min_train_samples:
        final_model = _estimator()
        final_model.fit(samples.loc[:, FEATURE_COLUMNS], samples["target"].to_numpy(dtype=float))
        artifact = {
            "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
            "model": final_model,
            "model_version": model_version,
            "data_version": snapshot.audit["data_version"],
            "feature_columns": list(FEATURE_COLUMNS),
            "frequency_minutes": frequency_minutes,
            "horizon_steps": horizon_steps,
            "horizon_minutes": frequency_minutes * horizon_steps,
            "unit": "m",
            "source_type": source_type,
            "pipeline_version": __version__,
            "training_sample_count": int(len(samples)),
            "sklearn_version": sklearn.__version__,
            "python_version": sys.version.split()[0],
        }
        joblib.dump(artifact, artifact_path, compress=3)
        artifact_checksum = sha256_file(artifact_path)
        report["training"].update(
            {"model_trained": True, "training_samples": int(len(samples)), "artifact_sha256": artifact_checksum}
        )
        data_manifest_path = output_dir / "data_manifest.json"
        data_manifest_path.write_text(
            json.dumps(report["data_manifest"], indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    else:
        report["training"]["reason"] = f"supervised_samples<{min_train_samples}"

    benchmark_path = output_dir / "benchmark.json"
    benchmark_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    if final_model is not None:
        try:
            report["mlflow"] = _log_mlflow(
                report,
                output_dir,
                artifact_path,
                final_model,
                tracking_uri_override=mlflow_tracking_uri,
                artifact_root_override=mlflow_artifact_root,
            )
        except Exception as exc:
            report["mlflow"] = {"status": "FAILED", "error_type": type(exc).__name__}
        benchmark_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        artifact_manifest = {
            "manifest_version": 1,
            "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
            "model_version": model_version,
            "data_version": snapshot.audit["data_version"],
            "source_type": source_type,
            "artifact_sha256": sha256_file(artifact_path),
            "benchmark_sha256": sha256_file(benchmark_path),
            "data_manifest_sha256": sha256_file(output_dir / "data_manifest.json"),
            "model_file": artifact_path.name,
            "benchmark_file": benchmark_path.name,
            "data_manifest_file": "data_manifest.json",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        (output_dir / "manifest.json").write_text(
            json.dumps(artifact_manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {
                "status": evaluation["status"],
                "input_records": snapshot.audit["input_records"],
                "usable_records": snapshot.audit["usable_records"],
                "stations": snapshot.audit["station_count"],
                "supervised_samples": int(len(samples)),
                "folds_scored": evaluation["folds_scored"],
                "model_trained": report["training"]["model_trained"],
                "model_version": model_version,
                "source_type": source_type,
                "mlflow_status": report["mlflow"]["status"],
                "report": "benchmark.json",
            },
            ensure_ascii=False,
        )
    )
    return report


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train/evaluate the Mekong water-level forecast pipeline")
    parser.add_argument("--data", required=True, type=Path, help="Local CSV snapshot; keep it outside Git")
    parser.add_argument("--output", type=Path, default=Path("artifacts"), help="Private local artifact directory")
    parser.add_argument("--frequency-minutes", type=int, default=15)
    parser.add_argument("--horizon-steps", type=int, default=1)
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--min-train-samples", type=int, default=100)
    parser.add_argument("--min-station-test-samples", type=int, default=8)
    parser.add_argument("--station-column", default="station_id")
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument("--level-column", default="water_level")
    parser.add_argument("--unit-column", default="unit")
    parser.add_argument("--source-type", choices=sorted(SOURCE_TYPES), required=True, help="Explicit source label shown in manifests and UI")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    mapping = {
        "station_id": args.station_column,
        "timestamp": args.timestamp_column,
        "water_level": args.level_column,
        "unit": args.unit_column,
    }
    try:
        report = run_training(
            args.data,
            args.output,
            frequency_minutes=args.frequency_minutes,
            horizon_steps=args.horizon_steps,
            folds=args.folds,
            min_train_samples=args.min_train_samples,
            min_station_test_samples=args.min_station_test_samples,
            column_map=mapping,
            source_type=args.source_type,
        )
    except (DataContractError, ValueError, OSError, pd.errors.ParserError) as exc:
        print(f"input_error: {exc}", file=sys.stderr)
        return 2
    if not report["training"]["model_trained"]:
        return 3
    return 0 if report["mlflow"]["status"] == "LOGGED_AND_REGISTERED" else 4


if __name__ == "__main__":
    raise SystemExit(main())
