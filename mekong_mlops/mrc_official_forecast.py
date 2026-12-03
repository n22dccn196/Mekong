"""Collect and safely serve date-only MRC Flood Forecasting bulletin data."""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

LOGGER = logging.getLogger("mekong.mrc_official_forecast")
BULLETIN_URL = "https://ffw.mrcmekong.org/bulletin.php"
MRC_2025_GUIDELINES_URL = (
    "https://www.mrcmekong.org/?document_id=01UW7SHK62W7NUCKUFHNBJEDJ5ISP6SBIR"
    "&download_document=1&name=Guidelines-for-Custodianship-and-Management-of-the-MRC-IS.pdf"
)
MRC_STATIONS: dict[str, dict[str, Any]] = {
    "019803": {
        "ffw_code": "TCH",
        "source_name": "Tan Chau",
        "accepted_bulletin_names": ["tan chau"],
        "river": "Mekong",
        "country": "Viet Nam",
        "station_url": "https://ffw.mrcmekong.org/stations.php?StCode=TCH&StName=Tan%20Chau",
        "monitoring_catalog_url": "https://monitoring.mrcmekong.org/",
        "mapping_evidence": "Official MRC monitoring catalogue: Tan Chau / Mekong / Viet Nam / 019803.",
    },
    "039801": {
        "ffw_code": "CDO",
        "source_name": "Chau Doc",
        "accepted_bulletin_names": ["chau doc", "chau doc bassac"],
        "river": "Bassac",
        "country": "Viet Nam",
        "station_url": "https://ffw.mrcmekong.org/stations.php?StCode=CDO&StName=Chau%20Doc%20%28Bassac%29",
        "monitoring_catalog_url": "https://monitoring.mrcmekong.org/",
        "mapping_evidence": "Official MRC monitoring catalogue: Chau Doc / Bassac / Viet Nam / 039801.",
    },
}
RIGHTS_MANIFEST_RELATIVE = Path("artifacts/mrc/portfolio_demo/mrc_official_forecast_rights.json")
SNAPSHOT_RELATIVE = Path("artifacts/mrc/portfolio_demo/mrc_official_forecast/latest.json")


