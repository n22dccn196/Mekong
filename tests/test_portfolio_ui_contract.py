from pathlib import Path


def test_public_ui_uses_split_read_only_routes_and_versioned_assets():
    root = Path(__file__).resolve().parents[1]
    html = (root / "portfolio_ui" / "index.html").read_text(encoding="utf-8")
    app = (root / "portfolio_ui" / "assets" / "app.js").read_text(encoding="utf-8")
    assert "app.js?v=station-detail-20261123e" in html
    assert "app.css?v=station-detail-20261123e" in html
    assert 'id="station-grid"' in html and 'id="station-detail"' in html
    assert 'id="retry-button"' in html
    assert '"/v1/public/stations"' in app
    assert '"/v1/public/stations/"' in app
    assert "/v1/public/overview" not in app


def test_public_ui_bounds_requests_and_keeps_only_tab_memory_on_failure():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "app.js").read_text(encoding="utf-8")
    assert "setTimeout(function(){timedOut=true;ctl.abort()},8000)" in app
    assert "await response.text()" in app
    assert "if(listInFlight)return listInFlight" in app
    assert "detailController.abort()" in app
    assert 'error.name==="TimeoutError"' in app
    assert "renderDetail(lastGoodDetail,true" in app
    assert "Forecast hidden while the connection is unavailable." in app
    assert "localStorage" not in app and "sessionStorage" not in app and "indexedDB" not in app
    assert "Retry" in app



def test_forecast_generation_time_is_visible_only_from_detail_payload():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "app.js").read_text(encoding="utf-8")
    assert "forecast_generated_at_utc?time(s.forecast_generated_at_utc)" in app
    assert "GENERATED " in app



def test_local_network_access_requires_a_user_gesture_then_starts_auto_refresh():
    root = Path(__file__).resolve().parents[1]
    app = (root / "portfolio_ui" / "assets" / "app.js").read_text(encoding="utf-8")
    assert 'navigator.permissions.query({name:"local-network"})' in app
    assert 'if(!navigator.permissions||!navigator.permissions.query){localPermissionState="unsupported";showLocalPermissionGate("prompt"' in app
    assert 'catch(_){localPermissionState="unsupported";showLocalPermissionGate("prompt"' in app
    assert 'initLocalNetworkAccess();' in app
    assert 'connectFromGesture()' in app
    assert 'window.setInterval(refreshStations,30000)' in app
    assert "Access-Control-Allow-Private-Network" not in app
