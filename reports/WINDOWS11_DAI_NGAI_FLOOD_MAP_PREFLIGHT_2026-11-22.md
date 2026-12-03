# Windows 11 Dai Ngai and flood-map preflight
**Evidence date:** 2026-11-22 (Asia/Bangkok)  
**Host / checkout:** [Windows host], D:\CodexProjects\MekongMLOps  
**Verified base commit:** 25972b9cf2cfd63d53d65b123b34fa70cec6bbba
Documentation-only handoff. No MRC endpoint, portal account, browser session, chart key, credential, or protected resource was accessed. No WSL/Docker/VM feature, scheduled task, Windows service, or process was started or changed.
## Windows 11 snapshot
- Strict SSH with the verified identity and known host key succeeded. Recorded ED25519 fingerprint: SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM.
- Before this report: HEAD 25972b9cf2cfd63d53d65b123b34fa70cec6bbba; branch milestone-2-mlops-local; working tree clean.
- Existing native supervisor remained running as [Windows host]\UeSer. API listener 127.0.0.1:8000; /health returned ok, model mekong-ridge-99054f2bd55878f4, source fixture.
- /api/alerts/layers: bulletin DELAYED_DATE_ONLY_BULLETIN (report date 2026-11-15); project riverine LIVE_BLOCKED / NOT_AUTHORIZED, zero authorized Vietnamese stations; official FFG ACCESS_BLOCKED; external dispatch disabled.
- config/vn_station_scope.json has NOT_AUTHORIZED, all rights false, and no stations. The authorized-intake history/live-pilot directories have no data payload. No background task/service is configured. The existing supervisor is unchanged.
## Dai Ngai 039812
The official MRC monitoring index lists Dai Ngai, station 039812, Bassac, Viet Nam, HYCOS, public status Normal. It says the station is supposed to send every 15 minutes and that station selection shows water-level charts. This is public metadata and expected cadence only; Normal is not a fresh reading or authorization. The station-specific page returned no readable chart content in the available read-only inspection.
| Field | Evidence | Status |
|---|---|---|
| Station, river, country | 039812, Bassac, Viet Nam | Public metadata; not authorized for this project |
| Series type | Generic MRC description: water-level chart | Exact parameter/series ID and other variables NOT_VERIFIED |
| Cadence | Expected send every 15 minutes | Actual cadence/latency NOT_VERIFIED |
| Measurement time/timezone | Not in readable page or intake | NOT_VERIFIED |
| Unit, vertical datum, gauge zero | Not present | NOT_VERIFIED |
| Threshold/source/version/effective date | Not present | NOT_VERIFIED |
| History or redacted Response/Preview | No readable series or authorized sample in intake | NOT_RUN |
| New live measurements | 0 of 2 successive newer observations verified | LIVE_BLOCKED |
No chart image was used to infer a key; no undocumented route was scraped; no API request was made. Public Swagger routes do not prove account auth scope, station entitlement or data-use rights. CKAN Hydromet says ΓÇ£No License ProvidedΓÇ¥; portal registration alone is not dataset-specific permission.
**Safe handoff:** after personal portal sign-in, return catalog/station record ID and official documentation or written permission for telemetry, station 039812, display/evaluation, model use and retention. Place only a permitted secret-redacted Response/Preview or metadata export at D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\live-pilot\. Also return official endpoint/auth documentation and approved Windows credential configuration name/path, never its value in chat. The sample must establish station ID, parameter, measurement/receipt times, timezone, unit, datum, cadence/quality flags and threshold provenance. Require two successive readings with distinct newer measurement timestamps before marking it live.
## Forecast and requested outputs
The locked protocol is mrc-water-level-v1, LOCKED_BEFORE_HOLDOUT, hash f9a16a1c90a4437bf7b76620cde58ab0993977d874344317feba9d74ecc85d8c. Holdout remains NOT_OPENED_NO_ELIGIBLE_MRC_HISTORY.
- Compare persistence and target-only Ridge on identical station/origin/cadence/horizon rows. Short term: +1 exact cadence step, +1h, +6h only when exact target times exist. Daily: native 1440-minute cadence/horizon 1, with no resampling or gap filling.
- Require >=90% exact cadence continuity; temporal split 60/15/10/15 for train/selection/calibration/test with crossing labels purged. Minimum 200/40/40 train/selection/test rows per station/horizon. Ridge requires test MAE >=5% below persistence and RMSE no higher.
- Upstream, tide, rain and operations inputs are not authorized/inspected. Evaluate groups separately on identical eligible rows and splits; retain only out-of-sample useful inputs actually available at each origin. Public topology alone does not authorize non-Vietnam inputs.
- Current /v1/forecast returns one target time and point stage in metres, model/data versions, horizon and optional verified intervals. Riverine logic separates observed/predicted threshold exceedance and gates on authorization, freshness, unit/datum and threshold provenance. It currently returns categorical crossing status, not a multi-step stage path, first forecast crossing time or calibrated exceedance probability.
- Do not derive these missing outputs from fixture data. They require authorized history, verified station thresholds and separate calibration/evaluation. 80%/95% intervals remain hidden unless locked station-period-horizon criteria pass. Event counts, calibration/reliability, false alarms, misses and lead time are NOT_RUN until independent history supports them.
| Output | Status |
|---|---|
| Authorized Vietnamese stage path | NOT_RUN; fixture is not a station result |
| Observed threshold crossing | Guard exists; Dai Ngai observation/threshold absent |
| Forecast crossing time / lead time | NOT_IMPLEMENTED in current response; NOT_RUN |
| Exceedance probability | NOT_IMPLEMENTED as calibrated output; NOT_RUN |
| 80%/95% intervals | Hidden pending validation |
| MRC persistence/Ridge and feature groups | NOT_RUN; no eligible authorized history/inputs |
Keep official MRC bulletin, project riverine research signal and official Vietnam FFG separate. The current bulletin is delayed/date-only replay, not live. FFG is ACCESS_BLOCKED pending product rights, Vietnam scope and issue/valid-time semantics.
## Flood-map tracks
No project geospatial data was found. Matching raster/vector files are only PyArrow/SciPy package test fixtures inside .venv, not Mekong inputs or labels.
| Track | Evidence and decision |
|---|---|
| Official permitted layers | NCHMF's official map presents rain, water-level and flow stations, alarm levels, FFG/DBZ, infrastructure and remote-sensing/base-map layers. The site shows system login. No permitted feed/API, schema, terms or access scope is present. Presentation-reference-only; integration BLOCKED. |
| Hydraulic model | Provisional candidate: Da Nang, October 2025 flood. An official MARD/VDDMA report describes 400 GNSS-surveyed flood marks and a separate IOC survey of 220 (overlap/unique IDs unknown), 1,304 historical landslide points and 49 flash-flood areas, plus local rain/flood instrumentation. It links the city inundation map, which did not load in the read-only inspection. No raw survey/map file is in the project. This is the clearest documented candidate found, not proof of complete model-ready data. Region NOT_LOCKED; model BLOCKED. Need permitted raw observations with IDs, coordinates/CRS, time/event, water-level-vs-depth meaning, vertical datum/benchmark and quality; terrain and river bathymetry/cross sections; structures; rainfall and upstream/downstream boundary hydrographs; operations where applicable; and independent validation. Do not add 400+220 or assume marks are complete independent depth labels. |
| Spatial ML | No independent georeferenced depth labels/permission are present. Reported marks alone do not establish a complete depth target set. BLOCKED pending independent event-labelled depth/extent, CRS/datum and rights. If supplied, split by event and spatial block, not random neighboring points. |
Copernicus DEM is a possible terrain-screening source only after access/tile checks. It is a global 30 m/90 m digital surface model including buildings, vegetation and infrastructure, not channel bathymetry or a validated local bare-earth model. The 30 m view service has registration/category restrictions. No DEM was downloaded. HEC-RAS 7.0.2 is officially available for Windows 10/11, but was not installed/run because complete authorized model inputs are absent.
Keep separate map layers for (1) official issued products with issue/valid time, (2) observed flood extents/marks with observation time, and (3) modelled depth with model/version, scenario, datum and validation. Nothing is currently published by this project.
## Remaining inputs
1. Live: official endpoint/auth docs; written entitlement/scope for 039812 and other allowed stations; display/evaluation/model/retention terms; approved credential mechanism and Windows config name/path; permitted redacted Response/Preview in live-pilot intake.
2. History: exact catalog ID/record/resource version; dataset-specific reuse/training terms; authorized stations/date range; export filename and full Windows path under artifacts\mrc\authorized-intake\history\; schema/time/unit/quality conventions.
3. Threshold: station value, unit, datum, source/version/effective date and warning semantics.
4. FFG: product/Vietnam scope, terms, authorized feed/export, issue/valid times and version.
5. Map: official-layer and Da Nang data access/terms; unique IDs/overlap for 400/220 marks; CRS/datum/measured variable; terrain, bathymetry, boundary/rain/operations inputs and independent validation labels.
No MRC request was sent for the user. No password, cookie, token or old authorization was read or used. If only authorized history arrives, run the locked benchmark while live stays LIVE_BLOCKED. A public chart remains metadata/reference, not a project live feed.
## Official references
- MRC monitoring index and Dai Ngai: https://monitoring.mrcmekong.org/ and https://monitoring.mrcmekong.org/station/039812.
- MRC API route index: https://data-services.mrcmekong.org/.
- MRC portal terms: https://portal.mrcmekong.org/about/terms-of-service.
- CKAN Hydromet: https://ckan.mrcmekong.org/dataset/hydromet.
- MARD/VDDMA Da Nang report and linked map: https://phongchongthientai.mard.gov.vn/Pages/da-nang-xay-dung-ban-do-so-phuc-vu-ung-pho-lu-lut.aspx and https://muangap.danang.gov.vn/.
- NCHMF official map: https://luquetsatlo.nchmf.gov.vn/.
- Copernicus DEM/access update: https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM and https://dataspace.copernicus.eu/news/2026-8-25-copernicus-dem-30m-view-service-update.
- HEC-RAS Windows distribution: https://www.hec.usace.army.mil/software/hec-ras/download.aspx.