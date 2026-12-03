from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import threading
from http.server import ThreadingHTTPServer

import pytest

from mekong_mlops import mrc_official_forecast as mrc
from mekong_mlops.portfolio_demo import DEFAULT_ORIGIN, make_handler


def _bulletin(tan_chau_forecast: str = "1.55") -> str:
    return f'''<!doctype html><table id="exportTable">
      <tr><th>Location</th><th>Observed Rainfall (mm)</th><th>Zero gauge above M.S.L (m)</th><th>Min WL</th>
      <th colspan="2">Observed W. level againt zero gauge(m)</th><th colspan="7">Forecasted Water Levels (m)</th></tr>
      <tr><td>-</td><td>22/11/2026</td><td>-</td><td>-</td><td>22/11/2026</td><td>23/11/2026</td>
      <td>24/11/2026</td><td>25/11/2026</td><td>26/11/2026</td><td>27/11/2026</td><td>28/11/2026</td><td>29/11/2026</td><td>30/11/2026</td></tr>
      <tr><td>Tan Chau</td><td>0</td><td>0</td><td>-0.37</td><td>1.71</td><td>1.81</td>
      <td>1.88</td><td>1.91</td><td>1.90</td><td>1.84</td><td>1.74</td><td>1.63</td><td>{tan_chau_forecast}</td></tr>
      <tr><td>Chau Doc</td><td>nr</td><td>0</td><td>-0.60</td><td>1.76</td><td>1.89</td>
      <td>1.96</td><td>1.99</td><td>1.98</td><td>1.92</td><td>1.82</td><td>1.71</td><td>1.63</td></tr>
    </table>'''


def test_bulletin_parser_preserves_date_only_observations_forecast_and_station_mapping():
    result = mrc.parse_bulletin(
        _bulletin(), retrieved_at=datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc),
    )
    tan_chau = result["stations"]["019803"]
    assert result["issue_at_utc"] is None
    assert result["issue_date"] is None
    assert result["date_precision"] == "date_only"
    assert tan_chau["mrc_ffw_station_code"] == "TCH"
    assert tan_chau["mapping_status"] == "VERIFIED_OFFICIAL_CATALOG"
    assert tan_chau["observations"] == [
        {"valid_date": "2026-11-22", "water_level_m": 1.71},
        {"valid_date": "2026-11-23", "water_level_m": 1.81},
    ]
    assert tan_chau["forecast"][0] == {"valid_date": "2026-11-24", "water_level_m": 1.88}
    assert tan_chau["forecast"][-1] == {"valid_date": "2026-11-30", "water_level_m": 1.55}
    assert result["forecast_valid_from"] == "2026-11-24"
    assert result["forecast_valid_through"] == "2026-11-30"
    assert tan_chau["vertical_datum"] == "MRC FFW station zero gauge; no conversion applied"


def test_parser_rejects_missing_mapping_row_and_value_date_misalignment():
    with pytest.raises(ValueError, match="missing mapped station"):
        mrc.parse_bulletin(_bulletin().replace("<tr><td>Chau Doc</td>", "<tr><td>Unknown</td>"))
    broken = _bulletin().replace("<td>30/11/2026</td>", "<td>bad-date</td>", 1)
    with pytest.raises(ValueError, match="Unsupported MRC bulletin date"):
        mrc.parse_bulletin(broken)


def test_station_page_context_preserves_local_time_and_source_specific_zero_gauge():
    context = mrc.parse_station_page_context(
        "<p>Water level on 2026-11-23 at 07:00 AM = 1.81 m</p>"
        "<p>Zero gauge Tan Chau = 0.001 m above MSL</p>"
    )
    assert context["displayed_level_date"] == "2026-11-23"
    assert context["displayed_level_time_text"] == "07:00 AM"
    assert context["displayed_level_time_zone"] is None
    assert context["displayed_level_m"] == 1.81
    assert context["station_page_zero_gauge_above_msl_m"] == 0.001
    assert context["date_time_is_not_utc"] is True


def test_refresh_is_idempotent_and_retains_corrected_revisions(tmp_path: Path):
    now = datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc)
    refresh = lambda html: (lambda _url: html.encode("utf-8"))
    first = mrc.refresh_snapshot(tmp_path, now=now, force=True, fetcher=refresh(_bulletin()))
    second = mrc.refresh_snapshot(tmp_path, now=now, force=True, fetcher=refresh(_bulletin()))
    revised = mrc.refresh_snapshot(tmp_path, now=now, force=True, fetcher=refresh(_bulletin("1.56")))
    assert first["status"] == second["status"] == revised["status"] == "COMPLETE"
    assert first["revision_created"] is True
    assert second["revision_created"] is False
    assert revised["revision_created"] is True
    revisions = tmp_path / "artifacts/mrc/portfolio_demo/mrc_official_forecast/revisions"
    assert len(list(revisions.glob("*.json"))) == 2
    latest = json.loads((tmp_path / "artifacts/mrc/portfolio_demo/mrc_official_forecast/latest.json").read_text())
    assert latest["stations"]["019803"]["forecast"][-1]["water_level_m"] == 1.56


