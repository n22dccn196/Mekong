# MRC Recent Telemetry Collection Acceptance - 2026-11-22

## Host and source state

- Host: [Windows host]; checkout: `D:\CodexProjects\MekongMLOps`.
- SSH host key: strict checking passed; ED25519 fingerprint `SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM`.
- Verified baseline HEAD: `765c5c040b1890e9b53860fced490750d07ab559`, branch `milestone-2-mlops-local`. At start, only the requested collector, its test, and this report were untracked. Those files were preserved and updated; the native task helper is new.
- Collection ran with native Windows Python in `.venv`; no reboot, Docker/WSL, Windows 10 changes, training, model promotion, or scheduled task registration.
- Existing API remained at `127.0.0.1:8000`, PID 31940. Health returned `ok`, model `mekong-ridge-99054f2bd55878f4`, source `fixture`. Collector uses a separate SQLite DB.

## Collector changes

- Upstream polling is now limited to the exact station-code/name/country/river intersection of the MRC telemetry catalog and the official RFMMC forecast-station list, plus the MRC catalog latitude being north of all Viet Nam targets on that same river. Crosswalk mismatches: 0. This establishes network membership and relative position; hydraulic influence and model utility remain unvalidated.
- Selected upstream IDs (18): `010501, 011201, 011901, 011903, 012002, 012703, 013101, 013102, 013401, 013402, 013801, 013901, 014501, 014901, 019802, 019806, 033401, 033402`. Mainstem Mekong has 16; Bassac has 2 (`033401`, `033402`). All 17 eligible Viet Nam water-level stations remain targets.
- Twelve previous same-river/north candidates are excluded from regular polling because they are outside this curated RFMMC subset: `010402, 010701, 010901, 011501, 012702, 013501, 013601, 013806, 013903, 013905, 014003, 092600`. Their old raw evidence and any persisted observations remain intact.
- Added an OS process lock and thread guard around `run_once`; a second writer fails before creating a run. Added tests for cross-process exclusion, idempotent upsert/correction journaling, and HTTP 200 responses missing `measurements` not overwriting a previously good DB row.
- Corrected collector log timestamps for future runs to UTC. Historical log lines from runs before this fix used local Windows time followed by a literal `Z`; use each run manifest (UTC) as the authoritative clock for those runs.

## Run reconciliation and raw verification

| Run (UTC) | Selected | OK | Failed | New points | Unchanged | Corrected | Duplicates / missing timestamps | SHA and DB reconciliation |
|---|---:|---:|---:|---:|---:|---:|---|---|
| `20261122T033309Z` | 47 | 36 | 11 | 81 | 97146 | 0 | 0 / 0 | All raw hashes match; all successful raw rows match DB hashes |
| `20261122T051817Z` | 11 | 0 | 11 | 0 | 0 | 0 | 0 / 0 | All raw hashes match; all successful raw rows match DB hashes |
| `20261122T053820Z` | 35 | 25 | 10 | 190 | 71876 | 0 | 0 / 0 | All raw hashes match; all successful raw rows match DB hashes |

Run `20261122T033309Z` selected 47 stations (17 Viet Nam plus 30 broad candidates). The raw response had 36 measurement arrays and 11 HTTP 200 JSON objects containing only a `station` root. A single bounded retry `20261122T051817Z` retried exactly those 11 IDs; all 11 again returned HTTP 200 without `measurements`, all raw responses are preserved, and none inserted an observation. The later curated run selected 35 stations and had 10 such Viet Nam failures; station `010402` was not polled again after being removed from regular scope.

Failed IDs from the first run and bounded retry: `010402` (Xieng Kok), `440201` (Kontum), `450502` (Giang Son), `450701` (Duc Xuyen), `451305` (Ban Don), `901503` (Long Dinh), `902602` (Vi Thanh), `908001` (Cho Lach), `908002` (My Hoa), `980601` (Vam Nao), `981702` (Tra Vinh). For all, HTTP 200 did not include `measurements`; SQLite has zero points for each. In the current run, the ten Viet Nam failures remain: `440201, 450502, 450701, 451305, 901503, 902602, 908001, 908002, 980601, 981702`.

