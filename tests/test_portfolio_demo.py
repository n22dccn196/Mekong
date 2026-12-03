from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
import pytest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mekong_mlops.portfolio_demo import DEFAULT_ORIGIN, make_handler


def test_read_only_handler_serves_health_and_blocks_other_origins(tmp_path: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tmp_path, {DEFAULT_ORIGIN}))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urlopen(base + "/healthz", timeout=3) as response:
            assert json.loads(response.read()) == {"status": "UP", "source_type": "mrc_telemetry"}
            assert response.headers.get("Access-Control-Allow-Origin") is None
        preflight = Request(base + "/v1/public/overview", method="OPTIONS", headers={"Origin": "https://example.invalid"})
        try:
            urlopen(preflight, timeout=3)
            raise AssertionError("non-allowlisted origin unexpectedly passed preflight")
        except HTTPError as error:
            assert error.code == 403
        mutation = Request(base + "/v1/public/overview", method="POST")
        try:
            urlopen(mutation, timeout=3)
            raise AssertionError("mutation method unexpectedly succeeded")
        except HTTPError as error:
            assert error.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_report_candidate_gates_require_real_data_and_station_pass():
    from mekong_mlops.portfolio_demo import _report_horizons

    report = {
        "source_type": "real", "rights_status": "AUTHORIZED",
        "data_manifest": {"stations": ["019803"]},
        "horizons": [{
            "horizon_id": "15m_step1",
            "result": {
                "status": "SCORED", "promotion_candidate": True,
                "point_forecast_criteria_passed": True,
                "point_criteria_by_station": [{"station_id": "019803", "passed": True}],
                "horizon_steps": 1,
            },
            "artifact": {"file": "15m_step1.joblib", "sha256": "abc"},
        }],
    }
    assert 1 in _report_horizons(report)
    report["source_type"] = "fixture"
    with pytest.raises(ValueError, match="Only authorized real MRC"):
        _report_horizons(report)
    report["source_type"] = "real"
    report["horizons"][0]["result"]["point_criteria_by_station"][0]["passed"] = False
    assert _report_horizons(report) == {}


def test_live_measurement_keeps_forecast_blocked_on_cadence_gap(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    now = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    rights_path = tmp_path / "rights.json"
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED",
        "cadence_minutes": 15,
        "unit": "m",
        "station_ids": ["019803", "039801"],
        "station_timezones": {"019803": "Asia/Ho_Chi_Minh", "039801": "Asia/Ho_Chi_Minh"},
    }), encoding="utf-8")
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps({
        "rights_manifest_sha256": demo._sha256(rights_path),
        "data_manifest": {"stations": ["019803", "039801"], "data_version": "sha256:test"},
        "protocol_lock": {"protocol_version": "mrc-water-level-v1", "protocol_sha256": "locked"},
    }), encoding="utf-8")

    def station_records(_db_path, station_id):
        return ([{
            "timestamp": now,
            "water_level": 1.25,
            "received_at_utc": "2026-11-22T10:00:05Z",
            "source_url": "https://api.mrcmekong.org/telemetry",
        }], {
            "status": "OK",
            "latest_pull": {"status": "OK", "http_status": 200},
            "quality_flags_available": False,
        })

    def make_forecast(_root, station_id, *_args):
        if station_id == "019803":
            raise ValueError("forecast history contains a cadence gap")
        return [{"horizon_minutes": 15, "model_version": "real-ridge-test"}]

    monkeypatch.setattr(demo, "_report_horizons", lambda _report: {1: {}})
    monkeypatch.setattr(demo, "_read_station_records", station_records)
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified": True, "reason": None})
    monkeypatch.setattr(demo, "_make_station_forecasts", make_forecast)

    result = demo.refresh_forecast_snapshot(
        tmp_path, now=now, db_path=tmp_path / "unused.sqlite3",
        rights_path=rights_path, report_path=report_path,
        snapshot_path=tmp_path / "live" / "forecast_snapshot.json",
    )

    assert result["stations"]["019803"]["status"] == "LIVE_VERIFIED"
    assert result["stations"]["019803"]["forecast_count"] == 0
    saved = json.loads((tmp_path / "live" / "forecast_snapshot.json").read_text(encoding="utf-8"))
    assert saved["stations"]["019803"]["forecast_status"] == "BLOCKED_INPUT"
    assert saved["stations"]["019803"]["forecast_reason"] == "forecast history contains a cadence gap"
    assert saved["stations"]["039801"]["forecast_status"] == "READY"
    assert saved["stations"]["039801"]["forecasts"][0]["model_version"] == "real-ridge-test"


