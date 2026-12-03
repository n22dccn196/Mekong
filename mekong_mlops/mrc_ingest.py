"""MRC public RFDMC bulletin parser and local, idempotent replay store.

This source is a date-only bulletin. It is deliberately kept separate from the
timestamped HYCOS telemetry contract and must not be used to train sub-daily
models or to claim measured uncertainty bands.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

BULLETIN_URL = "https://ffw.mrcmekong.org/bulletin.php"
TELEMETRY_URL = "UNVERIFIED_NOT_CONFIGURED"
# Public Swagger documents Hydromet routes, but live HYCOS access and rights are not verified.
HYDROMET_API_BASE = "https://data-services.mrcmekong.org"
DB_DEFAULT = Path("artifacts/mrc/mrc.sqlite3")
MAX_BULLETIN_BYTES = 5_000_000

# Public RFDMC forecast-page scope: 22 mainstream points plus Jinghong as an
# upstream observation input. This is not the 45-station HYCOS telemetry list.
STATIONS: tuple[dict[str, str], ...] = (
    {"station_id": "JIN", "station_name": "Jinghong", "role": "upstream_observation"},
    {"station_id": "CSA", "station_name": "Chiang Saen", "role": "forecast_point"},
    {"station_id": "LUA", "station_name": "Luang Prabang", "role": "forecast_point"},
    {"station_id": "CKH", "station_name": "Chiang Khan", "role": "forecast_point"},
    {"station_id": "VIE", "station_name": "Vientiane", "role": "forecast_point"},
    {"station_id": "NON", "station_name": "Nongkhai", "role": "forecast_point"},
    {"station_id": "PAK", "station_name": "Paksane", "role": "forecast_point"},
    {"station_id": "NAK", "station_name": "Nakhon Phanom", "role": "forecast_point"},
    {"station_id": "THA", "station_name": "Thakhek", "role": "forecast_point"},
    {"station_id": "MUK", "station_name": "Mukdahan", "role": "forecast_point"},
    {"station_id": "SAV", "station_name": "Savannakhet", "role": "forecast_point"},
    {"station_id": "KHO", "station_name": "Khong Chiam", "role": "forecast_point"},
    {"station_id": "PKS", "station_name": "Pakse", "role": "forecast_point"},
    {"station_id": "STR", "station_name": "Stung Treng", "role": "forecast_point"},
    {"station_id": "KRA", "station_name": "Kratie", "role": "forecast_point"},
    {"station_id": "KOM", "station_name": "Kompong Cham", "role": "forecast_point"},
    {"station_id": "PPB", "station_name": "Phnom Penh (Bassac)", "role": "forecast_point"},
    {"station_id": "PPP", "station_name": "Phnom Penh Port", "role": "forecast_point"},
    {"station_id": "KOH", "station_name": "Koh Khel (Bassac)", "role": "forecast_point"},
    {"station_id": "NEA", "station_name": "Neak Luong", "role": "forecast_point"},
    {"station_id": "PRE", "station_name": "Prek Kdam (Tonle Sap)", "role": "forecast_point"},
    {"station_id": "TCH", "station_name": "Tan Chau", "role": "forecast_point"},
    {"station_id": "CDO", "station_name": "Chau Doc (Bassac)", "role": "forecast_point"},
)


def _name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


_NAME_TO_STATION: dict[str, dict[str, str]] = {}
for _station in STATIONS:
    _NAME_TO_STATION[_name_key(_station["station_name"])] = _station
for _alias, _code in {
    "jinghong": "JIN",
    "stungtreng": "STR",
    "kohkhel": "KOH",
    "prekdam": "PRE",
}.items():
    _station = next(row for row in STATIONS if row["station_id"] == _code)
    _NAME_TO_STATION[_name_key(_alias)] = _station


class _TableReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._table_depth = 0
        self._rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._rows = []
        elif self._table_depth == 1 and tag == "tr":
            self._row = []
        elif self._table_depth == 1 and tag in {"td", "th"} and self._row is not None:
            self._cell_parts = []
        elif self._table_depth == 1 and tag == "br" and self._cell_parts is not None:
            self._cell_parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._table_depth == 1 and tag in {"td", "th"} and self._cell_parts is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell_parts)).strip()
            if self._row is not None:
                self._row.append(text)
            self._cell_parts = None
        elif self._table_depth == 1 and tag == "tr" and self._row is not None:
            if self._row:
                self._rows.append(self._row)
            self._row = None
        elif tag == "table" and self._table_depth:
            self._table_depth -= 1
            if self._table_depth == 0:
                self.tables.append(self._rows)


def _number(value: str | None) -> float | None:
    if value is None or value.strip() in {"", "-", "—", "–", "NA", "N/A"}:
        return None
    try:
        number = float(value.replace(",", "").strip())
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


def _parse_date(value: str) -> date | None:
    value = value.strip()
    for fmt in ("%d/%m/%Y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def source_cadence_for(report_date: date) -> str:
    return "daily_jun_oct" if 6 <= report_date.month <= 10 else "weekly_monday_nov_may"


def parse_bulletin_html(
    content: str | bytes,
    *,
    retrieved_at_utc: datetime | None = None,
    source_url: str = BULLETIN_URL,
    source_type: str = "public_bulletin_replay",
) -> dict[str, Any]:
    """Parse one public bulletin without inventing a measurement time or zone."""
    if isinstance(content, bytes):
        if len(content) > MAX_BULLETIN_BYTES:
            raise ValueError("MRC bulletin exceeds the configured 5 MB safety cap")
        text = content.decode("utf-8-sig", errors="replace")
    else:
        text = content
        if len(text.encode("utf-8")) > MAX_BULLETIN_BYTES:
            raise ValueError("MRC bulletin exceeds the configured 5 MB safety cap")

    if source_type not in {"public_bulletin_replay", "public_bulletin_fetch"}:
        raise ValueError("source_type must distinguish a public bulletin replay from a public bulletin fetch")
    reader = _TableReader()
    reader.feed(text)
    header_info: tuple[list[list[str]], int] | None = None
    for table in reader.tables:
        for index, row in enumerate(table):
            joined = " ".join(row).casefold()
            if "location" in joined and "observed w." in joined and "forecasted water" in joined:
                header_info = table, index
                break
        if header_info:
            break
    if header_info is None:
        raise ValueError("No RFDMC bulletin table with observed and forecast water-level headers was found")

    table, header_index = header_info
    if header_index + 1 >= len(table):
        raise ValueError("RFDMC bulletin date header is missing")
    date_cells = table[header_index + 1]
    if len(date_cells) < 5:
        raise ValueError("RFDMC bulletin does not contain an observed-date column")
    report_date = _parse_date(date_cells[4])
    if report_date is None:
        raise ValueError("RFDMC observed report date is missing or unrecognized")

    forecast_dates = [_parse_date(value) for value in date_cells[5:]]
    records_by_code: dict[str, dict[str, Any]] = {}
    unmapped_station_rows: list[str] = []
    for row in table[header_index + 2 :]:
        if not row:
            continue
        station = _NAME_TO_STATION.get(_name_key(row[0]))
        if station is None:
            continue
        code = station["station_id"]
        observed = _number(row[4] if len(row) > 4 else None)
        forecasts = []
        for position, target_date in enumerate(forecast_dates, start=5):
            if target_date is None or position >= len(row):
                continue
            value = _number(row[position])
            if value is not None:
                forecasts.append(
                    {"target_date": target_date.isoformat(), "water_level_m": value}
                )
        records_by_code[code] = {
            **station,
            "report_date": report_date.isoformat(),
            "reported_water_level_m": observed,
            "observation_status": "AVAILABLE" if observed is not None else "NO_VALUE",
            "published_forecasts": forecasts,
            "published_forecast_status": "AVAILABLE" if forecasts else "NO_VALUE",
        }

    records = []
    for station in STATIONS:
        records.append(
            records_by_code.get(
                station["station_id"],
                {
                    **station,
                    "report_date": report_date.isoformat(),
                    "reported_water_level_m": None,
                    "observation_status": "NO_ROW",
                    "published_forecasts": [],
                    "published_forecast_status": "NO_ROW",
                },
            )
        )

    retrieved = retrieved_at_utc or datetime.now(timezone.utc)
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    retrieved = retrieved.astimezone(timezone.utc)
    return {
        "source_id": "mrc_rfdmc_public_bulletin",
        "source_url": source_url,
        "source_type": source_type,
        "retrieved_at_utc": retrieved.isoformat(),
        "report_date": report_date.isoformat(),
        "source_cadence": source_cadence_for(report_date),
        "unit": "m",
        "measurement_time_semantics": "date-only; exact observation time and timezone are UNKNOWN",
        "scope": "23 RFDMC public-page points: 22 forecast points plus Jinhong upstream observation",
        "records": records,
        "station_count_in_scope": len(STATIONS),
        "station_rows_found": len(records_by_code),
        "observations_available": sum(r["observation_status"] == "AVAILABLE" for r in records),
        "stations_with_published_forecast": sum(
            r["published_forecast_status"] == "AVAILABLE" for r in records
        ),
    }


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    path = path.resolve()
    if readonly:
        if not path.exists():
            raise FileNotFoundError(path)
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


class BulletinStore:
    """SQLite store for date-only bulletin values and their receive timestamps."""

    def __init__(self, path: Path = DB_DEFAULT, *, readonly: bool = False) -> None:
        self.path = path
        self.readonly = readonly
        if not readonly:
            self.initialize()

    def initialize(self) -> None:
        with _connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS bulletin_observations (
                    station_id TEXT NOT NULL,
                    station_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    report_date TEXT NOT NULL,
                    water_level_m REAL,
                    observation_status TEXT NOT NULL,
                    first_received_at_utc TEXT NOT NULL,
                    last_received_at_utc TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    PRIMARY KEY (station_id, report_date)
                );
                CREATE TABLE IF NOT EXISTS bulletin_forecasts (
                    station_id TEXT NOT NULL,
                    issue_date TEXT NOT NULL,
                    target_date TEXT NOT NULL,
                    water_level_m REAL NOT NULL,
                    first_received_at_utc TEXT NOT NULL,
                    last_received_at_utc TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    PRIMARY KEY (station_id, issue_date, target_date)
                );
                CREATE TABLE IF NOT EXISTS source_sync (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    retrieved_at_utc TEXT NOT NULL,
                    report_date TEXT,
                    source_cadence TEXT,
                    status TEXT NOT NULL,
                    http_status INTEGER,
                    error_type TEXT,
                    source_url TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'public_bulletin_replay',
                    duplicate_count INTEGER NOT NULL DEFAULT 0,
                    late_count INTEGER NOT NULL DEFAULT 0,
                    correction_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS telemetry_observations (
                    station_id TEXT NOT NULL,
                    observed_at_utc TEXT NOT NULL,
                    water_level_m REAL NOT NULL,
                    first_received_at_utc TEXT NOT NULL,
                    last_received_at_utc TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    PRIMARY KEY (station_id, observed_at_utc)
                );
                CREATE TABLE IF NOT EXISTS telemetry_sync (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    retrieved_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL,
                    http_status INTEGER,
                    error_type TEXT,
                    source_url TEXT NOT NULL,
                    station_id TEXT,
                    latest_observed_at_utc TEXT
                );
                CREATE TABLE IF NOT EXISTS real_forecasts (
                    forecast_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    origin_at_utc TEXT NOT NULL,
                    target_at_utc TEXT NOT NULL,
                    horizon_minutes INTEGER NOT NULL,
                    model_version TEXT NOT NULL,
                    data_version TEXT NOT NULL,
                    predicted_water_level_m REAL NOT NULL,
                    prediction_intervals_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    actual_water_level_m REAL,
                    error_m REAL,
                    absolute_error_m REAL,
                    squared_error_m REAL,
                    covered_80 INTEGER,
                    covered_95 INTEGER,
                    scored_at_utc TEXT,
                    UNIQUE (station_id, origin_at_utc, target_at_utc, model_version)
                );
                """
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(source_sync)")}
            if "source_type" not in columns:
                db.execute("ALTER TABLE source_sync ADD COLUMN source_type TEXT NOT NULL DEFAULT 'public_bulletin_replay'")
            db.execute(
                "UPDATE source_sync SET source_type='public_bulletin_fetch' "
                "WHERE source_type='public_bulletin_live'"
            )
            telemetry_columns = {row["name"] for row in db.execute("PRAGMA table_info(telemetry_sync)")}
            if "station_id" not in telemetry_columns:
                db.execute("ALTER TABLE telemetry_sync ADD COLUMN station_id TEXT")
            if "latest_observed_at_utc" not in telemetry_columns:
                db.execute("ALTER TABLE telemetry_sync ADD COLUMN latest_observed_at_utc TEXT")

    def store_snapshot(
        self, snapshot: dict[str, Any], *, http_status: int = 200
    ) -> dict[str, int]:
        if self.readonly:
            raise PermissionError("BulletinStore is read-only")
        received = snapshot["retrieved_at_utc"]
        report_date = snapshot["report_date"]
        duplicates = late = corrections = inserted = 0
        with _connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            for row in snapshot["records"]:
                old = db.execute(
                    "SELECT water_level_m FROM bulletin_observations WHERE station_id=? AND report_date=?",
                    (row["station_id"], report_date),
                ).fetchone()
                latest = db.execute(
                    "SELECT MAX(report_date) AS latest FROM bulletin_observations WHERE station_id=?",
                    (row["station_id"],),
                ).fetchone()["latest"]
                if latest is not None and report_date < latest:
                    late += 1
                if old is None:
                    inserted += int(row["reported_water_level_m"] is not None)
                    db.execute(
                        """INSERT INTO bulletin_observations
                        (station_id,station_name,role,report_date,water_level_m,observation_status,
                         first_received_at_utc,last_received_at_utc,source_url)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                        (
                            row["station_id"], row["station_name"], row["role"], report_date,
                            row["reported_water_level_m"], row["observation_status"], received,
                            received, snapshot["source_url"],
                        ),
                    )
                elif old["water_level_m"] == row["reported_water_level_m"]:
                    duplicates += 1
                    db.execute(
                        """UPDATE bulletin_observations SET last_received_at_utc=?, observation_status=?,
                        source_url=? WHERE station_id=? AND report_date=?""",
                        (received, row["observation_status"], snapshot["source_url"], row["station_id"], report_date),
                    )
                else:
                    corrections += 1
                    db.execute(
                        """UPDATE bulletin_observations SET water_level_m=?, observation_status=?,
                        last_received_at_utc=?, source_url=? WHERE station_id=? AND report_date=?""",
                        (row["reported_water_level_m"], row["observation_status"], received,
                         snapshot["source_url"], row["station_id"], report_date),
                    )
                for forecast in row["published_forecasts"]:
                    db.execute(
                        """INSERT INTO bulletin_forecasts
                        (station_id,issue_date,target_date,water_level_m,first_received_at_utc,last_received_at_utc,source_url)
                        VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(station_id,issue_date,target_date) DO UPDATE SET
                        water_level_m=excluded.water_level_m,last_received_at_utc=excluded.last_received_at_utc,
                        source_url=excluded.source_url""",
                        (
                            row["station_id"], report_date, forecast["target_date"],
                            forecast["water_level_m"], received, received, snapshot["source_url"],
                        ),
                    )
            db.execute(
                """INSERT INTO source_sync
                (retrieved_at_utc,report_date,source_cadence,status,http_status,error_type,source_url,source_type,
                 duplicate_count,late_count,correction_count)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    received, report_date, snapshot["source_cadence"], "SUCCESS", http_status, None,
                    snapshot["source_url"], snapshot["source_type"], duplicates, late, corrections,
                ),
            )
            db.commit()
        return {"inserted": inserted, "duplicates": duplicates, "late": late, "corrections": corrections}

    def record_failure(
        self, *, error_type: str, retrieved_at_utc: datetime | None = None, http_status: int | None = None,
        source_type: str = "public_bulletin_fetch",
    ) -> None:
        if self.readonly:
            raise PermissionError("BulletinStore is read-only")
        received = (retrieved_at_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        with _connect(self.path) as db:
            db.execute(
                """INSERT INTO source_sync
                (retrieved_at_utc,status,http_status,error_type,source_url,source_type)
                VALUES (?,'FAILED',?,?,?,?)""",
                (received, http_status, error_type, BULLETIN_URL, source_type),
            )

    def status(self, *, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if not self.path.exists():
            return {
                "source_id": "mrc_rfdmc_public_bulletin",
                "upstream_status": "NOT_FETCHED",
                "last_success_at_utc": None,
                "latest_report_date": None,
                "measurement_age_days": None,
                "freshness": "NO_DATA",
                "forecast_generation_allowed": False,
            }
        with _connect(self.path, readonly=True) as db:
            latest = db.execute(
                """SELECT * FROM source_sync WHERE status='SUCCESS'
                ORDER BY retrieved_at_utc DESC,id DESC LIMIT 1"""
            ).fetchone()
            latest_report = db.execute(
                """SELECT * FROM source_sync WHERE status='SUCCESS'
                ORDER BY report_date DESC,retrieved_at_utc DESC,id DESC LIMIT 1"""
            ).fetchone()
            failed = db.execute(
                """SELECT * FROM source_sync WHERE status='FAILED'
                ORDER BY retrieved_at_utc DESC,id DESC LIMIT 1"""
            ).fetchone()
        if latest is None:
            return {
                "source_id": "mrc_rfdmc_public_bulletin",
                "upstream_status": "FAILED" if failed else "NOT_FETCHED",
                "last_error_type": failed["error_type"] if failed else None,
                "last_failure_at_utc": failed["retrieved_at_utc"] if failed else None,
                "last_success_at_utc": None,
                "latest_report_date": None,
                "measurement_age_days": None,
                "freshness": "NO_DATA",
                "forecast_generation_allowed": False,
            }
        latest_report = latest_report or latest
        report_date = date.fromisoformat(latest_report["report_date"])
        age_days = (now.astimezone(timezone.utc).date() - report_date).days
        expected_max = 2 if report_date.month in range(6, 11) else 8
        freshness = "STALE" if age_days > expected_max else "DELAYED" if age_days > 1 else "CURRENT"
        upstream_status = "ERROR_LAST_FETCH" if failed and failed["retrieved_at_utc"] > latest["retrieved_at_utc"] else "OK"
        return {
            "source_id": "mrc_rfdmc_public_bulletin",
            "source_url": latest_report["source_url"],
            "source_type": latest_report["source_type"],
            "upstream_status": upstream_status,
            "last_error_type": failed["error_type"] if upstream_status != "OK" and failed else None,
            "last_failure_at_utc": failed["retrieved_at_utc"] if failed else None,
            "last_success_at_utc": latest["retrieved_at_utc"],
            "latest_report_date": latest_report["report_date"],
            "source_cadence": latest_report["source_cadence"],
            "measurement_age_days": age_days,
            "max_age_days_for_source_cadence": expected_max,
            "freshness": freshness,
            "measurement_time_semantics": "date-only; exact observation time and timezone are UNKNOWN",
            "forecast_generation_allowed": False,
            "forecast_block_reason": "No authorized timestamped telemetry or eligible daily training series is available.",
        }

    def latest_observations(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with _connect(self.path, readonly=True) as db:
            rows = db.execute(
                """SELECT o.* FROM bulletin_observations o
                JOIN (SELECT station_id,MAX(report_date) AS latest_date FROM bulletin_observations
                      GROUP BY station_id) x
                ON o.station_id=x.station_id AND o.report_date=x.latest_date
                ORDER BY o.station_id"""
            ).fetchall()
        return [dict(row) for row in rows]

    def history(self, station_id: str, *, limit: int = 365) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with _connect(self.path, readonly=True) as db:
            rows = db.execute(
                """SELECT * FROM bulletin_observations WHERE station_id=? AND water_level_m IS NOT NULL
                ORDER BY report_date DESC LIMIT ?""",
                (station_id, max(1, min(int(limit), 3650))),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def published_forecasts(self, station_id: str, *, issue_date: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with _connect(self.path, readonly=True) as db:
            if issue_date:
                rows = db.execute(
                    """SELECT * FROM bulletin_forecasts WHERE station_id=? AND issue_date=?
                    ORDER BY target_date""",
                    (station_id, issue_date),
                ).fetchall()
            else:
                rows = db.execute(
                    """SELECT f.* FROM bulletin_forecasts f JOIN
                    (SELECT station_id,MAX(issue_date) AS latest FROM bulletin_forecasts GROUP BY station_id) x
                    ON f.station_id=x.station_id AND f.issue_date=x.latest
                    WHERE f.station_id=? ORDER BY f.target_date""",
                    (station_id,),
                ).fetchall()
        return [dict(row) for row in rows]

    def record_telemetry_sync(
        self, *, status: str, retrieved_at_utc: datetime | None = None,
        http_status: int | None = None, error_type: str | None = None,
        source_url: str = TELEMETRY_URL, station_id: str | None = None,
        latest_observed_at_utc: datetime | str | None = None,
    ) -> None:
        if self.readonly:
            raise PermissionError("BulletinStore is read-only")
        if status not in {"OK", "FAILED", "BLOCKED_AUTH"}:
            raise ValueError("invalid telemetry sync status")
        retrieved = self._timestamp_utc(retrieved_at_utc or datetime.now(timezone.utc))
        latest_observed = (
            self._timestamp_utc(latest_observed_at_utc)
            if latest_observed_at_utc is not None
            else None
        )
        with _connect(self.path) as db:
            db.execute(
                """INSERT INTO telemetry_sync
                (retrieved_at_utc,status,http_status,error_type,source_url,station_id,latest_observed_at_utc)
                VALUES (?,?,?,?,?,?,?)""",
                (retrieved, status, http_status, error_type, source_url, station_id, latest_observed),
            )

    def telemetry_status(
        self, *, frequency_minutes: int = 15, now: datetime | None = None,
        station_id: str | None = None,
    ) -> dict[str, Any]:
        if frequency_minutes <= 0:
            raise ValueError("frequency_minutes must be positive")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if not self.path.exists():
            return {"upstream_status": "NOT_FETCHED", "freshness": "NO_DATA",
                    "forecast_generation_allowed": False, "latest_observation": None}
        try:
            with _connect(self.path, readonly=True) as db:
                if station_id is None:
                    sync = db.execute(
                        "SELECT * FROM telemetry_sync ORDER BY retrieved_at_utc DESC,id DESC LIMIT 1"
                    ).fetchone()
                else:
                    sync = db.execute(
                        """SELECT * FROM telemetry_sync WHERE station_id=? OR station_id IS NULL
                        ORDER BY retrieved_at_utc DESC,id DESC LIMIT 1""",
                        (station_id,),
                    ).fetchone()
                if station_id is None:
                    observation = db.execute(
                        """SELECT * FROM telemetry_observations
                        ORDER BY observed_at_utc DESC,station_id LIMIT 1"""
                    ).fetchone()
                else:
                    observation = db.execute(
                        """SELECT * FROM telemetry_observations WHERE station_id=?
                        ORDER BY observed_at_utc DESC LIMIT 1""",
                        (station_id,),
                    ).fetchone()
        except sqlite3.OperationalError:
            return {"upstream_status": "NOT_AUTHORIZED", "freshness": "NO_DATA",
                    "forecast_generation_allowed": False, "latest_observation": None}
        if observation is None:
            return {"upstream_status": sync["status"] if sync else "NOT_FETCHED",
                    "last_error_type": sync["error_type"] if sync and sync["status"] != "OK" else None,
                    "last_sync_at_utc": sync["retrieved_at_utc"] if sync else None,
                    "freshness": "NO_DATA", "forecast_generation_allowed": False,
                    "latest_observation": None}
        observed_at = datetime.fromisoformat(observation["observed_at_utc"])
        age_seconds = (now.astimezone(timezone.utc) - observed_at).total_seconds()
        max_age_seconds = frequency_minutes * 60 * 2
        if age_seconds < -60:
            freshness = "INVALID_FUTURE_TIMESTAMP"
        elif age_seconds > max_age_seconds:
            freshness = "STALE"
        elif age_seconds > frequency_minutes * 60:
            freshness = "DELAYED"
        else:
            freshness = "CURRENT"
        sync_is_error = bool(sync and sync["status"] != "OK")
        sync_at = datetime.fromisoformat(sync["retrieved_at_utc"]) if sync else None
        sync_age_seconds = (now.astimezone(timezone.utc) - sync_at).total_seconds() if sync_at else None
        observation_received = datetime.fromisoformat(observation["last_received_at_utc"])
        sync_is_stale = bool(
            sync_at is not None
            and (sync_age_seconds < -60 or sync_age_seconds > max_age_seconds or sync_at < observation_received)
        )
        allowed = bool(
            sync and sync["status"] == "OK" and not sync_is_stale
            and freshness in {"CURRENT", "DELAYED"}
        )
        upstream_status = (
            "ERROR_LAST_FETCH" if sync_is_error else
            "STALE_SYNC" if sync_is_stale else
            "OK" if sync else "NOT_FETCHED"
        )
        return {
            "upstream_status": upstream_status,
            "last_error_type": sync["error_type"] if sync_is_error else None,
            "last_sync_at_utc": sync["retrieved_at_utc"] if sync else None,
            "sync_age_seconds": sync_age_seconds,
            "freshness": freshness,
            "measurement_age_seconds": age_seconds,
            "max_age_seconds": max_age_seconds,
            "latest_observation": dict(observation),
            "forecast_generation_allowed": allowed,
            "forecast_block_reason": None if allowed else "authorized timestamped telemetry is absent, stale, future-dated, or the latest source sync failed or is stale",
        }

    def telemetry_live_proof(
        self, station_id: str, *, frequency_minutes: int = 15,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Require successive authorized pulls to report newer measurements."""
        if frequency_minutes <= 0:
            raise ValueError("frequency_minutes must be positive")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if not self.path.exists():
            return {"live_verified": False, "reason": "NO_DATABASE", "station_id": station_id}
        try:
            with _connect(self.path, readonly=True) as db:
                rows = db.execute(
                    """SELECT * FROM telemetry_sync WHERE station_id=?
                    ORDER BY retrieved_at_utc DESC,id DESC LIMIT 2""",
                    (station_id,),
                ).fetchall()
                if len(rows) == 2:
                    present = [
                        db.execute(
                            """SELECT 1 FROM telemetry_observations
                            WHERE station_id=? AND observed_at_utc=?""",
                            (station_id, row["latest_observed_at_utc"]),
                        ).fetchone() is not None
                        for row in rows
                    ]
                else:
                    present = []
        except sqlite3.OperationalError:
            return {"live_verified": False, "reason": "LIVE_PROOF_SCHEMA_MISSING", "station_id": station_id}
        if len(rows) != 2:
            return {"live_verified": False, "reason": "TWO_SUCCESSIVE_PULLS_REQUIRED", "station_id": station_id}
        if any(row["status"] != "OK" for row in rows):
            return {"live_verified": False, "reason": "LATEST_PULL_NOT_SUCCESSFUL", "station_id": station_id}
        if any(not row["latest_observed_at_utc"] for row in rows):
            return {"live_verified": False, "reason": "PULL_HAS_NO_MEASUREMENT_TIMESTAMP", "station_id": station_id}
        if not all(present):
            return {"live_verified": False, "reason": "PULL_MEASUREMENT_NOT_STORED", "station_id": station_id}
        try:
            newer_pull = datetime.fromisoformat(rows[0]["retrieved_at_utc"])
            older_pull = datetime.fromisoformat(rows[1]["retrieved_at_utc"])
            newer_measurement = datetime.fromisoformat(rows[0]["latest_observed_at_utc"])
            older_measurement = datetime.fromisoformat(rows[1]["latest_observed_at_utc"])
        except (TypeError, ValueError):
            return {"live_verified": False, "reason": "INVALID_PULL_TIMESTAMP", "station_id": station_id}
        if newer_pull <= older_pull or newer_measurement <= older_measurement:
            return {"live_verified": False, "reason": "NO_NEW_MEASUREMENT_ACROSS_PULLS", "station_id": station_id}
        current = now.astimezone(timezone.utc)
        max_age = timedelta(minutes=frequency_minutes * 2)
        pull_age = current - newer_pull.astimezone(timezone.utc)
        measurement_age = current - newer_measurement.astimezone(timezone.utc)
        if pull_age < timedelta(seconds=-60) or pull_age > max_age:
            return {"live_verified": False, "reason": "LATEST_PULL_STALE_OR_FUTURE", "station_id": station_id}
        if measurement_age < timedelta(seconds=-60) or measurement_age > max_age:
            return {"live_verified": False, "reason": "LATEST_MEASUREMENT_STALE_OR_FUTURE", "station_id": station_id}
        if newer_measurement > newer_pull + timedelta(seconds=60):
            return {"live_verified": False, "reason": "MEASUREMENT_AFTER_RECEIVE_TIME", "station_id": station_id}
        return {
            "live_verified": True,
            "reason": None,
            "station_id": station_id,
            "successful_pulls": 2,
            "latest_observed_at_utc": newer_measurement.astimezone(timezone.utc).isoformat(),
            "latest_received_at_utc": newer_pull.astimezone(timezone.utc).isoformat(),
        }

    @staticmethod
    def _timestamp_utc(value: datetime | str) -> str:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timestamp must include a timezone offset")
        return parsed.astimezone(timezone.utc).isoformat()

    def record_real_forecast(
        self, prediction: dict[str, Any], *, allowed_station_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        if self.readonly:
            raise PermissionError("BulletinStore is read-only")
        if prediction.get("source_type") != "real":
            raise ValueError("Only real MRC model forecasts are recorded in the MRC score ledger")
        station_id = str(prediction.get("station_id", "")).strip()
        permitted = {row["station_id"] for row in STATIONS} if allowed_station_ids is None else allowed_station_ids
        if station_id not in permitted:
            raise ValueError("station_id is outside the authorized forecast scope")
        origin = self._timestamp_utc(prediction["forecast_at"])
        target = self._timestamp_utc(prediction["target_at"])
        horizon = int(prediction["forecast_horizon_minutes"])
        if horizon <= 0 or (datetime.fromisoformat(target) - datetime.fromisoformat(origin)).total_seconds() != horizon * 60:
            raise ValueError("forecast horizon does not match origin and target timestamps")
        version = str(prediction["model_version"])
        data_version = str(prediction["data_version"])
        predicted = float(prediction["predicted_water_level"])
        intervals = prediction.get("prediction_intervals", {})
        now = datetime.now(timezone.utc).isoformat()
        with _connect(self.path) as db:
            cur = db.execute(
                """INSERT INTO real_forecasts
                (station_id,origin_at_utc,target_at_utc,horizon_minutes,model_version,data_version,
                 predicted_water_level_m,prediction_intervals_json,created_at_utc)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(station_id,origin_at_utc,target_at_utc,model_version) DO NOTHING""",
                (station_id, origin, target, horizon, version, data_version, predicted, json.dumps(intervals), now),
            )
            row = db.execute(
                """SELECT forecast_id FROM real_forecasts
                WHERE station_id=? AND origin_at_utc=? AND target_at_utc=? AND model_version=?""",
                (station_id, origin, target, version),
            ).fetchone()
        return {"forecast_id": int(row["forecast_id"]), "inserted": cur.rowcount == 1}

    def latest_telemetry_observation(self, station_id: str) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with _connect(self.path, readonly=True) as db:
            row = db.execute(
                """SELECT * FROM telemetry_observations WHERE station_id=?
                ORDER BY observed_at_utc DESC LIMIT 1""",
                (station_id,),
            ).fetchone()
        return dict(row) if row else None

    def telemetry_history(
        self, station_id: str, *, limit: int, allowed_station_ids: set[str],
    ) -> list[dict[str, Any]]:
        """Read normalized station history inside a caller-verified rights scope."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ValueError("limit must be an integer from 1 to 10000")
        if station_id not in allowed_station_ids:
            raise ValueError("station_id is outside the authorized telemetry scope")
        if not self.path.exists():
            return []
        with _connect(self.path, readonly=True) as db:
            rows = db.execute(
                """SELECT station_id,observed_at_utc,water_level_m
                FROM telemetry_observations WHERE station_id=?
                ORDER BY observed_at_utc DESC LIMIT ?""",
                (station_id, limit),
            ).fetchall()
        return [
            {
                "station_id": row["station_id"],
                "timestamp": row["observed_at_utc"],
                "water_level": float(row["water_level_m"]),
                "unit": "m",
            }
            for row in reversed(rows)
        ]

    def ingest_timestamped_observation(
        self, *, station_id: str, observed_at: datetime | str, water_level: float, unit: str,
        received_at_utc: datetime | None = None, source_url: str = TELEMETRY_URL,
        allowed_station_ids: set[str] | None = None,
    ) -> dict[str, int]:
        """Store authorized timestamped telemetry and score forecasts when labels arrive."""
        if self.readonly:
            raise PermissionError("BulletinStore is read-only")
        permitted = {row["station_id"] for row in STATIONS} if allowed_station_ids is None else allowed_station_ids
        if station_id not in permitted:
            raise ValueError("station_id is outside the authorized telemetry scope")
        observed = self._timestamp_utc(observed_at)
        received = self._timestamp_utc(received_at_utc or datetime.now(timezone.utc))
        factor = {"m": 1.0, "meter": 1.0, "meters": 1.0, "cm": 0.01, "mm": 0.001}.get(unit.strip().lower())
        if factor is None:
            raise ValueError("unsupported water-level unit")
        level = float(water_level) * factor
        if not (level == level and abs(level) != float("inf")):
            raise ValueError("water level must be finite")
        with _connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT water_level_m FROM telemetry_observations WHERE station_id=? AND observed_at_utc=?",
                (station_id, observed),
            ).fetchone()
            latest = db.execute(
                "SELECT MAX(observed_at_utc) AS latest FROM telemetry_observations WHERE station_id=?",
                (station_id,),
            ).fetchone()["latest"]
            late = int(latest is not None and observed < latest)
            duplicate = int(old is not None and float(old["water_level_m"]) == level)
            correction = int(old is not None and not duplicate)
            if old is None:
                db.execute(
                    """INSERT INTO telemetry_observations
                    (station_id,observed_at_utc,water_level_m,first_received_at_utc,last_received_at_utc,source_url)
                    VALUES (?,?,?,?,?,?)""",
                    (station_id, observed, level, received, received, source_url),
                )
            elif correction:
                db.execute(
                    """UPDATE telemetry_observations SET water_level_m=?,last_received_at_utc=?,source_url=?
                    WHERE station_id=? AND observed_at_utc=?""",
                    (level, received, source_url, station_id, observed),
                )
            else:
                db.execute(
                    """UPDATE telemetry_observations SET last_received_at_utc=?,source_url=?
                    WHERE station_id=? AND observed_at_utc=?""",
                    (received, source_url, station_id, observed),
                )
            forecasts = db.execute(
                """SELECT * FROM real_forecasts WHERE station_id=? AND target_at_utc=?""",
                (station_id, observed),
            ).fetchall()
            scored = 0
            for forecast in forecasts:
                error = float(forecast["predicted_water_level_m"]) - level
                intervals = json.loads(forecast["prediction_intervals_json"])
                covered = {}
                for nominal in ("80", "95"):
                    band = intervals.get(nominal)
                    if band and band.get("status") == "VERIFIED" and band.get("display_allowed") is True:
                        covered[nominal] = int(float(band["lower_m"]) <= level <= float(band["upper_m"]))
                    else:
                        covered[nominal] = None
                db.execute(
                    """UPDATE real_forecasts SET actual_water_level_m=?,error_m=?,absolute_error_m=?,
                    squared_error_m=?,covered_80=?,covered_95=?,scored_at_utc=? WHERE forecast_id=?""",
                    (level, error, abs(error), error * error, covered["80"], covered["95"], received, forecast["forecast_id"]),
                )
                scored += 1
            db.commit()
        return {"duplicate": duplicate, "late": late, "correction": correction, "forecasts_scored": scored}

    def forecast_score_summary(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with _connect(self.path, readonly=True) as db:
            rows = db.execute(
                """SELECT station_id,horizon_minutes,model_version,COUNT(*) AS n,
                   AVG(absolute_error_m) AS mae_m,AVG(squared_error_m) AS mse_m,
                   AVG(CASE WHEN covered_80 IS NOT NULL THEN covered_80 END) AS coverage_80,
                   SUM(CASE WHEN covered_80 IS NOT NULL THEN 1 ELSE 0 END) AS n_coverage_80,
                   AVG(CASE WHEN covered_95 IS NOT NULL THEN covered_95 END) AS coverage_95,
                   SUM(CASE WHEN covered_95 IS NOT NULL THEN 1 ELSE 0 END) AS n_coverage_95
                   FROM real_forecasts WHERE actual_water_level_m IS NOT NULL
                   GROUP BY station_id,horizon_minutes,model_version
                   ORDER BY station_id,horizon_minutes,model_version"""
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            mse = item.pop("mse_m")
            item["rmse_m"] = float(mse) ** 0.5 if mse is not None else None
            result.append(item)
        return result


def coverage_manifest(snapshot: dict[str, Any], *, telemetry_auth_status: str) -> dict[str, Any]:
    records = {row["station_id"]: row for row in snapshot["records"]}
    stations = []
    for station in STATIONS:
        row = records.get(station["station_id"], {})
        stations.append(
            {
                **station,
                "observation": {
                    "public_bulletin": row.get("observation_status", "NO_ROW"),
                    "telemetry": telemetry_auth_status,
                    "latest_report_date": row.get("report_date"),
                    "measurement_unit": "m",
                    "measurement_time_semantics": "date-only; exact time and timezone UNKNOWN",
                },
                "short_term_forecast": {
                    "+1_step": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                    "+1_hour": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                    "+6_hours": "BLOCKED_NO_AUTHORIZED_15_MIN_TELEMETRY",
                },
                "daily_forecast": {
                    "local_model_+1_day": "NOT_RUN_INSUFFICIENT_DAILY_HISTORY",
                    "published_bulletin": row.get("published_forecast_status", "NO_ROW"),
                },
                "bands": {"80": "NOT_CALIBRATED", "95": "NOT_CALIBRATED"},
            }
        )
    return {
        "manifest_version": 1,
        "source_id": snapshot["source_id"],
        "source_url": snapshot["source_url"],
        "source_type": snapshot["source_type"],
        "retrieved_at_utc": snapshot["retrieved_at_utc"],
        "report_date": snapshot["report_date"],
        "source_cadence": snapshot["source_cadence"],
        "unit": "m",
        "time_semantics": snapshot["measurement_time_semantics"],
        "telemetry_auth_status": telemetry_auth_status,
        "telemetry_rate_limit": "UNKNOWN; do not poll without source authorization and documentation",
        "historical_dataset_status": "BLOCKED_NO_DATASET_SPECIFIC_LICENSE_OR_EXPORT",
        "station_scope": snapshot["scope"],
        "station_count": len(stations),
        "stations": stations,
    }
