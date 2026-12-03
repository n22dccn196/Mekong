"""FastAPI forecast service, local status page, and Prometheus metrics."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from mekong_mlops import __version__
from mekong_mlops.alerts import (
    canonical_bulletin_source_type,
    classify_official_ffg,
    evaluate_project_riverine_signal,
    load_vn_station_scope,
)
from mekong_mlops.features import MINIMUM_HISTORY_OBSERVATIONS
from mekong_mlops.trajectory import predict_trajectory_from_observations
from mekong_mlops.inference import ForecastInputError, load_artifact, predict_from_observations
from mekong_mlops.mrc_ingest import BulletinStore, STATIONS
from mekong_mlops.registry import API_VERSION, RegistryError, load_registered_artifact, read_serving_pointer
from mekong_mlops.schema import DataContractError

logger = logging.getLogger("uvicorn.error")

REQUESTS = Counter(
    "mekong_http_requests_total",
    "HTTP requests handled by the Mekong forecast API",
    ("method", "route", "status"),
)
ERRORS = Counter(
    "mekong_http_errors_total",
    "HTTP 4xx and 5xx responses from the Mekong forecast API",
    ("method", "route", "status"),
)
LATENCY = Histogram(
    "mekong_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ("method", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
MODEL_INFO = Counter(
    "mekong_serving_model_versions_total",
    "Count of times a verified model version has been loaded by this process",
    ("model_version", "source_type"),
)
_MODEL_INFO_SEEN: set[tuple[str, str]] = set()


def _verified_prediction_intervals(artifact: dict, prediction: dict) -> dict[str, dict]:
    blocked = {level: {"status": "NOT_VERIFIED", "display_allowed": False} for level in ("80", "95")}
    station_id = str(prediction.get("station_id", ""))
    origin = datetime.fromisoformat(prediction["forecast_at"])
    timezone_name = artifact.get("station_timezones", {}).get(station_id)
    if not timezone_name or origin.tzinfo is None or origin.utcoffset() is None:
        return blocked
    try:
        local = origin.astimezone(ZoneInfo(str(timezone_name)))
    except (ZoneInfoNotFoundError, ValueError):
        return blocked
    period = "wet_jun_oct" if local.month in range(6, 11) else "dry_nov_may"
    output = {}
    for level in ("80", "95"):
        entry = next(
            (
                row for row in artifact.get("calibration", [])
                if str(row.get("station_id")) == station_id
                and row.get("period") == period
                and str(row.get("level")) == level
            ),
            None,
        )
        quantiles = entry.get("residual_quantiles_m") if entry else None
        if not entry or entry.get("status") != "VERIFIED" or entry.get("display_allowed") is not True or not quantiles:
            output[level] = blocked[level]
            continue
        center = float(prediction["predicted_water_level"])
        output[level] = {
            "status": "VERIFIED",
            "display_allowed": True,
            "nominal_coverage": float(entry.get("nominal_coverage", int(level) / 100)),
            "observed_coverage": entry.get("observed_coverage"),
            "mean_width_m": entry.get("mean_width_m"),
            "calibration_n": entry.get("calibration_n"),
            "test_n": entry.get("test_n"),
            "period": period,
            "lower_m": center + float(quantiles["lower"]),
            "upper_m": center + float(quantiles["upper"]),
        }
    return output


def _record_model(artifact: dict) -> None:
    key = (artifact["model_version"], artifact["source_type"])
    if key not in _MODEL_INFO_SEEN:
        MODEL_INFO.labels(*key).inc()
        _MODEL_INFO_SEEN.add(key)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timestamp: datetime
    water_level: float = Field(allow_inf_nan=False)
    unit: str


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station_id: str = Field(min_length=1)
    forecast_at: datetime
    observations: list[Observation] = Field(min_length=1)


class ForecastResponse(BaseModel):
    api_version: Literal["v1"]
    station_id: str
    forecast_at: str
    target_at: str
    predicted_water_level: float
    unit: Literal["m"]
    model_version: str
    data_version: str
    forecast_horizon_minutes: int
    prediction_intervals: dict[str, dict] = Field(default_factory=dict)


class ThresholdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: float = Field(allow_inf_nan=False)
    unit: str
    vertical_datum: str
    source: str
    version: str


class TrajectoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station_id: str = Field(min_length=1)
    forecast_at: datetime
    observations: list[Observation] = Field(default_factory=list)
    horizon_steps: list[int] = Field(min_length=1, max_length=8)
    threshold: ThresholdInput | None = None
    station_vertical_datum: str | None = None


def _load_benchmark_report(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _summarize_benchmark(report: dict | None) -> dict | None:
    if report is None:
        return None
    evaluation = report.get("evaluation", {})
    data = report.get("data", {})
    return {
        "status": evaluation.get("status", "UNKNOWN"),
        "source_type": data.get("source_type", "UNKNOWN"),
        "model_version": report.get("training", {}).get("model_version"),
        "data_version": data.get("data_version"),
        "records": data.get("usable_records"),
        "stations": data.get("station_count"),
        "ridge": evaluation.get("overall", {}).get("ridge", {}),
        "persistence": evaluation.get("overall", {}).get("persistence", {}),
    }


def create_app(
    model_path: Path | None = None,
    mrc_db_path: Path | None = None,
    mrc_coverage_path: Path | None = None,
    vn_station_scope_path: Path | None = None,
) -> FastAPI:
    fixed_model_path = model_path or (Path(os.environ["MEKONG_MODEL_PATH"]) if os.environ.get("MEKONG_MODEL_PATH") else None)
    registry_dir = Path(os.environ.get("MEKONG_REGISTRY_DIR", "artifacts/registry"))
    benchmark_path = Path(os.environ.get("MEKONG_BENCHMARK_PATH", "reports/fixture_benchmark.json"))
    mrc_database = mrc_db_path or Path(os.environ.get("MEKONG_MRC_DB_PATH", "artifacts/mrc/mrc.sqlite3"))
    coverage_path = mrc_coverage_path or Path(os.environ.get("MEKONG_MRC_COVERAGE_PATH", "artifacts/mrc/station-coverage.json"))
    vn_scope_path = vn_station_scope_path or Path(os.environ.get("MEKONG_VN_STATION_SCOPE_PATH", "config/vn_station_scope.json"))
    app = FastAPI(title="Mekong water-level forecast demo", version=__version__)
    app.state.model_path = fixed_model_path
    app.state.registry_dir = registry_dir
    app.state.vn_station_scope_path = vn_scope_path
    app.state.artifact = None
    app.state.manifest = None
    app.state.loaded_model_version = None
    app.state.loaded_model_checksum = None
    app.state.model_reload_error = None
    app.state.active_benchmark_report = None
    # Apply additive SQLite schema migrations before either API or worker accesses the shared ledger.
    app.state.mrc_store = BulletinStore(mrc_database)

    def refresh_artifact():
        if fixed_model_path is not None:
            if app.state.artifact is not None:
                return app.state.artifact
            try:
                app.state.artifact = load_artifact(fixed_model_path)
                app.state.loaded_model_version = app.state.artifact["model_version"]
                app.state.active_benchmark_report = _load_benchmark_report(benchmark_path)
                _record_model(app.state.artifact)
                app.state.model_reload_error = None
                return app.state.artifact
            except Exception as exc:
                app.state.model_reload_error = type(exc).__name__
                return None

        try:
            pointer = read_serving_pointer(registry_dir)
            if pointer is None:
                raise RegistryError("No model is currently promoted")
            if (
                app.state.artifact is not None
                and pointer["model_version"] == app.state.loaded_model_version
                and pointer["artifact_sha256"] == app.state.loaded_model_checksum
            ):
                app.state.model_reload_error = None
                return app.state.artifact
            artifact, manifest, checksum = load_registered_artifact(registry_dir)
            app.state.artifact = artifact
            app.state.manifest = manifest
            benchmark_path_for_model = registry_dir / "versions" / artifact["model_version"] / manifest["benchmark_file"]
            app.state.active_benchmark_report = _load_benchmark_report(benchmark_path_for_model)
            app.state.loaded_model_version = artifact["model_version"]
            app.state.loaded_model_checksum = checksum
            _record_model(artifact)
            app.state.model_reload_error = None
            return artifact
        except Exception as exc:
            # Keep an already loaded immutable version serving if a changed
            # pointer or artifact fails verification.
            app.state.model_reload_error = type(exc).__name__
            return app.state.artifact

    @app.middleware("http")
    async def request_metrics_and_log(request: Request, call_next):
        started = time.perf_counter()
        if request.url.path == "/metrics":
            return await call_next(request)
        try:
            response = await call_next(request)
        except Exception:
            elapsed = time.perf_counter() - started
            route_obj = request.scope.get("route")
            route = getattr(route_obj, "path", "unmatched")
            REQUESTS.labels(request.method, route, "500").inc()
            ERRORS.labels(request.method, route, "500").inc()
            LATENCY.labels(request.method, route).observe(elapsed)
            logger.exception("request failed method=%s route=%s", request.method, route)
            raise
        elapsed = time.perf_counter() - started
        route_obj = request.scope.get("route")
        route = getattr(route_obj, "path", "unmatched")
        status = str(response.status_code)
        REQUESTS.labels(request.method, route, status).inc()
        if response.status_code >= 400:
            ERRORS.labels(request.method, route, status).inc()
        LATENCY.labels(request.method, route).observe(elapsed)
        logger.info(
            "request method=%s path=%s status=%s latency_ms=%.3f route=%s",
            request.method,
            route,
            status,
            elapsed * 1000,
            route,
        )
        return response

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home():
        page = Path(__file__).with_name("web") / "index.html"
        return HTMLResponse(page.read_text(encoding="utf-8"))

    @app.get("/health")
    def health():
        artifact = refresh_artifact()
        return {
            "status": "ok" if artifact is not None and app.state.model_reload_error is None else "degraded" if artifact else "unavailable",
            "api_version": API_VERSION,
            "model_loaded": artifact is not None,
            "model_version": artifact.get("model_version") if artifact else None,
            "source_type": artifact.get("source_type") if artifact else None,
            "reload_error_type": app.state.model_reload_error,
        }

    @app.get("/api/status")
    def status():
        artifact = refresh_artifact()
        report = app.state.active_benchmark_report
        benchmark = _summarize_benchmark(report)
        if benchmark is not None:
            benchmark["matches_serving_model"] = bool(
                artifact
                and benchmark.get("model_version") == artifact.get("model_version")
                and benchmark.get("data_version") == artifact.get("data_version")
            )
        return {
            "api_version": API_VERSION,
            "service_version": __version__,
            "health": "ok" if artifact is not None and app.state.model_reload_error is None else "degraded" if artifact else "unavailable",
            "source": {
                "type": artifact.get("source_type") if artifact else "UNKNOWN",
                "label_basis": "training source_type",
                "data_version": artifact.get("data_version") if artifact else None,
            },
            "forecast_contract": {
                "minimum_history_observations": MINIMUM_HISTORY_OBSERVATIONS,
                "frequency_minutes": artifact.get("frequency_minutes") if artifact else None,
                "horizon_steps": artifact.get("horizon_steps") if artifact else None,
            },
            "benchmark": benchmark,
            "serving_model_version": artifact.get("model_version") if artifact else None,
            "reload_error_type": app.state.model_reload_error,
            "links": {
                "mlflow": os.environ.get("MEKONG_MLFLOW_URL", "http://localhost:5000"),
                "prometheus": os.environ.get("MEKONG_PROMETHEUS_URL", "http://localhost:9090"),
                "grafana": os.environ.get("MEKONG_GRAFANA_URL", "http://localhost:3000"),
                "docs": "/docs",
            },
        }

    @app.get("/api/alerts/layers")
    def alert_layers():
        source = app.state.mrc_store.status()
        source_type = canonical_bulletin_source_type(source.get("source_type"))
        if source.get("freshness") == "STALE":
            bulletin_status = "STALE"
        elif source.get("freshness") == "NO_DATA":
            bulletin_status = "NOT_AVAILABLE"
        elif source.get("freshness") == "DELAYED":
            bulletin_status = "DELAYED_DATE_ONLY_BULLETIN"
        else:
            bulletin_status = "AVAILABLE_DATE_ONLY_BULLETIN"
        scope = load_vn_station_scope(app.state.vn_station_scope_path)
        station_checks = []
        signals = []
        all_live_verified = bool(scope["station_ids"])
        for station in scope["stations"]:
            station_id = station["station_id"]
            try:
                cadence = int(station["cadence_minutes"])
                proof = app.state.mrc_store.telemetry_live_proof(
                    station_id, frequency_minutes=cadence
                )
            except (KeyError, TypeError, ValueError):
                cadence = 0
                proof = {"live_verified": False, "reason": "STATION_CADENCE_INVALID"}
            latest = app.state.mrc_store.latest_telemetry_observation(station_id)
            observation = None
            if latest is not None:
                observation = {
                    "station_id": station_id,
                    "source_type": "mrc_authorized_telemetry",
                    "observed_at_utc": latest.get("observed_at_utc"),
                    "received_at_utc": latest.get("last_received_at_utc"),
                    "water_level": latest.get("water_level_m"),
                    "unit": "m",
                    "vertical_datum": station.get("vertical_datum"),
                }
            evaluated = evaluate_project_riverine_signal(
                station,
                observation,
                station.get("threshold"),
                authorized_station_ids=set(scope["station_ids"]),
                live_proof_verified=bool(proof.get("live_verified")),
            )
            all_live_verified = all_live_verified and bool(proof.get("live_verified"))
            station_checks.append({
                "station_id": station_id,
                "live_proof": proof.get("live_verified", False),
                "live_proof_reason": proof.get("reason"),
                "signal_status": evaluated["status"],
            })
            signals.extend(evaluated.get("signals", []))
        if scope["authorization_status"] != "AUTHORIZED" or not all_live_verified:
            riverine_status = "LIVE_BLOCKED"
        elif any(row["signal_status"] != "READY" for row in station_checks):
            riverine_status = "SIGNALS_HIDDEN_MISSING_METADATA_OR_STALE"
        else:
            riverine_status = "READY"
        return {
            "as_of_utc": datetime.now(timezone.utc).isoformat(),
            "external_dispatch_enabled": False,
            "layers": [
                {
                    "id": "mrc_official_bulletin",
                    "class": "official_mrc_bulletin",
                    "status": bulletin_status,
                    "source_type": source_type,
                    "freshness": source.get("freshness", "NO_DATA"),
                    "report_date": source.get("latest_report_date"),
                    "date_only": True,
                    "is_live_telemetry": False,
                },
                {
                    "id": "project_riverine",
                    "class": "project_computed_riverine_signal",
                    "status": riverine_status,
                    "scope_status": scope["authorization_status"],
                    "scope_reason": scope["reason"],
                    "authorized_vietnam_station_count": len(scope["station_ids"]),
                    "stations": station_checks,
                    "signals": signals,
                },
                {
                    "id": "official_ffg",
                    "class": "official_flash_flood_guidance",
                    **classify_official_ffg(access_authorized=False, issue_time_utc=None),
                    "product": "UNCONFIRMED",
                },
            ],
            "presentation_reference": {
                "name": "NCHMF flash-flood and landslide warning system",
                "url": "https://luquetsatlo.nchmf.gov.vn/",
                "role": "presentation_reference_only",
            },
        }

    def load_mrc_coverage() -> dict:
        try:
            value = json.loads(coverage_path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                value["source_type"] = canonical_bulletin_source_type(value.get("source_type"))
                return value
            return {}
        except (OSError, json.JSONDecodeError):
            return {
                "manifest_version": 1,
                "source_id": "mrc_rfdmc_public_bulletin",
                "source_type": "public_bulletin_replay",
                "telemetry_auth_status": "LIVE_BLOCKED",
                "historical_dataset_status": "BLOCKED_NO_DATASET_SPECIFIC_LICENSE_OR_EXPORT",
                "stations": [
                    {
                        **station,
                        "observation": {"public_bulletin": "NOT_FETCHED", "telemetry": "BLOCKED_AUTH"},
                        "short_term_forecast": {
                            "+1_step": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                            "+1_hour": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                            "+6_hours": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                        },
                        "daily_forecast": {
                            "local_model_+1_day": "NOT_RUN_INSUFFICIENT_DAILY_HISTORY",
                            "published_bulletin": "NOT_FETCHED",
                        },
                        "bands": {"80": "NOT_CALIBRATED", "95": "NOT_CALIBRATED"},
                    }
                    for station in STATIONS
                ],
            }

    @app.get("/api/mrc/coverage")
    def mrc_coverage():
        return load_mrc_coverage()

    @app.get("/api/mrc/monitor")
    def mrc_monitor():
        store = BulletinStore(mrc_database, readonly=True)
        source = store.status()
        source["source_type"] = canonical_bulletin_source_type(source.get("source_type"))
        latest = {row["station_id"]: row for row in store.latest_observations()}
        manifest = load_mrc_coverage()
        telemetry = app.state.mrc_store.telemetry_status()
        coverage = {row["station_id"]: row for row in manifest.get("stations", [])}
        stations = []
        for station in STATIONS:
            reading = latest.get(station["station_id"])
            stations.append(
                {
                    **station,
                    "observation": reading,
                    "coverage": coverage.get(station["station_id"], {}),
                }
            )
        return {
            "source": source,
            "stations": stations,
            "station_count": len(stations),
            "source_data_kind": "date_only_public_bulletin",
            "source_type": source.get("source_type", "UNKNOWN"),
            "timestamped_telemetry": telemetry,
            "local_model_forecasts": "BLOCKED",
        }

    @app.get("/api/mrc/monitor/{station_id}")
    def mrc_station_monitor(station_id: str):
        station = next((item for item in STATIONS if item["station_id"] == station_id), None)
        if station is None:
            raise HTTPException(status_code=404, detail="Unknown station in the public RFDMC scope")
        store = BulletinStore(mrc_database, readonly=True)
        source = store.status()
        source["source_type"] = canonical_bulletin_source_type(source.get("source_type"))
        history = store.history(station_id)
        published = store.published_forecasts(station_id)
        telemetry = app.state.mrc_store.telemetry_status(station_id=station_id)
        if source.get("freshness") == "STALE" or source.get("upstream_status") != "OK":
            published = []
        return {
            "station": station,
            "source": source,
            "timestamped_telemetry": telemetry,
            "history": history,
            "published_bulletin_forecasts": published,
            "forecast_note": (
                "These are MRC-published bulletin values, not forecasts generated or validated by this local model."
                if published
                else "No current MRC-published forecast values are available. Local model forecasts are disabled."
            ),
            "prediction_bands": {"80": "NOT_CALIBRATED", "95": "NOT_CALIBRATED"},
        }
    @app.get("/api/mrc/scores")
    def mrc_scores():
        return {
            "source_type": "real_timestamped_mrc_telemetry_only",
            "scores": app.state.mrc_store.forecast_score_summary(),
        }

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/v1/forecast", response_model=ForecastResponse)
    def forecast(payload: ForecastRequest):
        artifact = refresh_artifact()
        if artifact is None:
            raise HTTPException(status_code=503, detail="No verified serving model is available")
        if payload.forecast_at.tzinfo is None or payload.forecast_at.utcoffset() is None:
            raise HTTPException(status_code=422, detail="forecast_at must include a timezone")
        for item in payload.observations:
            if item.timestamp.tzinfo is None or item.timestamp.utcoffset() is None:
                raise HTTPException(status_code=422, detail="Observation timestamps must include a timezone")
        try:
            if artifact.get("source_type") == "real":
                scope = load_vn_station_scope(vn_scope_path)
                if scope["authorization_status"] != "AUTHORIZED" or payload.station_id not in scope["station_ids"]:
                    raise HTTPException(status_code=403, detail="Forecasts are restricted to stations in the verified Vietnam MRC rights scope")
                frequency = int(artifact["frequency_minutes"])
                live_proof = app.state.mrc_store.telemetry_live_proof(
                    payload.station_id, frequency_minutes=frequency
                )
                if not live_proof.get("live_verified"):
                    raise HTTPException(status_code=503, detail="LIVE_BLOCKED: two successive authorized pulls with newer measurements are required")
                telemetry = app.state.mrc_store.telemetry_status(
                    frequency_minutes=frequency, station_id=payload.station_id
                )
                latest = telemetry.get("latest_observation")
                if not telemetry.get("forecast_generation_allowed") or latest is None:
                    raise HTTPException(status_code=503, detail=telemetry.get("forecast_block_reason", "Fresh authorized MRC telemetry is required"))
                latest_at = datetime.fromisoformat(latest["observed_at_utc"]).astimezone(timezone.utc)
                requested_at = payload.forecast_at.astimezone(timezone.utc)
                if requested_at != latest_at:
                    raise HTTPException(status_code=409, detail="forecast_at must equal the latest authorized MRC observation time")
                submitted = [
                    item for item in payload.observations
                    if item.timestamp.astimezone(timezone.utc) == latest_at
                ]
                if not submitted:
                    raise HTTPException(status_code=409, detail="Prediction input must include the latest authorized MRC observation")
                factors = {"m": 1.0, "meter": 1.0, "meters": 1.0, "cm": 0.01, "mm": 0.001}
                latest_input = submitted[-1]
                factor = factors.get(latest_input.unit.strip().lower())
                if factor is None or abs(float(latest_input.water_level) * factor - float(latest["water_level_m"])) > 1e-6:
                    raise HTTPException(status_code=409, detail="Prediction input does not match the latest authorized MRC observation")
            result = predict_from_observations(
                station_id=payload.station_id,
                forecast_at=payload.forecast_at,
                observations=[item.model_dump() for item in payload.observations],
                artifact=artifact,
            )
            intervals = _verified_prediction_intervals(artifact, result) if artifact.get("source_type") == "real" else {}
            result["prediction_intervals"] = intervals
            if artifact.get("source_type") == "real":
                app.state.mrc_store.record_real_forecast(
                    {**result, "source_type": "real"},
                    allowed_station_ids=set(load_vn_station_scope(vn_scope_path)["station_ids"]),
                )
            return {"api_version": API_VERSION, **result}
        except (DataContractError, ForecastInputError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/forecast/trajectory")
    def forecast_trajectory(payload: TrajectoryRequest):
        artifact = refresh_artifact()
        if artifact is None:
            raise HTTPException(status_code=503, detail="No verified serving model is available")
        if payload.forecast_at.tzinfo is None or payload.forecast_at.utcoffset() is None:
            raise HTTPException(status_code=422, detail="forecast_at must include a timezone")
        for item in payload.observations:
            if item.timestamp.tzinfo is None or item.timestamp.utcoffset() is None:
                raise HTTPException(status_code=422, detail="Observation timestamps must include a timezone")
        threshold = payload.threshold.model_dump() if payload.threshold is not None else None
        station_datum = payload.station_vertical_datum
        observations = [item.model_dump() for item in payload.observations]
        live_proof_verified = False
        authorized_station_ids: set[str] = set()
        if artifact.get("source_type") == "real":
            if observations:
                raise HTTPException(status_code=422, detail="Real trajectories read history only from the authorized server-side telemetry store")
            scope = load_vn_station_scope(vn_scope_path)
            if scope["authorization_status"] != "AUTHORIZED" or payload.station_id not in scope["station_ids"]:
                raise HTTPException(status_code=403, detail="Forecasts are restricted to stations in the verified Vietnam MRC rights scope")
            station = next(row for row in scope["stations"] if row["station_id"] == payload.station_id)
            frequency = int(artifact["frequency_minutes"])
            live_proof = app.state.mrc_store.telemetry_live_proof(
                payload.station_id, frequency_minutes=frequency
            )
            if not live_proof.get("live_verified"):
                raise HTTPException(status_code=503, detail="LIVE_BLOCKED: two successive authorized pulls with newer measurements are required")
            telemetry = app.state.mrc_store.telemetry_status(
                frequency_minutes=frequency, station_id=payload.station_id
            )
            latest = telemetry.get("latest_observation")
            if not telemetry.get("forecast_generation_allowed") or latest is None:
                raise HTTPException(status_code=503, detail=telemetry.get("forecast_block_reason", "Fresh authorized MRC telemetry is required"))
            latest_at = datetime.fromisoformat(latest["observed_at_utc"]).astimezone(timezone.utc)
            requested_at = payload.forecast_at.astimezone(timezone.utc)
            if requested_at != latest_at:
                raise HTTPException(status_code=409, detail="forecast_at must equal the latest authorized MRC observation time")
            path_evaluation = artifact.get("forecast_path_evaluation")
            if (
                not isinstance(path_evaluation, dict)
                or path_evaluation.get("status") != "VERIFIED"
                or path_evaluation.get("method") != "recursive_one_step"
            ):
                raise HTTPException(status_code=503, detail="Forecast path is blocked until recursive one-step evaluation is verified on eligible time splits")
            threshold = station.get("threshold")
            station_datum = station.get("vertical_datum")
            authorized_station_ids = set(scope["station_ids"])
            observations = app.state.mrc_store.telemetry_history(
                payload.station_id,
                limit=MINIMUM_HISTORY_OBSERVATIONS,
                allowed_station_ids=authorized_station_ids,
            )
            if len(observations) < MINIMUM_HISTORY_OBSERVATIONS:
                raise HTTPException(status_code=503, detail="Insufficient authorized server-side telemetry history for recursive forecast")
            stored_latest_at = datetime.fromisoformat(observations[-1]["timestamp"]).astimezone(timezone.utc)
            if stored_latest_at != latest_at:
                raise HTTPException(status_code=409, detail="Server-side telemetry history changed; retry against the latest verified observation")
            live_proof_verified = True
        elif not observations:
            raise HTTPException(status_code=422, detail="Fixture trajectories require explicit fixture observations")
        try:
            result = predict_trajectory_from_observations(
                station_id=payload.station_id,
                forecast_at=payload.forecast_at,
                observations=observations,
                artifact=artifact,
                horizon_steps=payload.horizon_steps,
                threshold=threshold,
                station_vertical_datum=station_datum,
                live_proof_verified=live_proof_verified,
            )
            if artifact.get("source_type") == "real" and result["status"] == "READY":
                for point in result["forecast_path"]:
                    app.state.mrc_store.record_real_forecast(
                        {
                            "source_type": "real",
                            "station_id": payload.station_id,
                            "forecast_at": result["forecast_origin_at"],
                            "target_at": point["target_at"],
                            "forecast_horizon_minutes": point["forecast_horizon_minutes"],
                            "predicted_water_level": point["predicted_water_level"],
                            "model_version": point["model_version"],
                            "data_version": point["data_version"],
                            "prediction_intervals": point["prediction_intervals"],
                        },
                        allowed_station_ids=authorized_station_ids,
                    )
            return {"api_version": API_VERSION, **result}
        except (DataContractError, ForecastInputError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return app


app = create_app()
