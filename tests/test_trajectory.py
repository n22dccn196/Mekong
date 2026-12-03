import numpy as np
import pandas as pd
from mekong_mlops.features import FEATURE_COLUMNS
from mekong_mlops.trajectory import predict_trajectory_from_observations
class RisingOneStepModel:
    def predict(self, frame):
        return frame["level_lag_0"].to_numpy(dtype=float) + 0.01
def fixture_artifact():
    return {
        "artifact_schema_version": 1,
        "model": RisingOneStepModel(),
        "model_version": "fixture-recursive-v1",
        "data_version": "sha256:fixture-only",
        "feature_columns": list(FEATURE_COLUMNS),
        "frequency_minutes": 15,
        "horizon_steps": 1,
        "unit": "m",
        "source_type": "fixture",
    }
def fixture_history(periods=120):
    times = pd.date_range("2024-01-01T00:00:00Z", periods=periods, freq="15min")
    return pd.DataFrame({
        "station_id": "039812",
        "timestamp": times,
        "water_level": np.ones(periods),
        "unit": "m",
    })
def threshold(value=1.025):
    return {
        "value": value,
        "unit": "m",
        "vertical_datum": "FIXTURE-DATUM",
        "source": "fixture threshold",
        "version": "fixture-v1",
    }
def test_recursive_path_finds_first_discrete_threshold_crossing_and_hides_probability():
    history = fixture_history()
    origin = history.timestamp.iloc[-1]
    result = predict_trajectory_from_observations(
        station_id="039812",
        forecast_at=origin,
        observations=history,
        artifact=fixture_artifact(),
        horizon_steps=[1, 4, 24],
        threshold=threshold(),
        station_vertical_datum="FIXTURE-DATUM",
    )
    assert result["status"] == "READY"
    assert result["source_type"] == "fixture"
    assert result["is_live_telemetry"] is False
    assert result["method"] == "recursive_one_step"
    assert result["missing_data"]["status"] == "COMPLETE"
    assert len(result["forecast_path"]) == 24
    assert [result["forecast_path"][step - 1]["forecast_horizon_minutes"] for step in (1, 4, 24)] == [15, 60, 360]
    crossing = result["first_forecast_crossing"]
    assert crossing["status"] == "FORECAST_CROSSING"
    assert crossing["forecast_crossing_at"] == (origin + pd.Timedelta(minutes=45)).isoformat()
    assert crossing["bracket_start_at"] == (origin + pd.Timedelta(minutes=30)).isoformat()
    assert crossing["bracket_end_at"] == (origin + pd.Timedelta(minutes=45)).isoformat()
    assert crossing["crossing_method"].endswith("no interpolation")
    assert result["threshold_exceedance_probability"]["status"] == "NOT_CALIBRATED"
    assert result["threshold_exceedance_probability"]["probability"] is None
    assert result["threshold_exceedance_probability"]["display_allowed"] is False
    assert result["forecast_path"][0]["prediction_intervals"]["80"]["display_allowed"] is False
def test_missing_required_timestamp_returns_explicit_status_without_imputation():
    history = fixture_history()
    origin = history.timestamp.iloc[-1]
    missing_time = origin - pd.Timedelta(minutes=15 * 8)
    history = history.loc[history.timestamp.ne(missing_time)].copy()
    result = predict_trajectory_from_observations(
        station_id="039812",
        forecast_at=origin,
        observations=history,
        artifact=fixture_artifact(),
        horizon_steps=[1, 4],
        threshold=threshold(),
        station_vertical_datum="FIXTURE-DATUM",
    )
    assert result["status"] == "INSUFFICIENT_DATA"
    assert result["reason"] == "REQUIRED_POINT_IN_TIME_HISTORY_HAS_GAPS"
    assert result["forecast_path"] == []
    assert result["missing_data"]["imputation"] == "NONE"
    assert result["missing_data"]["missing_observation_count"] == 1
    assert result["missing_data"]["missing_observation_times_utc"] == [missing_time.isoformat()]
    assert result["first_forecast_crossing"]["status"] == "BLOCKED_MISSING_DATA"
    assert result["threshold_exceedance_probability"]["status"] == "BLOCKED_MISSING_DATA"
def test_threshold_metadata_mismatch_hides_crossing_even_when_path_exists():
    history = fixture_history()
    result = predict_trajectory_from_observations(
        station_id="039812",
        forecast_at=history.timestamp.iloc[-1],
        observations=history,
        artifact=fixture_artifact(),
        horizon_steps=[1, 4],
        threshold=threshold(),
        station_vertical_datum="OTHER-DATUM",
    )
    assert result["status"] == "READY"
    assert result["forecast_path"]
    assert result["first_forecast_crossing"]["status"] == "HIDDEN_MISSING_METADATA"
    assert result["threshold_exceedance_probability"]["status"] == "HIDDEN_MISSING_METADATA"
def test_already_exceeded_observation_is_not_reported_as_a_forecast_crossing():
    history = fixture_history()
    history.loc[history.index[-1], "water_level"] = 1.2
    result = predict_trajectory_from_observations(
        station_id="039812",
        forecast_at=history.timestamp.iloc[-1],
        observations=history,
        artifact=fixture_artifact(),
        horizon_steps=[1],
        threshold=threshold(1.1),
        station_vertical_datum="FIXTURE-DATUM",
    )
    assert result["observed_threshold_exceedance"] == "EXCEEDED"
    assert result["first_forecast_crossing"]["status"] == "NOT_APPLICABLE_ALREADY_ABOVE"
    assert result["first_forecast_crossing"]["forecast_crossing_at"] is None
