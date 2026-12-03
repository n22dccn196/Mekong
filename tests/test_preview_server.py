from datetime import date
from pathlib import Path

from mekong_mlops.preview_server import _date_range_status


def test_bulletin_date_status_is_inclusive_on_last_valid_date():
    assert _date_range_status("2026-11-16", "2026-11-23", today_utc=date(2026, 11, 23)) == "WITHIN_LISTED_DATES"


def test_bulletin_date_status_marks_after_valid_through_as_expired():
    assert _date_range_status("2026-11-16", "2026-11-23", today_utc=date(2026, 11, 24)) == "EXPIRED"


def test_bulletin_date_status_marks_before_start_as_not_yet_valid():
    assert _date_range_status("2026-11-16", "2026-11-23", today_utc=date(2026, 11, 15)) == "NOT_YET_VALID"


def test_bulletin_date_status_rejects_unknown_or_reversed_dates():
    assert _date_range_status("unknown", "2026-11-23", today_utc=date(2026, 11, 22)) == "DATE_RANGE_UNVERIFIED"
    assert _date_range_status("2026-11-24", "2026-11-23", today_utc=date(2026, 11, 22)) == "DATE_RANGE_UNVERIFIED"

import json
from datetime import datetime, timedelta, timezone

from mekong_mlops import preview_server


def _scope(root, ids):
    path = root / "artifacts" / "mrc" / "portfolio_demo" / "display_scope_manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": "AUTHORIZED", "station_ids": ids}), encoding="utf-8")
    return path


def test_preview_overview_uses_compact_station_builder_and_keeps_leading_zero(tmp_path):
    _scope(tmp_path, ["039812"])
    calls = {}

    def builder(repo, **kwargs):
        calls.update(kwargs)
        return {
            "source_type": "mrc_telemetry",
            "status": "LIVE",
            "server_time_utc": "2026-11-23T00:00:00Z",
            "cadence_minutes": 15,
            "freshness_limit_minutes": 30,
            "stations": [{"station_id": "039812", "history_24h": [{"water_level_m": 1.0}]}],
        }

    result = preview_server.build_preview_overview(tmp_path, overview_builder=builder)
    assert result["stations"][0]["station_id"] == "039812"
    assert "history_24h" not in result["stations"][0]
    assert calls["rights_path"].name == "display_scope_manifest.json"


def test_preview_detail_is_scoped_and_returns_requested_period(tmp_path, monkeypatch):
    _scope(tmp_path, ["039812"])
    monkeypatch.setattr(
        preview_server, "_history_series",
        lambda *args, **kwargs: {"period": "7d", "status": "AVAILABLE", "points": []},
    )

    def builder(repo, station_id, **kwargs):
        return {"source_type": "mrc_telemetry", "station": {"station_id": station_id, "history_24h": [1]}}

    now = datetime(2026, 11, 23, tzinfo=timezone.utc)
    result = preview_server.build_preview_detail(
        tmp_path, "039812", period="7d", now=now, detail_builder=builder,
    )
    assert result["station"]["station_id"] == "039812"
    assert "history_24h" not in result["station"]
    assert result["series"]["period"] == "7d"
    assert preview_server.build_preview_detail(tmp_path, "999999", period="7d", now=now, detail_builder=builder) is None


def test_history_series_marks_cadence_gaps_and_partial_season(tmp_path, monkeypatch):
    now = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
    times = [now - timedelta(minutes=60), now - timedelta(minutes=45), now]
    rows = [
        {"timestamp": t, "water_level": 1.0 + i / 10, "received_at_utc": t.isoformat().replace("+00:00", "Z")}
        for i, t in enumerate(times)
    ]
    monkeypatch.setattr(
        preview_server, "_read_station_records",
        lambda *args, **kwargs: (rows, {"status": "OK"}),
    )

    series = preview_server._history_series(tmp_path, "039812", "24h", now=now)
    assert series["point_count"] == 3
    assert series["cadence_minutes"] == 30.0
    assert series["gap_count"] == 1
    assert series["longest_gap_minutes"] == 45.0
    assert [p["segment"] for p in series["points"]] == [0, 0, 1]

    season = preview_server._history_series(tmp_path, "039812", "season", now=now)
    assert season["status"] == "PARTIAL_COVERAGE"
    assert "seasonal window" in season["reason"]


def test_flood_map_layers_remain_separate_and_blocked():
    payload = preview_server._reference_payload(today_utc=date(2026, 11, 23))
    mapping = payload["flood_mapping"]
    assert mapping["modeled_depth_status"] == "BLOCKED"
    assert mapping["observed_inundation_status"] == "BLOCKED_NO_LOCAL_GEOREFERENCED_VALIDATION"
    assert mapping["spatial_ml_depth_status"] == "BLOCKED_NO_INDEPENDENT_DEPTH_LABELS"
    assert mapping["official_layer_status"] == "LINK_ONLY_RIGHTS_NOT_VERIFIED"

def test_preview_basemap_is_served_as_generalized_context_only():
    import xml.etree.ElementTree as ET

    root = Path(__file__).resolve().parents[1] / "mekong_mlops" / "web" / "preview"
    asset = root / "station-basemap.svg"
    parsed = ET.parse(asset)
    description = parsed.find("{http://www.w3.org/2000/svg}desc")
    assert description is not None
    assert "Locator context only" in description.text
    assert "not station topology" in description.text
    assert "flood extent" in description.text
    server = (root.parents[1] / "preview_server.py").read_text(encoding="utf-8")
    script = (root / "app.js").read_text(encoding="utf-8")
    assert '"/station-basemap.svg": static_root / "station-basemap.svg"' in server
    assert 'href:"/station-basemap.svg"' in script


def test_preview_dashboard_has_station_and_mobile_resilience_contract():
    root = Path(__file__).resolve().parents[1] / "mekong_mlops" / "web" / "preview"
    page = (root / "index.html").read_text(encoding="utf-8")
    script = (root / "app.js").read_text(encoding="utf-8")
    styles = (root / "app.css").read_text(encoding="utf-8")

    for marker in ("station-map", "station-search", "station-picker", "cross-section", "period-picker", "forecast-cards"):
        assert marker in page
    assert "Illustrative cross-section" in page
    assert page.index('class="bank-shape"') < page.index('id="water-body"') < page.index('class="bed-line"')
    assert "Date.parse(f.target_at_utc)>=now" in script
    assert "8000" in script
    assert "detailAbort.abort()" in script
    assert "if(ui.listBusy)return" in script
    assert "setInterval" in script and "30000" in script
    assert "if(Object.keys(m).length)put" in script
    assert "localStorage" not in script and "sessionStorage" not in script
    assert "@media(max-width:650px)" in styles
    for marker in (
        "LIVE 2D flood output: BLOCKED",
        "Official MRC map / bulletin",
        "Observed inundation extent",
        "Hydraulic modeled depth / extent",
        "Spatial ML depth",
        "Long Xuyen remains a data-acquisition priority only",
        "no 6-hour 2D forecast",
    ):
        assert marker in page
