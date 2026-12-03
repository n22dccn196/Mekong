"""Seeded synthetic fixture generator; contains no MRC observations."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_SEED = 20261120


def generate_fixture(
    output: Path,
    *,
    seed: int = DEFAULT_SEED,
    stations: int = 4,
    periods: int = 1200,
    start: str = "2024-01-01T00:00:00Z",
) -> pd.DataFrame:
    if stations < 1 or periods < 1:
        raise ValueError("stations and periods must be positive")
    rng = np.random.default_rng(seed)
    timestamps = pd.date_range(start=start, periods=periods, freq="15min", tz="UTC")
    rows = []
    time_index = np.arange(periods, dtype=float)
    for station_num in range(stations):
        base = 1.1 + 0.17 * station_num
        daily = 0.18 * np.sin(2 * np.pi * time_index / 96 + station_num * 0.3)
        slow = 0.00025 * time_index + 0.04 * np.sin(2 * np.pi * time_index / (96 * 5))
        noise = rng.normal(0.0, 0.012, size=periods)
        levels = base + daily + slow + noise
        rows.extend(
            {
                "station_id": f"SYN-{station_num + 1:02d}",
                "timestamp": timestamp.isoformat(),
                "water_level": float(level),
                "unit": "m",
            }
            for timestamp, level in zip(timestamps, levels)
        )
    frame = pd.DataFrame(rows).sample(frac=1, random_state=seed).reset_index(drop=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False)
    return frame


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a deterministic synthetic-only fixture")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--stations", type=int, default=4)
    parser.add_argument("--periods", type=int, default=1200)
    args = parser.parse_args(argv)
    frame = generate_fixture(args.output, seed=args.seed, stations=args.stations, periods=args.periods)
    print(f"synthetic_fixture rows={len(frame)} stations={args.stations} seed={args.seed} output={args.output.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
