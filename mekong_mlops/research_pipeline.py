"""Locked chronological evaluation for MRC horizons and residual intervals.

No holdout rows are read until the protocol lock and dataset-specific rights
manifest pass validation. This module never interpolates missing timestamps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from mekong_mlops import __version__
from mekong_mlops.features import FEATURE_COLUMNS, build_supervised_samples
from mekong_mlops.registry import ARTIFACT_SCHEMA_VERSION, sha256_file
from mekong_mlops.schema import DataContractError, normalize_frame

PROTOCOL_LOCK_DEFAULT = Path(__file__).resolve().parents[1] / "reports" / "MRC_MODEL_PROTOCOL_V1.lock.json"
RIGHTS_REQUIRED_FIELDS = {"status", "source_id", "license_or_permission", "auth_method", "rate_limit", "cadence_minutes", "unit", "station_ids", "station_timezones", "data_period", "measured_latency_seconds"}
CRITERIA = {
    "minimum_exact_cadence_fraction": 0.90,
    "minimum_train_samples_per_station": 200,
    "minimum_validation_samples_per_station": 40,
    "minimum_test_samples_per_station": 40,
    "selection": "lowest validation MAE on the same station/origin/horizon rows; ties choose persistence",
    "ridge_promotion": "holdout MAE at least 5% below persistence and holdout RMSE no higher",
    "persistence_promotion": "selected on validation and holdout does not regress against persistence (same estimator)",
    "interval_80": {
        "calibration_n": 40, "minimum_tail_n": 4, "test_n": 40, "tail_probability": 0.10,
        "coverage_range": [0.75, 0.85], "minimum_test_block_n": 10,
        "maximum_three_block_coverage_range": 0.20,
    },
    "interval_95": {
        "calibration_n": 400, "minimum_tail_n": 10, "test_n": 80, "tail_probability": 0.025,
        "coverage_range": [0.90, 0.98], "minimum_test_block_n": 20,
        "maximum_three_block_coverage_range": 0.20,
    },
    "interval_quantiles": "empirical residual quantiles with NumPy method=higher, fitted on calibration rows only",
    "temporal_splits": {"train": 0.60, "selection": 0.15, "calibration": 0.10, "test": 0.15},
    "split_purge": "exclude rows whose target_time reaches or crosses the next partition boundary",
    "season_period": "wet months June-October and dry months November-May in station-local time",
}


class PersistenceEstimator:
    """Sklearn-compatible persistence baseline using the origin observation."""

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "PersistenceEstimator":
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X["level_lag_0"].to_numpy(dtype=float)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_protocol_lock(lock_path: Path = PROTOCOL_LOCK_DEFAULT) -> dict[str, Any]:
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    if lock.get("status") != "LOCKED_BEFORE_HOLDOUT":
        raise DataContractError("Protocol is not locked before holdout access")
    protocol_file = lock_path.parent / lock["protocol_file"]
    actual = sha256_file(protocol_file)
    if actual != lock.get("protocol_sha256"):
        raise DataContractError("Protocol lock hash does not match the protocol file")
    return lock


def validate_rights_manifest(path: Path) -> dict[str, Any]:
    """Require dataset-specific permission before reading any training CSV."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("status") != "AUTHORIZED":
        raise DataContractError("Dataset-specific reuse permission is not AUTHORIZED")
    missing = sorted(RIGHTS_REQUIRED_FIELDS - set(manifest))
    if missing:
        raise DataContractError(f"Rights manifest missing fields: {', '.join(missing)}")
    if not manifest.get("source_url") and not manifest.get("catalog_id"):
        raise DataContractError("Rights manifest must include a source URL or catalog ID")
    if not isinstance(manifest.get("station_timezones"), dict) or not manifest["station_timezones"]:
        raise DataContractError("Rights manifest must map every included station to its local timezone")
    if not isinstance(manifest.get("station_ids"), list) or not manifest["station_ids"]:
        raise DataContractError("Rights manifest must list the authorized station IDs")
    if not isinstance(manifest.get("data_period"), dict) or not {"start", "end"} <= set(manifest["data_period"]):
        raise DataContractError("Rights manifest must declare the available data period")
    if not isinstance(manifest["cadence_minutes"], int) or manifest["cadence_minutes"] <= 0:
        raise DataContractError("Rights manifest cadence_minutes must be a positive integer")
    if not str(manifest["unit"]).strip():
        raise DataContractError("Rights manifest unit must be non-empty")
    try:
        latency = float(manifest["measured_latency_seconds"])
    except (TypeError, ValueError) as exc:
        raise DataContractError("measured_latency_seconds must be numeric") from exc
    if not np.isfinite(latency) or latency < 0:
        raise DataContractError("measured_latency_seconds must be finite and non-negative")
    for bound in ("start", "end"):
        try:
            parsed = pd.Timestamp(manifest["data_period"][bound])
        except (TypeError, ValueError) as exc:
            raise DataContractError("Rights manifest data_period bounds must be timestamps") from exc
        if pd.isna(parsed) or parsed.tzinfo is None or parsed.utcoffset() is None:
            raise DataContractError("Rights manifest data_period bounds must include timezone offsets")
    for station_id, zone in manifest["station_timezones"].items():
        try:
            ZoneInfo(str(zone))
        except ZoneInfoNotFoundError as exc:
            raise DataContractError(f"Invalid station timezone for {station_id}") from exc
    return manifest


