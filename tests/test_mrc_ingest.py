from datetime import datetime, timezone

from mekong_mlops.mrc_ingest import (
    STATIONS,
    BulletinStore,
    coverage_manifest,
    parse_bulletin_html,
)
from mekong_mlops.worker import ingest_once, next_source_check


def bulletin(report_date="15/11/2026", level="3.200"):
    return f"""
    <html><table>
      <tr><th>Location</th><th>Observed Rainfall (mm)</th><th>Zero gauge</th>
          <th>Min WL</th><th>Observed W. level against zero gauge(m)</th>
          <th>Forecasted Water Levels (m)</th></tr>
      <tr><td>-</td><td>{report_date}</td><td>-</td><td>-</td>
          <td>{report_date}</td><td>16/11/2026</td></tr>
      <tr><td>Chiang Saen</td><td>0</td><td>357.11</td><td>0</td>
          <td>{level}</td><td>3.450</td></tr>
    </table></html>
    """


def at(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_bulletin_parser_preserves_date_only_scope_and_coverage():
    snapshot = parse_bulletin_html(
        bulletin(),
        retrieved_at_utc=at("2026-11-20T16:08:00Z"),
    )
    assert snapshot["report_date"] == "2026-11-15"
    assert snapshot["source_cadence"] == "weekly_monday_nov_may"
    assert snapshot["measurement_time_semantics"].startswith("date-only")
    assert len(snapshot["records"]) == 23
    assert snapshot["station_rows_found"] == 1
    chiang = next(row for row in snapshot["records"] if row["station_id"] == "CSA")
    assert chiang["reported_water_level_m"] == 3.2
    assert chiang["published_forecasts"] == [
        {"target_date": "2026-11-16", "water_level_m": 3.45}
    ]
    coverage = coverage_manifest(snapshot, telemetry_auth_status="HTTP_401_NO_AUTHORIZATION")
    assert coverage["station_count"] == len(STATIONS)
    csa = next(row for row in coverage["stations"] if row["station_id"] == "CSA")
    assert csa["short_term_forecast"]["+6_hours"].startswith("BLOCKED")
    assert csa["bands"] == {"80": "NOT_CALIBRATED", "95": "NOT_CALIBRATED"}


def test_store_is_idempotent_and_keeps_late_rows_and_last_good_on_failure(tmp_path):
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    first = parse_bulletin_html(bulletin(), retrieved_at_utc=at("2026-11-15T02:00:00Z"))
    result1 = store.store_snapshot(first)
    assert result1["inserted"] == 1

    duplicate = parse_bulletin_html(bulletin(), retrieved_at_utc=at("2026-11-15T02:05:00Z"))
    result2 = store.store_snapshot(duplicate)
    assert result2["duplicates"] == 23
    assert result2["corrections"] == 0

    late = parse_bulletin_html(
        bulletin(report_date="14/11/2026", level="3.100"),
        retrieved_at_utc=at("2026-11-16T02:00:00Z"),
    )
    result3 = store.store_snapshot(late)
    assert result3["late"] == 23
    assert result3["inserted"] == 1

    store.record_failure(error_type="TimeoutError", retrieved_at_utc=at("2026-11-17T02:00:00Z"))
    status = store.status(now=at("2026-11-20T00:00:00Z"))
    assert status["upstream_status"] == "ERROR_LAST_FETCH"
    assert status["latest_report_date"] == "2026-11-15"
    assert status["measurement_age_days"] == 5
    latest = next(row for row in store.latest_observations() if row["station_id"] == "CSA")
    assert latest["report_date"] == "2026-11-15"
    assert latest["water_level_m"] == 3.2
    assert [row["report_date"] for row in store.history("CSA")] == ["2026-11-14", "2026-11-15"]


def test_source_schedule_matches_published_weekly_and_daily_cadence():
    dry = next_source_check(at("2026-11-20T17:00:00Z"))
    assert dry.weekday() == 0
    assert (dry.hour, dry.minute) == (8, 0)
    wet = next_source_check(at("2026-08-04T01:00:00Z"))
    assert wet.day == 5
    assert (wet.hour, wet.minute) == (8, 0)


def test_timestamped_telemetry_scores_after_label_and_blocks_failed_or_stale_source(tmp_path):
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    origin = at("2026-11-20T00:00:00Z")
    target = at("2026-11-20T00:15:00Z")
    store.ingest_timestamped_observation(
        station_id="CSA", observed_at=origin, water_level=3.2, unit="m",
        received_at_utc=origin + __import__("datetime").timedelta(minutes=1),
    )
    store.record_telemetry_sync(status="OK", retrieved_at_utc=origin + __import__("datetime").timedelta(minutes=1))
    fresh = store.telemetry_status(station_id="CSA", frequency_minutes=15, now=origin + __import__("datetime").timedelta(minutes=2))
    assert fresh["forecast_generation_allowed"] is True
    assert fresh["freshness"] == "CURRENT"

    recorded = store.record_real_forecast({
        "source_type": "real",
        "station_id": "CSA",
        "forecast_at": origin.isoformat(),
        "target_at": target.isoformat(),
        "forecast_horizon_minutes": 15,
        "model_version": "mrc-test-v1",
        "data_version": "sha256:test",
        "predicted_water_level": 3.3,
        "prediction_intervals": {
            "80": {"status": "VERIFIED", "display_allowed": True, "lower_m": 3.2, "upper_m": 3.4},
            "95": {"status": "NOT_VERIFIED", "display_allowed": False},
        },
    })
    assert recorded["inserted"] is True
    scored = store.ingest_timestamped_observation(
        station_id="CSA", observed_at=target, water_level=3.35, unit="m",
        received_at_utc=target + __import__("datetime").timedelta(minutes=1),
    )
    assert scored["forecasts_scored"] == 1
    summary = store.forecast_score_summary()[0]
    assert abs(summary["mae_m"] - 0.05) < 1e-9
    assert summary["n_coverage_80"] == 1
    assert summary["coverage_80"] == 1.0
    assert summary["n_coverage_95"] == 0

    late = store.ingest_timestamped_observation(
        station_id="CSA", observed_at=origin + __import__("datetime").timedelta(minutes=5),
        water_level=3.25, unit="m", received_at_utc=target + __import__("datetime").timedelta(minutes=2),
    )
    assert late["late"] == 1
    assert store.latest_telemetry_observation("CSA")["observed_at_utc"] == target.isoformat()

    store.record_telemetry_sync(
        status="FAILED", http_status=503, error_type="TimeoutError",
        retrieved_at_utc=target + __import__("datetime").timedelta(minutes=3),
    )
    failed = store.telemetry_status(station_id="CSA", frequency_minutes=15, now=target + __import__("datetime").timedelta(minutes=4))
    assert failed["upstream_status"] == "ERROR_LAST_FETCH"
    assert failed["forecast_generation_allowed"] is False
    stale = store.telemetry_status(station_id="CSA", frequency_minutes=15, now=target + __import__("datetime").timedelta(minutes=40))
    assert stale["freshness"] == "STALE"
    assert stale["forecast_generation_allowed"] is False


def test_shared_worker_replay_writes_source_type_hash_latency_and_coverage(tmp_path, monkeypatch):
    artifact_dir = tmp_path / "mrc"
    coverage_path = artifact_dir / "station-coverage.json"
    monkeypatch.setenv("MEKONG_MRC_ARTIFACT_DIR", str(artifact_dir))
    monkeypatch.setenv("MEKONG_MRC_COVERAGE_PATH", str(coverage_path))
    monkeypatch.setenv("MEKONG_MRC_TELEMETRY_AUTH_STATUS", "HTTP_401_NO_AUTHORIZATION")
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    result = ingest_once(store, html=bulletin().encode("utf-8"))
    assert result["status"] == "SUCCESS"
    assert result["source_type"] == "public_bulletin_replay"
    assert result["measured_source_latency_seconds"] is None
    assert len(result["raw_snapshot_sha256"]) == 64
    manifest = __import__("json").loads((artifact_dir / "data-manifest.json").read_text(encoding="utf-8"))
    assert manifest["source_type"] == "public_bulletin_replay"
    assert manifest["training_eligible"] is False
    assert manifest["measured_source_latency_seconds"] is None
    assert manifest["source_delay_days"] >= 0
    coverage = __import__("json").loads(coverage_path.read_text(encoding="utf-8"))
    assert coverage["station_count"] == 23


def test_recent_measurement_with_old_sync_is_not_forecast_eligible(tmp_path):
    store = BulletinStore(tmp_path / "mrc.sqlite3")
    now = at("2026-11-20T12:00:00Z")
    observed = now - __import__("datetime").timedelta(minutes=1)
    store.ingest_timestamped_observation(
        station_id="CSA", observed_at=observed, water_level=3.2, unit="m",
        received_at_utc=observed,
    )
    store.record_telemetry_sync(
        status="OK", retrieved_at_utc=now - __import__("datetime").timedelta(hours=1),
    )
    status = store.telemetry_status(station_id="CSA", frequency_minutes=15, now=now)
    assert status["freshness"] == "CURRENT"
    assert status["upstream_status"] == "STALE_SYNC"
    assert status["forecast_generation_allowed"] is False
