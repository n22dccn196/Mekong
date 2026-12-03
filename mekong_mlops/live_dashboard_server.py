"""Render the public Mekong dashboard as HTML from the Windows-local snapshot.

The browser receives one HTML document and same-origin static assets. It does
not call the read-only JSON API or any upstream source.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from mekong_mlops.mrc_official_forecast import build_public_station_forecast
from mekong_mlops.portfolio_demo import (
    _load_json,
    _utc_text,
    build_public_dashboard_comparison,
    build_public_dashboard_health,
    build_public_dashboard_references,
    build_public_station_detail,
    build_public_station_history,
    build_public_station_list,
)

LOGGER = logging.getLogger("mekong.live_dashboard")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8102
DEFAULT_STATION_ID = "039801"
ASSET_VERSION = "live-html-20261128a"
MAX_DOCUMENT_BYTES = 12 * 1024 * 1024
ALLOWED_ASSETS = {
    "/assets/app.css": ("portfolio_ui/assets/app.css", "text/css; charset=utf-8"),
    "/assets/live-app.js": ("portfolio_ui/assets/live-app.js", "text/javascript; charset=utf-8"),
    "/assets/station-basemap.svg": ("portfolio_ui/assets/station-basemap.svg", "image/svg+xml; charset=utf-8"),
}
PHOTO_URL = "/assets/mrc/tan-chau-water.jpg"
PHOTO_FILE = Path("artifacts/mrc/portfolio_demo/display_public/assets/tan-chau-water.jpg")
PROFILE_FILE = Path("artifacts/mrc/portfolio_demo/display_public/mrc_profiles.json")


def _json_for_html(value: Any) -> str:
    """Serialize data in a non-executable application/json script element."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _one(query: dict[str, list[str]], key: str, default: str, *, limit: int = 120) -> str:
    value = str((query.get(key) or [default])[0]).strip()
    if len(value) > limit:
        raise ValueError(f"The {key} selection is too long.")
    return value


def _profile_map(repo_root: Path) -> dict[str, Any]:
    path = repo_root / PROFILE_FILE
    if not path.is_file():
        return {}
    try:
        value = _load_json(path)
    except (OSError, json.JSONDecodeError):
        LOGGER.warning("MRC display profile metadata is absent or unreadable; rendering the station without a mapped profile")
        return {}
    profiles = value.get("profiles") if isinstance(value, dict) else None
    return profiles if isinstance(profiles, dict) else {}


def _station_display_assets(repo_root: Path, station_id: str) -> dict[str, Any]:
    profiles = _profile_map(repo_root)
    profile = profiles.get(station_id)
    if not isinstance(profile, dict):
        profile = None
    photo = None
    if station_id == "019803" and (repo_root / PHOTO_FILE).is_file():
        photo = {
            "url": PHOTO_URL,
            "source_name": "Tuoi Tre",
            "source_url": "https://tuoitre.vn/ve-an-giang-mua-nuoc-noi-long-nhu-muon-reo-vui-20241028094859458.htm",
            "published_date": "2024-10-28",
            "capture_date": None,
            "mapping_status": "USER_ATTESTED_PUBLIC_DISPLAY",
            "station_id": station_id,
            "note": "Photo context only. Capture time is not stated; the displayed measurement is not aligned to the photographed waterline.",
        }
    station_name = "Tan Chau" if station_id == "019803" else "Chau Doc" if station_id == "039801" else None
    return {
        "station_id": station_id,
        "photo": photo,
        "photo_status": "AVAILABLE" if photo else "NO_STATION_SPECIFIC_ASSET",
        "photo_reason": None if photo else (
            f"No station-specific photo asset mapped to catalog station {station_id} is present in the reviewed Windows asset bundle."
        ),
        "cross_section": profile,
        "cross_section_status": "AVAILABLE" if profile else "NO_VERIFIED_PROFILE",
        "cross_section_reason": None if profile else (
            f"No verified MRC FFW station-code crosswalk and profile asset are available for catalog station {station_id}."
        ),
        "station_name": station_name,
    }


def _normalise_tab(value: str) -> str:
    return value if value in {"stations", "compare", "health"} else "stations"


