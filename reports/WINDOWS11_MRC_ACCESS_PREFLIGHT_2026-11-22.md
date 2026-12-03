# MRC access preflight and station-scope inventory

As of 2026-11-22 Asia/Bangkok. This is a documentation and metadata preflight only. No portal login, protected endpoint call, cookie/token access, telemetry read, or download was performed.

## Current Windows 11 state

- Host [Windows host]; checkout D:\CodexProjects\MekongMLOps.
- Strict SSH connection succeeded with the previously verified identity. Known ED25519 host-key fingerprint remains SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM.
- HEAD b138b12fae277beb3b323c05f66cc8d363b30b0d, branch milestone-2-mlops-local, working tree clean before this report.
- Existing supervisor/API/bulletin worker are RUNNING. Windows process owner for all three is [Windows host]\UeSer. API answers only on 127.0.0.1:8000; /health is ok, source_type=fixture, model mekong-ridge-99054f2bd55878f4. The three API layer statuses remain bulletin=DELAYED_DATE_ONLY_BULLETIN, project riverine=LIVE_BLOCKED, FFG=ACCESS_BLOCKED. External dispatch remains false.
- No Mekong Scheduled Task exists. A persistent service/task has not been configured or tested after SSH closure; keep the existing supervisor as directed until feed rights pass.
- SQLite runtime counts: telemetry_sync=0, telemetry_observations=0, real_forecasts=0. config\vn_station_scope.json remains NOT_AUTHORIZED with no stations.
- No MRC auth variable is implemented. No .env, credential file, token, or cookie was read or used. Existing project config variables are non-secret paths/status variables only.

A secret directory has been prepared on Windows 11 at D:\CodexProjects\MekongMLOps-secrets\mrc-auth. Its explicit ACL is Modify for [Windows host]\UeSer only; inheritance is disabled and it contains zero files. No MRC-specific filename, environment variable, or credential format was invented. The application does not yet read this directory; MRC's supported credential mechanism and schema must be provided before wiring it into the worker.

Existing intake folders are empty:
- D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\history
- D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\live-pilot

## What the public MRC sources establish

