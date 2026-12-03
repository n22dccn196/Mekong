"""One shared, low-frequency MRC RFDMC public-bulletin worker."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, time as daytime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from mekong_mlops.mrc_ingest import (
    BULLETIN_URL,
    MAX_BULLETIN_BYTES,
    BulletinStore,
    parse_bulletin_html,
)

BANGKOK = ZoneInfo("Asia/Bangkok")
USER_AGENT = "MekongMLOps-local-research/0.3 (+local-only; MRC source attribution in reports)"


def fetch_bulletin(timeout_seconds: int = 15) -> tuple[bytes, int]:
    request = urllib.request.Request(
        BULLETIN_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        status = int(response.status)
        payload = response.read(MAX_BULLETIN_BYTES + 1)
    if status != 200:
        raise urllib.error.HTTPError(BULLETIN_URL, status, "unexpected HTTP status", None, None)
    if len(payload) > MAX_BULLETIN_BYTES:
        raise ValueError("MRC bulletin exceeds the configured 5 MB safety cap")
    return payload, status


def next_source_check(now: datetime | None = None) -> datetime:
    """Schedule once per source publishing cadence: daily wet season, Monday dry season."""
    now = (now or datetime.now(timezone.utc)).astimezone(BANGKOK)
    is_wet_season = 6 <= now.month <= 10
    target_time = daytime(8, 0)
    if is_wet_season:
        candidate = now.replace(hour=target_time.hour, minute=target_time.minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate
    days_until_monday = (0 - now.weekday()) % 7
    candidate = now.replace(hour=target_time.hour, minute=target_time.minute, second=0, microsecond=0)
    candidate += timedelta(days=days_until_monday)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate


def ingest_once(store: BulletinStore, *, html: bytes | None = None) -> dict:
    try:
        status = 200
        source_type = "public_bulletin_replay"
        request_started = time.monotonic()
        if html is None:
            html, status = fetch_bulletin()
            source_type = "public_bulletin_fetch"
        source_latency_seconds = time.monotonic() - request_started if source_type == "public_bulletin_fetch" else None
        retrieved = datetime.now(timezone.utc)
        snapshot = parse_bulletin_html(html, retrieved_at_utc=retrieved, source_type=source_type)
        counts = store.store_snapshot(snapshot, http_status=status)

        artifact_dir = Path(os.environ.get("MEKONG_MRC_ARTIFACT_DIR", "artifacts/mrc"))
        snapshot_dir = artifact_dir / "source-snapshots"
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        snapshot_name = "rfdmc-bulletin-" + retrieved.strftime("%Y%m%dT%H%M%S.%fZ") + ".html"
        snapshot_path = snapshot_dir / snapshot_name
        snapshot_path.write_bytes(html)
        raw_sha256 = hashlib.sha256(html).hexdigest()
        from mekong_mlops.mrc_ingest import coverage_manifest

        auth_status = os.environ.get("MEKONG_MRC_TELEMETRY_AUTH_STATUS", "LIVE_BLOCKED")
        coverage_path = Path(os.environ.get("MEKONG_MRC_COVERAGE_PATH", str(artifact_dir / "station-coverage.json")))
        coverage_path.parent.mkdir(parents=True, exist_ok=True)
        coverage_path.write_text(json.dumps(
            coverage_manifest(snapshot, telemetry_auth_status=auth_status),
            indent=2, ensure_ascii=False,
        ) + "\n", encoding="utf-8")
        data_manifest = {
            "manifest_version": 1,
            "source_id": snapshot["source_id"],
            "source_url": snapshot["source_url"],
            "source_type": snapshot["source_type"],
            "catalog_id": None,
            "access_rights": "public-page display/replay with attribution; dataset-specific training permission NOT established",
            "authorization_status": "public bulletin observed without login; hydromet dataset training permission not established",
            "auth_method": "public HTML GET without credentials" if source_type == "public_bulletin_fetch" else "saved HTML replay",
            "rate_limit": "not published; worker polls only at the page's stated cadence and caps response at 5 MB",
            "measured_source_latency_seconds": source_latency_seconds,
            "source_delay_days": (retrieved.date() - datetime.fromisoformat(snapshot["report_date"]).date()).days,
            "retrieved_at_utc": snapshot["retrieved_at_utc"],
            "report_date": snapshot["report_date"],
            "source_cadence": snapshot["source_cadence"],
            "data_period": {
                "start": snapshot["report_date"],
                "end": snapshot["report_date"],
                "exact_measurement_time_known": False,
                "timezone": "UNKNOWN",
            },
            "station_ids": [row["station_id"] for row in snapshot["records"]],
            "station_timezones": "UNKNOWN; bulletin values are date-only",
            "measurement_unit": "m",
            "measurement_time_semantics": snapshot["measurement_time_semantics"],
            "raw_snapshot_file": str(Path("source-snapshots") / snapshot_name),
            "raw_snapshot_sha256": raw_sha256,
            "raw_snapshot_bytes": len(html),
            "station_count_in_scope": snapshot["station_count_in_scope"],
            "station_rows_found": snapshot["station_rows_found"],
            "observations_available": snapshot["observations_available"],
            "stations_with_published_forecast": snapshot["stations_with_published_forecast"],
            "training_eligible": False,
            "training_status": "BLOCKED_DATE_ONLY_AND_NO_DATASET_SPECIFIC_RIGHTS",
            "training_block_reasons": [
                "bulletin has date-only values and unknown measurement time/timezone",
                "history export and dataset-specific reuse authorization are not available",
                "MRC live telemetry rights, endpoint authentication, and new timestamped measurements are not verified",
            ],
            "telemetry_status": auth_status,
            "historical_dataset_status": "BLOCKED_NO_DATASET_SPECIFIC_LICENSE_OR_EXPORT",
            "khdlv2_used_for_training": False,
            "old_bearer_used": False,
        }
        data_manifest_path = artifact_dir / "data-manifest.json"
        data_manifest_path.write_text(json.dumps(data_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {
            "status": "SUCCESS",
            "source_type": source_type,
            "retrieved_at_utc": retrieved.isoformat(),
            "report_date": snapshot["report_date"],
            "raw_snapshot_file": str(snapshot_path),
            "raw_snapshot_sha256": raw_sha256,
            "measured_source_latency_seconds": source_latency_seconds,
            "stations_with_observation": snapshot["observations_available"],
            "stations_with_published_forecast": snapshot["stations_with_published_forecast"],
            **counts,
        }
    except Exception as exc:
        store.record_failure(error_type=type(exc).__name__)
        return {"status": "FAILED", "error_type": type(exc).__name__}


def run_worker(store: BulletinStore, *, poll: bool = True) -> None:
    """Fetch once on an empty store, then honor the MRC page's publish cadence."""
    status = store.status()
    if status["last_success_at_utc"] is None:
        print(json.dumps(ingest_once(store), ensure_ascii=False), flush=True)
    if not poll:
        return
    while True:
        now = datetime.now(timezone.utc)
        status = store.status(now=now)
        if status.get("upstream_status") in {"ERROR_LAST_FETCH", "FAILED"}:
            failed_at = status.get("last_failure_at_utc")
            retry_at = datetime.fromisoformat(failed_at) + timedelta(hours=6) if failed_at else now + timedelta(hours=6)
        else:
            retry_at = next_source_check(now)
        delay = max(1.0, min((retry_at - now).total_seconds(), 300.0))
        time.sleep(delay)
        if datetime.now(timezone.utc) >= retry_at:
            result = ingest_once(store)
            print(json.dumps(result, ensure_ascii=False), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest the public MRC RFDMC bulletin at its published cadence")
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("MEKONG_MRC_DB_PATH", "artifacts/mrc/mrc.sqlite3")))
    parser.add_argument("--input-html", type=Path, help="Parse a saved public bulletin replay instead of making a network request")
    parser.add_argument("--received-at-utc", help="Override receive timestamp for a saved replay; ISO timestamp with timezone")
    parser.add_argument("--once", action="store_true", help="Run one bounded source request and exit")
    parser.add_argument("--manifest-output", type=Path, help="Write station coverage JSON when importing a saved bulletin")
    parser.add_argument("--data-manifest-output", type=Path, help="Write a provenance and training-eligibility manifest")
    parser.add_argument(
        "--telemetry-auth-status",
        default="LIVE_BLOCKED",
        help="Evidence status for the separate timestamped telemetry route",
    )
    args = parser.parse_args(argv)
    store = BulletinStore(args.db)
    if args.input_html:
        received = datetime.fromisoformat(args.received_at_utc) if args.received_at_utc else datetime.now(timezone.utc)
        if received.tzinfo is None or received.utcoffset() is None:
            parser.error("--received-at-utc must include a timezone")
        snapshot = parse_bulletin_html(args.input_html.read_bytes(), retrieved_at_utc=received)
        counts = store.store_snapshot(snapshot)
        if args.manifest_output:
            from mekong_mlops.mrc_ingest import coverage_manifest

            args.manifest_output.parent.mkdir(parents=True, exist_ok=True)
            args.manifest_output.write_text(
                json.dumps(
                    coverage_manifest(snapshot, telemetry_auth_status=args.telemetry_auth_status),
                    indent=2,
                    ensure_ascii=False,
                ) + "\n",
                encoding="utf-8",
            )
        if args.data_manifest_output:
            raw_snapshot = args.input_html.read_bytes()
            data_manifest = {
                "manifest_version": 1,
                "source_id": snapshot["source_id"],
                "source_url": snapshot["source_url"],
                "source_type": snapshot["source_type"],
                "raw_snapshot_file": args.input_html.name,
                "raw_snapshot_sha256": hashlib.sha256(raw_snapshot).hexdigest(),
                "raw_snapshot_bytes": len(raw_snapshot),
                "retrieved_at_utc": snapshot["retrieved_at_utc"],
                "report_date": snapshot["report_date"],
                "source_cadence": snapshot["source_cadence"],
                "measurement_unit": "m",
                "measurement_time_semantics": snapshot["measurement_time_semantics"],
                "station_count_in_scope": snapshot["station_count_in_scope"],
                "station_rows_found": snapshot["station_rows_found"],
                "observations_available": snapshot["observations_available"],
                "stations_with_published_forecast": snapshot["stations_with_published_forecast"],
                "training_eligible": False,
                "training_status": "BLOCKED_DATE_ONLY_AND_NO_DATASET_SPECIFIC_RIGHTS",
                "training_block_reasons": [
                    "bulletin has date-only values and unknown measurement time/timezone",
                    "history export and dataset-specific reuse authorization are not available",
                    "MRC live telemetry rights, endpoint authentication, and new timestamped measurements are not verified",
                ],
                "telemetry_status": args.telemetry_auth_status,
                "historical_dataset_status": "BLOCKED_NO_DATASET_SPECIFIC_LICENSE_OR_EXPORT",
                "khdlv2_used_for_training": False,
                "old_bearer_used": False,
            }
            args.data_manifest_output.parent.mkdir(parents=True, exist_ok=True)
            args.data_manifest_output.write_text(
                json.dumps(data_manifest, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        print(json.dumps({"status": "REPLAY_IMPORTED", "report_date": snapshot["report_date"], **counts}, ensure_ascii=False))
        return 0
    run_worker(store, poll=not args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
