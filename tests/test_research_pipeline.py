import hashlib
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from mekong_mlops.features import build_supervised_samples
from mekong_mlops.research_pipeline import (
    DataContractError,
    chronological_partitions,
    evaluate_horizon,
    run_research_protocol,
    verify_protocol_lock,
)


def daily_series(periods=900):
    times = pd.date_range("2020-01-01T00:00:00Z", periods=periods, freq="1D")
    index = np.arange(periods, dtype=float)
    return pd.DataFrame({
        "station_id": "S-DAILY",
        "timestamp": times,
        "water_level": 3.0 + index * 0.0005 + np.sin(index / 15) * 0.04,
        "unit": "m",
    })



def test_protocol_lock_accepts_utf8_bom_without_changing_protocol_hash(tmp_path):
    protocol = tmp_path / "protocol.md"
    protocol_bytes = b"locked protocol bytes\n"
    protocol.write_bytes(protocol_bytes)
    lock = {
        "status": "LOCKED_BEFORE_HOLDOUT",
        "protocol_file": protocol.name,
        "protocol_sha256": hashlib.sha256(protocol_bytes).hexdigest(),
    }
    lock_path = tmp_path / "protocol.lock.json"
    lock_path.write_bytes(b"\xef\xbb\xbf" + json.dumps(lock).encode("utf-8"))

    verified = verify_protocol_lock(lock_path)

    assert verified == lock


def test_temporal_partitions_purge_crossing_targets_and_do_not_overlap():
    frame = daily_series()
    samples = build_supervised_samples(frame, frequency_minutes=1440, horizon_steps=1).samples
    parts, info = chronological_partitions(samples)
    assert info["status"] == "READY"
    assert parts["train"].target_time.max() < pd.Timestamp(info["train_boundary"])
    assert parts["selection"].target_time.max() < pd.Timestamp(info["selection_boundary"])
    assert parts["calibration"].target_time.max() < pd.Timestamp(info["calibration_boundary"])
    assert set(parts["train"].origin_time).isdisjoint(parts["selection"].origin_time)
    assert set(parts["selection"].origin_time).isdisjoint(parts["calibration"].origin_time)
    assert set(parts["calibration"].origin_time).isdisjoint(parts["test"].origin_time)


def test_daily_evaluation_uses_exact_native_daily_targets_and_reports_same_pairs():
    result = evaluate_horizon(
        daily_series(),
        frequency_minutes=1440,
        horizon_steps=1,
        station_timezones={"S-DAILY": "Asia/Bangkok"},
    )
    assert result["status"] == "SCORED"
    assert result["horizon_minutes"] == 1440
    assert result["validation"]["same_station_origin_horizon_rows"] is True
    assert result["holdout"]["same_station_origin_horizon_rows"] is True
    assert result["holdout"]["selected_model"]["n"] >= 40
    assert result["holdout"]["per_station"][0]["station_id"] == "S-DAILY"
    assert result["no_future_interpolation"] is True


def test_rights_gate_runs_before_training_file_is_opened(tmp_path):
    rights = tmp_path / "rights.json"
    rights.write_text(json.dumps({
        "status": "BLOCKED",
        "source_url": "https://example.invalid",
        "license_or_permission": "UNKNOWN",
        "station_timezones": {"S": "Asia/Bangkok"},
        "cadence_minutes": 1440,
        "water_level_unit": "m",
    }))
    with pytest.raises(DataContractError, match="not AUTHORIZED"):
        run_research_protocol(
            tmp_path / "does-not-exist.csv",
            tmp_path / "out",
            rights_manifest_path=rights,
            protocol_lock_path=tmp_path / "does-not-exist.lock.json",
            frequency_minutes=1440,
            horizons=(1,),
        )


def test_missing_exact_target_is_not_interpolated():
    frame = daily_series(400)
    missing = frame.timestamp.iloc[200]
    gapped = frame.loc[frame.timestamp.ne(missing)].copy()
    samples = build_supervised_samples(gapped, frequency_minutes=1440, horizon_steps=1).samples
    assert not samples.target_time.eq(missing).any()
    assert not samples.origin_time.eq(missing).any()


def test_real_protocol_input_preserves_leading_zero_station_ids(tmp_path):
    data = tmp_path / "observations.csv"
    data.write_text(
        "station_id,timestamp,water_level,unit\n"
        "039801,2026-11-22T08:30:00Z,1.2,m\n",
        encoding="utf-8",
    )
    rights = tmp_path / "rights.json"
    rights.write_text(json.dumps({
        "status": "AUTHORIZED",
        "source_id": "MRC telemetry fixture for parser test",
        "source_url": "https://example.invalid/mrc",
        "license_or_permission": "isolated parser regression test only",
        "auth_method": "none",
        "rate_limit": "test-only",
        "cadence_minutes": 15,
        "unit": "m",
        "station_ids": ["039801"],
        "station_timezones": {"039801": "Asia/Ho_Chi_Minh"},
        "data_period": {
            "start": "2026-11-22T08:30:00Z",
            "end": "2026-11-22T08:30:00Z",
        },
        "measured_latency_seconds": 0,
    }))
    result = run_research_protocol(
        data,
        tmp_path / "out",
        rights_manifest_path=rights,
        frequency_minutes=15,
        horizons=(1,),
    )
    assert result["data_manifest"]["stations"] == ["039801"]
    assert result["horizons"][0]["result"]["status"] == "INSUFFICIENT_DATA"
