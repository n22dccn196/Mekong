import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from mekong_mlops.api import create_app
from mekong_mlops.mrc_ingest import BulletinStore, STATIONS, coverage_manifest, parse_bulletin_html


def _bulletin():
    report_date = datetime.now(timezone.utc).date()
    forecast_date = report_date + timedelta(days=1)
    return f"""
    <table>
      <tr><th>Location</th><th>Rain</th><th>Zero gauge</th><th>Min WL</th>
          <th>Observed W. level against zero gauge(m)</th><th>Forecasted Water Levels (m)</th></tr>
      <tr><td>-</td><td>{report_date:%d/%m/%Y}</td><td>-</td><td>-</td>
          <td>{report_date:%d/%m/%Y}</td><td>{forecast_date:%d/%m/%Y}</td></tr>
      <tr><td>Chiang Saen</td><td>0</td><td>357</td><td>0</td><td>3.2</td><td>3.4</td></tr>
    </table>
    """


def _get(app, path):
    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get(path)
    return asyncio.run(request())


def test_mrc_read_api_exposes_scope_and_keeps_bulletin_vs_model_separate(tmp_path):
    db = tmp_path / "mrc.sqlite3"
    store = BulletinStore(db)
    retrieved_at = datetime.now(timezone.utc)
    report_date = retrieved_at.date().isoformat()
    snapshot = parse_bulletin_html(
        _bulletin(),
        retrieved_at_utc=retrieved_at,
    )
    store.store_snapshot(snapshot)
    coverage_path = tmp_path / "coverage.json"
    coverage_path.write_text(__import__("json").dumps(
        coverage_manifest(snapshot, telemetry_auth_status="HTTP_401_NO_AUTHORIZATION")
    ))
    app = create_app(
        model_path=tmp_path / "missing-fixture-model.joblib",
        mrc_db_path=db,
        mrc_coverage_path=coverage_path,
    )
    monitor = _get(app, "/api/mrc/monitor")
    assert monitor.status_code == 200
    body = monitor.json()
    assert body["station_count"] == len(STATIONS)
    assert body["source"]["latest_report_date"] == report_date
    assert body["source"]["measurement_time_semantics"].startswith("date-only")
    csa = next(row for row in body["stations"] if row["station_id"] == "CSA")
    assert csa["observation"]["water_level_m"] == 3.2
    assert body["local_model_forecasts"] == "BLOCKED"

    layers = _get(app, "/api/alerts/layers").json()["layers"]
    by_id = {layer["id"]: layer for layer in layers}
    assert by_id["mrc_official_bulletin"]["is_live_telemetry"] is False
    assert by_id["project_riverine"]["status"] == "LIVE_BLOCKED"
    assert by_id["official_ffg"]["status"] == "ACCESS_BLOCKED"

    detail = _get(app, "/api/mrc/monitor/CSA")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert len(detail_body["published_bulletin_forecasts"]) == 1
    assert "not forecasts generated or validated" in detail_body["forecast_note"]
    assert detail_body["prediction_bands"] == {"80": "NOT_CALIBRATED", "95": "NOT_CALIBRATED"}
    assert _get(app, "/api/mrc/monitor/UNKNOWN").status_code == 404