def test_cadence_gap_exposes_expected_next_refresh_without_old_forecast(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    now = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    rights_path = tmp_path / "artifacts/mrc/portfolio_demo/rights_manifest.json"
    rights_path.parent.mkdir(parents=True)
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED", "cadence_minutes": 15, "unit": "m",
        "station_ids": ["039801"],
    }), encoding="utf-8")
    report_path = tmp_path / "artifacts/mrc/portfolio_demo/models/research_report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({
        "rights_manifest_sha256": demo._sha256(rights_path),
        "data_manifest": {"stations": ["039801"], "data_version": "sha256:test"},
        "protocol_lock": {"protocol_version": "mrc-water-level-v1", "protocol_sha256": "locked"},
    }), encoding="utf-8")
    old_snapshot_at = "2026-11-22T09:45:00Z"
    generated_at = "2026-11-22T09:46:00Z"
    snapshot_path = tmp_path / "artifacts/mrc/portfolio_demo/live/forecast_snapshot.json"
    snapshot_path.parent.mkdir(parents=True)
    snapshot_path.write_text(json.dumps({"stations": {"039801": {
        "observed_at_utc": old_snapshot_at,
        "forecast_generated_at_utc": generated_at,
        "forecast_status": "READY",
        "forecasts": [{"horizon_minutes": 60, "predicted_water_level_m": 1.2}],
    }}}), encoding="utf-8")

    monkeypatch.setattr(demo, "_report_horizons", lambda _report: {4: {}})
    monkeypatch.setattr(demo, "eligible_station_ids", lambda _report: {"039801"})
    monkeypatch.setattr(demo, "_read_station_records", lambda *_args, **_kwargs: ([{
        "timestamp": now, "water_level": 1.4,
        "received_at_utc": "2026-11-22T10:00:05Z",
        "source_url": "https://api.mrcmekong.org/telemetry",
    }], {"status": "OK", "latest_pull": {"status": "OK", "http_status": 200,
                                              "retrieved_at_utc": "2026-11-22T10:00:05Z"},
        "quality_flags_available": False}))
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified": True})

    result = demo.build_public_station_detail(tmp_path, "039801", now=now)
    station = result["station"]
    assert station["forecast_status"] == "WAITING_FOR_FORECAST_REFRESH"
    assert station["forecast"] == []
    assert station["forecast_refresh_expected_at_utc"] == "2026-11-22T10:01:00Z"


