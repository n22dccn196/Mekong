# MRC source verification and access drafts — 2026-11-22

## Verified Windows 11 state

- [Windows host], D:\CodexProjects\MekongMLOps; strict SSH known-host verification passed (ED25519 SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM).
- HEAD 5f567d58fb606528fe9f4e403b14dcccb4b69862, branch milestone-2-mlops-local; checkout was clean before this report.
- Existing native API was not restarted: loopback 127.0.0.1:8000 /health returned ok, model_loaded=true, model_version=mekong-ridge-99054f2bd55878f4, source_type=fixture.
- config\vn_station_scope.json: authorization_status=NOT_AUTHORIZED, zero stations. Authorized history and live-pilot intake folders each have zero files.
- No MRC API request was made. No credential, old Bearer, cookie, chart key, or credential value was read or used.

## Official MRC evidence and limits

- Data Portal terms: visitors may search/view metadata; registered users may download or purchase by dataset/account price category. Login alone does not grant project-specific storage, model training, derivative, display, or redistribution rights. https://portal.mrcmekong.org/about/terms-of-service
- Public CKAN Hydromet is a mixed-resource record and says “No License Provided”; no Dai Ngai 039812 water-level resource was identified there. https://ckan.mrcmekong.org/dataset/hydromet
- Official Data API Swagger index lists hydromet station and station/date routes plus login/logout/renew-token operations. Fetch of the live schema timed out; authentication scheme, response schema, limits and station entitlement are UNKNOWN. Route listing is not permission to call. https://data-services.mrcmekong.org/
- Public MRC monitoring metadata lists Dai Ngai 039812, Bassac, Viet Nam, HYCOS, status “Normal,” expected send interval 15 minutes. This is not a received measurement or freshness proof. https://monitoring.mrcmekong.org/
- MRC Data Portal covers current and historical hydromet series, but the public page does not identify this account’s record or rights. https://www.mrcmekong.org/data-and-information-systems-and-services/

| Dai Ngai field | Evidence |
|---|---|
| Name/code/river/country/project | Dai Ngai / 039812 / Bassac / Viet Nam / HYCOS; public metadata |
| Public status / nominal cadence | Normal / expected 15 min; not live acceptance |
| Catalog, resource/version, series IDs | UNKNOWN; no station-specific record or authorized Preview/Response |
| Measured quantity/sensor, actual cadence | UNKNOWN |
| Observation time semantics/timezone | UNKNOWN |
| Unit and vertical datum/benchmark | UNKNOWN |
| Threshold source/version/effective date | UNKNOWN |
| Rights | NOT_AUTHORIZED; no assigned station in project scope |

## User steps

### Historical Data Portal
Sign in personally at https://portal.mrcmekong.org/. Search Hydromet and Dai Ngai or 039812. Open the exact record/resource; record catalog ID, URL/title, resource/version and series ID, account access/price category, date coverage, and dataset-specific terms. Inspect Preview/schema first. Download only a small sample allowed by the account terms. If those terms do not expressly cover storage and model development, get written MRC permission first. Save the permitted export and rights document directly under D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\history.

Return: catalog ID/URL, resource/version and series ID, complete Windows path/filename, date range, and rights-document filename.

### Live/recent telemetry
Obtain official feed documentation and written station/series entitlement before any call. Ask MRC for the approved endpoint/base path, supported authentication, least-privilege scope, limits, and permitted read-only test. Confirm series/parameter; observation and receive-time semantics; timezone; cadence/latency; unit; datum; quality/revision flags; and threshold source/version. Do not infer the endpoint/auth from a chart or browser session. After approval, store the secret on Windows using MRC’s supported method, outside Git/logs and readable only by the worker account. Return only the configuration variable name or protected path, never the value. Save sanitized docs/Preview/Response under artifacts\mrc\authorized-intake\live-pilot.

## Unsent MRC request drafts

### A. Historical export
Subject: Request for authorized historical hydromet export and data-use terms for Dai Ngai 039812

Dear MRC Data Portal / Hydromet custodian,

I am preparing a Mekong water-level forecasting and local MLOps evaluation. Please identify the exact catalog record and resource/version containing the Dai Ngai, Viet Nam, station 039812 water-level series. Please confirm its station and series/parameter IDs, date coverage, schema, quality/correction flags, timestamp semantics/timezone, cadence, units, vertical datum, thresholds and provenance, export limits, and checksum/provenance.

May I download a small sample for [start date] to [end date]? Please provide the dataset-specific rights for storage, preprocessing, research, train/validation/test, model derivatives, internal display, publication/redistribution, attribution, and retention/deletion. If the current catalog terms do not cover these uses, please advise the written permission/license required.

Sincerely,
[Name / Organization / Contact]

### B. Live telemetry
Subject: Request for authorized limited MRC telemetry pilot for Dai Ngai 039812

Dear MRC Hydromet / Data Services contact,

Please advise the official authorization process for a limited read-only telemetry pilot, starting with Dai Ngai 039812. Please provide official feed/API documentation and confirm the approved endpoint/base path, MRC-supported authentication and least-privilege credential provisioning, permitted station/series IDs, response schema, observation/receive timestamps and timezone, cadence/latency, unit, vertical datum, quality/revision flags, threshold source/version, query limits/quota/retries, and the allowed uses for retrieval, internal display, storage, evaluation, model training/derivatives, publication and retention.

Please confirm that two small consecutive reads are permitted to verify freshness from new observation timestamps and values. Do not send credentials by email. A portal login or public chart status will not be treated as API entitlement.

Sincerely,
[Name / Organization / Contact]

## Acceptance status

- Live = LIVE_BLOCKED: no reads or new measurements; no station is live.
- History = BLOCKED; no authorized export or dataset-specific reuse/training rights. Benchmark NOT_RUN.
- Locked protocol: mrc-water-level-v1; SHA-256 f9a16a1c90a4437bf7b76620cde58ab0993977d874344317feba9d74ecc85d8c; holdout NOT_OPENED_NO_ELIGIBLE_MRC_HISTORY.
- Real-data /v1/forecast/trajectory acceptance NOT_RUN; API remains fixture-backed. MRC probabilities and 80%/95% intervals are not enabled.
- Supervisor/background transition not attempted. Long Xuyen remains the priority area for separate map-data collection.
- To continue, provide the history catalog/resource/series IDs, permitted Windows export path and rights document; plus official live API docs/entitlement, sanitized Response/Preview and Windows config name/path. Keep all secrets on Windows.