def _estimator():
    return make_pipeline(StandardScaler(), Ridge(alpha=1.0))


def _metric(actual: np.ndarray, predicted: np.ndarray) -> dict[str, Any]:
    if len(actual) == 0:
        return {"n": 0, "mae": None, "rmse": None}
    error = np.asarray(predicted, dtype=float) - np.asarray(actual, dtype=float)
    return {
        "n": int(len(error)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(np.square(error)))),
    }


def _period(origin: pd.Timestamp, timezone_name: str) -> str:
    local = origin.tz_convert(ZoneInfo(timezone_name))
    return "wet_jun_oct" if local.month in range(6, 11) else "dry_nov_may"


def _add_period(samples: pd.DataFrame, station_timezones: dict[str, str]) -> pd.DataFrame:
    missing = sorted(set(samples.station_id.astype(str)) - set(station_timezones))
    if missing:
        raise DataContractError(f"Station timezone missing for: {', '.join(missing)}")
    result = samples.copy()
    result["period"] = [
        _period(pd.Timestamp(origin), station_timezones[str(station)])
        for station, origin in zip(result.station_id, result.origin_time)
    ]
    return result


def cadence_eligibility(frame: pd.DataFrame, frequency_minutes: int) -> dict[str, dict[str, Any]]:
    expected = pd.Timedelta(minutes=frequency_minutes)
    result: dict[str, dict[str, Any]] = {}
    for station_id, station in frame.groupby("station_id", sort=True):
        diffs = station.sort_values("timestamp").timestamp.diff().dropna()
        matching = int((diffs == expected).sum())
        total = int(len(diffs))
        fraction = matching / total if total else 0.0
        result[str(station_id)] = {
            "expected_step_minutes": frequency_minutes,
            "observed_intervals": total,
            "exact_intervals": matching,
            "exact_cadence_fraction": fraction,
            "status": "ELIGIBLE" if fraction >= CRITERIA["minimum_exact_cadence_fraction"] else "INELIGIBLE_CADENCE",
            "reason": None if fraction >= CRITERIA["minimum_exact_cadence_fraction"] else "exact cadence support below locked threshold",
        }
    return result


