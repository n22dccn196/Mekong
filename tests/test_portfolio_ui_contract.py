from pathlib import Path


def test_live_html_shell_references_only_same_origin_assets_and_server_markers():
    root = Path(__file__).resolve().parents[1]
    html = (root / "portfolio_ui" / "index.html").read_text(encoding="utf-8")
    assert "live-html-20261128a" in html
    assert "./assets/live-app.js" in html
    assert "./assets/app.css" in html
    assert "./config.js" not in html
    assert "./assets/app.js" not in html
    assert "<!-- MEKONG_SERVER_DETAIL -->" in html
    assert "<!-- MEKONG_BOOTSTRAP -->" in html
    assert 'id="station-map"' in html and 'id="station-grid"' in html
    assert 'id="station-detail"' in html and 'id="retry-button"' in html


def test_browser_uses_one_document_snapshot_and_no_dynamic_private_api_calls():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "live-app.js").read_text(encoding="utf-8")
    assert 'getElementById("mekong-bootstrap")' in app
    assert "fetch(" not in app
    assert "XMLHttpRequest" not in app
    assert "/v1/public/" not in app
    assert "MEKONG_API_BASE" not in app
    assert "location.reload()" in app
    assert "}, 15000)" in app
    assert "sessionStorage" in app  # in-session alert de-duplication and scroll restore only


def test_all_three_approved_display_blocks_are_ordered_and_lazy():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "live-app.js").read_text(encoding="utf-8")
    server = (root / "mekong_mlops" / "live_dashboard_server.py").read_text(encoding="utf-8")
    sequence = ['data-lazy-block="photo"', 'data-lazy-block="profile"', 'data-lazy-block="forecasts"']
    assert app.index(sequence[0]) < app.index(sequence[1]) < app.index(sequence[2])
    assert server.index(sequence[0]) < server.index(sequence[1]) < server.index(sequence[2])
    assert 'loading="lazy"' in app
    assert "IntersectionObserver" in app
    assert "No station-specific photo asset" in app
    assert "No verified MRC cross-section is mapped" in app
    assert "issue date/time" in app
    assert "No conversion applied" in app


def test_dashboard_keeps_nine_functions_and_existing_map_attribution():
    root = Path(__file__).resolve().parents[1]
    html = (root / "portfolio_ui" / "index.html").read_text(encoding="utf-8")
    app = (root / "portfolio_ui" / "assets" / "live-app.js").read_text(encoding="utf-8")
    for marker in (
        'id="station-map"', 'id="station-search"', 'id="country-filter"',
        'id="river-filter"', 'id="status-filter"', 'id="station-detail"',
        'id="compare-stations"', 'id="compare-export-csv"', 'id="compare-export-png"',
        'id="health-table"', 'id="threshold-status"',
        'id="alert-list"', 'id="alert-toast"',
    ):
        assert marker in html
    for marker in (
        'id="history-range"', 'id="export-csv"', 'id="export-png"',
        "function renderMrcForecast", "function renderResearchForecast",
        "function renderHistoryChart", "function renderComparison", "function renderHealth",
        "processThresholdAlerts", 'addAlert("loss"', 'addAlert("recovery"',
    ):
        assert marker in app
    assert "target_at_utc" in app and "generated_at_utc" in app
    asset = root / "portfolio_ui" / "assets" / "station-basemap.svg"
    assert asset.is_file()
    svg = asset.read_text(encoding="utf-8")
    assert "Natural Earth Admin-0 Countries, 1:110m Cultural Vectors, version 5.1.1" in svg
    assert "Public domain" in svg
    assert "naturalearthdata.com/about/terms-of-use/" in svg
    assert 'href: "./assets/station-basemap.svg"' in app


def test_exports_include_observations_and_project_forecasts_not_attested_display_sources():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "live-app.js").read_text(encoding="utf-8")
    export_block = app[app.index("function exportRowsForHistory"):app.index("function exportCsv")]
    assert "PROJECT_FORECAST" in export_block
    assert "MRC" not in export_block
    assert "displayAssets" not in export_block
    assert "cross_section" not in export_block
    assert "photo" not in export_block


def test_live_server_is_loopback_only_and_exposes_allowlisted_assets():
    root = Path(__file__).resolve().parents[1]
    server = (root / "mekong_mlops" / "live_dashboard_server.py").read_text(encoding="utf-8")
    assert "render_document" in server
    assert "build_public_station_list" in server
    assert "build_public_station_detail" in server
    assert "build_public_station_history" in server
    assert "build_public_dashboard_health" in server
    assert "build_public_dashboard_comparison" in server
    assert "ALLOWED_ASSETS" in server
    assert "application/json" in server
    assert "Access-Control-Allow-Origin" not in server
    assert '"/v1/public/stations"' not in server
    assert 'if host != DEFAULT_HOST' in server