def test_public_history_supports_custom_range_and_marks_archive_coverage(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    rights_path = tmp_path / "rights.json"
    rights_path.write_text(json.dumps({"status": "AUTHORIZED", "unit": "m", "station_ids": ["039801"]}), encoding="utf-8")
    rows = [
        {"timestamp": datetime(2026, 11, 26, 0, tzinfo=timezone.utc), "water_level": 1.1,
         "received_at_utc": "2026-11-26T00:00:05Z", "source_url": "MRC"},
        {"timestamp": datetime(2026, 11, 26, 0, 15, tzinfo=timezone.utc), "water_level": 1.2,
         "received_at_utc": "2026-11-26T00:15:05Z", "source_url": "MRC"},
        {"timestamp": datetime(2026, 11, 28, 11, 45, tzinfo=timezone.utc), "water_level": 1.3,
         "received_at_utc": "2026-11-28T11:45:05Z", "source_url": "MRC"},
    ]
    monkeypatch.setattr(demo, "_read_station_records", lambda *_args, **_kwargs: (rows, {"status": "OK"}))

    result = demo.build_public_station_history(
        tmp_path, "039801", period="custom", start_date="2026-11-26", end_date="2026-11-28",
        rights_path=rights_path, now=now,
    )
    assert result["status"] == "PARTIAL_COVERAGE"
    assert result["requested_end_utc"] == "2026-11-28T12:00:00Z"
    assert result["point_count"] == 3
    assert result["gap_count"] == 1
    assert result["points"][1]["segment"] == 0
    assert result["points"][2]["segment"] == 1
    assert "archive" in result["reason"].lower() or "coverage" in result["reason"].lower()


def test_public_history_rejects_future_and_over_limit_custom_ranges(tmp_path: Path):
    import mekong_mlops.portfolio_demo as demo

    now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
    rights_path = tmp_path / "rights.json"
    rights_path.write_text(json.dumps({"status": "AUTHORIZED", "station_ids": ["039801"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be in the future"):
        demo.build_public_station_history(
            tmp_path, "039801", period="custom", start_date="2026-11-29",
            end_date="2026-11-29", rights_path=rights_path, now=now,
        )
    with pytest.raises(ValueError, match="limited to 180 days"):
        demo.build_public_station_history(
            tmp_path, "039801", period="custom", start_date="2026-01-01",
            end_date="2026-07-01", rights_path=rights_path, now=now,
        )


def test_public_health_reports_source_history_forecast_and_threshold_reason(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    monkeypatch.setattr(demo, "build_public_station_list", lambda *_args, **_kwargs: {
        "server_time_utc": "2026-11-28T12:00:00Z", "cadence_minutes": 15,
        "stations": [{
            "station_id": "039801", "name": "Chau Doc", "river": "Bassac", "country": "Viet Nam",
            "status": "LIVE_VERIFIED", "observation_reason": None,
            "latest_measurement": {"water_level_m": 1.2, "measured_at_utc": "2026-11-28T11:45:00Z"},
            "forecast_status": "READY", "forecast_reason": None,
            "source_poll_status": "OK", "source_poll_at_utc": "2026-11-28T11:45:05Z",
            "source_poll_http_status": 200,
        }],
    })
    health = demo.build_public_dashboard_health(tmp_path, now=datetime(2026, 11, 28, 12, tzinfo=timezone.utc))
    station = health["stations"][0]
    assert station["components"]["source"]["status"] == "OK"
    assert station["components"]["history"]["status"] == "AVAILABLE"
    assert station["components"]["forecast"]["status"] == "READY"
    assert station["components"]["thresholds"]["status"] == "BLOCKED_EFFECTIVE_DATE_UNKNOWN"
    assert "effective date" in station["components"]["thresholds"]["reason"].lower()


def test_dashboard_history_compare_health_and_reference_routes_are_read_only(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    monkeypatch.setattr(demo, "build_public_station_history", lambda _root, station_id, **_kwargs: {
        "station_id": station_id, "period": "24h", "status": "AVAILABLE", "points": [],
    })
    monkeypatch.setattr(demo, "build_public_dashboard_comparison", lambda _root, station_ids, **_kwargs: {
        "source_type": "mrc_telemetry", "stations": [{"station_id": value} for value in station_ids],
    })
    monkeypatch.setattr(demo, "build_public_dashboard_health", lambda *_args, **_kwargs: {
        "source_type": "mrc_telemetry", "stations": [],
    })

    server = ThreadingHTTPServer(("127.0.0.1", 0), demo.make_handler(tmp_path, {DEFAULT_ORIGIN}))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urlopen(base + "/v1/public/stations/039801/history?period=24h", timeout=3) as response:
            assert json.loads(response.read())["station_id"] == "039801"
        with urlopen(base + "/v1/public/compare?stations=039801,019803&period=24h", timeout=3) as response:
            assert len(json.loads(response.read())["stations"]) == 2
        with urlopen(base + "/v1/public/health", timeout=3) as response:
            assert json.loads(response.read())["stations"] == []
        with urlopen(base + "/v1/public/dashboard/references", timeout=3) as response:
            assert json.loads(response.read())["thresholds"]["status"] == "BLOCKED_EFFECTIVE_DATE_UNKNOWN"
        preflight = Request(base + "/v1/public/stations/039801/history", method="OPTIONS", headers={"Origin": DEFAULT_ORIGIN})
        with urlopen(preflight, timeout=3) as response:
            assert response.status == 204
        mutation = Request(base + "/v1/public/health", method="POST")
        try:
            urlopen(mutation, timeout=3)
            raise AssertionError("dashboard POST unexpectedly succeeded")
        except HTTPError as error:
            assert error.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_public_overview_hides_forecast_when_measurement_is_stale(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    repo = tmp_path
    rights_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    rights_path.parent.mkdir(parents=True)
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED",
        "cadence_minutes": 15,
        "unit": "m",
        "station_ids": ["039801"],
        "station_timezones": {"039801": "Asia/Ho_Chi_Minh"},
    }), encoding="utf-8")
    report_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "models" / "research_report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({
        "source_type": "real",
        "rights_status": "AUTHORIZED",
        "rights_manifest_sha256": demo._sha256(rights_path),
        "data_manifest": {"stations": ["039801"], "data_version": "sha256:test"},
        "protocol_lock": {"protocol_version": "mrc-water-level-v1", "protocol_sha256": "locked"},
        "horizons": [],
    }), encoding="utf-8")
    observed = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    snapshot_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "live" / "forecast_snapshot.json"
    snapshot_path.parent.mkdir(parents=True)
    snapshot_path.write_text(json.dumps({
        "stations": {"039801": {
            "live_verified_at_utc": "2026-11-22T10:00:00Z",
            "observed_at_utc": "2026-11-22T10:00:00Z",
            "forecast_status": "READY",
            "forecast_generated_at_utc": "2026-11-22T10:01:00Z",
            "forecasts": [{"model_version": "previous-real-model"}],
        }},
    }), encoding="utf-8")
    monkeypatch.setattr(demo, "_read_station_records", lambda *_args: ([
        {"timestamp": observed, "water_level": 1.0, "received_at_utc": "2026-11-22T10:00:05Z", "source_url": "https://api.mrcmekong.org/telemetry"}
    ], {"status": "OK", "latest_pull": {"status": "OK", "http_status": 200}, "quality_flags_available": False}))
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified": False, "reason": "no new observation"})

    payload = demo.build_public_overview(repo, now=datetime(2026, 11, 22, 10, 31, tzinfo=timezone.utc))

    station = payload["stations"][0]
    assert station["status"] == "STALE"
    assert station["forecast_status"] == "STALE"
    assert station["forecast"] == []
    assert station["forecast_generated_at_utc"] is None
    assert payload["status"] == "STALE_OR_BLOCKED"


def test_authorized_observation_is_kept_when_station_has_no_verified_model(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    repo = tmp_path
    now = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    rights_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "rights_manifest.json"
    rights_path.parent.mkdir(parents=True)
    rights_path.write_text(json.dumps({
        "status": "AUTHORIZED",
        "cadence_minutes": 15,
        "unit": "m",
        "station_ids": ["039801"],
        "station_timezones": {"039801": "Asia/Ho_Chi_Minh"},
    }), encoding="utf-8")
    report_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "models" / "research_report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({
        "source_type": "real",
        "rights_status": "AUTHORIZED",
        "rights_manifest_sha256": demo._sha256(rights_path),
        "data_manifest": {"stations": [], "data_version": "sha256:test"},
        "protocol_lock": {"protocol_version": "mrc-water-level-v1", "protocol_sha256": "locked"},
        "horizons": [],
    }), encoding="utf-8")

    monkeypatch.setattr(demo, "_read_station_records", lambda *_args: ([{
        "timestamp": now,
        "water_level": 1.0,
        "received_at_utc": "2026-11-22T10:00:05Z",
        "source_url": "https://api.mrcmekong.org/telemetry",
    }], {"status": "OK", "latest_pull": {"status": "OK", "http_status": 200}, "quality_flags_available": False}))
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified": True, "reason": None})
    monkeypatch.setattr(demo, "_make_station_forecasts", lambda *_args: pytest.fail("forecast was attempted without a benchmark"))

    result = demo.refresh_forecast_snapshot(repo, now=now)
    assert result["stations"]["039801"]["status"] == "LIVE_VERIFIED"
    assert result["stations"]["039801"]["forecast_count"] == 0
    snapshot_path = repo / "artifacts" / "mrc" / "portfolio_demo" / "live" / "forecast_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["stations"]["039801"]["forecast_status"] == "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK"

    overview = demo.build_public_overview(repo, now=now)
    station = overview["stations"][0]
    assert station["station_id"] == "039801"
    assert station["status"] == "LIVE_VERIFIED"
    assert station["latest_measurement"]["measured_at_utc"] == "2026-11-22T10:00:00Z"
    assert station["forecast"] == []
    assert station["forecast_status"] == "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK"