def chronological_partitions(samples: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Split globally by origin time and purge labels crossing each boundary."""
    origins = pd.DatetimeIndex(sorted(samples["origin_time"].drop_duplicates()))
    n = len(origins)
    if n < 20:
        return {}, {"status": "INSUFFICIENT_DATA", "unique_origins": n, "reason": "fewer_than_20_unique_origins"}
    shares = CRITERIA["temporal_splits"]
    train_i = max(1, int(np.floor(n * shares["train"])))
    select_i = max(train_i + 1, int(np.floor(n * (shares["train"] + shares["selection"]))))
    calibration_i = max(select_i + 1, int(np.floor(n * (shares["train"] + shares["selection"] + shares["calibration"]))))
    train_i = min(train_i, n - 3)
    select_i = min(select_i, n - 2)
    calibration_i = min(calibration_i, n - 1)
    train_end, select_end, calibration_end = origins[train_i], origins[select_i], origins[calibration_i]
    origin = samples["origin_time"]
    target = samples["target_time"]
    parts = {
        "train": samples.loc[(origin < train_end) & (target < train_end)].copy(),
        "selection": samples.loc[(origin >= train_end) & (origin < select_end) & (target < select_end)].copy(),
        "calibration": samples.loc[(origin >= select_end) & (origin < calibration_end) & (target < calibration_end)].copy(),
        "test": samples.loc[origin >= calibration_end].copy(),
    }
    metadata = {
        "status": "READY",
        "unique_origins": n,
        "train_boundary": train_end.isoformat(),
        "selection_boundary": select_end.isoformat(),
        "calibration_boundary": calibration_end.isoformat(),
        "parts": {name: {"samples": int(len(part))} for name, part in parts.items()},
        "target_crossing_rows_purged": {
            "train": int(((origin < train_end) & (target >= train_end)).sum()),
            "selection": int(((origin >= train_end) & (origin < select_end) & (target >= select_end)).sum()),
            "calibration": int(((origin >= select_end) & (origin < calibration_end) & (target >= calibration_end)).sum()),
        },
        "split_basis": "unique origin timestamps shared across stations",
    }
    if any(parts[name].empty for name in ("train", "selection", "calibration", "test")):
        metadata["status"] = "INSUFFICIENT_DATA"
        metadata["reason"] = "one or more purged temporal partitions are empty"
    return parts, metadata


def _eligible_station_rows(part: pd.DataFrame, min_samples: int) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    if "station_id" not in part.columns:
        return part.assign(station_id=pd.Series(dtype="string")), []
    kept = []
    report = []
    for station_id, group in part.groupby("station_id", sort=True):
        status = "ELIGIBLE" if len(group) >= min_samples else "INSUFFICIENT_DATA"
        report.append({"station_id": str(station_id), "samples": int(len(group)), "status": status,
                       "reason": None if status == "ELIGIBLE" else f"samples<{min_samples}"})
        if status == "ELIGIBLE":
            kept.append(group)
    return (pd.concat(kept, ignore_index=True) if kept else part.iloc[0:0].copy()), report


def _predict(model, part: pd.DataFrame) -> np.ndarray:
    return model.predict(part.loc[:, FEATURE_COLUMNS])


def _band_result(calibration: pd.DataFrame, test: pd.DataFrame, cal_pred: np.ndarray, test_pred: np.ndarray,
                 *, level: int) -> dict[str, Any]:
    spec = CRITERIA[f"interval_{level}"]
    cal_n, test_n = len(calibration), len(test)
    if cal_n < spec["calibration_n"] or test_n < spec["test_n"]:
        return {"status": "NOT_CALIBRATED", "reason": "insufficient calibration or holdout samples",
                "calibration_n": cal_n, "test_n": test_n, "nominal_coverage": level / 100}
    alpha = 1.0 - level / 100.0
    expected_tail_n = int(np.floor(cal_n * alpha / 2.0))
    if expected_tail_n < spec["minimum_tail_n"]:
        return {"status": "NOT_CALIBRATED", "reason": "insufficient calibration samples in each residual tail",
                "calibration_n": cal_n, "test_n": test_n, "expected_samples_per_tail": expected_tail_n,
                "minimum_samples_per_tail": spec["minimum_tail_n"], "nominal_coverage": level / 100}
    residual = calibration["target"].to_numpy(dtype=float) - np.asarray(cal_pred, dtype=float)
    lo, hi = np.quantile(residual, [alpha / 2.0, 1.0 - alpha / 2.0], method="higher")
    actual = test["target"].to_numpy(dtype=float)
    lower = np.asarray(test_pred, dtype=float) + lo
    upper = np.asarray(test_pred, dtype=float) + hi
    covered = (actual >= lower) & (actual <= upper)
    ordered = test.assign(_covered=covered, _width=upper - lower).sort_values("origin_time")
    blocks = [ordered.iloc[indexes] for indexes in np.array_split(np.arange(len(ordered)), 3)]
    block_report = []
    for index, block in enumerate(blocks, start=1):
        n = len(block)
        block_report.append({
            "block": index, "n": n,
            "coverage": float(block["_covered"].mean()) if n else None,
            "mean_width": float(block["_width"].mean()) if n else None,
            "status": "SCORED" if n >= spec["minimum_test_block_n"] else "INSUFFICIENT_DATA",
        })
    valid_blocks = [b["coverage"] for b in block_report if b["status"] == "SCORED"]
    coverage = float(covered.mean())
    width = float(np.mean(upper - lower))
    stability_range = max(valid_blocks) - min(valid_blocks) if len(valid_blocks) == 3 else None
    in_range = spec["coverage_range"][0] <= coverage <= spec["coverage_range"][1]
    stable = stability_range is not None and stability_range <= spec["maximum_three_block_coverage_range"]
    verified = in_range and stable and np.isfinite(width)
    return {
        "status": "VERIFIED" if verified else "NOT_VERIFIED",
        "nominal_coverage": level / 100,
        "observed_coverage": coverage,
        "mean_width_m": width,
        "calibration_n": cal_n,
        "test_n": test_n,
        "residual_quantiles_m": {"lower": float(lo), "upper": float(hi)},
        "three_time_blocks": block_report,
        "coverage_range_across_blocks": stability_range,
        "coverage_threshold": spec["coverage_range"],
        "stability_threshold": spec["maximum_three_block_coverage_range"],
        "display_allowed": verified,
    }


def evaluate_horizon(frame: pd.DataFrame, *, frequency_minutes: int, horizon_steps: int,
                     station_timezones: dict[str, str]) -> dict[str, Any]:
    build = build_supervised_samples(frame, frequency_minutes=frequency_minutes, horizon_steps=horizon_steps)
    samples, _ = _eligible_station_rows(build.samples, 1)
    samples = _add_period(samples, station_timezones) if len(samples) else samples.assign(period=pd.Series(dtype=str))
    cadence = cadence_eligibility(frame, frequency_minutes)
    eligible_ids = {sid for sid, info in cadence.items() if info["status"] == "ELIGIBLE"}
    ineligible_cadence = sorted(set(samples.station_id.astype(str)) - eligible_ids) if len(samples) else []
    samples = samples.loc[samples.station_id.astype(str).isin(eligible_ids)].copy()
    if samples.empty:
        return {
            "status": "INSUFFICIENT_DATA", "frequency_minutes": frequency_minutes,
            "horizon_steps": horizon_steps, "horizon_minutes": frequency_minutes * horizon_steps,
            "cadence_eligibility": cadence, "excluded_for_cadence": ineligible_cadence,
            "sample_build": build.stations, "reason": "no exact-cadence supervised samples",
        }
    parts, split_info = chronological_partitions(samples)
    result: dict[str, Any] = {
        "status": split_info["status"], "frequency_minutes": frequency_minutes,
        "horizon_steps": horizon_steps, "horizon_minutes": frequency_minutes * horizon_steps,
        "cadence_eligibility": cadence, "excluded_for_cadence": ineligible_cadence,
        "sample_build": build.stations, "partitions": split_info,
    }
    if split_info["status"] != "READY":
        return result

    train, train_coverage = _eligible_station_rows(parts["train"], CRITERIA["minimum_train_samples_per_station"])
    validation, val_coverage = _eligible_station_rows(parts["selection"], CRITERIA["minimum_validation_samples_per_station"])
    test, test_coverage = _eligible_station_rows(parts["test"], CRITERIA["minimum_test_samples_per_station"])
    validation = validation.loc[validation.station_id.isin(train.station_id.unique())]
    test = test.loc[test.station_id.isin(validation.station_id.unique())]
    calibration = parts["calibration"].loc[parts["calibration"].station_id.isin(validation.station_id.unique())]
    period_coverage = {}
    for split_name, partition, minimum in (
        ("train", train, CRITERIA["minimum_train_samples_per_station"]),
        ("selection", validation, CRITERIA["minimum_validation_samples_per_station"]),
        ("calibration", calibration, CRITERIA["interval_80"]["calibration_n"]),
        ("test", test, CRITERIA["minimum_test_samples_per_station"]),
    ):
        period_coverage[split_name] = [
            {
                "station_id": str(station_id),
                "period": str(period),
                "samples": int(len(group)),
                "minimum_samples": int(minimum),
                "status": "ELIGIBLE" if len(group) >= minimum else "INSUFFICIENT_DATA",
            }
            for (station_id, period), group in partition.groupby(["station_id", "period"], sort=True)
        ]
    if train.empty or validation.empty or test.empty or calibration.empty:
        result.update({"status": "INSUFFICIENT_DATA", "reason": "eligible station intersection is empty in a required partition",
                       "station_coverage": {"train": train_coverage, "selection": val_coverage, "test": test_coverage}})
        return result

    ridge_validation = _estimator().fit(train.loc[:, FEATURE_COLUMNS], train["target"].to_numpy(dtype=float))
    val_actual = validation["target"].to_numpy(dtype=float)
    val_ridge = _predict(ridge_validation, validation)
    val_persistence = validation["level_lag_0"].to_numpy(dtype=float)
    validation_metrics = {
        "ridge": _metric(val_actual, val_ridge),
        "persistence": _metric(val_actual, val_persistence),
        "same_station_origin_horizon_rows": True,
    }
    selected = "ridge" if validation_metrics["ridge"]["mae"] < validation_metrics["persistence"]["mae"] else "persistence"
    fit_rows = pd.concat([train, validation], ignore_index=True)
    if selected == "ridge":
        final_model = _estimator().fit(fit_rows.loc[:, FEATURE_COLUMNS], fit_rows["target"].to_numpy(dtype=float))
    else:
        final_model = PersistenceEstimator().fit(fit_rows.loc[:, FEATURE_COLUMNS], fit_rows["target"].to_numpy(dtype=float))

    cal_pred = _predict(final_model, calibration)
    test_pred = _predict(final_model, test)
    test_actual = test["target"].to_numpy(dtype=float)
    persistence_test = test["level_lag_0"].to_numpy(dtype=float)
    ridge_final = _estimator().fit(fit_rows.loc[:, FEATURE_COLUMNS], fit_rows["target"].to_numpy(dtype=float))
    ridge_test = _predict(ridge_final, test)
    test["predicted_selected"] = test_pred
    test["predicted"] = test_pred
    test["predicted_ridge"] = ridge_test
    test["predicted_persistence"] = persistence_test
    per_station_test = []
    for station_id, group in test.groupby("station_id", sort=True):
        actual_station = group["target"].to_numpy(dtype=float)
        period_metrics = []
        for period, period_rows in group.groupby("period", sort=True):
            period_actual = period_rows["target"].to_numpy(dtype=float)
            period_metrics.append({
                "period": str(period),
                "n": int(len(period_rows)),
                "selected_model": _metric(period_actual, period_rows["predicted_selected"].to_numpy(dtype=float)),
                "ridge": _metric(period_actual, period_rows["predicted_ridge"].to_numpy(dtype=float)),
                "persistence": _metric(period_actual, period_rows["predicted_persistence"].to_numpy(dtype=float)),
            })
        per_station_test.append({
            "station_id": str(station_id),
            "n": int(len(group)),
            "selected_model": _metric(actual_station, group["predicted_selected"].to_numpy(dtype=float)),
            "ridge": _metric(actual_station, group["predicted_ridge"].to_numpy(dtype=float)),
            "persistence": _metric(actual_station, group["predicted_persistence"].to_numpy(dtype=float)),
            "periods": period_metrics,
        })
    test_metrics = {
        "selected_model": _metric(test_actual, test_pred),
        "ridge": _metric(test_actual, ridge_test),
        "persistence": _metric(test_actual, persistence_test),
        "same_station_origin_horizon_rows": True,
        "per_station": per_station_test,
    }

    calibration["predicted"] = cal_pred
    calibration["period"] = calibration["period"].astype(str)
    test["period"] = test["period"].astype(str)
    bands = []
    for station_id in sorted(set(calibration.station_id) & set(test.station_id)):
        for period in sorted(set(calibration.loc[calibration.station_id.eq(station_id), "period"]) &
                             set(test.loc[test.station_id.eq(station_id), "period"])):
            cal_group = calibration.loc[calibration.station_id.eq(station_id) & calibration.period.eq(period)]
            test_group = test.loc[test.station_id.eq(station_id) & test.period.eq(period)]
            for level in (80, 95):
                cal_predictions = cal_group["predicted"].to_numpy(dtype=float)
                test_predictions = test_group["predicted"].to_numpy(dtype=float)
                bands.append({
                    "station_id": str(station_id), "period": period, "level": level,
                    **_band_result(cal_group, test_group, cal_predictions, test_predictions, level=level),
                })

    point_criteria_by_station = []
    for station in per_station_test:
        selected_station = station["selected_model"]
        persistence_station = station["persistence"]
        if selected == "ridge":
            passed = (
                selected_station["mae"] is not None and persistence_station["mae"] is not None
                and selected_station["mae"] <= persistence_station["mae"] * 0.95
                and selected_station["rmse"] <= persistence_station["rmse"]
            )
        else:
            passed = (
                selected_station["mae"] is not None and persistence_station["mae"] is not None
                and selected_station["mae"] <= persistence_station["mae"]
                and selected_station["rmse"] <= persistence_station["rmse"]
            )
        point_criteria_by_station.append({
            "station_id": station["station_id"],
            "selected_model": selected,
            "passed": bool(passed),
            "reason": None if passed else "holdout MAE/RMSE promotion threshold failed on this station",
        })
    point_pass = bool(point_criteria_by_station) and all(row["passed"] for row in point_criteria_by_station)
    result.update({
        "status": "SCORED",
        "sample_count": int(len(samples)),
        "station_coverage": {"train": train_coverage, "selection": val_coverage, "test": test_coverage},
        "station_period_coverage": period_coverage,
        "selected_model": selected,
        "validation": validation_metrics,
        "holdout": test_metrics,
        "intervals": bands,
        "point_forecast_criteria_passed": bool(point_pass),
        "point_criteria_by_station": point_criteria_by_station,
        "promotion_candidate": bool(point_pass),
        "promotion_status": "CANDIDATE_REQUIRES_SOURCE_AND_ARTIFACT_REVIEW" if point_pass else "NOT_ELIGIBLE",
        "no_future_interpolation": True,
        "horizon_support": "exact target timestamps only",
        "model": final_model,
    })
    return result


def _log_candidate_runs(report: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Log evaluated candidate artifacts in MLflow; promotion remains a separate CLI action."""
    candidates = [
        item for item in report["horizons"]
        if item.get("artifact") and item.get("result", {}).get("status") == "SCORED"
    ]
    if not candidates:
        return {"status": "NOT_LOGGED_NO_SCORED_CANDIDATES", "runs": []}
    try:
        import mlflow
        from mlflow.tracking import MlflowClient

        tracking_uri = __import__("os").environ.get("MLFLOW_TRACKING_URI", "http://localhost:5000")
        mlflow.set_tracking_uri(tracking_uri)
        client = MlflowClient(tracking_uri=tracking_uri)
        experiment = client.get_experiment_by_name("mekong-mrc-water-level-research")
        experiment_id = experiment.experiment_id if experiment else client.create_experiment(
            "mekong-mrc-water-level-research"
        )
        run_records = []
        for item in candidates:
            result = item["result"]
            artifact_info = item["artifact"]
            with mlflow.start_run(experiment_id=experiment_id, run_name=item["horizon_id"]) as run:
                mlflow.log_params({
                    "source_type": "real",
                    "frequency_minutes": int(result["frequency_minutes"]),
                    "horizon_steps": int(result["horizon_steps"]),
                    "selected_model": result["selected_model"],
                    "protocol_sha256": report["protocol_lock"]["protocol_sha256"],
                    "rights_manifest_sha256": report["rights_manifest_sha256"],
                    "data_version": report["data_manifest"]["data_version"],
                })
                mlflow.set_tags({
                    "promotion_candidate": str(bool(result["promotion_candidate"])).lower(),
                    "source_url": report["source_url"],
                    "holdout_status": "SCORED_UNDER_LOCKED_PROTOCOL",
                })
                metrics = {}
                for split_name in ("validation", "holdout"):
                    split = result.get(split_name, {})
                    for model_name in ("ridge", "persistence"):
                        for metric_name in ("mae", "rmse"):
                            value = split.get(model_name, {}).get(metric_name)
                            if value is not None:
                                metrics[f"{split_name}_{model_name}_{metric_name}"] = float(value)
                for metric_name in ("mae", "rmse"):
                    value = result.get("holdout", {}).get("selected_model", {}).get(metric_name)
                    if value is not None:
                        metrics[f"holdout_selected_{metric_name}"] = float(value)
                if metrics:
                    mlflow.log_metrics(metrics)
                mlflow.log_artifact(str(output_dir / artifact_info["file"]), artifact_path="candidates")
                run_records.append({"horizon_id": item["horizon_id"], "run_id": run.info.run_id})
        return {
            "status": "LOGGED",
            "tracking_uri_kind": "http" if tracking_uri.startswith(("http://", "https://")) else "local",
            "experiment_name": "mekong-mrc-water-level-research",
            "runs": run_records,
        }
    except Exception as exc:
        return {"status": "FAILED", "error_type": type(exc).__name__, "runs": []}


def run_research_protocol(input_path: Path, output_dir: Path, *, rights_manifest_path: Path,
                          protocol_lock_path: Path = PROTOCOL_LOCK_DEFAULT, source_type: str = "real",
                          frequency_minutes: int = 15, horizons: tuple[int, ...] = (1, 4, 24),
                          column_map: dict[str, str] | None = None) -> dict[str, Any]:
    # Validate rights and lock before opening the training input or creating holdout metrics.
    rights = validate_rights_manifest(rights_manifest_path)
    lock = verify_protocol_lock(protocol_lock_path)
    if source_type != "real":
        raise DataContractError("The locked MRC research protocol only accepts authorized real MRC data")
    station_column = (column_map or {}).get("station_id", "station_id")
    raw = pd.read_csv(input_path, dtype={station_column: "string"})
    normalized = normalize_frame(raw, column_map)
    data = normalized.frame
    if int(rights["cadence_minutes"]) != int(frequency_minutes):
        raise DataContractError("Requested cadence does not match the authorized dataset cadence; daily rows must not be upsampled")
    declared_unit = str(rights["unit"]).strip().lower()
    if normalized.audit["source_units"] != [declared_unit]:
        raise DataContractError("Input units do not match the dataset-specific rights manifest")
    allowed_stations = {str(value) for value in rights["station_ids"]}
    observed_stations = set(data.station_id.astype(str))
    if not observed_stations <= allowed_stations:
        raise DataContractError(f"Input contains unauthorized station IDs: {', '.join(sorted(observed_stations - allowed_stations))}")
    for station_id in observed_stations:
        if station_id not in rights["station_timezones"]:
            raise DataContractError(f"Station timezone missing from rights manifest: {station_id}")
    period_start = pd.Timestamp(rights["data_period"]["start"]).tz_convert("UTC")
    period_end = pd.Timestamp(rights["data_period"]["end"]).tz_convert("UTC")
    if data.timestamp.min() < period_start or data.timestamp.max() > period_end:
        raise DataContractError("Input timestamps fall outside the authorized dataset period")
    results = []
    for horizon in horizons:
        result = evaluate_horizon(
            data,
            frequency_minutes=frequency_minutes,
            horizon_steps=horizon,
            station_timezones=rights["station_timezones"],
        )
        model = result.pop("model", None)
        entry = {
            "horizon_id": f"{frequency_minutes}m_step{horizon}",
            "result": result,
        }
        output_dir.mkdir(parents=True, exist_ok=True)
        if model is not None:
            model_version = f"mekong-{result['selected_model']}-{frequency_minutes}m-step{horizon}-{normalized.audit['data_version'][-12:]}"
            artifact_path = output_dir / f"{entry['horizon_id']}.joblib"
            artifact = {
                "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
                "model": model,
                "model_type": result["selected_model"],
                "model_version": model_version,
                "data_version": normalized.audit["data_version"],
                "feature_columns": list(FEATURE_COLUMNS),
                "frequency_minutes": frequency_minutes,
                "horizon_steps": horizon,
                "horizon_minutes": frequency_minutes * horizon,
                "unit": "m",
                "source_type": "real",
                "pipeline_version": __version__,
                "calibration": result["intervals"],
                "station_timezones": rights["station_timezones"],
                "promotion_candidate": result["promotion_candidate"],
            }
            joblib.dump(artifact, artifact_path, compress=3)
            entry["artifact"] = {
                "file": artifact_path.name,
                "sha256": sha256_file(artifact_path),
                "model_version": model_version,
                "promotion_candidate": result["promotion_candidate"],
            }
        results.append(entry)
    report = {
        "report_version": 1,
        "source_type": "real",
        "source_url": rights.get("source_url") or rights.get("catalog_id"),
        "catalog_id": rights.get("catalog_id"),
        "auth_method": rights["auth_method"],
        "rate_limit": rights["rate_limit"],
        "cadence_minutes": rights["cadence_minutes"],
        "unit": rights["unit"],
        "station_ids_authorized": rights["station_ids"],
        "authorized_data_period": rights["data_period"],
        "measured_latency_seconds": rights["measured_latency_seconds"],
        "rights_status": rights["status"],
        "rights_manifest_sha256": sha256_file(rights_manifest_path),
        "protocol_lock": lock,
        "input_file_sha256": sha256_file(input_path),
        "data_manifest": normalized.audit,
        "frequency_minutes": frequency_minutes,
        "horizons": results,
        "holdout_access": "LOCKED_BY_PROTOCOL_HASH_BEFORE_SCORING",
        "training_claim": "The input is accepted only after the rights manifest is AUTHORIZED.",
        "mlflow": {"status": "NOT_RUN"},
        "created_at_utc": datetime.now().astimezone().isoformat(),
    }
    report["mlflow"] = _log_candidate_runs(report, output_dir)
    report_path = output_dir / "research_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Locked, leakage-safe MRC model selection and interval evaluation")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--rights-manifest", type=Path, required=True)
    parser.add_argument("--protocol-lock", type=Path, default=PROTOCOL_LOCK_DEFAULT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--frequency-minutes", type=int, required=True, help="1440 for native daily data; never upsample daily data")
    parser.add_argument("--horizons", default="1,4,24", help="step counts; for daily data pass --horizons 1")
    parser.add_argument("--source-type", choices=("real",), default="real")
    parser.add_argument("--station-column", default="station_id")
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument("--level-column", default="water_level")
    parser.add_argument("--unit-column", default="unit")
    args = parser.parse_args(argv)
    horizons = tuple(int(value.strip()) for value in args.horizons.split(",") if value.strip())
    if not horizons or any(value <= 0 for value in horizons):
        parser.error("--horizons must contain positive step counts")
    column_map = {
        "station_id": args.station_column,
        "timestamp": args.timestamp_column,
        "water_level": args.level_column,
        "unit": args.unit_column,
    }
    try:
        report = run_research_protocol(
            args.data, args.output, rights_manifest_path=args.rights_manifest,
            protocol_lock_path=args.protocol_lock, source_type=args.source_type,
            frequency_minutes=args.frequency_minutes, horizons=horizons, column_map=column_map,
        )
    except (DataContractError, OSError, ValueError, json.JSONDecodeError, pd.errors.ParserError) as exc:
        print(f"input_error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "COMPLETE",
        "horizons": len(report["horizons"]),
        "source_type": report["source_type"],
        "report": str(args.output / "research_report.json"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