def test_schedule_matches_mrc_seasonal_update_frequency():
    previous = {"retrieved_at_utc": "2026-11-23T02:00:00Z"}
    monday = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)
    tuesday = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
    assert mrc._scheduled_update_due(monday, previous) is True
    assert mrc._scheduled_update_due(tuesday, previous) is True  # retry after seven days
    recent = {"retrieved_at_utc": "2026-11-28T07:00:00Z"}
    assert mrc._scheduled_update_due(tuesday, recent) is False


def test_public_endpoint_withholds_values_until_public_reuse_is_recorded(tmp_path: Path):
    snapshot = mrc.parse_bulletin(_bulletin(), retrieved_at=datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc))
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    result = mrc.build_public_station_forecast(
        tmp_path, "019803", now=datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc),
        snapshot_path=snapshot_path,
    )
    assert result["status"] == "RIGHTS_PENDING"
    assert result["public_values_withheld"] is True
    assert result["forecast"] == []
    assert result["observations"] == []


def test_public_endpoint_distinguishes_missing_mapping_and_expired_forecast(tmp_path: Path):
    unmapped = mrc.build_public_station_forecast(tmp_path, "039803")
    assert unmapped["status"] == "UNMAPPED"
    snapshot = mrc.parse_bulletin(_bulletin(), retrieved_at=datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc))
    snapshot["forecast_valid_through"] = "2026-11-27"
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    rights_path = tmp_path / "rights.json"
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED", "public_distribution": True,
        "license_reference": "MRC-approved-license-001", "approved_at_utc": "2026-11-27T00:00:00Z",
    }), encoding="utf-8")
    expired = mrc.build_public_station_forecast(
        tmp_path, "019803", now=datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc),
        snapshot_path=snapshot_path, rights_path=rights_path,
    )
    assert expired["status"] == "EXPIRED"
    assert expired["issue_at_utc"] is None
    assert expired["forecast"][-1]["valid_date"] == "2026-11-30"


def test_publication_accepts_scoped_user_attestation_without_fabricating_a_license(tmp_path: Path):
    snapshot = mrc.parse_bulletin(_bulletin(), retrieved_at=datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc))
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    rights_path = tmp_path / "rights.json"
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED", "public_distribution": True,
        "authorization_basis": "USER_ATTESTATION",
        "attestation_reference": "approved-hand-off.md",
        "approved_at_utc": "2026-11-28T14:13:17Z",
        "public_scope": "Rendered public dashboard HTML and same-origin display assets only",
    }), encoding="utf-8")
    result = mrc.build_public_station_forecast(
        tmp_path, "019803", now=datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc),
        snapshot_path=snapshot_path, rights_path=rights_path,
    )
    assert result["status"] == "CURRENT"
    assert result["rights_status"] == "USER_ATTESTED"
    assert result["authorization_basis"] == "USER_ATTESTATION"
    assert result["authorization_reference"] == "approved-hand-off.md"
    assert "license_reference" not in result
    assert result["forecast"][-1] == {"valid_date": "2026-11-30", "water_level_m": 1.55}


def test_public_mrc_route_is_cors_limited_and_maps_no_extra_paths(tmp_path: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tmp_path, {DEFAULT_ORIGIN}))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        request = Request(base + "/v1/public/stations/019803/mrc-forecast", headers={"Origin": DEFAULT_ORIGIN})
        with urlopen(request, timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["status"] == "RIGHTS_PENDING"
            assert payload["public_values_withheld"] is True
            assert response.headers.get("Access-Control-Allow-Origin") == DEFAULT_ORIGIN
        preflight = Request(
            base + "/v1/public/stations/019803/mrc-forecast", method="OPTIONS",
            headers={"Origin": DEFAULT_ORIGIN, "Access-Control-Request-Method": "GET"},
        )
        with urlopen(preflight, timeout=3) as response:
            assert response.status == 204
        mutation = Request(base + "/v1/public/stations/019803/mrc-forecast", method="POST")
        with pytest.raises(HTTPError) as error:
            urlopen(mutation, timeout=3)
        assert error.value.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
