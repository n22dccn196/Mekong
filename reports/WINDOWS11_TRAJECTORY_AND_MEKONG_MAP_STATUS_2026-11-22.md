# Windows 11 trajectory, Dai Ngai feed, and Mekong flood-map status

**Evidence date:** 2026-11-22 (Asia/Bangkok)  
**Host / checkout:** [Windows host], `D:\CodexProjects\MekongMLOps`  
**Base HEAD verified before edits:** `a6321cf67815ddaa885e76aa3c805d4b58551ec1`  
**Branch:** `milestone-2-mlops-local`  
**SSH host key:** ED25519 `SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM`

## Scope and current runtime

All project edits, test data, logs, and reports in this handoff were written on Windows 11 over strict-host-key SSH. The local controller did not hold a project checkout. Windows 11 reports build 26200. No reboot, WSL/Virtual Machine Platform enablement, Docker install, Windows 10 change, background-service creation, or supervisor migration was performed.

At the start of this work, HEAD matched the requested commit. The API and cadence-audit changes from the ongoing pilot were present as uncommitted work; this handoff includes them with the new trajectory code and tests. The final Git commit is the successor to the base HEAD above.

The existing native process remains loopback-only at `127.0.0.1:8000`. Read-only checks returned `/health=ok`; `/api/status` reported serving model `mekong-ridge-99054f2bd55878f4`, `source_type=fixture`, one-step/15-minute contract, and fixture benchmark data (4,800 records, 4 stations). The running OpenAPI document does not list `/v1/forecast/trajectory`, so the process has not loaded this handoff's code. ASGI tests exercise the changed route; the live supervisor was not restarted because MRC telemetry is still blocked. Browser visual checks were NOT_RUN. Docker, Prometheus scraping, and Grafana were not tested or changed.

## Dai Ngai 039812 feed evidence

The public MRC monitoring index currently lists Dai Ngai / Bassac / station `039812` / Viet Nam / HYCOS, with public status `Normal`, and says the station is supposed to send every 15 minutes. This is public station metadata, not a fresh observation or project permission. The station-specific page yielded no readable series in this inspection. No redacted Response/Preview or metadata export was present in either authorized-intake folder. No MRC endpoint was called.

| Field | Evidence available | Acceptance status |
|---|---|---|
| Station identity | Official index: Dai Ngai, Bassac, `039812`, Viet Nam, HYCOS | Metadata verified |
| Parameter / series ID | Public index does not identify the exact response series | NOT_VERIFIED |
| Measurement timestamp / timezone | No readable series or permitted sample | NOT_VERIFIED |
| Actual cadence / latency | Expected send interval is 15 minutes; observed cadence is unknown | NOT_VERIFIED |
| Unit / vertical datum / gauge zero | No permitted sample or metadata record | NOT_VERIFIED |
| Threshold value and provenance | No station-specific value, datum, source/version, or effective date | NOT_VERIFIED |
| Consecutive newer measurements | No authorized pulls or response samples | LIVE_BLOCKED |
| Authorized Vietnamese stations | `config/vn_station_scope.json` says `NOT_AUTHORIZED`; 0 authorized stations | BLOCKED |

The current `/api/alerts/layers` response reports project riverine `LIVE_BLOCKED`, scope `NOT_AUTHORIZED`, zero authorized Vietnamese stations, and no signals. The official bulletin remains delayed/date-only replay (report date 2026-11-15); FFG remains `ACCESS_BLOCKED`. These are separate classes. None is tagged as live telemetry. The external dispatch flag is false.

