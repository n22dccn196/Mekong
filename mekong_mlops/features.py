"""Point-in-time feature generation and non-overlapping temporal folds."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit

FEATURE_COLUMNS = (
    "level_lag_0",
    "level_lag_1",
    "level_lag_4",
    "level_lag_96",
    "rolling_mean_4",
    "rolling_mean_96",
)
DEFAULT_LAG_STEPS = (0, 1, 4, 96)
MINIMUM_HISTORY_OBSERVATIONS = max(DEFAULT_LAG_STEPS) + 1


@dataclass(frozen=True)
class SampleBuild:
    samples: pd.DataFrame
    stations: list[dict]


def _features_for_history(
    history: pd.DataFrame,
    forecast_at: pd.Timestamp,
    frequency_minutes: int,
) -> dict[str, float]:
    """Build features from observations at or before forecast_at only."""
    if frequency_minutes <= 0:
        raise ValueError("frequency_minutes must be positive")
    step = pd.Timedelta(minutes=frequency_minutes)
    levels = dict(zip(history["timestamp"], history["water_level"]))
    if forecast_at not in levels:
        raise ValueError("An observation at forecast_at is required")
    if any(timestamp > forecast_at for timestamp in levels):
        raise ValueError("Observations after forecast_at are not allowed")

    result: dict[str, float] = {}
    for lag in DEFAULT_LAG_STEPS:
        timestamp = forecast_at - lag * step
        if timestamp not in levels:
            raise ValueError(f"Missing required lag observation at {timestamp.isoformat()}")
        result[f"level_lag_{lag}"] = float(levels[timestamp])

    for window in (4, 96):
        expected = [forecast_at - i * step for i in range(window - 1, -1, -1)]
        if any(timestamp not in levels for timestamp in expected):
            raise ValueError(f"Missing observations for rolling_mean_{window}")
        result[f"rolling_mean_{window}"] = float(np.mean([levels[timestamp] for timestamp in expected]))
    return result


def build_supervised_samples(
    frame: pd.DataFrame,
    frequency_minutes: int = 15,
    horizon_steps: int = 1,
) -> SampleBuild:
    """Create direct horizon samples using exact, past-only timestamps.

    Rows with a missing exact future label or incomplete history are omitted
    and counted per station. No interpolation, backfill, or forward fill is
    performed.
    """
    if frequency_minutes <= 0 or horizon_steps <= 0:
        raise ValueError("frequency_minutes and horizon_steps must be positive")
    delta = pd.Timedelta(minutes=frequency_minutes)
    horizon = horizon_steps * delta
    rows: list[dict] = []
    station_reports: list[dict] = []

    for station_id, station in frame.groupby("station_id", sort=True):
        station = station.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
        times = station["timestamp"].tolist()
        values = station["water_level"].astype(float).tolist()
        value_by_time = dict(zip(times, values))
        complete_history = 0
        missing_future = 0
        missing_history = 0
        for origin, observed in zip(times, values):
            target_time = origin + horizon
            if target_time not in value_by_time:
                missing_future += 1
                continue
            history = {origin - lag * delta: value_by_time.get(origin - lag * delta) for lag in DEFAULT_LAG_STEPS}
            if any(value is None for value in history.values()):
                missing_history += 1
                continue
            rolling: dict[str, float] = {}
            missing_window = False
            for window in (4, 96):
                expected = [origin - i * delta for i in range(window - 1, -1, -1)]
                vals = [value_by_time.get(timestamp) for timestamp in expected]
                if any(value is None for value in vals):
                    missing_window = True
                    break
                rolling[f"rolling_mean_{window}"] = float(np.mean(vals))
            if missing_window:
                missing_history += 1
                continue
            row = {
                "station_id": station_id,
                "origin_time": origin,
                "target_time": target_time,
                "target": float(value_by_time[target_time]),
                "level_lag_0": float(observed),
                "level_lag_1": float(history[origin - delta]),
                "level_lag_4": float(history[origin - 4 * delta]),
                "level_lag_96": float(history[origin - 96 * delta]),
                **rolling,
            }
            rows.append(row)
            complete_history += 1
        station_reports.append(
            {
                "station_id": station_id,
                "usable_observations": int(len(station)),
                "eligible_samples": complete_history,
                "missing_exact_horizon_label": missing_future,
                "insufficient_point_in_time_history": missing_history,
                "status": "ELIGIBLE" if complete_history else "INSUFFICIENT_DATA",
            }
        )

    samples = pd.DataFrame(rows)
    if not samples.empty:
        samples = samples.sort_values(["origin_time", "station_id"], kind="mergesort").reset_index(drop=True)
    return SampleBuild(samples=samples, stations=station_reports)


@dataclass(frozen=True)
class TemporalFold:
    fold: int
    train: pd.DataFrame
    test: pd.DataFrame
    test_start: pd.Timestamp
    test_end: pd.Timestamp


def make_temporal_folds(samples: pd.DataFrame, n_splits: int) -> list[TemporalFold]:
    """Expanding-window folds over distinct origins; test blocks do not overlap.

    Training labels must be observed strictly before the first test forecast
    origin. This one-horizon purge keeps target times out of the test period.
    """
    if n_splits < 1:
        raise ValueError("n_splits must be at least 1")
    times = pd.DatetimeIndex(samples["origin_time"].drop_duplicates().sort_values())
    if len(times) <= n_splits:
        return []
    splitter = TimeSeriesSplit(n_splits=n_splits)
    folds: list[TemporalFold] = []
    previous_test_end: pd.Timestamp | None = None
    for number, (train_idx, test_idx) in enumerate(splitter.split(times), start=1):
        test_times = times[test_idx]
        test_start, test_end = test_times[0], test_times[-1]
        if previous_test_end is not None and test_start <= previous_test_end:
            raise AssertionError("Temporal test blocks overlap")
        previous_test_end = test_end
        test = samples.loc[
            samples["origin_time"].isin(test_times) & samples["target_time"].le(test_end)
        ].copy()
        train = samples.loc[samples["target_time"] < test_start].copy()
        folds.append(TemporalFold(number, train, test, test_start, test_end))
    return folds