def _build_page_data(repo_root: Path, query_string: str) -> dict[str, Any]:
    query = parse_qs(query_string, keep_blank_values=False, max_num_fields=40)
    now = datetime.now(timezone.utc)
    stations_payload = build_public_station_list(repo_root, now=now)
    stations = stations_payload.get("stations")
    if not isinstance(stations, list):
        stations = []
    valid_ids = {str(item.get("station_id", "")) for item in stations if isinstance(item, dict)}

    station_id = _one(query, "station_id", DEFAULT_STATION_ID, limit=6)
    if len(station_id) != 6 or not station_id.isascii() or not station_id.isdecimal() or station_id not in valid_ids:
        station_id = DEFAULT_STATION_ID if DEFAULT_STATION_ID in valid_ids else (next(iter(valid_ids), ""))
    period = _one(query, "period", "24h", limit=12)
    if period not in {"24h", "7d", "season", "custom"}:
        period = "24h"
    start_date = _one(query, "start", "", limit=10) or None
    end_date = _one(query, "end", "", limit=10) or None
    tab = _normalise_tab(_one(query, "tab", "stations", limit=12))
    filters = {
        "search": _one(query, "q", "", limit=80),
        "country": _one(query, "country", "all", limit=60),
        "river": _one(query, "river", "all", limit=60),
        "status": _one(query, "status", "all", limit=20),
    }
    compare_period = _one(query, "compare_period", "24h", limit=12)
    if compare_period not in {"24h", "7d", "season", "custom"}:
        compare_period = "24h"
    compare_start = _one(query, "compare_start", "", limit=10) or None
    compare_end = _one(query, "compare_end", "", limit=10) or None
    compare_ids = [item for item in _one(query, "stations", "", limit=60).split(",") if item]
    compare_ids = compare_ids[:6]

    detail = build_public_station_detail(repo_root, station_id, now=now) if station_id else None
    history: dict[str, Any] | None = None
    history_error = None
    if station_id:
        try:
            history = build_public_station_history(
                repo_root, station_id, period=period, start_date=start_date,
                end_date=end_date, now=now,
            )
        except ValueError as exc:
            history_error = str(exc)
            period, start_date, end_date = "24h", None, None
            history = build_public_station_history(repo_root, station_id, period=period, now=now)
    mrc_forecast = build_public_station_forecast(repo_root, station_id, now=now) if station_id else None
    display_assets = _station_display_assets(repo_root, station_id) if station_id else {}
    references = build_public_dashboard_references(now=now)

    health = None
    comparison = None
    comparison_error = None
    if tab == "health":
        health = build_public_dashboard_health(repo_root, now=now)
    elif tab == "compare":
        if not compare_ids:
            compare_ids = [station_id] if station_id else []
        if any(item not in valid_ids for item in compare_ids) or len(set(compare_ids)) != len(compare_ids):
            comparison_error = "Choose up to six distinct stations from the MRC catalog."
            compare_ids = [station_id] if station_id else []
        try:
            comparison = build_public_dashboard_comparison(
                repo_root, compare_ids, period=compare_period,
                start_date=compare_start, end_date=compare_end, now=now,
            ) if compare_ids else None
        except (ValueError, PermissionError) as exc:
            comparison_error = str(exc)
            comparison = None

    return {
        "service": "Mekong Signals live HTML dashboard",
        "source_type": "mrc_telemetry",
        "status": stations_payload.get("status", "BLOCKED"),
        "server_time_utc": _utc_text(now),
        "snapshot_read_at_utc": _utc_text(now),
        "snapshot_read_started_at_utc": _utc_text(now),
        "station_list": stations_payload,
        "station_id": station_id,
        "detail": detail,
        "history": history,
        "history_error": history_error,
        "mrc_forecast": mrc_forecast,
        "display_assets": display_assets,
        "references": references,
        "health": health,
        "comparison": comparison,
        "comparison_error": comparison_error,
        "period": period,
        "start": start_date,
        "end": end_date,
        "filters": filters,
        "tab": tab,
        "compare_ids": compare_ids,
        "compare_period": compare_period,
        "compare_start": compare_start,
        "compare_end": compare_end,
    }


def _esc(value: Any) -> str:
    text = str(value if value is not None else "")
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;"))


