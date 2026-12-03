from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import statistics
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from mekong_mlops.portfolio_demo import (
    STATION_META,
    _read_station_records,
    build_public_station_detail,
    build_public_station_list,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8101
CADENCE_MINUTES = 15
PREVIEW_HISTORY_LIMIT = 100_000
PREVIEW_CHART_POINT_LIMIT = 1200
LOGGER = logging.getLogger("mekong.portfolio.preview")
REFERENCE_INFO: dict[str, Any] = {
    "checked_at_utc": "2026-11-23T01:45:00Z",
    "monitoring": {
        "label": "MRC Near-real-time Hydrometeorological Monitoring",
        "url": "https://monitoring.mrcmekong.org/",
        "status": "Official station catalog and chart link",
    },
    "river_bulletin": {
        "label": "MRC RFDMC Weekly River Bulletin",
        "url": "https://ffw.mrcmekong.org/bulletin.php",
        "issue_date": "2026-11-15",
        "valid_start_date": "2026-11-16",
        "valid_through_date": "2026-11-23",
        "valid_dates": "2026-11-16 to 2026-11-23",
        "time_precision": "Date only; issue time not published on the inspected page",
        "status": "Issue date and validity dates checked on the official MRC page; content remains link-only.",
    },
    "ffg": {
        "label": "MRC Flash Flood Guidance",
        "url": "https://ffw.mrcmekong.org/ffg.php",
        "latest_issue_found_utc": "2026-01-12T00:00:00Z",
        "status": "STALE_SOURCE_TIMESTAMP; open the official page for current information",
    },
    "thresholds": {
        "status": "BLOCKED_EFFECTIVE_DATE_UNKNOWN",
        "message": "MRC catalog alarm/flood values have no verified effective date here; no exceedance signal is calculated.",
    },
    "flood_mapping": {
        "modeled_depth_status": "BLOCKED",
        "observed_inundation_status": "BLOCKED_NO_LOCAL_GEOREFERENCED_VALIDATION",
        "spatial_ml_depth_status": "BLOCKED_NO_INDEPENDENT_DEPTH_LABELS",
        "official_layer_status": "LINK_ONLY_RIGHTS_NOT_VERIFIED",
        "reason": "No authoritative station-to-domain polygons, local surveyed terrain or bathymetry, bank or control geometry, verified boundary forcing, or independent georeferenced flood extent/depth labels are present in the checkout.",
    },    "research_forecast": {
        "label": "Mekong MLOps research water-level forecast",
        "status": "Point forecasts only where station and horizon gates passed; not an official warning",
    },
}

def _date_range_status(valid_start_date: str, valid_through_date: str, *, today_utc: date | None = None) -> str:
    current = today_utc or datetime.now(timezone.utc).date()
    try:
        start = date.fromisoformat(valid_start_date)
        end = date.fromisoformat(valid_through_date)
    except (TypeError, ValueError):
        return "DATE_RANGE_UNVERIFIED"
    if end < start:
        return "DATE_RANGE_UNVERIFIED"
    if current < start:
        return "NOT_YET_VALID"
    if current > end:
        return "EXPIRED"
    return "WITHIN_LISTED_DATES"


def _reference_payload(*, today_utc: date | None = None) -> dict[str, Any]:
    current = today_utc or datetime.now(timezone.utc).date()
    payload = json.loads(json.dumps(REFERENCE_INFO))
    bulletin = payload["river_bulletin"]
    bulletin["date_status"] = _date_range_status(
        bulletin.get("valid_start_date", ""),
        bulletin.get("valid_through_date", ""),
        today_utc=current,
    )
    bulletin["status_as_of_utc_date"] = current.isoformat()
    return payload

def _authorized_station_ids(repo_root: Path) -> set[str]:
    path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "display_scope_manifest.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    if not isinstance(value, dict) or value.get("status") != "AUTHORIZED":
        return set()
    station_ids = value.get("station_ids", [])
    if not isinstance(station_ids, list):
        return set()
    return {str(station_id) for station_id in station_ids if isinstance(station_id, (str, int))}


def _station_for_preview(station: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "station_id", "name", "river", "country", "latitude", "longitude",
        "vertical_datum", "metadata_source", "unit_reference",
        "unit_metadata_available", "datum_metadata_available",
        "timezone_metadata_available", "quality_flags_available",
        "catalog_station_type", "station_role", "status",
        "latest_measurement", "forecast_status", "forecast_reason",
        "forecast_generated_at_utc", "model_version", "forecast_available",
        "forecast_horizons_minutes", "observation_reason", "observation_metadata",
    )
    result = {key: station.get(key) for key in fields}
    result["station_id"] = str(station.get("station_id", ""))
    catalog = STATION_META.get(result["station_id"], {})
    for key in (
        "name", "river", "country", "latitude", "longitude",
        "vertical_datum", "metadata_source", "station_role",
    ):
        if key in catalog:
            result[key] = catalog[key]
    return result


def build_preview_overview(repo_root: Path, *, overview_builder=None) -> dict[str, Any]:
    rights_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "display_scope_manifest.json"
    allowed = _authorized_station_ids(repo_root)
    if not allowed:
        raise PermissionError("No approved preview display scope is configured")
    benchmark_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "benchmark_rights_manifest.json"
    if not benchmark_path.is_file():
        benchmark_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    builder = overview_builder or build_public_station_list
    payload = builder(
        repo_root,
        rights_path=rights_path,
        benchmark_rights_path=benchmark_path,
    )
    stations = [
        _station_for_preview(row)
        for row in payload.get("stations", [])
        if isinstance(row, dict) and str(row.get("station_id", "")) in allowed
    ]
    return {
        "service": "Mekong Signals private preview",
        "source_type": payload.get("source_type"),
        "status": payload.get("status"),
        "server_time_utc": payload.get("server_time_utc"),
        "cadence_minutes": payload.get("cadence_minutes"),
        "freshness_limit_minutes": payload.get("freshness_limit_minutes"),
        "stations": stations,
    }


def _history_series(repo_root: Path, station_id: str, period: str, *, now: datetime) -> dict[str, Any]:
    db_path = repo_root / "artifacts" / "mrc" / "telemetry" / "recent" / "normalized_observations.sqlite3"
    records, db_info = _read_station_records(db_path, station_id, limit=PREVIEW_HISTORY_LIMIT)
    cadence_seconds = 15 * 60
    if period == "24h":
        requested_start = now - timedelta(hours=24)
    elif period == "7d":
        requested_start = now - timedelta(days=7)
    elif period == "season":
        requested_start = now - timedelta(days=180)
    else:
        raise ValueError("Unsupported history period")
    selected = [row for row in records if row["timestamp"] >= requested_start]
    if not selected:
        return {
            "period": period, "status": "NO_POINTS_IN_PERIOD",
            "reason": "No normalized MRC measurements fall inside this requested window.",
            "requested_start_utc": requested_start.isoformat().replace("+00:00", "Z"),
            "requested_end_utc": now.isoformat().replace("+00:00", "Z"),
            "coverage_start_utc": None, "coverage_end_utc": None,
            "coverage_days": 0, "point_count": 0, "cadence_minutes": None,
            "coverage_percent": 0.0, "gap_count": 0, "longest_gap_minutes": None,
            "quality_status": db_info.get("status"), "points": [],
        }
    deltas = [(b["timestamp"] - a["timestamp"]).total_seconds() for a, b in zip(selected, selected[1:])]
    positive = [delta for delta in deltas if delta > 0]
    actual_cadence = round(statistics.median(positive) / 60, 1) if positive else None
    expected_intervals = max(1, int((now - requested_start).total_seconds() / cadence_seconds))
    coverage_percent = min(100.0, round(len(selected) / expected_intervals * 100, 1))
    gap_limit = cadence_seconds * 1.5
    gaps = [delta for delta in deltas if delta > gap_limit]
    segment = 0
    points = []
    previous = None
    for row in selected:
        if previous is not None and (row["timestamp"] - previous).total_seconds() > gap_limit:
            segment += 1
        points.append({
            "measured_at_utc": row["timestamp"].isoformat().replace("+00:00", "Z"),
            "water_level_m": row["water_level"],
            "received_at_utc": row["received_at_utc"],
            "segment": segment,
        })
        previous = row["timestamp"]
    full_point_count = len(points)
    groups = {}
    for point in points:
        groups.setdefault(point["segment"], []).append(point)
    chart_points = []
    per_group = max(2, PREVIEW_CHART_POINT_LIMIT // max(1, len(groups)))
    for group in groups.values():
        if len(group) <= per_group:
            chart_points.extend(group)
        else:
            indices = sorted({round(i * (len(group) - 1) / (per_group - 1)) for i in range(per_group)})
            chart_points.extend(group[i] for i in indices)
    points = chart_points
    actual_start, actual_end = selected[0]["timestamp"], selected[-1]["timestamp"]
    actual_span_days = round((actual_end - actual_start).total_seconds() / 86400, 2)
    reason = None
    status = "AVAILABLE"
    if len(records) >= PREVIEW_HISTORY_LIMIT:
        status = "PARTIAL_COVERAGE"
        reason = "The selected-station history read cap was reached; coverage may be truncated."
    elif period == "season" and actual_span_days < 90:
        status = "PARTIAL_COVERAGE"
        reason = (
            f"Only {actual_span_days:g} days of normalized telemetry are present in this local database; "
            "the requested seasonal window is not covered."
        )
    return {
        "period": period, "status": status, "reason": reason,
        "requested_start_utc": requested_start.isoformat().replace("+00:00", "Z"),
        "requested_end_utc": now.isoformat().replace("+00:00", "Z"),
        "coverage_start_utc": actual_start.isoformat().replace("+00:00", "Z"),
        "coverage_end_utc": actual_end.isoformat().replace("+00:00", "Z"),
        "coverage_days": actual_span_days, "point_count": full_point_count, "chart_point_count": len(points),
        "history_read_capped": len(records) >= PREVIEW_HISTORY_LIMIT,
        "cadence_minutes": actual_cadence, "coverage_percent": coverage_percent,
        "gap_count": len(gaps),
        "longest_gap_minutes": round(max(gaps) / 60, 1) if gaps else 0,
        "quality_status": db_info.get("status"), "points": points,
    }


def build_preview_detail(
    repo_root: Path, station_id: str, *, period: str = "24h",
    now: datetime | None = None, detail_builder=None,
) -> dict[str, Any] | None:
    if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal():
        return None
    if period not in {"24h", "7d", "season"}:
        raise ValueError("Unsupported history period")
    allowed = _authorized_station_ids(repo_root)
    if station_id not in allowed:
        return None
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rights_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "display_scope_manifest.json"
    benchmark_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "benchmark_rights_manifest.json"
    if not benchmark_path.is_file():
        benchmark_path = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    builder = detail_builder or build_public_station_detail
    payload = builder(
        repo_root, station_id, now=current,
        rights_path=rights_path, benchmark_rights_path=benchmark_path,
    )
    if not payload or not isinstance(payload.get("station"), dict):
        return None
    station = payload["station"]
    station["station_id"] = str(station.get("station_id", station_id))
    station.pop("history_24h", None)
    return {
        "service": "Mekong Signals private preview",
        "source_type": payload.get("source_type"),
        "server_time_utc": payload.get("server_time_utc"),
        "cadence_minutes": payload.get("cadence_minutes"),
        "freshness_limit_minutes": payload.get("freshness_limit_minutes"),
        "station": station,
        "series": _history_series(repo_root, station_id, period, now=current),
        "benchmark": payload.get("benchmark"),
        "policy": payload.get("policy"),
    }


def make_handler(repo_root: Path):
    static_root = repo_root / "mekong_mlops" / "web" / "preview"
    static_routes = {
        "/": static_root / "index.html",
        "/app.css": static_root / "app.css",
        "/app.js": static_root / "app.js",
        "/station-basemap.svg": static_root / "station-basemap.svg",
        "/station-basemap.svg": static_root / "station-basemap.svg",
        "/station-basemap.svg": static_root / "station-basemap.svg",
    }

    class Handler(BaseHTTPRequestHandler):
        server_version = "MekongPortfolioPrivatePreview/1"

        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path
            if path == "/healthz":
                self._send(b'{"status":"UP","scope":"tailnet-preview"}', "application/json; charset=utf-8")
                return
            if path == "/v1/preview/references":
                body = json.dumps(_reference_payload(), ensure_ascii=False, allow_nan=False).encode("utf-8")
                self._send(body, "application/json; charset=utf-8")
                return
            if path == "/v1/preview/overview":
                try:
                    payload = build_preview_overview(repo_root)
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except Exception as exc:
                    LOGGER.warning("preview overview unavailable: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","stations":[],"error":"source_unavailable"}', "application/json; charset=utf-8", 503)
                return
            prefix = "/v1/preview/stations/"
            if path.startswith(prefix):
                station_id = path[len(prefix):]
                period = parse_qs(parsed.query).get("period", ["24h"])[0]
                try:
                    payload = build_preview_detail(repo_root, station_id, period=period)
                    if payload is None:
                        self._send(b'{"error":"station_not_found_or_out_of_scope"}', "application/json; charset=utf-8", 404)
                        return
                    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    self._send(body, "application/json; charset=utf-8")
                except ValueError:
                    self._send(b'{"error":"invalid_period"}', "application/json; charset=utf-8", 400)
                except Exception as exc:
                    LOGGER.warning("preview station detail unavailable: %s", type(exc).__name__)
                    self._send(b'{"status":"BLOCKED","error":"source_unavailable"}', "application/json; charset=utf-8", 503)
                return
            target = static_routes.get(path)
            if target is not None and target.is_file():
                content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                self._send(target.read_bytes(), f"{content_type}; charset=utf-8")
                return
            self._send(b'{"error":"not_found"}', "application/json; charset=utf-8", 404)

        def do_HEAD(self) -> None:
            self.do_GET()

        def _method_not_allowed(self) -> None:
            self._send(b'{"error":"method_not_allowed"}', "application/json; charset=utf-8", 405)

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _method_not_allowed

        def log_message(self, fmt: str, *args: Any) -> None:
            path = urlsplit(self.path).path
            LOGGER.info("client=%s method=%s path=%s", self.client_address[0], self.command, path)

    return Handler

def run_server(repo_root: Path, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    if host != DEFAULT_HOST or port != DEFAULT_PORT:
        raise ValueError("Preview server may bind only to 127.0.0.1:8101")
    log_dir = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / "private-preview.log", maxBytes=2_097_152, backupCount=3, encoding="utf-8"
    )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[file_handler], force=True)
    server = ThreadingHTTPServer((host, port), make_handler(repo_root))
    server.daemon_threads = True
    LOGGER.info("private preview listening on %s:%d", host, port)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loopback-only Mekong MLOps private preview")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--host", choices=(DEFAULT_HOST,), default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, choices=(DEFAULT_PORT,), default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    run_server(args.repo_root.resolve(), host=args.host, port=args.port)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
