# Mekong MLOps - Windows 11 live-alert deployment handoff

Date: 2026-11-21 (UTC). All repository, test, database, runtime, and report operations in this deployment were performed on [Windows host] over verified SSH. The local Luna session acted only as the SSH controller.

## Scope and source control

- Host: [Windows host] (ueser@100.123.121.119); checkout: D:\CodexProjects\MekongMLOps.
- Verified SSH identity fingerprint: SHA256:q0IAEIz/cDudZA/WhFoZvwVGmtFFQpBLqSQ97upeyQk; verified host key fingerprint: SHA256:n/bcs5djbz3EkFWPyGld6p6IwIAriugAxDrAbOzlYHM.
- Starting branch: milestone-2-mlops-local; starting HEAD: af00db95debc26811732d222c40ceb461866b593; checkout was clean before these edits.
- No reboot, WSL, Docker, Windows 10, volume, or external alert-dispatch changes.
- Deployment files remain in this checkout. Git diff whitespace check passed with the existing CRLF baseline honored. Windows core.whitespace=cr-at-eol was used; existing line endings were not normalized.

## Native runtime status

The native Python supervisor currently runs in an attached SSH session. It manages the API and public-bulletin worker, binds the API to 127.0.0.1:8000, restarts a failed child, and rotates each log at 1 MB with three backups. No Mekong Scheduled Task was created. Keep the SSH Run session attached for this runtime; it is not configured for logoff/reboot auto-start.

- Supervisor: RUNNING; API: RUNNING; bulletin worker: RUNNING.
- Self-recovery smoke: deliberately stopped API parent PID 37684; supervisor restarted the API as PID 9468, with restart_count=1. /health returned 200 afterward.
- GET /health: status=ok, model loaded, source=fixture, version=mekong-ridge-99054f2bd55878f4.
- GET /api/status: successful in the pilot.
- GET /metrics: 200; mekong_http_requests_total present. This is the application's endpoint only; Prometheus and Grafana are NOT_RUN.
- Listener check: loopback-only on 127.0.0.1:8000.
- External alert dispatch: disabled.
- There are no Mekong Scheduled Tasks. A Windows task was not appropriate while no account has verified rights to read an authorized live feed/configuration.

### Three independent warning layers

| Layer | Current status | Evidence and interpretation |
|---|---|---|
| Official MRC bulletin | DELAYED_DATE_ONLY_BULLETIN | Public bulletin fetched at 2026-11-21T06:09:13Z; report date 2026-11-15. It has no station measurement time, so it is not live telemetry and is not model input. Worker log records 20 bulletin observation rows and 20 published forecast rows. |
| Project riverine signal | LIVE_BLOCKED | Station scope is empty (NOT_AUTHORIZED); database has zero telemetry syncs, zero timestamped telemetry observations, and zero real forecasts. No Vietnamese station forecast is emitted. |
| Official FFG | ACCESS_BLOCKED | No specific product/account entitlement or issued product with issue/valid time was provided. |
| Presentation reference | NCHMF flash-flood/landslide system | Reference only; no NCHMF feed ingestion is claimed. |

The API keeps observed threshold exceedance separate from forecast threshold exceedance, requires station metadata and recent timestamped data, and exposes 80%/95% bands only when calibration metadata is verified. Acceptance tests exercise these fail-closed paths with synthetic fixtures; they do not validate any real station threshold or interval.

## MRC access, rights, and secret handling

