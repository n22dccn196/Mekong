# Source and data audit

## Source baseline

- Repository: `https://github.com/n22dccn196/Mekong`
- Baseline branch: `main`
- Upstream commit inspected: `fb9b2b041c13f5d2c44f7f63edca0b61b4aec564`
- Sanitized local baseline snapshot before the new implementation: `332464d82b0610a876a129c2efd4c2de93213c03`.
- Other advertised branch inspected: `copilot/research-mekong-repository` at `586105da7811d448ebb0bc96f8d7a16b9fab6339`; it contains no project files.
- The isolated local Git history was rewritten to remove the upstream crawler/dashboard sources, notebook outputs, and old report artifacts because source files contained hard-coded Bearer authorization values and the notebook retained outputs. The original upstream SHA above is retained as provenance; it is not an ancestor in the sanitized local history. No credentials were copied or used. No push or remote write was performed.

## Instructions and code review

The upstream tree contained `.gitignore`, `README.md`, `app14.py`, `final3.py`, `update_data.py`, and `final2 (2) - Copy.ipynb`. No `AGENTS.md` was found in the checkout or parent directories. The README documents a crawler, station files, model evaluation, and a notebook workflow, but its named benchmark runner, feature module, config, reports, and CSV artifacts are absent from the checked tree. The Python sources and notebook were inspected statically before any execution. No crawler or notebook was run.

## Count and benchmark reconciliation

| Claim | Evidence source | Status |
|---|---|---|
| 182,550 records | User CV PDF, Mekong project bullets, dated 2026-11-20 workspace copy | CV claim; no matching source snapshot or run artifact found to reproduce the count. |
| 264K+ raw records | Upstream README, methodology section | README claim; raw files are absent from the checked repository and supplied local files. |
| 192K+ processed records | Upstream README, project structure/methodology sections | README claim; processed CSVs are absent from the checked repository and supplied local files. |
| 79 stations | Upstream README | README dataset description; station-level data is absent. |
| 1/79 stations; 0 walk-forward folds | Upstream README, “Benchmark Round 1 (Initial Run)” | README's stated initial run, not independently reproducible because its runner and input files are absent. |
| RMSE 0.006154; R² 0.999681 | Upstream README, key result and initial-run table | README claim only; the initial-run coverage does not establish a 79-station result. |

The CV count, README counts, and README's initial benchmark refer to different claims/runs. This checkout does not reconcile them. Any full-dataset benchmark remains **CHƯA XÁC MINH**.

## Snapshot search

Inspected both CV PDFs, `CV_GITHUB_REPOSITORY_AUDIT.html`, `CV_PROJECTS_JUNIOR_AI_ML_OPTIONS.html`, `CV_RECRUITER_LENS_PROJECT_REVIEW.html`, the other supplied PDF, and the supplied ZIP file listing. The ZIP contains certificate material and no Mekong CSV/parquet. Searched `/home/faai` for Mekong-named CSV/parquet and station/water-level CSV candidates; none were found. The repo tree has no raw or processed dataset files. No new source was substituted.

To run the real-data benchmark later, provide a permitted local CSV snapshot with at least these fields (or the corresponding column mapping): `station_id`, `timestamp` with timezone or UTC semantics, `water_level`, and `unit` (`m`, `cm`, or `mm`). Prefer both the raw snapshot used for the 264K+ count and the exact processed snapshot behind 182,550 / 192K+, plus any station metadata needed to map station codes and units. Keep those files outside Git and Docker build context.

## API and file trace at the upstream source commit

The table below is a static trace of the source at the exact upstream commit above. `SOURCE` means code or notebook source contains the route and parser. `DOCUMENTED` means a route appears only in comments or official API documentation. `SUCCESSFUL` would require an observed request and response; none was established in this audit. Credentials are excluded; any authorization scheme below is only the header name and type found in source. No legacy credential was used.