def test_atomic_snapshot_readers_see_only_complete_json(tmp_path: Path):
    import time
    from mekong_mlops.portfolio_demo import _atomic_write_json, _load_json

    path = tmp_path / "live" / "forecast_snapshot.json"
    size = 65536
    _atomic_write_json(path, {"generation": 0, "payload": "a" * size})
    started = threading.Event()
    finished = threading.Event()
    failures = []

    def read_repeatedly():
        started.set()
        while not finished.is_set():
            try:
                item = _load_json(path)
                marker = chr(ord("a") + int(item["generation"]) % 26)
                if item["payload"] != marker * size:
                    failures.append("partial or mixed snapshot")
                    return
            except Exception as exc:
                failures.append(type(exc).__name__)
                return
            time.sleep(0.0005)

    reader = threading.Thread(target=read_repeatedly)
    reader.start()
    assert started.wait(timeout=2)
    for generation in range(1, 41):
        marker = chr(ord("a") + generation % 26)
        _atomic_write_json(path, {"generation": generation, "payload": marker * size})
    finished.set()
    reader.join(timeout=3)

    assert not reader.is_alive()
    assert failures == []



def test_private_preview_filters_to_approved_display_scope(tmp_path: Path):
    import json
    from mekong_mlops.preview_server import build_preview_overview

    manifest = tmp_path / "artifacts" / "mrc" / "portfolio_demo" / "display_scope_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"status": "AUTHORIZED", "station_ids": ["039812", "039801"]}), encoding="utf-8")
    payload = {
        "source_type": "mrc_telemetry", "status": "LIVE",
        "server_time_utc": "2026-11-22T10:00:00Z", "cadence_minutes": 15,
        "freshness_limit_minutes": 30, "benchmark": {"private": "not exposed"},
        "stations": [
            {"station_id": "039812", "name": "Dai Ngai", "station_role": "vietnam_target",
             "status": "LIVE_BLOCKED", "latest_measurement": None, "forecast": [],
             "observation_reason": "Latest MRC response was HTTP 200 but contained no measurements.",
             "observation_metadata": {"gaps": ["Vertical datum unavailable."]}},
            {"station_id": "039801", "name": "Chau Doc", "station_role": "vietnam_target",
             "status": "LIVE_VERIFIED", "latest_measurement": {"water_level_m": 1.0},
             "live_update_proof": {"private": True},
             "forecast_available": True, "forecast_horizons_minutes": [15, 60, 360],
             "forecast": [{"horizon_steps": 1, "horizon_minutes": 15, "target_at_utc": "2026-11-22T10:15:00Z",
                           "predicted_water_level_m": 1.1, "model_type": "ridge", "model_version": "v1",
                           "benchmark_status": "POINT_FORECAST_VERIFIED"},
                          {"horizon_minutes": 60, "benchmark_status": "NOT_VERIFIED", "predicted_water_level_m": 1.2}]},
            {"station_id": "009999", "status": "LIVE_VERIFIED", "latest_measurement": {"water_level_m": 99.0}},
        ],
    }
    result = build_preview_overview(tmp_path, overview_builder=lambda *_args, **_kwargs: payload)
    by_id = {row["station_id"]: row for row in result["stations"]}
    assert set(by_id) == {"039801", "039812"}
    assert by_id["039812"]["latest_measurement"] is None
    assert by_id["039812"]["observation_reason"].startswith("Latest MRC response")
    assert by_id["039801"]["forecast_available"] is True
    assert by_id["039801"]["forecast_horizons_minutes"] == [15, 60, 360]
    assert "forecast" not in by_id["039801"]
    assert "benchmark" not in result
    assert "live_update_proof" not in by_id["039801"]