To verify Dai Ngai, place a secret-redacted Response/Preview or official metadata export in `D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\live-pilot\`. It must establish the catalog/station/series IDs, parameter, observed and received timestamps, timezone, cadence, quality flags, unit, datum/gauge zero, and threshold source/version/effective date. Two consecutive authorized pulls must store distinct newer measurement times before the station can be marked live. An HTTP 200 or public `Normal` status is insufficient.

## Forecast-path implementation and tests

The code adds a canonical cadence-coverage audit and a recursive one-step trajectory path for engineering evaluation. The implementation uses UTC timestamps and metre normalization, requires exact point-in-time history, performs no interpolation, limits the path to 96 cadence steps, and reports missing observations explicitly. It separates the observed threshold state from the first discrete forecast step at or above a verified threshold. The crossing response includes the bracketing observation/forecast times and does not interpolate a crossing time.

Threshold signals stay hidden unless station datum, unit, value, source, and version are present and match. Exceedance probability and 80%/95% intervals remain `NOT_CALIBRATED` with `display_allowed=false`; the code does not present them as verified outputs.

For real-source API requests, the new route rejects client-supplied history and reads the latest 97 observations from the server-side SQLite telemetry store, restricted to the authorized station scope. It checks that the stored latest time still matches the latest verified telemetry time and blocks serving until the recursive path has a separately verified time-split evaluation. This route is not loaded by the currently running API process.

Fixture-only checks covered cadence gaps, a 15-minute recursive path, a first synthetic threshold crossing at 45 minutes, datum mismatch, already-above-threshold handling, missing-history status, and the real-route server-store boundary using a temporary synthetic database/scope. Those simulated rights and observations are test scaffolding only; they are not MRC evidence and do not establish live telemetry.

Windows-native regression command:

```powershell
Set-Location D:\CodexProjects\MekongMLOps
.\.venv\Scripts\python.exe -m pytest -q
```

Result: **47 passed, 2 third-party deprecation warnings in 14.50 seconds**. The warnings came from MLflow SQLAlchemy `noload` and `codecs.open`. Log: `reports\windows11_recursive_path_pytest_20261122.log`.

Real-data persistence/Ridge comparisons, target-only versus upstream/tide/rain/operations feature groups, station/horizon calibration, false alarms, misses, and lead time remain NOT_RUN. No real flood forecast, probability, or interval is enabled.

## Map workstreams

The preflight report's Da Nang proposal is superseded by the current scope. The **priority region for first hydraulic data acquisition is the Long Xuyen Quadrangle / Long Xuyen City area in An Giang**, within the Vietnamese Mekong Delta. This is the best-documented candidate found, not a model-ready or released project domain.

An official 2015 Mekong Delta study reports a VRSAP hydraulic model with a DEM dated 2008, water levels at more than 3,000 nodes for 1998/2000/2004, 23 water-level stations, five flow stations, boundary water levels/flows, rainfall/evaporation and initial conditions. It reports good/very-good EF and R² categories and includes observed/simulated hydrographs for Long Xuyen in 2004. A MARD-hosted GIZ report separately describes Long Xuyen's drainage model and a satellite-adjusted DEM. These reports establish documented historical work, not access to those raw inputs, current datum compatibility, dataset reuse permission, or independent validation files for this project. The MCRP upper-delta assessment states that its proposed Long Xuyen floodway assessment was preliminary and that a full 2D model needs a DTM, breaklines/canals/dikes, river and sea boundary conditions, roughness, calibration, and verification. Therefore the area is selected for data-rights and input recovery; the model build remains **BLOCKED**.

| Track | Current evidence and state |
|---|---|
| Official released layers | NCHMF's official web map presents rainfall, water-level/flow gauges, alarm levels, FFG/DBZ, works, and base/remote-sensing layers. MRC Toolbox exposes historical modeled flood animation/depth/duration for the Mekong Delta, including 2000. Project feed/reuse rights, API schema, and valid-time semantics are not established. **Integration BLOCKED; reference only.** |
| Hydraulic model | Priority candidate: Long Xuyen Quadrangle / Long Xuyen City. Historical reports document terrain/model work and gauge comparisons, but project raw DEM/bathymetry/cross-sections, CRS/vertical datum, river/tide boundary hydrographs, structure operations, calibration series, independent event validation, and reuse rights are absent. **Model BLOCKED; no depth map generated.** |
| Spatial ML | No independent georeferenced observed-depth labels, event extents with validation metadata, or rights are in the project. Hydraulic or VRSAP modeled depth is not an independent ML target. **BLOCKED; no spatial ML training run.** |

Keep three map products separately identified: (1) official issued products and their issue/valid times; (2) independently observed flood extent/marks with event and observation times; and (3) project-modeled depth with model version, scenario, datum, and validation. No project map is published. The NCHMF page is a presentation reference, not proof of machine-readable integration rights.

## Exact inputs still needed

1. **Live telemetry for 039812 and any additional stations:** catalog and series IDs; redacted Response/Preview or official schema; endpoint/auth documentation and station-level read/display/evaluation/model-use/retention rights; two successive samples with new measurement timestamps; station timezone, actual cadence, unit, datum/gauge zero, quality flags, and thresholds with source/version/effective date.
2. **Secure Windows configuration:** the MRC-supported credential mechanism plus the Windows variable name or protected configuration path and its reader ACL for the worker account. Share only the name/path and setup instructions here, never the secret, cookie, or token. Portal login alone does not prove feed entitlement.
3. **Historical data:** catalog/resource ID and version, reuse/training terms, station/date scope, schema/time/unit/quality metadata, and the export's full Windows path under `D:\CodexProjects\MekongMLOps\artifacts\mrc\authorized-intake\history\`.
4. **FFG:** official product/region scope, use rights, authorized feed/export, issue and valid timestamps, and version.
5. **Long Xuyen hydraulic pilot:** permitted DTM/DEM and bathymetry/cross-sections with CRS and vertical datum; river/canal and structure geometry/operations; upstream flow and downstream river/tide boundary time series; rainfall where in scope; event-matched observed water levels/flood extent/depth for independent calibration and validation; source and use rights for every file.
6. **Spatial ML:** independent event-labelled depth observations with coordinates/CRS/datum, acquisition time and quality, plus rights for training and display.

If only authorized history arrives, run the locked persistence/Ridge protocol while keeping live telemetry `LIVE_BLOCKED`. Do not open 80%/95% bands or release research signals until their own station-period validation gates pass.

## Official sources reviewed

- [MRC near-real-time monitoring index and Dai Ngai station](https://monitoring.mrcmekong.org/station/039812) — station identity/status and expected 15-minute reporting only.
- [MARD/MONRE-hosted 2015 Mekong Delta VRSAP study](https://adaptation.dcc.mae.gov.vn/wp-content/uploads/2022/06/Bao-cao-tong-hop_BDKH44.pdf) — model inputs and boundaries (pp. 130, 136), gauge/calibration evidence (pp. 137–138, 237–239).
- [MARD-hosted Mekong Urban Flood Proofing and Drainage Programme final report](https://mcrp.mard.gov.vn/FileUpload/2021-09/mv4u1KS0ekOwqmmR201122%20-%20FPP%20Final%20Report%20EN.pdf) — Long Xuyen drainage model and DEM discussion (p. 46).
- [MARD/MCRP Water Management in the Upper Mekong Delta](https://mcrp.mard.gov.vn/FileUpload/2021-09/4dh8WmVG4Emyn9M92016%20-%20ICMP%20-%20Water%20Management%20in%20the%20upper%20Mekong%20Delta%20-%20EN.pdf) — Long Xuyen Quadrangle preliminary hydraulics and full-model input requirements (pp. 32–35, 54).
- [DWRM WRI-CosMaDSS overview](https://dwrm.mae.gov.vn/xay-dung-cong-cu-ho-tro-ra-quyet-inh-quan-ly-vung-bo-va-hoat-ong-ho-chua-thuong-nguon-en-vung-bo-bien-ong-bang-song-cuu-long-15464.htm) — coastal Mekong system described as integrating hydromet, tide, topography, coastline, and other data; project access/validation is not established.
- [MRC DSF/Toolbox applications](https://portal.mrcmekong.org/toolbox/application) — historical modeled flood animation/depth/duration, not a live warning feed.
- [NCHMF flash-flood and landslide warning map](https://luquetsatlo.nchmf.gov.vn/) — official presentation reference and visible map layers.

No MRC request was sent. No password, cookie, legacy Bearer value, or protected endpoint was accessed.
