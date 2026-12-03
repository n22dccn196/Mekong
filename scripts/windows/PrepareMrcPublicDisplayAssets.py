"""Prepare the approved display-only MRC profile and photo assets on Windows."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REVIEW_REL = Path("artifacts/mrc/portfolio_demo/display_samples_20261128")
DISPLAY_REL = Path("artifacts/mrc/portfolio_demo/display_public")
RIGHTS_REL = Path("artifacts/mrc/portfolio_demo/mrc_official_forecast_rights.json")
PHOTO_ARTICLE = "https://tuoitre.vn/ve-an-giang-mua-nuoc-noi-long-nhu-muon-reo-vui-20241028094859458.htm"
PROFILE_SOURCES = {
    "019803": {"code": "TCH", "name": "Tan Chau", "source": "https://ffw.mrcmekong.org/fetch_cs.php?StCode=TCH", "station_url": "https://ffw.mrcmekong.org/stations.php?StCode=TCH&StName=Tan%20Chau"},
    "039801": {"code": "CDO", "name": "Chau Doc", "source": "https://ffw.mrcmekong.org/fetch_cs.php?StCode=CDO", "station_url": "https://ffw.mrcmekong.org/stations.php?StCode=CDO&StName=Chau%20Doc%20%28Bassac%29"},
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def source_record(records: list[dict[str, Any]], name: str) -> dict[str, Any]:
    match = next((row for row in records if row.get("file") == name), None)
    if not match:
        raise SystemExit(f"source manifest has no record for {name}")
    return match


def parse_profile(text: str) -> tuple[list[dict[str, float]], float]:
    pattern = re.compile(r"\{\s*x:([-+]?\d+(?:\.\d+)?)\s*,\s*y:([-+]?\d+(?:\.\d+)?)\s*,\s*w:([-+]?\d+(?:\.\d+)?)")
    rows = [(float(x), float(y), float(w)) for x, y, w in pattern.findall(text)]
    if len(rows) < 3:
        raise ValueError("MRC cross-section response contains fewer than three x/y/w records")
    markers = {row[2] for row in rows}
    if len(markers) != 1:
        raise ValueError("MRC water marker changes inside one cross-section response")
    return [{"x": x, "y": y} for x, y, _ in rows], markers.pop()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--approved-at-utc", required=True)
    args = parser.parse_args()
    repo = args.repo_root.resolve()
    review = repo / REVIEW_REL
    display = repo / DISPLAY_REL
    raw = review / "raw"
    manifest = load_json(review / "source_fetch_manifest.json")
    if not isinstance(manifest, list):
        raise SystemExit("source fetch manifest is not a list")

    profiles: dict[str, Any] = {}
    for station_id, mapping in PROFILE_SOURCES.items():
        filename = f"mrc_fetch_cs_{mapping['code']}.txt"
        source_path = raw / filename
        record = source_record(manifest, filename)
        actual_sha = sha256(source_path)
        if actual_sha != record.get("sha256"):
            raise SystemExit(f"source hash mismatch for {filename}")
        points, marker = parse_profile(source_path.read_text(encoding="utf-8-sig"))
        profiles[station_id] = {
            "station_id": station_id,
            "station_code": mapping["code"],
            "station_name": mapping["name"],
            "mapping_status": "VERIFIED_OFFICIAL_CATALOG",
            "mapping_evidence": "MRC monitoring catalogue station ID and official FFW station page crosswalk recorded in the review report.",
            "source_url": mapping["source"],
            "station_url": mapping["station_url"],
            "retrieved_at_utc": record["retrieved_at_utc"],
            "source_payload_sha256": actual_sha,
            "schematic": True,
            "x_unit": None,
            "y_unit": None,
            "vertical_datum": None,
            "water_marker_m": marker,
            "water_marker_note": "MRC source field w; displayed numerically but not registered to profile coordinates.",
            "points": points,
        }

    bulletin_path = repo / "artifacts/mrc/portfolio_demo/mrc_official_forecast/latest.json"
    bulletin = load_json(bulletin_path)
    for station_id, profile in profiles.items():
        source_station = (bulletin.get("stations") or {}).get(station_id, {})
        context = source_station.get("station_page_context") or {}
        profile["station_page_zero_gauge_above_msl_m"] = context.get("station_page_zero_gauge_above_msl_m")
        profile["bulletin_zero_gauge_above_msl_m"] = source_station.get("bulletin_zero_gauge_above_msl_m")
        profile["datum_conversion_applied"] = False

    photo_name = "mrc_tch_station_photo.jpg"
    photo_source = raw / photo_name
    photo_record = source_record(manifest, photo_name)
    photo_sha = sha256(photo_source)
    if photo_sha != photo_record.get("sha256"):
        raise SystemExit("photo source hash mismatch")
    photo_output = display / "assets" / "tan-chau-water.jpg"
    photo_output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(photo_source, photo_output)

    display.mkdir(parents=True, exist_ok=True)
    profile_path = display / "mrc_profiles.json"
    profile_path.write_text(json.dumps({
        "schema_version": 1,
        "scope": "public-dashboard-display-only",
        "source_attribution": "Mekong River Commission Flood Forecasting and Warning",
        "profiles": profiles,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rights = {
        "status": "AUTHORIZED",
        "public_distribution": True,
        "authorization_basis": "USER_ATTESTATION",
        "attestation_reference": "MEKONG_LIVE_HTML_LUNA_HANDOFF_2026-11-28.md",
        "approved_at_utc": args.approved_at_utc,
        "public_scope": "Public rendered Mekong dashboard HTML and its same-origin display assets only: user-attested station-photo source mapping, MRC schematic cross-section data, and MRC official forecast values. Render station-specific values only where this Windows candidate has explicit technical metadata and source records.",
        "attested_station_scope": "The user attests that all 79 catalog station mappings have been verified; supporting documents remain confidential and are not requested or stored.",
        "excluded_scopes": [
            "CSV exports and PNG exports",
            "case-study screenshots and portfolio ZIP",
            "GitHub Pages source assets",
            "live 2D flood mapping",
        ],
        "machine_record_contains_confidential_supporting_documents": False,
    }
    rights_path = repo / RIGHTS_REL
    rights_path.parent.mkdir(parents=True, exist_ok=True)
    rights_path.write_text(json.dumps(rights, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "COMPLETE",
        "profile_path": str(profile_path),
        "profile_station_ids": sorted(profiles),
        "profile_point_counts": {station_id: len(value["points"]) for station_id, value in profiles.items()},
        "photo_path": str(photo_output),
        "photo_sha256": sha256(photo_output),
        "rights_manifest_path": str(rights_path),
        "rights_basis": rights["authorization_basis"],
        "rights_scope": "public rendered dashboard HTML and same-origin display assets only",
    }, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
