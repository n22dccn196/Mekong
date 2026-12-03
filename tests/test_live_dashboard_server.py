from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

from mekong_mlops import live_dashboard_server as live


def _station():
    return {
        "station_id": "039801", "name": "Chau Doc", "country": "Viet Nam", "river": "Bassac",
        "latitude": 10.70528, "longitude": 105.13351, "status": "LIVE_VERIFIED",
        "source_poll_status": "OK", "source_poll_at_utc": "2026-11-28T14:00:00Z",
        "source_poll_http_status": 200,
        "latest_measurement": {"water_level_m": 1.5, "measured_at_utc": "2026-11-28T13:45:00Z", "received_at_utc": "2026-11-28T14:00:00Z", "age_minutes": 15},
        "observation_metadata": {"unit": "m", "vertical_datum": None, "gaps": []},
        "forecast_status": "READY", "forecast": [], "forecast_generated_at_utc": "2026-11-28T14:00:01Z",
        "forecast_reason": None,
    }


def _install_data_stubs(monkeypatch):
    station = _station()
    list_payload = {"status": "LIVE", "server_time_utc": "2026-11-28T14:00:01Z", "cadence_minutes": 15, "freshness_limit_minutes": 30, "stations": [station]}
    monkeypatch.setattr(live, "build_public_station_list", lambda *args, **kwargs: list_payload)
    monkeypatch.setattr(live, "build_public_station_detail", lambda *args, **kwargs: {"station": station})
    monkeypatch.setattr(live, "build_public_station_history", lambda *args, **kwargs: {"station_id": "039801", "period": kwargs.get("period", "24h"), "status": "AVAILABLE", "points": [], "point_count": 0, "coverage_percent": 0})
    monkeypatch.setattr(live, "build_public_station_forecast", lambda *args, **kwargs: {"station_id": "039801", "status": "UNMAPPED", "reason": "No verified forecast mapping.", "forecast": [], "observations": []})
    monkeypatch.setattr(live, "build_public_dashboard_references", lambda **kwargs: {"thresholds": {"status": "BLOCKED_EFFECTIVE_DATE_UNKNOWN", "reason": "Not verified."}})
    monkeypatch.setattr(live, "build_public_dashboard_health", lambda *args, **kwargs: {"server_time_utc": "2026-11-28T14:00:01Z", "cadence_minutes": 15, "station_count": 1, "stations": [], "thresholds": {}})
    monkeypatch.setattr(live, "build_public_dashboard_comparison", lambda *args, **kwargs: {"server_time_utc": "2026-11-28T14:00:01Z", "stations": [], "warning": "No conversion."})


def test_server_renders_selected_station_and_embeds_snapshot_safely(monkeypatch):
    _install_data_stubs(monkeypatch)
    payload = live.render_document(Path(__file__).resolve().parents[1], "station_id=039801&period=7d&tab=stations")
    html = payload.decode("utf-8")
    assert "Chau Doc" in html
    assert "MEKONG_SERVER_DETAIL" not in html
    assert "MEKONG_BOOTSTRAP" not in html
    assert 'id="mekong-bootstrap"' in html
    assert 'data-lazy-block="photo"' in html
    assert 'data-lazy-block="profile"' in html
    assert 'data-lazy-block="forecasts"' in html
    assert "snapshot_read_at_utc" in html
    assert "snapshot_read_completed_at_utc" in html
    assert "rendered_at_utc" in html
    assert "/v1/public/" not in html
    assert ".ts.net" not in html


def test_live_server_exposes_html_assets_only_not_json_api(monkeypatch):
    _install_data_stubs(monkeypatch)
    repo = Path(__file__).resolve().parents[1]
    server = ThreadingHTTPServer(("127.0.0.1", 0), live.make_handler(repo))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urlopen(base + "/?station_id=039801", timeout=5) as response:
            html = response.read().decode("utf-8")
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("text/html")
            assert response.headers["Cache-Control"] == "no-store, max-age=0"
            assert "Content-Security-Policy" in response.headers
            assert "Chau Doc" in html
        with urlopen(base + "/assets/live-app.js?v=live-html-20261128a", timeout=5) as response:
            app = response.read().decode("utf-8")
            assert response.status == 200
            assert "fetch(" not in app
            assert "/v1/public/" not in app
        for path in ("/v1/public/stations", "/v1/public/health", "/healthz", "/artifacts/mrc/portfolio_demo/rights_manifest.json"):
            try:
                urlopen(base + path, timeout=5)
            except HTTPError as error:
                assert error.code == 404
            else:
                raise AssertionError(f"private route unexpectedly available: {path}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_bootstrap_json_escapes_script_delimiters():
    value = {"name": "</script><script>alert(1)</script>", "line": "\u2028"}
    encoded = live._json_for_html(value)
    assert "</script>" not in encoded
    assert "<script>" not in encoded
    assert "\\u2028" in encoded
    assert json.loads(encoded) == value