| Method and route | Parameters | Auth | Static locator | Response fields read | Timestamp handling | Output | Evidence |
|---|---|---|---|---|---|---|---|
| `GET https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/stations` | no path or query parameters | `Authorization: Bearer` in `app14.py`; value omitted | `app14.py:1491-1513,1593-1699` | top-level list; station `name`, `waterLevel`, `rainFall`, `lastMeasurement`/`last_measurement`; fallback `telemetry[]` entries `parameter`, `value`, `timestamp`; metadata supplies `stationId`, coordinates, thresholds | API timestamps are passed through as strings for `last_measurement`; local `last_updated` is assigned `datetime.now()` without a zone | in-memory station DataFrame; no source CSV write in this function | SOURCE; no successful request observed |
| `GET https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/measurement/{station_id}` | station ID in path; `update_data.py` zero-pads it to six characters; no query parameters | `Authorization: Bearer` in `app14.py` and `update_data.py`; value omitted | `app14.py:1783-1822`; `update_data.py:41-105` | root `measurements[]`; object keys `d` (date/time), `w` (water level), `r` (rainfall); `update_data.py` also accepts point arrays | `app14.py` uses `pd.to_datetime(d)` without an explicit zone normalization; `update_data.py` localizes naive values to UTC, preserves aware offsets, then converts to `Asia/Ho_Chi_Minh` | `app14.py` returns an in-memory frame; `update_data.py` returns a parsed frame and may append/emit station CSVs described below | SOURCE; no successful request observed |
| `GET https://api.mrcmekong.org/api/v1/time-series/station/{station_name}/recent` | `days` is assigned locally in a commented block but is not passed to `requests.get`; no effective query parameter | commented code supplies the same Bearer header variable; value omitted | `app14.py:1734-1779` | expected top-level list with `parameter`, `value`, `timestamp`; keeps `water_level` and `rainfall` | `pd.to_datetime(timestamp)`; no explicit UTC normalization | in-memory pivoted DataFrame | DOCUMENTED source comment only; no request observed |
| `GET https://api.open-meteo.com/v1/forecast` | `latitude`, `longitude`, `daily`, `past_days=7`, `forecast_days=1`, `timezone=Asia/Bangkok` | none configured | `app14.py:260-277` (commented block) | full JSON object returned; caller stores it under station ID and does not extract named fields in this helper | timezone requested as `Asia/Bangkok`; no local timestamp conversion in the helper | in-memory `weather_results`; no file write in this helper | DOCUMENTED source comment only; no request observed |
| `GET https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/measurement/{station_id}` | six-digit zero-padded ID; no query parameters | no Authorization header is configured for this `final3.py` call | `final3.py:68-171` | local `{station_id}.json` is tried first; accepts root `measurements` or legacy `data`; network parser reads `d`/date-time and `w`/level values | API timestamp parsed with `utc=True` and converted to `Asia/Ho_Chi_Minh`; rows sorted and duplicate timestamps dropped | `VN_{station_name}_Water_Level_{station_id}_updated_{YYYYMMDD}.csv`; downstream forecast CSV, metrics CSV, and PNG are written under the paths configured in the script (`final3.py:376-462`) | SOURCE; code also has a local-JSON fallback; no request observed |
| `GET https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/measurement/{station_id}` | station ID held in notebook variable; no query parameter observed in the traced call | Bearer-type Authorization header appears in notebook source; value omitted | `final2 (2) - Copy.ipynb`, code cells 0 and 35 (cell 0 lines 6-14; cell 35 lines 75-140); related CSV writer in cell 5 line 178 | cell 35 reads station `stationName`/`stationCode` and response `measurements`; it builds lag fields | cell 35 contains timestamp parsing/conversion around lines 78-79; no source request was executed to verify API timestamp semantics | CSV output is written in cells 5 and 35; cell 35 uses a path variable, so this audit does not infer a concrete filename | SOURCE; saved notebook outputs were not inspected or used; no successful request observed |
| `GET https://data-services.mrcmekong.org/api/v1/hydromet/station` | no parameters established from the Swagger route name | UNKNOWN | official Swagger route documentation supplied for this handoff | UNKNOWN; schema not retrieved | UNKNOWN | none downloaded | DOCUMENTED only; direct shell connection timed out |
| `GET https://data-services.mrcmekong.org/api/v1/hydromet/station/{station_code}/{startdate}/{enddate}` | station code, start date, end date are path parameters | UNKNOWN | official Swagger route documentation supplied for this handoff | UNKNOWN; schema/units/timezone/cadence/limit not retrieved | UNKNOWN | none downloaded | DOCUMENTED only; direct shell connection timed out |
| `/login` at the data-services host | method and parameters not established from the supplied route inventory | UNKNOWN | official Swagger route documentation supplied for this handoff | UNKNOWN | UNKNOWN | none downloaded | DOCUMENTED route name only; no request made |

