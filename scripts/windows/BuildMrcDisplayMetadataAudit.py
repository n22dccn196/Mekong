"""Audit technical metadata and mapped MRC display blocks for all 79 stations."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mekong_mlops.mrc_official_forecast import MRC_STATIONS
from mekong_mlops.portfolio_demo import _station_scope_metadata

CATALOG_REL = Path("artifacts/mrc/portfolio_demo/display_samples_20261128/raw/mrc_monitoring_catalog.json")
PROFILE_REL = Path("artifacts/mrc/portfolio_demo/display_public/mrc_profiles.json")
OUTPUT_REL = Path("reports/MRC_DISPLAY_STATION_METADATA_AUDIT_2026-11-28.csv")
PHOTO_STATIONS = {"019803"}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def station_id(value: Any) -> str:
    text = str(value or "").strip()
    return text.zfill(6) if text.isdecimal() else text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    args = parser.parse_args()
    repo = args.repo_root.resolve()
    catalog = load_json(repo / CATALOG_REL)
    profiles = load_json(repo / PROFILE_REL).get("profiles", {})
    if not isinstance(catalog, list) or len(catalog) != 79:
        raise SystemExit("The reviewed MRC technical catalog must contain exactly 79 rows")
    metadata = _station_scope_metadata(repo)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in catalog:
        sid = station_id(record.get("stationId"))
        if not sid or sid in seen:
            raise SystemExit("The MRC station catalog has a missing or duplicate station ID")
        seen.add(sid)
        meta = metadata.get(sid, {})
        mapping = MRC_STATIONS.get(sid)
        profile = profiles.get(sid)
        photo = sid in PHOTO_STATIONS
        gaps = []
        if not mapping:
            gaps.append("No verified numeric telemetry ID to FFW station-code crosswalk was located in the reviewed catalog/report bundle.")
        if not photo:
            gaps.append("No station-specific photo asset is mapped in the reviewed Windows asset bundle.")
        if not profile:
            gaps.append("No mapped MRC FFW cross-section profile is present in the reviewed Windows asset bundle.")
        if not mapping:
            forecast_status = "NO_VERIFIED_FFW_CROSSWALK"
        else:
            forecast_status = "AVAILABLE_IN_CURRENT_BULLETIN"
        rows.append({
            "station_id": sid,
            "name": record.get("name") or meta.get("name"),
            "river": record.get("river") or meta.get("river"),
            "country": record.get("country") or meta.get("country"),
            "latitude": record.get("latitude", meta.get("latitude")),
            "longitude": record.get("longitude", meta.get("longitude")),
            "mrc_station_type": record.get("stationType"),
            "water_level_sensor": record.get("wlSensor"),
            "water_level_sensor_type": record.get("wlSensorType"),
            "catalog_parsing_enabled": record.get("parsingEnabled"),
            "catalog_show_on_website": record.get("showOnWebsite"),
            "metadata_source": "MRC recent telemetry station catalog; technical fields retained as published",
            "unit_metadata_status": "VERIFIED_REFERENCE" if meta.get("unit_metadata_available") else "NOT_IN_TELEMETRY_PAYLOAD",
            "vertical_datum_status": "VERIFIED_SOURCE" if meta.get("vertical_datum") else "NOT_AVAILABLE_IN_REVIEWED_METADATA",
            "timezone_metadata_status": "AVAILABLE" if meta.get("timezone_metadata_available") else "NOT_AVAILABLE_IN_REVIEWED_METADATA",
            "quality_flags_status": "AVAILABLE" if meta.get("quality_flags_available") else "NOT_AVAILABLE_IN_TELEMETRY_PAYLOAD",
            "ffw_station_code": mapping.get("ffw_code") if mapping else "",
            "ffw_mapping_status": "VERIFIED_OFFICIAL_CATALOG" if mapping else "NOT_FOUND_IN_REVIEWED_CROSSWALK",
            "photo_asset_status": "MAPPED_ASSET_AVAILABLE" if photo else "NO_MAPPED_ASSET_IN_REVIEWED_BUNDLE",
            "cross_section_status": "MAPPED_PROFILE_AVAILABLE" if profile else "NO_MAPPED_PROFILE_IN_REVIEWED_BUNDLE",
            "official_forecast_status": forecast_status,
            "user_attested_station_scope": "79-station mapping/display rights attested; supporting material not stored",
            "specific_missing_inputs": " ".join(gaps),
        })
    if len(seen) != 79:
        raise SystemExit(f"Expected 79 unique station IDs, found {len(seen)}")
    output = repo / OUTPUT_REL
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["station_id"]))
    mapped = sum(bool(row["ffw_station_code"]) for row in rows)
    profiles_count = sum(row["cross_section_status"] == "MAPPED_PROFILE_AVAILABLE" for row in rows)
    photos_count = sum(row["photo_asset_status"] == "MAPPED_ASSET_AVAILABLE" for row in rows)
    print(json.dumps({
        "status": "COMPLETE", "rows": len(rows), "verified_ffw_crosswalks": mapped,
        "mapped_profiles": profiles_count, "mapped_photos": photos_count,
        "output": str(output),
    }, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