1. The [MRC Data API Swagger](https://data-services.mrcmekong.org/) lists hydromet country/station/date-range operations, forecast-by-station/year, and login/logout/renew-token routes. The Swagger page timed out when opened for full schema inspection. The visible route list does not specify this account's entitlement, live-feed operation, auth scope, station scope, cadence, rate limits, reuse rights, or retention rights. Do not call a route solely because it is listed.
2. The [MRC Data Portal terms](https://portal.mrcmekong.org/about/terms-of-service) say visitors can view metadata; registered users may download or purchase according to dataset/user price categories. Login does not by itself establish dataset reuse, training, display, API, cache, or redistribution rights.
3. The public [CKAN Hydromet record](https://ckan.mrcmekong.org/dataset/hydromet) currently reports "No License Provided." The catalog index also lists "Hydromet Data"; its exact record, resources, and dataset-specific terms must be checked after the user signs in. Neither record is treated as permission.
4. The public [near-real-time monitoring page](https://monitoring.mrcmekong.org/) displays a Vietnam station table and station charts, and states a nominal/expected 15-minute send cadence for listed stations. That page's status or expected cadence is not an API grant, a received timestamp, or proof that a measurement is fresh.

## Public Vietnam station metadata candidates

The monitoring page's Vietnam table exposes these 17 candidate stations. This is public metadata only: none is in the authorized project scope, and no measurements were collected. "Normal" and "N/A" are the page's status labels, not verified timestamp freshness. HYCOS/Drought labels identify the page's project category, not flood-warning eligibility.

| Code | Station | River | Page project/status |
|---|---|---|---|
| 019803 | Tan Chau | Mekong | HYCOS / Normal |
| 019804 | My Thuan | Mekong | HYCOS / Normal |
| 985203 | Vam Kenh | Mekong | HYCOS / N/A |
| 440201 | Kontum | Dak Bla | HYCOS / N/A |
| 450502 | Giang Son | Krong Ana | HYCOS / N/A |
| 450701 | Duc Xuyen | Krong Kno | HYCOS / N/A |
| 451305 | Ban Don | Se Re Pok | HYCOS / N/A |
| 908001 | Cho Lach | Ham Luong | Drought / N/A |
| 908002 | My Hoa | Ham Luong | Drought / N/A |
| 981702 | Tra Vinh | Co Chien | HYCOS / N/A |
| 901503 | Long Dinh | Xang | Drought / N/A |
| 039801 | Chau Doc | Bassac | HYCOS / Normal |
| 980601 | Vam Nao | Vam Nao | HYCOS / N/A |
| 039803 | Can Tho | Bassac | HYCOS / Normal |
| 039812 | Dai Ngai | Bassac | HYCOS / Normal |
| 902602 | Vi Thanh | Xa No | Drought / N/A |
| 902601 | Phung Hiep | Cai Con | Drought / Normal |

The MRC public table also lists these Cambodian topology candidates; they are not yet approved model inputs:

| Code | Station | River | Screening note |
|---|---|---|---|
| 014003 | Koh Key | Mekong | Public HYCOS metadata |
| 014501 | Stung Treng | Mekong | Public HYCOS metadata |
| 014901 | Kratie | Mekong | Public HYCOS metadata |
| 019802 | Kompong Cham | Mekong | Public HYCOS metadata |
| 019806 | Neak Luong | Mekong | Public HYCOS metadata |
| 033401 | Chaktomuk | Bassac | Public HYCOS metadata |
| 033402 | Koh Khel | Bassac | Public HYCOS metadata |

The public listing supports the river labels and nominal cadence statements only. It does not establish which records this user may access, actual measurement availability, timezone, units, vertical datum, threshold provenance, quality flags, or as-of feature availability. A topology/as-of graph and authorized input subset remain NOT_RUN. Project forecasts must still target Vietnam stations only.

## User-side portal steps and exact return items

1. Sign in personally at the [MRC Data Portal](https://portal.mrcmekong.org/). Search the catalog for "Hydromet Data" and "Hydromet." Open the exact dataset record and capture its catalog ID, record URL/title, resource filename/version, access or price category shown to your account, and the dataset-specific license/terms. If the record does not expressly permit the intended use, request written permission from MRC before export or model use.
2. If a historical export is allowed, save the export and written permission under the Windows 11 history intake folder above. Return only the catalog ID/title, complete Windows export path, export filename/date range, and rights-document filename.
3. Treat near-real-time telemetry as a separate grant. Use the public monitoring page for station metadata only. In the official MRC API documentation or written MRC response, locate the operation explicitly authorized for telemetry, required auth method, token/renewal handling if any, scope, rate/query limits, caching/retention terms, and station-country scope. Return the official URL/PDF and the approved Windows credential-store or config variable/path name. Never send its value, a password, browser cookie, or request header.
4. Place only a permitted, non-secret sample response and the rights document under the live-pilot intake folder. The actual run will verify IDs and metadata, measurement versus receipt time, expected cadence, freshness, units/datum/threshold version, duplicate/late/correction handling, and two consecutive genuinely newer observations per station.
5. Request FFG rights separately. Return the official system/product, Vietnam geographic scope, feed or dataset permission, licensing, and issue/valid-time fields. A portal login or public monitoring chart does not establish FFG access.

## Current blockers

- Historical export: BLOCKED until exact catalog record, export, and dataset-specific reuse/training permission are supplied.
- Live telemetry: LIVE_BLOCKED until official endpoint/auth documentation, telemetry entitlement/scope, allowed station IDs, approved config name/path, and actual new readings are available.
- FFG: ACCESS_BLOCKED until its product, entitlement, geographic scope, terms, and issue/valid-time semantics are documented.
- Background service/task: NOT_CONFIGURED pending verified feed rights and a run-account access test. The current supervisor remains the rollback path.
- Real-data benchmark, station thresholds, calibration, and forecast display: NOT_RUN. No public page status is presented as a live measurement.

No external alerting is enabled.