### Data access decision

The direct request to `https://data-services.mrcmekong.org/` timed out. The current portal is JavaScript-rendered in the available text fetch. The handoff's Swagger evidence documents route shapes, but not successful responses, access credentials, data units, time zone, cadence, record limits, or a dataset-specific reuse grant. The portal's [Terms of Service](https://portal.mrcmekong.org/about/terms-of-service) distinguish viewing metadata from registered-user downloads/purchases; the published [Commercial Data Use Licence](https://portal.mrcmekong.org/assets/license/commercialDataUseLicense.pdf) requires the licensed dataset and permitted use to be specified. No source met the approved condition “rights and metadata clear,” so no MRC dataset or alternate external data was downloaded. The real-data benchmark is `NOT_RUN` and remains **CHƯA XÁC MINH**.

The explicit candidate search was already run twice during this handoff. It checked the checkout, `/home/faai/Desktop`, `/home/faai/Downloads`, `/mnt`, and `/media` for `app14.py`, `update_data.py`, `final3.py`, `station_metadata_master.csv`, `*Water_Level*.csv`, `*Mekong*Gold*.csv`, and benchmark logs. The mount listing included `/media/faai/83GB` and autofs entries `/mnt/327GB` and `/mnt/580GB`; this audit does not claim those autofs entries were mounted. No candidate matched in the checked paths. `/run/media` is absent and is not counted as a source searched. The existing report also records the earlier `/home/faai` search. No historical credential was used, printed, or persisted; authorization-bearing source lines were excluded from the report.

## Official MRC follow-up probe (2026-11-20)

The official [MRC Data API Swagger page](https://data-services.mrcmekong.org/) documents an OpenAPI 3.0 hydromet service with `GET /api/v1/hydromet/station` (station catalog), `GET /api/v1/hydromet/station/{station_code}` (measurements by station), and `GET /api/v1/hydromet/station/{station_code}/{startdate}/{enddate}` (measurements by station and date range). It also lists country/date-range routes and `POST /login`. The documentation search view did not expose response schemas, timestamp semantics, units, cadence, pagination/rate limits, or the authorization requirements for these routes. This is route documentation only, not evidence of a successful request.

The official [Data Portal Terms of Service](https://portal.mrcmekong.org/about/terms-of-service) state that visitors can search and view dataset metadata; registered users can download or purchase data, with fees depending on the dataset price category and account type. The portal says registration is free and open. The terms and [Commercial Data Use Licence](https://portal.mrcmekong.org/assets/license/commercialDataUseLicense.pdf) do not establish a reuse grant for the specific hydromet API response or dataset that would cover this benchmark. API-specific rights therefore remain `UNKNOWN`.

From this workspace on 2026-11-20, HTTPS attempts to `data-services.mrcmekong.org` for the Swagger JSON/YAML and OpenAPI paths failed before receiving an HTTP response with `URLError: [Errno 113] No route to host`. No API credentials were present or used. No `401` or `403` was observed because the host could not be reached. No station metadata or time-series records were downloaded. The MRC pilot and real-data benchmark remain `NOT_RUN`; the official source is not yet usable for this release until the endpoint is reachable and its response contract and permitted reuse are verified.

| Current route | Parameters | Auth / response schema | Evidence state |
|---|---|---|---|
| `GET /api/v1/hydromet/station` | none in the documented path | `UNKNOWN` | Official Swagger route documented; no request/response received |
| `GET /api/v1/hydromet/station/{station_code}` | station code | `UNKNOWN` | Official Swagger route documented; no request/response received |
| `GET /api/v1/hydromet/station/{station_code}/{startdate}/{enddate}` | station code, start date, end date in path | `UNKNOWN` | Official Swagger route documented; no request/response received |
| `POST /login` | `UNKNOWN` | Request shape and token/header contract `UNKNOWN` | Route name documented only; no request made |

This follow-up does not alter the original-source finding: `api.mrcmekong.org` calls in the project source are a separate legacy route family and were only statically traced. No credential-bearing source was executed.

### Count and metric ledger

| Item | Value | Evidence and status |
|---|---:|---|
| CV project record count | 182,550 | CV claim recorded in the baseline audit; source snapshot and matching run log absent; unreconciled |
| Upstream README raw count | 264K+ | README claim; raw files and count script absent; unreconciled |
| Upstream README processed count | 192K+ | README claim; processed files and count script absent; unreconciled |
| Upstream README station count | 79 | README claim; station metadata/data absent |
| Upstream initial benchmark coverage | 1/79 stations, 0 walk-forward folds | README's initial-run entry; not independently reproducible |
| Real-data Ridge/persistence result | UNKNOWN | no permitted original snapshot or successful MRC data request; `NOT_RUN` |

Do not compare these counts as if they described one verified snapshot. The fixture benchmark has its own seed, row count, stations, temporal folds, and data checksum in `reports/fixture_benchmark.json` and is labeled `fixture`.


## Additional Windows candidate search (2026-11-20)

A targeted search of the Windows user's Downloads, Documents, Desktop, and CodexProjects found a separate folder at `C:\\Users\\Admin\\Downloads\\KHDLv2`. It is not the sanitized checkout and was not modified or copied. The tree contains 267 files (1,613,022,155 bytes overall); the largest content is under the existing models folder.

The data subfolder has 26 station-named `train.csv` files. Each has 7,671 daily rows from 2000-01-01 to 2020-12-31 and the columns `date, dayofyear, water_level, rainfall, precipitation_sum, temperature_2m_max, et0_fao_evapotranspiration`. These files have no station ID, timezone, or measurement-unit column. `station_metadata_master.csv` has 79 rows with station IDs, names, coordinates, and thresholds, but no measurement-unit contract or mapping from the 26 file names to station IDs. Sampled station names have an encoding issue.

The inspected `train3.ipynb` cells read existing `data/<station>/train.csv` files; the checked cells do not establish their acquisition source. `Untitled-2.md` is a notebook-summary artifact, not source or licence evidence. `app.txt` calls the MRC recent-stations telemetry route and the Open-Meteo forecast route, but this does not establish the historical training CSV source or reuse grant. The separate `C:\\Users\\Admin\\Downloads\\MEKONG_DELTA_FEATURES.csv` contains 17 province-level feature rows, not a water-level time series.

Hashes for the 26 training CSVs, station metadata, and province feature CSV are in `reports/WINDOWS_DATA_CANDIDATE_SHA256_20261120.txt`. The KHDLv2 candidate was not copied, labeled real, or benchmarked. Its origin, units, timezone, mapping, and permitted reuse remain `UNKNOWN`. The official MRC response contract and dataset-specific reuse rights also remain `UNKNOWN`; no MRC request or download was made. Real-data validation remains `NOT_RUN`.