class _ExportTableParser(HTMLParser):
    """Read the MRC bulletin export table while retaining source cell spans."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, Any]]] = []
        self._active = False
        self._row: list[dict[str, Any]] | None = None
        self._cell: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "table" and attributes.get("id") == "exportTable":
            self._active = True
            return
        if not self._active:
            return
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            try:
                colspan = max(1, int(attributes.get("colspan") or 1))
            except ValueError:
                colspan = 1
            self._cell = {"text": "", "colspan": colspan}
        elif tag == "br" and self._cell is not None:
            self._cell["text"] += " "

    def handle_endtag(self, tag: str) -> None:
        if not self._active:
            return
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._cell["text"] = " ".join(str(self._cell["text"]).split())
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        elif tag == "table":
            self._active = False

    def handle_data(self, data: str) -> None:
        if self._active and self._cell is not None:
            self._cell["text"] += data


def _expand_cells(row: list[dict[str, Any]]) -> list[str]:
    expanded: list[str] = []
    for cell in row:
        expanded.extend([str(cell.get("text", ""))] * int(cell.get("colspan", 1)))
    return expanded


def _parse_date(value: str) -> date:
    value = value.strip()
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            pass
    raise ValueError(f"Unsupported MRC bulletin date: {value!r}")


def _parse_number(value: str) -> float | None:
    value = value.strip().replace(",", "")
    if not value or value.casefold() in {"-", "—", "–", "nr", "n/a", "na", "none"}:
        return None
    try:
        result = float(value)
    except ValueError as exc:
        raise ValueError(f"Expected a numeric MRC water level, got {value!r}") from exc
    if not (result == result and abs(result) != float("inf")):
        raise ValueError("MRC water level must be finite")
    return result


def _name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def parse_bulletin(html: str, *, retrieved_at: datetime | None = None) -> dict[str, Any]:
    """Parse the public MRC Weekly Bulletin table without inventing issue times."""
    parser = _ExportTableParser()
    parser.feed(html)
    rows = parser.rows
    header_index = next((
        index for index, row in enumerate(rows)
        if any("location" == str(cell.get("text", "")).strip().casefold() for cell in row)
        and any("observed w. level" in str(cell.get("text", "")).casefold() for cell in row)
        and any("forecasted water levels" in str(cell.get("text", "")).casefold() for cell in row)
    ), None)
    if header_index is None or header_index + 1 >= len(rows):
        raise ValueError("MRC bulletin export table or date header was not found")

    header_row = rows[header_index]
    column = 0
    observed_range: tuple[int, int] | None = None
    forecast_range: tuple[int, int] | None = None
    for cell in header_row:
        text = str(cell.get("text", "")).casefold()
        span = int(cell.get("colspan", 1))
        if "observed w. level" in text:
            observed_range = (column, column + span)
        if "forecasted water levels" in text:
            forecast_range = (column, column + span)
        column += span
    if observed_range is None or forecast_range is None:
        raise ValueError("MRC bulletin date columns could not be resolved")

    dates = _expand_cells(rows[header_index + 1])
    if len(dates) < max(observed_range[1], forecast_range[1]):
        raise ValueError("MRC bulletin date row has fewer columns than its header")
    observed_dates = [_parse_date(item) for item in dates[observed_range[0]:observed_range[1]] if item.strip()]
    forecast_dates = [_parse_date(item) for item in dates[forecast_range[0]:forecast_range[1]] if item.strip()]
    if not observed_dates or not forecast_dates:
        raise ValueError("MRC bulletin did not publish observed and forecast dates")

    wanted = {
        station_id: {_name_key(alias) for alias in meta["accepted_bulletin_names"]}
        for station_id, meta in MRC_STATIONS.items()
    }
    found: dict[str, dict[str, Any]] = {}
    for row in rows[header_index + 2:]:
        values = _expand_cells(row)
        if not values:
            continue
        row_name = _name_key(values[0])
        for station_id, meta in MRC_STATIONS.items():
            if row_name not in wanted[station_id]:
                continue
            if station_id in found:
                raise ValueError(f"Duplicate MRC bulletin row for {meta['source_name']}")
            if len(values) < max(observed_range[1], forecast_range[1]):
                raise ValueError(f"MRC bulletin row for {meta['source_name']} is incomplete")
            observed_values = values[observed_range[0]:observed_range[1]]
            forecast_values = values[forecast_range[0]:forecast_range[1]]
            if len(observed_values) != len(observed_dates) or len(forecast_values) != len(forecast_dates):
                raise ValueError(f"MRC bulletin values and dates do not align for {meta['source_name']}")
            found[station_id] = {
                "station_id": station_id,
                "mrc_ffw_station_code": meta["ffw_code"],
                "station_name": meta["source_name"],
                "river": meta["river"],
                "country": meta["country"],
                "mapping_status": "VERIFIED_OFFICIAL_CATALOG",
                "mapping_evidence": meta["mapping_evidence"],
                "observations": [
                    {"valid_date": day.isoformat(), "water_level_m": _parse_number(value)}
                    for day, value in zip(observed_dates, observed_values)
                ],
                "forecast": [
                    {"valid_date": day.isoformat(), "water_level_m": _parse_number(value)}
                    for day, value in zip(forecast_dates, forecast_values)
                ],
                "unit": "m",
                "vertical_datum": "MRC FFW station zero gauge; no conversion applied",
                "bulletin_zero_gauge_above_msl_m": _parse_number(values[2]) if len(values) > 2 else None,
                "minimum_water_level_m": _parse_number(values[3]) if len(values) > 3 else None,
                "source_url": meta["station_url"],
            }
    missing = [MRC_STATIONS[sid]["source_name"] for sid in MRC_STATIONS if sid not in found]
    if missing:
        raise ValueError("MRC bulletin is missing mapped station row(s): " + ", ".join(missing))

    current = (retrieved_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    payload = {
        "schema_version": 1,
        "source_type": "mrc_official_forecast",
        "source_name": "MRC Regional Flood and Drought Management Centre Weekly Bulletin",
        "source_url": BULLETIN_URL,
        "retrieved_at_utc": _utc_text(current),
        "issue_at_utc": None,
        "issue_date": None,
        "date_precision": "date_only",
        "observed_reference_dates": [day.isoformat() for day in observed_dates],
        "forecast_valid_from": min(forecast_dates).isoformat(),
        "forecast_valid_through": max(forecast_dates).isoformat(),
        "update_schedule": "daily during 1 June–31 October; weekly Monday during 1 November–31 May",
        "stations": found,
    }
    dataset = {key: value for key, value in payload.items() if key != "retrieved_at_utc"}
    payload["dataset_sha256"] = _sha256_bytes(_canonical_json(dataset))
    return payload


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _append_retrieval(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    key = (record.get("retrieved_at_utc", "")[:10], record.get("dataset_sha256"))
    if path.is_file():
        try:
            with path.open("r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        prior = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if (str(prior.get("retrieved_at_utc", ""))[:10], prior.get("dataset_sha256")) == key:
                        return
        except OSError:
            pass
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")


def _scheduled_update_due(now: datetime, previous: dict[str, Any] | None) -> bool:
    current = now.astimezone(timezone.utc)
    if not previous or not previous.get("retrieved_at_utc"):
        return True
    try:
        last = datetime.fromisoformat(str(previous["retrieved_at_utc"]).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return True
    if current.month in {6, 7, 8, 9, 10}:
        return current.date() > last.date()
    return current.weekday() == 0 and current.date() > last.date() or (current - last).total_seconds() >= 7 * 86400


def parse_station_page_context(html: str) -> dict[str, Any]:
    """Extract only explicitly printed station-page dates and zero-gauge metadata."""
    text = re.sub(r"<[^>]*>", " ", html)
    text = re.sub(r"\s+", " ", text)
    level = re.search(
        r"Water level on\s+(\d{4}-\d{2}-\d{2})\s+at\s+"
        r"(\d{1,2}:\d{2}\s*[AP]M)\s*=\s*([-+]?\d+(?:\.\d+)?)\s*m",
        text, re.IGNORECASE,
    )
    gauge = re.search(
        r"Zero gauge[^=]{0,80}=\s*([-+]?\d+(?:\.\d+)?)\s*m\s+above\s+MSL",
        text, re.IGNORECASE,
    )
    return {
        "status": "PARSED" if level or gauge else "NOT_PARSED",
        "displayed_level_date": level.group(1) if level else None,
        "displayed_level_time_text": level.group(2).upper() if level else None,
        "displayed_level_time_zone": None,
        "displayed_level_m": float(level.group(3)) if level else None,
        "station_page_zero_gauge_above_msl_m": float(gauge.group(1)) if gauge else None,
        "source_url": None,
        "date_time_is_not_utc": True,
    }


def _fetch(url: str, *, timeout: float = 25.0) -> bytes:
    request = Request(url, headers={
        "User-Agent": "Mekong-Signals-MRC-Forecast-Reader/1.0 (research; source attribution retained)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise URLError(f"MRC source returned HTTP {response.status}")
        content_type = str(response.headers.get("Content-Type", "")).casefold()
        if "html" not in content_type:
            raise ValueError(f"Expected the MRC bulletin HTML, got {content_type or 'unknown content type'}")
        return response.read()


def refresh_snapshot(
    repo_root: Path, *, now: datetime | None = None, force: bool = False,
    fetcher=None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    snapshot_path = repo_root / SNAPSHOT_RELATIVE
    previous = _load_json(snapshot_path)
    if not force and not _scheduled_update_due(current, previous):
        return {
            "status": "NOT_DUE", "source_type": "mrc_official_forecast",
            "last_retrieved_at_utc": previous.get("retrieved_at_utc") if previous else None,
            "next_schedule": "daily Jun-Oct; Monday Nov-May; retry after 7 days without success",
        }
    fetch = fetcher or _fetch
    try:
        raw = fetch(BULLETIN_URL)
        html = raw.decode("utf-8-sig", errors="strict")
        result = parse_bulletin(html, retrieved_at=current)
        result["source_html_sha256"] = _sha256_bytes(raw)
        for station_id, meta in MRC_STATIONS.items():
            station_raw = fetch(meta["station_url"])
            context = parse_station_page_context(station_raw.decode("utf-8-sig", errors="replace"))
            context["source_url"] = meta["station_url"]
            station = result["stations"][station_id]
            station["station_page_context"] = context
            page_level_matches = (
                context["displayed_level_date"]
                == station["observations"][-1]["valid_date"]
                and context["displayed_level_m"] is not None
                and station["observations"][-1]["water_level_m"] is not None
                and abs(context["displayed_level_m"] - station["observations"][-1]["water_level_m"]) <= 0.011
            )
            bulletin_gauge = station.get("bulletin_zero_gauge_above_msl_m")
            page_gauge = context.get("station_page_zero_gauge_above_msl_m")
            station["datum_crosscheck"] = {
                "status": "SOURCE_VALUES_DIFFER" if bulletin_gauge is not None and page_gauge is not None and abs(bulletin_gauge - page_gauge) > 0.0005 else "SOURCE_VALUES_MATCH_OR_INCOMPLETE",
                "bulletin_zero_gauge_above_msl_m": bulletin_gauge,
                "station_page_zero_gauge_above_msl_m": page_gauge,
                "level_reference_check": "MATCH" if page_level_matches else "UNVERIFIED_OR_DIFFERENT",
                "conversion_applied": False,
            }
        history_dir = snapshot_path.parent / "revisions"
        revision_path = history_dir / f"{result['dataset_sha256']}.json"
        is_revision = not revision_path.exists()
        if is_revision:
            _atomic_write_json(revision_path, result)
        _atomic_write_json(snapshot_path, result)
        record = {
            "retrieved_at_utc": result["retrieved_at_utc"],
            "dataset_sha256": result["dataset_sha256"],
            "source_html_sha256": result["source_html_sha256"],
            "revision_created": is_revision,
            "fetch_status": "OK",
        }
        _append_retrieval(snapshot_path.parent / "retrievals.jsonl", record)
        return {"status": "COMPLETE", "source_type": "mrc_official_forecast", **record}
    except Exception as exc:
        attempt = {
            "status": "SOURCE_ERROR", "attempted_at_utc": _utc_text(current),
            "error_type": type(exc).__name__, "source_url": BULLETIN_URL,
        }
        _atomic_write_json(snapshot_path.parent / "last_attempt.json", attempt)
        return {
            **attempt,
            "last_success_at_utc": previous.get("retrieved_at_utc") if previous else None,
            "last_dataset_sha256": previous.get("dataset_sha256") if previous else None,
        }


def _authorized_for_publication(rights_path: Path) -> tuple[bool, dict[str, Any]]:
    rights = _load_json(rights_path) or {}
    license_authorized = (
        rights.get("status") == "AUTHORIZED"
        and rights.get("public_distribution") is True
        and bool(str(rights.get("license_reference", "")).strip())
        and bool(str(rights.get("approved_at_utc", "")).strip())
    )
    attestation_authorized = (
        rights.get("status") == "AUTHORIZED"
        and rights.get("public_distribution") is True
        and rights.get("authorization_basis") == "USER_ATTESTATION"
        and bool(str(rights.get("attestation_reference", "")).strip())
        and bool(str(rights.get("approved_at_utc", "")).strip())
        and bool(str(rights.get("public_scope", "")).strip())
    )
    authorized = bool(license_authorized or attestation_authorized)
    return authorized, rights


def _freshness_status(snapshot: dict[str, Any], now: datetime) -> tuple[str, str | None]:
    try:
        valid_through = date.fromisoformat(str(snapshot["forecast_valid_through"]))
        retrieved = datetime.fromisoformat(str(snapshot["retrieved_at_utc"]).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        return "MISSING", "The source snapshot lacks a valid retrieval or forecast end date."
    current = now.astimezone(timezone.utc)
    if current.date() > valid_through:
        return "EXPIRED", "The MRC forecast validity period has ended."
    age_limit_days = 2 if current.month in {6, 7, 8, 9, 10} else 9
    if (current - retrieved).total_seconds() > age_limit_days * 86400:
        return "STALE", f"The MRC source snapshot is older than the {age_limit_days}-day seasonal freshness limit."
    return "CURRENT", None


def build_public_station_forecast(
    repo_root: Path, station_id: str, *, now: datetime | None = None,
    snapshot_path: Path | None = None, rights_path: Path | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    source = {
        "source_type": "mrc_official_forecast",
        "source_name": "MRC Regional Flood and Drought Management Centre Weekly Bulletin",
        "source_url": BULLETIN_URL,
        "station_id": station_id,
    }
    mapping = MRC_STATIONS.get(str(station_id))
    if mapping is None:
        return {
            **source, "status": "UNMAPPED",
            "reason": "No verified MRC FFW-to-telemetry station mapping is available for this station.",
            "issue_at_utc": None, "observations": [], "forecast": [],
        }
    source.update({
        "mrc_ffw_station_code": mapping["ffw_code"],
        "station_name": mapping["source_name"], "river": mapping["river"],
        "country": mapping["country"], "mapping_status": "VERIFIED_OFFICIAL_CATALOG",
        "mapping_evidence": mapping["mapping_evidence"],
    })
    rights_path = rights_path or repo_root / RIGHTS_MANIFEST_RELATIVE
    authorized, rights = _authorized_for_publication(rights_path)
    snapshot_path = snapshot_path or repo_root / SNAPSHOT_RELATIVE
    snapshot = _load_json(snapshot_path)
    if not authorized:
        return {
            **source, "status": "RIGHTS_PENDING",
            "reason": "Public redistribution permission for the MRC bulletin values is not recorded.",
            "rights_status": "REUSE_NOT_CONFIRMED",
            "rights_reference": MRC_2025_GUIDELINES_URL,
            "public_values_withheld": True,
            "retrieved_at_utc": snapshot.get("retrieved_at_utc") if snapshot else None,
            "issue_at_utc": None, "observations": [], "forecast": [],
        }
    if not snapshot:
        return {
            **source, "status": "MISSING",
            "reason": "No successful MRC bulletin snapshot is available.",
            "public_values_withheld": False,
            "issue_at_utc": None, "observations": [], "forecast": [],
        }
    station = snapshot.get("stations", {}).get(str(station_id))
    if not isinstance(station, dict):
        return {
            **source, "status": "MISSING",
            "reason": "The latest MRC bulletin does not include this mapped station.",
            "retrieved_at_utc": snapshot.get("retrieved_at_utc"),
            "public_values_withheld": False,
            "issue_at_utc": None, "observations": [], "forecast": [],
        }
    status, reason = _freshness_status(snapshot, current)
    return {
        **source, "status": status, "reason": reason,
        "rights_status": "USER_ATTESTED" if rights.get("authorization_basis") == "USER_ATTESTATION" else "AUTHORIZED",
        "authorization_basis": rights.get("authorization_basis", "LICENSE"),
        "authorization_reference": rights.get("attestation_reference") or rights.get("license_reference"),
        "retrieved_at_utc": snapshot.get("retrieved_at_utc"),
        "issue_at_utc": snapshot.get("issue_at_utc"),
        "issue_date": snapshot.get("issue_date"),
        "date_precision": snapshot.get("date_precision"),
        "observed_reference_dates": snapshot.get("observed_reference_dates", []),
        "forecast_valid_from": snapshot.get("forecast_valid_from"),
        "forecast_valid_through": snapshot.get("forecast_valid_through"),
        "unit": station.get("unit"),
        "vertical_datum": station.get("vertical_datum"),
        "bulletin_zero_gauge_above_msl_m": station.get("bulletin_zero_gauge_above_msl_m"),
        "observations": station.get("observations", []),
        "forecast": station.get("forecast", []),
        "public_values_withheld": False,
        "warning": "Do not combine with the Mekong Signals research forecast without verified datum conversion.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect the official MRC FFW weekly bulletin on Windows")
    parser.add_argument("action", choices=("refresh",))
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--force", action="store_true", help="fetch now even when the seasonal schedule is not due")
    args = parser.parse_args(argv)
    result = refresh_snapshot(args.repo_root.resolve(), force=args.force)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0 if result["status"] in {"COMPLETE", "NOT_DUE"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
