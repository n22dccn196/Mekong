"""Observe source, model, Windows HTML snapshot, and response timing together."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import time
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATIONS = ("019803", "039801")


class _BootstrapParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._capture = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "mekong-bootstrap":
            self._capture = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._capture:
            self._capture = False

    def handle_data(self, data: str) -> None:
        if self._capture:
            self.parts.append(data)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch_snapshot(base_url: str, station_id: str, timeout: float) -> tuple[dict[str, Any], float]:
    url = f"{base_url.rstrip('/')}/?station_id={station_id}"
    started = time.perf_counter()
    with urlopen(url, timeout=timeout) as response:
        if response.status != 200 or "text/html" not in response.headers.get("Content-Type", ""):
            raise RuntimeError(f"Unexpected HTML response for {station_id}: {response.status}")
        body = response.read().decode("utf-8")
    elapsed_ms = (time.perf_counter() - started) * 1000
    parser = _BootstrapParser()
    parser.feed(body)
    if not parser.parts:
        raise RuntimeError(f"No embedded dashboard snapshot for station {station_id}")
    payload = json.loads("".join(parser.parts))
    if str(payload.get("station_id")) != station_id:
        raise RuntimeError(f"Server returned the wrong selected station for {station_id}")
    return payload, elapsed_ms


def selected_times(payload: dict[str, Any]) -> dict[str, Any]:
    station = ((payload.get("detail") or {}).get("station") or {})
    summary = next(
        (item for item in ((payload.get("station_list") or {}).get("stations") or [])
         if str(item.get("station_id")) == str(payload.get("station_id"))),
        {},
    )
    forecasts = station.get("forecast") or summary.get("forecast") or []
    latest_forecast_time = max(
        (str(item.get("generated_at_utc") or station.get("forecast_generated_at_utc") or summary.get("forecast_generated_at_utc") or "")
         for item in forecasts if item.get("benchmark_status") == "POINT_FORECAST_VERIFIED"),
        default=str(station.get("forecast_generated_at_utc") or summary.get("forecast_generated_at_utc") or ""),
    )
    measurement = station.get("latest_measurement") or summary.get("latest_measurement") or {}
    return {
        "source_status": summary.get("status"),
        "forecast_status": station.get("forecast_status") or summary.get("forecast_status"),
        "measured_at_utc": measurement.get("measured_at_utc"),
        "received_at_utc": measurement.get("received_at_utc"),
        "forecast_generated_at_utc": latest_forecast_time or None,
        "snapshot_read_at_utc": payload.get("snapshot_read_at_utc"),
        "snapshot_read_completed_at_utc": payload.get("snapshot_read_completed_at_utc"),
        "rendered_at_utc": payload.get("rendered_at_utc"),
        "server_time_utc": payload.get("server_time_utc"),
    }



def update_advance_state(
    current: dict[str, Any], previous: dict[str, Any]
) -> tuple[dict[str, bool], dict[str, Any]]:
    fields = ("measured_at_utc", "forecast_generated_at_utc")
    advanced: dict[str, bool] = {}
    updated = dict(previous)
    for field in fields:
        value = current.get(field)
        prior = previous.get(field)
        advanced[field] = bool(value and prior and value > prior)
        if value and (prior is None or value >= prior):
            updated[field] = value
    return advanced, updated

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8102")
    parser.add_argument("--station-ids", nargs="+", default=list(DEFAULT_STATIONS))
    parser.add_argument("--interval-seconds", type=float, default=30.0)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    parser.add_argument("--max-hours", type=float, default=2.0)
    parser.add_argument("--minimum-advances", type=int, default=2)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/mrc/portfolio_demo/logs/live-html-refresh-diagnostic.jsonl")
    args = parser.parse_args()
    if args.interval_seconds < 5 or args.max_hours <= 0 or args.minimum_advances < 1:
        parser.error("interval must be at least 5 seconds, max-hours positive, and minimum-advances at least 1")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    last: dict[str, dict[str, Any]] = {}
    counts = {station_id: {"measurements": 0, "forecasts": 0} for station_id in args.station_ids}
    deadline = time.monotonic() + args.max_hours * 3600
    with args.output.open("a", encoding="utf-8", newline="\n") as stream:
        print(json.dumps({"event": "diagnostic_started", "at_utc": utc_now(), "station_ids": args.station_ids, "target_advances": args.minimum_advances}), file=stream, flush=True)
        while time.monotonic() < deadline:
            for station_id in args.station_ids:
                sampled_at = utc_now()
                try:
                    payload, elapsed_ms = fetch_snapshot(args.base_url, station_id, args.timeout_seconds)
                    values = selected_times(payload)
                    previous = last.get(station_id, {})
                    advances, last[station_id] = update_advance_state(values, previous)
                    measurement_advanced = advances["measured_at_utc"]
                    forecast_advanced = advances["forecast_generated_at_utc"]
                    counts[station_id]["measurements"] += int(measurement_advanced)
                    counts[station_id]["forecasts"] += int(forecast_advanced)
                    row = {
                        "event": "snapshot_sample", "sampled_at_utc": sampled_at,
                        "station_id": station_id, "http_elapsed_ms": round(elapsed_ms, 1),
                        "measurement_advance": measurement_advanced,
                        "forecast_advance": forecast_advanced,
                        "measurement_advances": counts[station_id]["measurements"],
                        "forecast_advances": counts[station_id]["forecasts"],
                        **values,
                    }
                except (OSError, URLError, TimeoutError, ValueError, RuntimeError) as exc:
                    row = {"event": "snapshot_error", "sampled_at_utc": sampled_at, "station_id": station_id, "error_type": type(exc).__name__}
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=stream, flush=True)
            if all(
                counts[sid]["measurements"] >= args.minimum_advances
                and counts[sid]["forecasts"] >= args.minimum_advances
                for sid in args.station_ids
            ):
                break
            time.sleep(args.interval_seconds)

    passed = all(
        counts[sid]["measurements"] >= args.minimum_advances
        and counts[sid]["forecasts"] >= args.minimum_advances
        for sid in args.station_ids
    )
    summary = {"event": "diagnostic_finished", "at_utc": utc_now(), "status": "PASS" if passed else "INCOMPLETE", "counts": counts, "output": str(args.output.resolve())}
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