The first full run had 97,227 normalized rows in its successful raw responses. Its rows all match persisted station/timestamp/row hashes. At the end of the latest run the DB contains 97,520 unique rows: 103 points older than the first run response window were retained, and 190 new points were accumulated after that snapshot; no timestamp inside the old raw span was unexplained. Latest-run successful raw rows: 72,066; all match DB hashes. Failed payloads do not replace observations. Latest DB corrections: 0. The idempotence/correction test verifies repeating the same rows adds no duplicate and a changed row is journaled once.

## Cumulative station coverage

Full 47-station coverage is in `artifacts\mrc\telemetry\recent\coverage\cumulative_coverage_20261122T053820Z.csv` (SHA-256 `054518abdb9acefdd27f90c07c064c5a7aa4e8f5c3f0484ae4571dc03cb357ae`). The adjacent `cumulative_manifest_20261122T053820Z.json` records raw/DB reconciliation, all source run IDs, row counts, SHA-256 values, per-station date bounds, longest exact 15-minute run, missing 15-minute slots, interval deviations, cadence mode, current attempt result and freshness proof.

The stored recent-feed span begins at `2026-10-22T03:00:00Z` for most regularly reporting stations and reaches `2026-11-22T05:30:00Z` for the freshest reads. This is accumulated data from the recent endpoint, not evidence of an archive download.

Among the current 35 stations, 22 have a three-pull proof with two strictly increasing observation timestamps and a current measurement within 30 minutes at collection time: `010501, 011201, 011901, 011903, 012002, 013101, 013102, 013402, 013801, 013901, 014501, 014901, 019802, 019803, 019804, 019806, 033401, 033402, 039801, 039803, 039812, 902601`. This is feed timestamp progression only. `operational_live_enabled` remains false and reuse rights are unassessed.
- Freshness exceptions among successful current responses: `012703` Paksane latest `2026-11-22T04:00Z`; `013401` Savannakhet latest `04:45Z`; `985203` Vam Kenh latest `2026-10-27T16:30Z`. They did not pass the current update proof. All other current successful records passed the proof.
- Observed cadence mode is 15 minutes for current successful mainstem/Bassac stations. `019803` Tan Chau and `019804` My Thuan each have 82/88 non-15-minute intervals respectively, mostly 5- or 10-minute deltas; `902601` Phung Hiep has 82 such intervals. Longest exact 15-minute segments are 195, 176, and 201 points. `039803` Can Tho and `039812` Dai Ngai each contain one 30-minute gap. `985203` is stale. Historical-only `092600` Jinghong is hourly (742 rows) and is not counted as 15-minute coverage.

Per-station coverage table (timestamps are UTC; `NOT_POLLED` means outside the new curated polling scope):