def _initial_detail_html(data: dict[str, Any]) -> str:
    detail = data.get("detail") or {}
    station = detail.get("station") or {}
    if not station:
        return '<div class="empty-card"><p>Live station detail is unavailable in this Windows snapshot. Use Retry after the local service recovers.</p></div>'
    measurement = station.get("latest_measurement") or {}
    mrc = data.get("mrc_forecast") or {}
    photo = data.get("display_assets", {}).get("photo")
    cross = data.get("display_assets", {}).get("cross_section")
    photo_markup = (
        f'<img loading="lazy" decoding="async" src="{_esc(photo["url"])}" alt="Mekong station photo for {_esc(station.get("name"))}">'
        f'<figcaption>{_esc(photo.get("source_name"))} · published {_esc(photo.get("published_date"))}; capture date unknown. Photo context only; not aligned to the measurement. '
        f'<a href="{_esc(photo.get("source_url"))}" rel="noopener noreferrer">Source attribution</a></figcaption>'
        if photo else f'<p>{_esc(data.get("display_assets", {}).get("photo_reason") or "No station-specific photo asset is available.")}</p>'
    )
    cross_note = (
        f'MRC schematic profile · {len(cross.get("points", []))} source coordinate pairs. '
        f'Coordinate units and vertical datum are not supplied; the water marker is shown separately and is not aligned to the profile. '
        f'<a href="{_esc(cross.get("source_url"))}" rel="noopener noreferrer">MRC source</a>'
        if cross else _esc(data.get("display_assets", {}).get("cross_section_reason") or "No verified station profile is available.")
    )
    mrc_summary = (
        f'{_esc(mrc.get("source_name"))} · {_esc(mrc.get("status"))} · valid {_esc(mrc.get("forecast_valid_from") or "date not supplied")} through {_esc(mrc.get("forecast_valid_through") or "date not supplied")} · issue time {_esc(mrc.get("issue_at_utc") or "not supplied")}'
        if mrc.get("forecast") else _esc(mrc.get("reason") or "No verified official MRC forecast is available for this station.")
    )
    return (
        f'<article class="detail-card server-rendered-detail"><header class="detail-head"><div><p class="eyebrow">SELECTED MRC STATION</p>'
        f'<h2>{_esc(station.get("name") or station.get("station_id"))}</h2><div class="detail-subtitle">{_esc(station.get("station_id"))} · {_esc(station.get("country"))} · {_esc(station.get("river"))}</div></div>'
        f'<span class="status-label">{_esc(station.get("status"))}</span></header>'
        f'<p class="server-snapshot-note">Snapshot read {_esc(data.get("snapshot_read_at_utc"))} · measurement {_esc(measurement.get("measured_at_utc"))} · received {_esc(measurement.get("received_at_utc"))}</p>'
        f'<section class="detail-section" data-lazy-block="photo"><h3>Station photo</h3><figure>{photo_markup}</figure></section>'
        f'<section class="detail-section" data-lazy-block="profile"><h3>Water-level cross-section</h3><p>{cross_note}</p></section>'
        f'<section class="detail-section" data-lazy-block="forecasts"><h3>Forecasts</h3><p>Official MRC: {mrc_summary}</p><p>Mekong Signals research forecast: {_esc(station.get("forecast_status"))} · {_esc(station.get("forecast_reason") or "point forecast only")}</p></section>'
        f'</article>'
    )


def render_document(repo_root: Path, query_string: str) -> bytes:
    data = _build_page_data(repo_root, query_string)
    data["snapshot_read_completed_at_utc"] = _utc_text(datetime.now(timezone.utc))
    template_path = repo_root / "portfolio_ui" / "index.html"
    template = template_path.read_text(encoding="utf-8")
    document = template.replace("<!-- MEKONG_SERVER_DETAIL -->", _initial_detail_html(data))
    data["rendered_at_utc"] = _utc_text(datetime.now(timezone.utc))
    data_script = '<script type="application/json" id="mekong-bootstrap">' + _json_for_html(data) + "</script>"
    document = document.replace("<!-- MEKONG_BOOTSTRAP -->", data_script)
    if "<!-- MEKONG_SERVER_DETAIL -->" in document or "<!-- MEKONG_BOOTSTRAP -->" in document:
        raise RuntimeError("dashboard template marker was not rendered")
    body = document.encode("utf-8")
    if len(body) > MAX_DOCUMENT_BYTES:
        raise RuntimeError("dashboard selection exceeded the safe HTML document limit")
    return body


