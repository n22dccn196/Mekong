"""Batch scoring CLI; routes every row through shared API inference logic."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from mekong_mlops.inference import ForecastInputError, load_artifact, predict_from_observations
from mekong_mlops.registry import API_VERSION
from mekong_mlops.schema import DataContractError, normalize_frame


def score_file(input_path: Path, output_path: Path, model_path: Path) -> list[dict]:
    snapshot = normalize_frame(pd.read_csv(input_path))
    artifact = load_artifact(model_path)
    results = []
    for station_id, station in snapshot.frame.groupby("station_id", sort=True):
        forecast_at = station["timestamp"].max()
        observations = station.loc[:, ["station_id", "timestamp", "water_level", "unit"]]
        results.append(
            {"api_version": API_VERSION, **predict_from_observations(
                station_id=station_id,
                forecast_at=forecast_at,
                observations=observations,
                artifact=artifact,
            )}
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(results).to_csv(output_path, index=False)
    print(json.dumps({"forecast_rows": len(results), "output": output_path.name, "model_version": artifact["model_version"]}))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Batch score each station at its latest observation")
    parser.add_argument("--input", required=True, type=Path, help="Local observations CSV")
    parser.add_argument("--output", required=True, type=Path, help="Forecast CSV destination")
    parser.add_argument("--model", type=Path, default=Path("artifacts/model.joblib"))
    args = parser.parse_args(argv)
    try:
        score_file(args.input, args.output, args.model)
    except (DataContractError, ForecastInputError, ValueError, OSError, pd.errors.ParserError) as exc:
        print(f"input_error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