| ID | Station | River | Current result | Stored rows | Oldest UTC | Newest UTC | Cadence mode (min) | Non-15m intervals | Missing 15m slots | Longest exact 15m run |
|---|---|---|---|---:|---|---|---:|---:|---:|---|
| 010402 | Xieng Kok | Mekong | RETRY_FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 010501 | Chiang Saen | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 010701 | Ban Xanghai | Mekong | NOT_POLLED | 422 | 2026-10-22T03:00:00.000000Z | 2026-10-26T12:45:00.000000Z | 15.0 | 2 | 2 | 319 (2026-10-23T05:15:00.000000Z to 2026-10-26T12:45:00.000000Z) |
| 010901 | Pak Beng | Mekong | NOT_POLLED | 2978 | 2026-10-22T03:00:00.000000Z | 2026-11-22T03:15:00.000000Z | 15.0 | 0 | 0 | 2978 (2026-10-22T03:00:00.000000Z to 2026-11-22T03:15:00.000000Z) |
| 011201 | Luang Prabang | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 011501 | Ban Pakhoung | Mekong | NOT_POLLED | 209 | 2026-10-22T03:00:00.000000Z | 2026-10-24T08:00:00.000000Z | 15.0 | 3 | 4 | 197 (2026-10-22T03:00:00.000000Z to 2026-10-24T04:00:00.000000Z) |
| 011901 | Vientiane KM4 | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 011903 | Chiang Khan | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 012002 | Nong Khai 2 | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 012702 | Bueng Kan | Mekong | NOT_POLLED | 2979 | 2026-10-22T03:00:00.000000Z | 2026-11-22T03:30:00.000000Z | 15.0 | 0 | 0 | 2979 (2026-10-22T03:00:00.000000Z to 2026-11-22T03:30:00.000000Z) |
| 012703 | Paksane | Mekong | OK | 2981 | 2026-10-22T03:00:00.000000Z | 2026-11-22T04:00:00.000000Z | 15.0 | 0 | 0 | 2981 (2026-10-22T03:00:00.000000Z to 2026-11-22T04:00:00.000000Z) |
| 013101 | Nakhon Phanom | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 013102 | Thakhek | Mekong | OK | 2986 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:15:00.000000Z | 15.0 | 0 | 0 | 2986 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:15:00.000000Z) |
| 013401 | Savannakhet | Mekong | OK | 2984 | 2026-10-22T03:00:00.000000Z | 2026-11-22T04:45:00.000000Z | 15.0 | 0 | 0 | 2984 (2026-10-22T03:00:00.000000Z to 2026-11-22T04:45:00.000000Z) |
| 013402 | Mukdahan | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 013501 | Khemarat | Mekong | NOT_POLLED | 2976 | 2026-10-22T03:00:00.000000Z | 2026-11-22T02:45:00.000000Z | 15.0 | 0 | 0 | 2976 (2026-10-22T03:00:00.000000Z to 2026-11-22T02:45:00.000000Z) |
| 013601 | Amnat Chareon | Mekong | NOT_POLLED | 2979 | 2026-10-22T03:00:00.000000Z | 2026-11-22T03:30:00.000000Z | 15.0 | 0 | 0 | 2979 (2026-10-22T03:00:00.000000Z to 2026-11-22T03:30:00.000000Z) |
| 013801 | Khong Chiam | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 013806 | Ban Mai Singsamphan | Mekong | NOT_POLLED | 2976 | 2026-10-22T03:00:00.000000Z | 2026-11-22T02:45:00.000000Z | 15.0 | 0 | 0 | 2976 (2026-10-22T03:00:00.000000Z to 2026-11-22T02:45:00.000000Z) |
| 013901 | Pakse | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 013903 | Pha Phin | Mekong | NOT_POLLED | 2966 | 2026-10-22T03:00:00.000000Z | 2026-11-22T02:00:00.000000Z | 15.0 | 1 | 7 | 2671 (2026-10-22T03:00:00.000000Z to 2026-11-18T22:30:00.000000Z) |
| 013905 | Don Sahong | Mekong | NOT_POLLED | 2977 | 2026-10-22T03:00:00.000000Z | 2026-11-22T03:00:00.000000Z | 15.0 | 0 | 0 | 2977 (2026-10-22T03:00:00.000000Z to 2026-11-22T03:00:00.000000Z) |
| 014003 | Koh Key | Mekong | NOT_POLLED | 2978 | 2026-10-22T03:00:00.000000Z | 2026-11-22T03:15:00.000000Z | 15.0 | 0 | 0 | 2978 (2026-10-22T03:00:00.000000Z to 2026-11-22T03:15:00.000000Z) |
| 014501 | Stung Treng | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 014901 | Kratie | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 019802 | Kompong Cham | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 019803 | Tan Chau | Mekong | OK | 3028 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 82 | 0 | 195 (2026-11-10T09:15:00.000000Z to 2026-11-12T09:45:00.000000Z) |
| 019804 | My Thuan | Mekong | OK | 3031 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 88 | 0 | 176 (2026-11-02T17:15:00.000000Z to 2026-11-04T13:00:00.000000Z) |
| 019806 | Neak Luong | Mekong | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 033401 | Chaktomuk | Bassac | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 033402 | Koh Khel | Bassac | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 039801 | Chau Doc | Bassac | OK | 2987 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 0 | 0 | 2987 (2026-10-22T03:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 039803 | Can Tho | Bassac | OK | 2985 | 2026-10-22T03:15:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 1 | 1 | 2643 (2026-10-25T17:00:00.000000Z to 2026-11-22T05:30:00.000000Z) |
| 039812 | Dai Ngai | Bassac | OK | 2986 | 2026-10-22T03:00:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 1 | 1 | 2487 (2026-10-22T03:00:00.000000Z to 2026-11-17T00:30:00.000000Z) |
| 092600 | Jinghong | Mekong | NOT_POLLED | 742 | 2026-10-22T03:00:00.000000Z | 2026-11-22T00:00:00.000000Z | 60.0 | 741 | 2223 | 0 |
| 440201 | Kontum | Dak Bla | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 450502 | Giang Son | Krong Ana | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 450701 | Duc Xuyen | Krong Kno | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 451305 | Ban Don | Se Re Pok | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 901503 | Long Dinh | Xang | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 902601 | Phung Hiep | Cai Con | OK | 3027 | 2026-10-22T03:15:00.000000Z | 2026-11-22T05:30:00.000000Z | 15.0 | 82 | 0 | 201 (2026-11-17T10:15:00.000000Z to 2026-11-19T12:15:00.000000Z) |
| 902602 | Vi Thanh | Xa No | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 908001 | Cho Lach | Ham Luong | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 908002 | My Hoa | Ham Luong | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 980601 | Vam Nao | Vam Nao | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 981702 | Tra Vinh | Co Chien | FAILED (HTTP 200; no measurements) | 0 | - | - | - | 0 | 0 | 0 |
| 985203 | Vam Kenh | Mekong | OK | 538 | 2026-10-22T03:15:00.000000Z | 2026-10-27T16:30:00.000000Z | 15.0 | 8 | 0 | 306 (2026-10-24T12:15:00.000000Z to 2026-10-27T16:30:00.000000Z) |

## Historical 15-minute archive

- Official MRC Swagger documents `GET /api/v1/hydromet/station/{station_code}/{startdate}/{enddate}` on the [MRC Data API Swagger](https://data-services.mrcmekong.org/). A one-day 039812 probe (`2026-11-20` to `2026-11-21`) was already attempted in `history_probes\20261122T030225Z\manifest.json`. DNS resolved, but TCP/443 from Windows 11 failed; no HTTP status or response body was obtained. A second TCP preflight at `2026-11-22T05:36Z` also failed, so no duplicate slow GET was issued.
- Result: `BLOCKED_TRANSPORT`. Authentication, entitlement, request-size limits, date-range inclusivity, archive start, and history resolution remain untested. No conclusion is drawn about a 31-day cap or dataset start.
- The public [MRC CKAN Hydromet dataset](https://ckan.mrcmekong.org/dataset/hydromet) was not confirmed to contain a 039812 15-minute resource/catalog ID; its page does not provide a usable license statement. No export or archive points were downloaded. The separate recent time-series feed remains the only source accumulated here.

## Native Windows polling task

- Prepared `scripts\windows\MrcTelemetryTask.ps1`. `-Action Plan` was executed; it reports `registered=False`, with rights, cadence, and run-account gates all false. No task was registered or started.
- The helper uses current Windows identity only, an interactive token, minimum 15-minute repetition, `MultipleInstances=IgnoreNew`, limited run level, and the collector OS lock. Its network access after SSH closes is not verified; rights, endpoint polling limits, and account access are not verified. Keep manual one-shot mode until those gates are evidenced.
- Plan/status: `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\MrcTelemetryTask.ps1 -Action Plan` or `-Action Status`. Once authorized and technically verified, registration requires `-Action Install -IntervalMinutes 15 -RightsVerified -PollingIntervalVerified -RunAccountVerified`. Stop/rollback: `-Action Stop` then `-Action Remove`. Plan and Status were run; no task was registered or started. Install does not start the task.
- Collector log: `artifacts\mrc\telemetry\recent\logs\collector.log`, rotating at 2 MB x 3. Older log entries for these runs have local time labeled with `Z`; run manifests retain correct UTC receive/measurement timestamps. Future logs use UTC after the formatter fix.

## Tests and repeat commands

- Windows 11 native full suite: `.venv\Scripts\python.exe -m pytest -q` -> **55 passed**, 2 dependency deprecation warnings, 14.82 seconds. Includes collector scope, normalization, idempotency/correction, cross-process single-writer lock, and malformed HTTP 200 preservation tests.
- Repeat curated recent sweep (respect the 15-minute minimum between per-station polls):

```powershell
Set-Location 'D:\CodexProjects\MekongMLOps'
& .\.venv\Scripts\python.exe -m mekong_mlops.mrc_telemetry_collector --min-interval-seconds 2
```
- This command writes under `artifacts\mrc\telemetry\recent`; it does not alter the serving API DB.

## Outstanding MRC inputs / acceptance state

- Needed to continue archive work: the exact MRC portal catalog/dataset and resource ID for 039812 and other target 15-minute history, or an official export saved directly on Windows under `D:\CodexProjects\MekongMLOps\intake\mrc\history\`. Include its official data dictionary/schema and version.
- Needed before periodic polling or use in forecasting/training: written MRC usage permission/terms covering retention, automated polling frequency, internal operational use, and training/forecasting. A public unauthenticated HTTP 200 is not authorization. No credentials were provided, queried, or written.
- If the official feed requires authentication, supply only the MRC-supported configuration mechanism name (environment variable/provider and Windows secret/config path) plus its authorization documentation; do not send the secret value in chat. Current recent requests used no Authorization or Cookie header.
- Current classifications: recent raw and normalized collection **PASS as an engineering path**; 22-station timestamp progression **PASS at collection time, not operational live**; 10 Viet Nam stations **FAILED_NO_MEASUREMENTS**; 12 excluded candidate stations **NOT_POLLED_CURRENT_SCOPE**; historical archive **BLOCKED_TRANSPORT**; MRC rights **NOT_ASSESSED**; training/promote **NOT_RUN**; API continues on fixture.

## Official references

- [MRC Data API Swagger](https://data-services.mrcmekong.org/)
- [MRC near-real-time hydrometeorological monitoring catalog](https://monitoring.mrcmekong.org/)
- [MRC RFMMC hydrological stations](https://ffw.mrcmekong.org/stations.php)
- [PMFM hydrological stations](https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/)
- [MRC CKAN Hydromet dataset](https://ckan.mrcmekong.org/dataset/hydromet)

## Follow-up collector coverage - 2026-11-22T14:15Z

New completed runs: 20261122T135542Z and 20261122T141042Z. Each selected 35 stations (17 Vietnamese targets and 18 crosswalk-selected upstream candidates), returned HTTP 200 with measurements for 25, and had 10 HTTP 200 responses without measurements. They added 24 and 21 points respectively; both runs had zero corrections, duplicates, and missing timestamps. Increasing-measurement proof covered 20 and 21 stations. Two consecutive cycles advanced Tan Chau 019803 and Chau Doc 039801 from 13:45Z to 14:00Z. This proves timestamp progression, not MRC usage rights or operational-warning readiness.

The current station/rights audit is reports\CURRENT_STATION_SCOPE_AND_RIGHTS_2026-11-22.csv. Only string IDs 019803 and 039801 are in the preview rights manifest; the API overview contains two stations. The ten no-measurement IDs are 440201, 450502, 450701, 451305, 901503, 902602, 908001, 908002, 980601, 981702. Twelve other north-river candidates remain NOT_POLLED because they are outside the curated official RFMMC forecast crosswalk. Their reasons and metadata are in the CSV.

Archive remains BLOCKED_TRANSPORT; one timed-out request does not establish a date-window or dataset-start limit. Usage rights outside the two manifest IDs remain NOT_ASSESSED. No model training or promotion was run.

## Latest collector cycle - 2026-11-22T14:31Z

Run 20261122T142542Z completed at 14:26:52.811Z. It selected 35 stations, returned measurements for 25, and had 10 HTTP 200 responses without measurements. It stored 25 new points, 72,007 unchanged points, zero corrected points, duplicates, or missing timestamps, and verified increasing timestamps for 19 stations. Tan Chau and Chau Doc both advanced to measurement time 14:15Z with receipts at 14:26:20Z and 14:26:24Z. Current preview count remains two. The station audit CSV is refreshed to this run.

This is timestamp progression evidence only. Collector reuse rights remain NOT_ASSESSED; archive remains BLOCKED_TRANSPORT; there was no model training or promotion.