def test_display_scope_includes_dai_ngai_but_forecasts_remain_benchmark_gated(tmp_path: Path, monkeypatch):
    import csv
    import mekong_mlops.portfolio_demo as demo

    repo = tmp_path
    base = repo / "artifacts" / "mrc" / "portfolio_demo"
    base.mkdir(parents=True)
    display = base / "display_scope_manifest.json"
    display.write_text(json.dumps({
        "status": "AUTHORIZED", "cadence_minutes": 15, "unit": "m",
        "station_ids": ["039812", "039801", "440201"],
        "station_timezones": {"039801": "Asia/Ho_Chi_Minh"},
    }), encoding="utf-8")
    benchmark = base / "benchmark_rights_manifest.json"
    benchmark.write_text(json.dumps({"status": "AUTHORIZED", "station_ids": ["039801"]}), encoding="utf-8")
    now = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    report = {
        "source_type": "real", "rights_status": "AUTHORIZED",
        "rights_manifest_sha256": demo._sha256(benchmark),
        "data_manifest": {"stations": ["039801"], "data_version": "sha256:test"},
        "protocol_lock": {"protocol_version": "mrc-water-level-v1", "protocol_sha256": "locked"},
        "horizons": [{
            "horizon_id": "15m_step1",
            "result": {
                "status": "SCORED", "promotion_candidate": True, "horizon_steps": 1,
                "point_forecast_criteria_passed": True,
                "point_criteria_by_station": [{"station_id": "039801", "passed": True}],
            },
            "artifact": {"file": "model.joblib", "sha256": "unused", "model_version": "verified-model"},
        }],
    }
    report_path = base / "models" / "research_report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps(report), encoding="utf-8")
    snapshot_path = base / "live" / "forecast_snapshot.json"
    snapshot_path.parent.mkdir(parents=True)
    snapshot = {"stations": {"039801": {
        "live_verified_at_utc": demo._utc_text(now), "observed_at_utc": demo._utc_text(now),
        "forecast_status": "READY", "forecast_generated_at_utc": "2026-11-22T10:01:00Z",
        "forecasts": [{
            "horizon_steps": 1, "horizon_minutes": 15, "target_at_utc": "2026-11-22T10:15:00Z",
            "predicted_water_level_m": 1.25, "model_type": "ridge", "model_version": "verified-model",
            "data_version": "sha256:test", "benchmark_status": "POINT_FORECAST_VERIFIED",
        }],
    }}}
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    scope_path = repo / "reports" / "CURRENT_STATION_SCOPE_AND_RIGHTS_2026-11-22.csv"
    scope_path.parent.mkdir(parents=True)
    fields = ["station_id", "role", "name", "country", "river", "latitude", "longitude",
              "datum_reference", "unit_metadata", "datum_metadata", "timezone_metadata",
              "quality_flags", "observed_unit_reference"]
    with scope_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows([
            {"station_id":"039801","role":"vietnam_target","name":"Chau Doc","country":"Viet Nam","river":"Bassac","latitude":"10.70528","longitude":"105.13351","datum_reference":"MRC PMFM: zero gauge 0 m MSL; Viet Nam datum Hondau","unit_metadata":"False","datum_metadata":"False","timezone_metadata":"False","quality_flags":"False","observed_unit_reference":"MRC chart shows m"},
            {"station_id":"039812","role":"vietnam_target","name":"Dai Ngai","country":"Viet Nam","river":"Bassac","latitude":"9.734","longitude":"106.074","datum_reference":"Not in telemetry payload or catalog export.","unit_metadata":"False","datum_metadata":"False","timezone_metadata":"False","quality_flags":"False","observed_unit_reference":"MRC chart shows m"},
            {"station_id":"440201","role":"vietnam_target","name":"Kontum","country":"Viet Nam","river":"Dak Bla","latitude":"14.34708","longitude":"108.03423","datum_reference":"Not in telemetry payload or catalog export.","unit_metadata":"False","datum_metadata":"False","timezone_metadata":"False","quality_flags":"False","observed_unit_reference":"MRC chart shows m"},
        ])
    def read_records(_db, station_id):
        if station_id == "440201":
            return [], {"status":"METADATA_INCOMPLETE","latest_pull":{"status":"OK","http_status":200},"quality_flags_available":False}
        value = 1.0 if station_id == "039801" else 1.4
        return ([{"timestamp":now,"water_level":value,"received_at_utc":"2026-11-22T10:00:05Z",
                  "source_url":"https://api.mrcmekong.org/telemetry"}],
                {"status":"OK","latest_pull":{"status":"OK","http_status":200},"quality_flags_available":False})
    monkeypatch.setattr(demo, "_read_station_records", read_records)
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified":True,"reason":None})

    overview = demo.build_public_overview(repo, now=now, rights_path=display, benchmark_rights_path=benchmark)
    by_id = {row["station_id"]:row for row in overview["stations"]}
    assert set(by_id) == {"039801","039812","440201"}
    assert by_id["039812"]["name"] == "Dai Ngai"
    assert by_id["039812"]["latest_measurement"]["water_level_m"] == 1.4
    assert by_id["039812"]["forecast"] == []
    assert by_id["039812"]["forecast_status"] == "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK"
    assert any("Vertical datum" in gap for gap in by_id["039812"]["observation_metadata"]["gaps"])
    assert by_id["039801"]["forecast_status"] == "READY"
    assert len(by_id["039801"]["forecast"]) == 1
    assert by_id["440201"]["latest_measurement"] is None
    assert "HTTP 200" in by_id["440201"]["observation_reason"]

    snapshot["stations"]["039801"]["forecasts"] = []
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    blocked = demo.build_public_overview(repo, now=now, rights_path=display, benchmark_rights_path=benchmark)
    station = next(row for row in blocked["stations"] if row["station_id"] == "039801")
    assert station["forecast_status"] == "BLOCKED_EMPTY_FORECAST"
    assert station["forecast"] == []
    assert station["forecast_generated_at_utc"] is None


