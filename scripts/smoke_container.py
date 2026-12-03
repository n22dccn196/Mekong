"""Exercise the running container over HTTP without sending any dataset to it."""

from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request

import pandas as pd


def post_json(url: str, payload: dict) -> tuple[int, dict, float]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status = response.status
            content = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        content = exc.read()
    elapsed_ms = (time.perf_counter() - started) * 1000
    return status, json.loads(content.decode("utf-8")), elapsed_ms


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=50)
    args = parser.parse_args()
    for attempt in range(40):
        try:
            with urllib.request.urlopen(f"{args.url}/health", timeout=1) as response:
                if response.status == 200:
                    break
        except OSError:
            time.sleep(0.5)
    else:
        raise SystemExit("API did not become healthy")

    frame = pd.read_csv(args.input)
    station_id = sorted(frame.station_id.unique())[0]
    station = frame.loc[frame.station_id.eq(station_id)].sort_values("timestamp").tail(100)
    payload = {
        "station_id": station_id,
        "forecast_at": station.timestamp.iloc[-1],
        "observations": station.loc[:, ["timestamp", "water_level", "unit"]].to_dict("records"),
    }
    success = post_json(f"{args.url}/v1/forecast", payload)
    if success[0] != 200:
        raise SystemExit(f"forecast failed status={success[0]} response={success[1]}")
    invalid = dict(payload)
    invalid["observations"] = payload["observations"] + [payload["observations"][-1]]
    failure = post_json(f"{args.url}/v1/forecast", invalid)
    if failure[0] != 422:
        raise SystemExit(f"expected duplicate input 422, got status={failure[0]}")
    warm_latencies = []
    for _ in range(args.requests):
        result = post_json(f"{args.url}/v1/forecast", payload)
        if result[0] != 200:
            raise SystemExit(f"forecast failed during latency sample status={result[0]}")
        warm_latencies.append(result[2])
    ordered = sorted(warm_latencies)
    p95_index = max(0, int(0.95 * len(ordered)) - 1)
    print(
        json.dumps(
            {
                "health": "ok",
                "forecast_status": success[0],
                "forecast_horizon_minutes": success[1]["forecast_horizon_minutes"],
                "model_version": success[1]["model_version"],
                "invalid_duplicate_status": failure[0],
                "cold_valid_request_latency_ms": round(success[2], 3),
                "warm_request_count": len(warm_latencies),
                "warm_latency_mean_ms": round(statistics.mean(warm_latencies), 3),
                "warm_latency_p50_ms": round(statistics.median(warm_latencies), 3),
                "warm_latency_p95_ms": round(ordered[p95_index], 3),
                "invalid_request_latency_ms": round(failure[2], 3),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
