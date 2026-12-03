"""Snapshot schema checks and canonicalization."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Mapping

import pandas as pd

CANONICAL_COLUMNS = ("station_id", "timestamp", "water_level", "unit")
UNIT_TO_METERS = {"m": 1.0, "meter": 1.0, "meters": 1.0, "cm": 0.01, "mm": 0.001}


class DataContractError(ValueError):
    """Raised when an input snapshot violates its declared data contract."""


@dataclass(frozen=True)
class Snapshot:
    frame: pd.DataFrame
    audit: dict


def normalize_frame(
    data: pd.DataFrame,
    column_map: Mapping[str, str] | None = None,
    expected_cadence_minutes: int | None = None,
) -> Snapshot:
    """Validate and sort a snapshot; convert supported levels to meters.

    Missing water levels are counted and omitted. Missing station, timestamp,
    or unit values, invalid numbers, unknown units, and duplicate station/time
    pairs fail explicitly.
    """
    if expected_cadence_minutes is not None and (
        isinstance(expected_cadence_minutes, bool)
        or not isinstance(expected_cadence_minutes, int)
        or expected_cadence_minutes <= 0
    ):
        raise ValueError("expected_cadence_minutes must be a positive integer")
    mapping = {name: name for name in CANONICAL_COLUMNS}
    if column_map:
        mapping.update(column_map)
    absent = [mapping[name] for name in CANONICAL_COLUMNS if mapping[name] not in data.columns]
    if absent:
        raise DataContractError(f"Missing required columns: {', '.join(absent)}")

    frame = pd.DataFrame({name: data[mapping[name]].copy() for name in CANONICAL_COLUMNS})
    frame["station_id"] = frame["station_id"].astype("string").str.strip()
    frame["unit"] = frame["unit"].astype("string").str.strip().str.lower()
    raw_timestamps = frame["timestamp"]
    parsed_timestamps = []
    missing_timezone = 0
    for value in raw_timestamps:
        try:
            parsed = pd.Timestamp(value)
            if pd.isna(parsed):
                parsed_timestamps.append(pd.NaT)
            elif parsed.tzinfo is None or parsed.utcoffset() is None:
                parsed_timestamps.append(pd.NaT)
                missing_timezone += 1
            else:
                parsed_timestamps.append(parsed.tz_convert("UTC"))
        except (TypeError, ValueError, OverflowError):
            parsed_timestamps.append(pd.NaT)
    frame["timestamp"] = pd.to_datetime(parsed_timestamps, utc=True, errors="coerce")

    bad_station = frame["station_id"].isna() | frame["station_id"].eq("")
    bad_timestamp = frame["timestamp"].isna()
    bad_unit = frame["unit"].isna() | frame["unit"].eq("")
    if bad_station.any():
        raise DataContractError(f"station_id is missing on {int(bad_station.sum())} row(s)")
    if bad_timestamp.any():
        detail = f"; {missing_timezone} row(s) have no timezone offset" if missing_timezone else ""
        raise DataContractError(f"timestamp is missing, invalid, or timezone-naive on {int(bad_timestamp.sum())} row(s){detail}")
    if bad_unit.any():
        raise DataContractError(f"unit is missing on {int(bad_unit.sum())} row(s)")

    original_level = frame["water_level"]
    numeric_level = pd.to_numeric(original_level, errors="coerce")
    missing_level = original_level.isna() | original_level.astype("string").str.strip().eq("")
    invalid_number = numeric_level.isna() & ~missing_level
    if invalid_number.any():
        raise DataContractError(f"water_level is not numeric on {int(invalid_number.sum())} row(s)")
    finite = numeric_level.dropna().map(lambda value: pd.notna(value) and abs(float(value)) != float("inf"))
    if not finite.all():
        raise DataContractError("water_level contains an infinite value")

    unknown_units = sorted(set(frame.loc[~bad_unit, "unit"]) - set(UNIT_TO_METERS))
    if unknown_units:
        raise DataContractError(f"Unsupported unit(s): {', '.join(unknown_units)}")
    factors = frame["unit"].map(UNIT_TO_METERS).astype(float)
    frame["water_level"] = numeric_level.astype(float) * factors

    duplicate_mask = frame.duplicated(["station_id", "timestamp"], keep=False)
    if duplicate_mask.any():
        examples = frame.loc[duplicate_mask, ["station_id", "timestamp"]].head(3)
        pairs = ", ".join(f"{r.station_id}@{r.timestamp.isoformat()}" for r in examples.itertuples())
        raise DataContractError(
            f"Duplicate station_id/timestamp records: {int(duplicate_mask.sum())} row(s); examples: {pairs}"
        )

    frame = frame.sort_values(["station_id", "timestamp"], kind="mergesort").reset_index(drop=True)
    missing_count = int(frame["water_level"].isna().sum())
    cadence_coverage: dict[str, dict] = {}
    if expected_cadence_minutes is not None:
        cadence = pd.Timedelta(minutes=expected_cadence_minutes)
        for station_id, station_rows in frame.groupby("station_id", sort=True):
            expected_grid = pd.date_range(
                start=station_rows["timestamp"].min(),
                end=station_rows["timestamp"].max(),
                freq=cadence,
            )
            expected_times = set(expected_grid.tolist())
            usable_times = set(station_rows.loc[station_rows["water_level"].notna(), "timestamp"].tolist())
            exact_times = expected_times & usable_times
            missing_times = sorted(expected_times - usable_times)
            expected_count = len(expected_times)
            fraction = len(exact_times) / expected_count if expected_count else 0.0
            cadence_coverage[str(station_id)] = {
                "expected_cadence_minutes": expected_cadence_minutes,
                "expected_timestamp_count": expected_count,
                "exact_usable_timestamp_count": len(exact_times),
                "missing_expected_timestamp_count": len(missing_times),
                "off_grid_timestamp_count": len(usable_times - expected_times),
                "exact_cadence_fraction": fraction,
                "protocol_90_percent_pass": fraction >= 0.90,
                "first_missing_timestamps_utc": [timestamp.isoformat() for timestamp in missing_times[:10]],
            }
    canonical_csv = frame.to_csv(
        index=False,
        columns=list(CANONICAL_COLUMNS),
        na_rep="<MISSING>",
        date_format="%Y-%m-%dT%H:%M:%S.%f%z",
        float_format="%.12g",
        lineterminator="\n",
    )
    digest = hashlib.sha256(canonical_csv.encode("utf-8")).hexdigest()
    usable = frame.dropna(subset=["water_level"]).copy().reset_index(drop=True)
    audit = {
        "data_version": f"sha256:{digest}",
        "input_records": int(len(frame)),
        "usable_records": int(len(usable)),
        "missing_water_level_records": missing_count,
        "station_count": int(frame["station_id"].nunique()),
        "stations": sorted(frame["station_id"].unique().tolist()),
        "source_units": sorted(set(frame["unit"].tolist())),
        "canonical_unit": "m",
        "expected_cadence_minutes": expected_cadence_minutes,
        "cadence_coverage": cadence_coverage,
        "timestamp_start": frame["timestamp"].min().isoformat() if len(frame) else None,
        "timestamp_end": frame["timestamp"].max().isoformat() if len(frame) else None,
    }
    return Snapshot(frame=usable, audit=audit)


def stable_config_hash(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()