def make_handler(repo_root: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MekongLiveHtml/1"

        def _send(
            self,
            status: int,
            content_type: str,
            body: bytes,
            *,
            head_only: bool = False,
            content_length: int | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'none'; object-src 'none'",
            )
            self.send_header("Content-Length", str(len(body) if content_length is None else content_length))
            self.end_headers()
            if self.command != "HEAD" and not head_only:
                self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/":
                try:
                    body = render_document(repo_root, urlsplit(self.path).query)
                except ValueError as exc:
                    message = _esc(str(exc))
                    body = ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><title>Selection unavailable</title>"
                            f"<h1>Selection unavailable</h1><p>{message}</p><a href=\"/\">Return to stations</a></html>").encode("utf-8")
                    self._send(400, "text/html; charset=utf-8", body)
                    return
                except Exception as exc:
                    LOGGER.exception("HTML snapshot render failed: %s", type(exc).__name__)
                    body = ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><title>Dashboard unavailable</title>"
                            "<h1>Dashboard temporarily unavailable</h1><p>The Windows snapshot could not be rendered. Use Retry.</p>"
                            "<a href=\"/\">Retry</a></html>").encode("utf-8")
                    self._send(503, "text/html; charset=utf-8", body)
                    return
                self._send(200, "text/html; charset=utf-8", body)
                return
            if path in ALLOWED_ASSETS:
                relative, content_type = ALLOWED_ASSETS[path]
                target = repo_root / relative
                if target.is_file():
                    self._send(200, content_type, target.read_bytes())
                    return
            if path == PHOTO_URL:
                target = repo_root / PHOTO_FILE
                if target.is_file():
                    self._send(200, "image/jpeg", target.read_bytes())
                    return
            self._send(404, "text/plain; charset=utf-8", b"Not found")

        def do_HEAD(self) -> None:
            path = urlsplit(self.path).path
            if path == "/":
                try:
                    body = render_document(repo_root, urlsplit(self.path).query)
                    self._send(200, "text/html; charset=utf-8", body, head_only=True)
                except Exception:
                    self._send(503, "text/plain; charset=utf-8", b"Unavailable", head_only=True)
                return
            if path in ALLOWED_ASSETS:
                relative, content_type = ALLOWED_ASSETS[path]
                target = repo_root / relative
                if target.is_file():
                    self._send(200, content_type, b"", head_only=True, content_length=target.stat().st_size)
                    return
            if path == PHOTO_URL and (repo_root / PHOTO_FILE).is_file():
                self._send(200, "image/jpeg", b"", head_only=True, content_length=(repo_root / PHOTO_FILE).stat().st_size)
                return
            self._send(404, "text/plain; charset=utf-8", b"", head_only=True)

        def do_POST(self) -> None:
            self._send(405, "text/plain; charset=utf-8", b"Method not allowed")

        do_PUT = do_PATCH = do_DELETE = do_POST

        def log_message(self, fmt: str, *args: Any) -> None:
            path = urlsplit(self.path).path
            LOGGER.info("client=%s method=%s path=%s", self.client_address[0], self.command, path)

    return Handler


def run_server(repo_root: Path, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    if host != DEFAULT_HOST:
        raise ValueError("The live dashboard may bind only to 127.0.0.1")
    if not 1024 <= port <= 65535:
        raise ValueError("The live dashboard port must be an unprivileged TCP port")
    log_dir = repo_root / "artifacts" / "mrc" / "portfolio_demo" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_dir / "live-html-dashboard.log", maxBytes=2_097_152, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[file_handler], force=True)
    server = ThreadingHTTPServer((host, port), make_handler(repo_root.resolve()))
    server.daemon_threads = True
    LOGGER.info("live HTML dashboard listening on loopback %s:%d", host, port)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mekong Windows-local server-rendered dashboard")
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    serve.add_argument("--host", choices=(DEFAULT_HOST,), default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    run_server(args.repo_root, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