def test_station_scope_metadata_loads_full_mrc_catalog_for_public_listing(tmp_path: Path):
    import mekong_mlops.portfolio_demo as demo

    catalog_path = tmp_path / "artifacts" / "mrc" / "telemetry" / "recent" / "runs" / "20261123T000000Z" / "station_catalog.csv"
    catalog_path.parent.mkdir(parents=True)
    catalog_path.write_text(
        "stationId,name,river,country,latitude,longitude,stationType,wlSensor,wlSensorType,parsingEnabled,showOnWebsite,lastStatus\n"
        "010402,Xieng Kok,Mekong,Lao PDR,20.90056,100.6364,HYCOS,True,RADAR,True,True,NODATA\n",
        encoding="utf-8",
    )

    metadata = demo._station_scope_metadata(tmp_path)

    assert metadata["010402"]["name"] == "Xieng Kok"
    assert metadata["010402"]["country"] == "Lao PDR"
    assert metadata["010402"]["station_role"] == "catalog_station"
    assert metadata["010402"]["latitude"] == 20.90056
    assert metadata["010402"]["catalog_show_on_website"] is True


def test_public_station_list_reads_latest_only_and_omits_detail_payloads(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    repo = tmp_path
    rights = repo / "rights.json"
    rights.write_text(json.dumps({
        "status": "AUTHORIZED", "cadence_minutes": 15, "unit": "m",
        "station_ids": ["039812"], "station_timezones": {"039812": "Asia/Ho_Chi_Minh"},
    }), encoding="utf-8")
    now = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    metadata = {
        "name": "Dai Ngai", "river": "Bassac", "country": "Viet Nam",
        "latitude": 9.734, "longitude": 106.074, "station_role": "vietnam_target",
        "vertical_datum": "MRC source reference", "metadata_source": "MRC catalog",
        "unit_reference": "MRC water level", "unit_metadata_available": True,
        "datum_metadata_available": True, "timezone_metadata_available": True,
    }
    monkeypatch.setattr(demo, "_station_scope_metadata", lambda _repo: {"039812": metadata})
    limits = []

    def read_records(_db, station_id, limit=demo.HISTORY_LIMIT):
        assert station_id == "039812"
        limits.append(limit)
        return ([{
            "timestamp": now, "water_level": 1.4,
            "received_at_utc": "2026-11-22T10:00:05Z", "source_url": "MRC recent telemetry",
        }], {
            "status": "OK",
            "latest_pull": {"status": "OK", "http_status": 200},
            "quality_flags_available": False,
        })

    monkeypatch.setattr(demo, "_read_station_records", read_records)
    monkeypatch.setattr(demo, "recent_update_proof", lambda *_args, **_kwargs: {"verified": True, "reason": None})

    result = demo.build_public_station_list(repo, now=now, rights_path=rights)
    station = result["stations"][0]

    assert result["view"] == "station_list"
    assert limits == [1]
    assert station["station_id"] == "039812"
    assert station["status"] == "LIVE_VERIFIED"
    assert station["latest_measurement"]["water_level_m"] == 1.4
    assert station["forecast_status"] == "NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK"
    assert station["forecast_available"] is False
    assert station["forecast_horizons_minutes"] == []
    assert "history_24h" not in station
    assert "forecast" not in station
    assert "live_update_proof" not in station


def test_public_station_detail_checks_exact_display_rights_and_preserves_id(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    rights = tmp_path / "rights.json"
    rights.write_text(json.dumps({"status": "AUTHORIZED", "station_ids": ["039812"]}), encoding="utf-8")
    monkeypatch.setattr(demo, "build_public_overview", lambda _repo, **kwargs: {
        "service": "Mekong MRC Portfolio Demo", "source_type": "mrc_telemetry",
        "status": "LIVE", "server_time_utc": "2026-11-22T10:00:00Z",
        "cadence_minutes": 15, "freshness_limit_minutes": 30,
        "stations": [{"station_id": kwargs["station_id"], "history_24h": [], "forecast": []}],
        "benchmark": {}, "policy": {},
    })

    result = demo.build_public_station_detail(tmp_path, "039812", rights_path=rights)
    assert result["view"] == "station_detail"
    assert result["station"]["station_id"] == "039812"
    assert demo.build_public_station_detail(tmp_path, "039801", rights_path=rights) is None


def test_public_station_routes_keep_overview_compatible_and_allow_only_read_routes(tmp_path: Path, monkeypatch):
    import mekong_mlops.portfolio_demo as demo

    monkeypatch.setattr(demo, "build_public_station_list", lambda _repo: {
        "view": "station_list", "stations": [{"station_id": "039812", "status": "LIVE_VERIFIED"}],
    })
    monkeypatch.setattr(demo, "build_public_station_detail", lambda _repo, station_id: (
        {"view": "station_detail", "station": {"station_id": station_id, "history_24h": []}}
        if station_id == "039812" else None
    ))
    monkeypatch.setattr(demo, "build_public_overview", lambda _repo: {
        "view": "legacy_overview", "stations": [{"station_id": "039812", "history_24h": [{"water_level_m": 1.4}]}],
    })

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tmp_path, {DEFAULT_ORIGIN}))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        request = Request(base + "/v1/public/stations", headers={"Origin": DEFAULT_ORIGIN})
        with urlopen(request, timeout=3) as response:
            listing = json.loads(response.read())
            assert response.status == 200
            assert response.headers.get("Access-Control-Allow-Origin") == DEFAULT_ORIGIN
            assert listing["stations"][0]["station_id"] == "039812"

        detail_request = Request(base + "/v1/public/stations/039812", headers={"Origin": DEFAULT_ORIGIN})
        with urlopen(detail_request, timeout=3) as response:
            detail = json.loads(response.read())
            assert detail["station"]["station_id"] == "039812"
            assert response.headers.get("Access-Control-Allow-Origin") == DEFAULT_ORIGIN

        preflight = Request(
            base + "/v1/public/stations/039812", method="OPTIONS",
            headers={"Origin": DEFAULT_ORIGIN, "Access-Control-Request-Method": "GET"},
        )
        with urlopen(preflight, timeout=3) as response:
            assert response.status == 204

        legacy = json.loads(urlopen(base + "/v1/public/overview", timeout=3).read())
        assert legacy["view"] == "legacy_overview"
        assert "history_24h" in legacy["stations"][0]

        for path in ("/v1/public/stations/039801", "/v1/public/stations/39812", "/v1/public/stations/039812/extra"):
            try:
                urlopen(base + path, timeout=3)
                raise AssertionError("unauthorized or malformed station route unexpectedly succeeded")
            except HTTPError as error:
                assert error.code == 404

        mutation = Request(base + "/v1/public/stations", method="POST")
        try:
            urlopen(mutation, timeout=3)
            raise AssertionError("station-list POST unexpectedly succeeded")
        except HTTPError as error:
            assert error.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