The official [MRC Data API Swagger](https://data-services.mrcmekong.org/) lists hydromet station/history routes and login/renew-token routes. This public documentation did not establish this account's scopes, API authorization flow, rate limits, station coverage, or live-feed entitlement. The [MRC portal terms](https://portal.mrcmekong.org/about/terms-of-service) distinguish metadata viewing from dataset download/purchase; portal login alone does not grant API, training, display, caching, or redistribution rights. The API OpenAPI/schema response and any authenticated response were not obtained.

The repo has no .env file; only .env.example exists. No current-process environment variable name containing MRC, TOKEN, SECRET, BEARER, AUTH, PASSWORD, or CREDENTIAL was present. Code uses MEKONG_MRC_DB_PATH, MEKONG_MRC_ARTIFACT_DIR, MEKONG_MRC_COVERAGE_PATH, MEKONG_MRC_TELEMETRY_AUTH_STATUS, and MEKONG_VN_STATION_SCOPE_PATH; these are database, artifact, status, and non-secret scope settings. There is no implemented credential variable because the official auth format is not verified. The old hard-coded Bearer value was not printed, tested, or used. Local secret material is excluded from Git by .gitignore rules for /config/local/, /secrets/, and *.mrc-auth.json.

Do not send a secret in chat. Once MRC supplies the supported auth mechanism, return only its documentation and the authorized configuration variable/path name. Store the secret on Windows, outside the repo and logs, with an ACL limited to the Windows account that runs the worker. For a file-based mechanism, a suitable user-owned location is %LOCALAPPDATA%\MekongMLOps\secrets\; the final filename and contents must follow MRC's verified auth mechanism. No secret file was created or populated during this deployment.

## Station scope, forecasting, and FFG

config\vn_station_scope.json currently contains authorization_status=NOT_AUTHORIZED, all rights false, and an empty stations list. No Vietnamese target station is admitted. The named candidate inputs Kratie, Neak Luong, and Koh Khel are excluded until station IDs, river/branch topology, data rights, and actual-availability timing are verified; no forecast target is assigned to them. No other station was inferred from a public bulletin or fixture.

- Historical export and MRC persistence/Ridge benchmarks: NOT_RUN (no authorized history export/license).
- Ridge with authorized upstream inputs: NOT_RUN (same history and as-of availability proof missing).
- Live ingestion and two-update-per-station proof: LIVE_BLOCKED (no authorized feed and no new timestamped readings).
- Lead time, false alarms, missed events: NOT_RUN (no eligible event history).
- 80%/95% intervals: hidden/unavailable until calibrated on authorized holdout data.
- MRC FFG versus Southeast Asia FFG product: unselected and ACCESS_BLOCKED. WMO lists both an MRC FFGS covering Cambodia, Lao PDR, Thailand, and Vietnam and a Southeast Asia FFGS; this does not establish feed access or product rights ([WMO FFGS coverage](https://community.wmo.int/site/knowledge-hub/programmes-and-initiatives/hydrology-and-water-resources/flash-flood-guidance-system-ffgs-global-coverage)).
- [NCHMF](https://luquetsatlo.nchmf.gov.vn/) is presentation reference only.

## Regression, fixtures, UI, and artifacts

- Native Windows Python: 3.15.2.
- python -m compileall -q mekong_mlops tests scripts: passed.
- python -m pytest -q tests: 41 passed, 2 third-party MLflow deprecation warnings; log: D:\CodexProjects\MekongMLOps\artifacts\windows-native-alert\logs\regression-final-20261121.log; SHA-256 2AC121FA2754FC6974D562365F9B93146900C56348F1AEAF0188EDAE09674D2B.
- Fixture/replay only: model mekong-ridge-99054f2bd55878f4; bulletin source public_bulletin_fetch, report date 2026-11-15. Neither is labelled live telemetry.
- UI visual inspection: BLOCKED. The prior in-app browser screenshot action was rejected by the permission review. An authorized visual check can be made in a browser on [Windows host] at http://127.0.0.1:8000/; no screenshot or three-tab visual acceptance is claimed from this run.
- Consistent SQLite pre-change backup, made with SQLite's backup API: D:\CodexProjects\MekongMLOps\artifacts\windows-native-live-alert\backups\mrc-pre-live-alert.sqlite3; SHA-256 d2da7db88425c5e6f8d89869d14c0b95370f8f2240e5f8287416c1f4ad86bcb0; manifest ...\mrc-pre-live-alert.backup.json. The project database itself was not overwritten by regression tests; runtime and regression databases are isolated under artifacts\windows-native-live-alert\ and artifacts\windows-native-alert\.

## Run, status, stop, and rollback

From a persistent SSH controller session, run the foreground supervisor and keep that session open:

    Set-Location 'D:\CodexProjects\MekongMLOps'
    .\scripts\windows_native_alerts.ps1 Run

From another SSH session, inspect or stop:

    Set-Location 'D:\CodexProjects\MekongMLOps'
    .\scripts\windows_native_alerts.ps1 Status
    .\scripts\windows_native_alerts.ps1 Stop

Runtime state and bounded logs:

- D:\CodexProjects\MekongMLOps\artifacts\windows-native-live-alert\runtime\supervisor.json
- D:\CodexProjects\MekongMLOps\artifacts\windows-native-live-alert\logs\api.log
- D:\CodexProjects\MekongMLOps\artifacts\windows-native-live-alert\logs\bulletin_worker.log

Code rollback: stop the supervisor, then revert the deployment commit recorded by Git; SQLite backup remains separately available at the path above. Do not reset or modify the Windows 10 checkout, VHDX, volumes, or projects.

## Exact inputs needed to unblock real-data work

1. Historical MRC data: official catalog ID/title; exact export path on Windows 11; dataset-specific terms/license for retention, research, train/validation/test, derivative models, display, and redistribution; schema and station metadata.
2. Live telemetry: official endpoint/auth documentation; the authorized configuration variable/path name (never its secret value); read, cache, forecast-training, and forecast-display rights; rate/query limits; eligible Vietnamese target and upstream station IDs.
3. Station metadata for each authorized ID: country, river and branch/topology, timezone, cadence, units, vertical datum, quality flags, and authoritative threshold source/version/effective date.
4. FFG: selected official product/system, Vietnam geographic coverage, feed/account authorization, licensing, and explicit issuance/valid times.
5. After authorization, provide two successive update results with genuinely newer measurements for the same stations. The pipeline records measurement and receipt times and checks duplicates, late/corrected rows, freshness, and timestamp consistency before marking a station live.

Until these arrive, keep the deployment LIVE_BLOCKED for telemetry, keep real forecasting and training NOT_RUN, and keep FFG ACCESS_BLOCKED. The currently running API and worker prove only native runtime and public bulletin/fixture behavior.
