# Public MRC catalog release status — 2026-11-23

Host: [Windows host] (Windows 11)  
Checkout: D:\CodexProjects\MekongMLOps  
Implementation commit: 84ba983b112d162f3f5d3b203773f9a5474903be on milestone-2-mlops-local  
main: d77a8a025793e583aff73d61ac463f1a2dc97568 (unchanged)  
Checkout working tree: clean after this report is committed.

## Release scope

The user instructed that every result and every station be public. The current MRC station catalog contains 79 unique six-digit IDs; all 79 rows were marked showOnWebsite=true. The public scope now contains all 79, with no catalog station excluded:

| Country | Stations |
|---|---:|
| Viet Nam | 17 |
| Cambodia | 21 |
| Thailand | 16 |
| Lao PDR | 23 |
| China | 2 |
| **Total** | **79** |

This is catalog-wide display, not a claim that every upstream station is hydraulically useful for a Vietnam forecast. Forecast eligibility remains station-specific and limited to the two previously benchmarked Vietnam stations.

The user instruction is recorded in artifacts\mrc\portfolio_demo\display_scope_manifest.json and rights_manifest.json; both have SHA-256 32a78d71289bc3ab9004e4bbcf60b0f89b989a021d96acc391994a0e0c1e7379. The previous two-station rights_manifest.json is retained at artifacts\mrc\portfolio_demo\acceptance\2026-11-23\pre-full-catalog-public\rights_manifest.before.json. benchmark_rights_manifest.json remains unchanged at SHA-256 527d3672dc33e798eaea3846793b7d20a116193130160fb35cfa5ef891267924.

The rights manifest records the user's operator authorization. A separate MRC-issued reuse license is not attached to the repository, so MRC terms remain independently NOT_ASSESSED.

## Collection and API evidence

Windows-native collector cycle 20261122T201258Z finished at 2026-11-22T20:15:45.163507Z:

- 79 selected; 64 returned usable telemetry; 15 failed payload/measurement validation (HTTP 200 responses, collector recorded CollectorError).
- 80,891 new points; 96,465 unchanged; 0 corrected; 0 duplicate; 0 missing timestamps.
- 23 stations had consecutive measurement-progression proof during this run.
- Raw payloads and SQLite remain under ignored artifacts\mrc\telemetry\recent; they are not in Git.

At 2026-11-22T20:21:42Z, Funnel API /v1/public/overview returned HTTP 200 and 79 unique station IDs with metadata for all 79. Statuses at that capture:

| Status | Stations |
|---|---:|
| LIVE_VERIFIED | 23 |
| LIVE_AWAITING_NEXT_MEASUREMENT | 2 |
| LIVE_BLOCKED | 23 |
| STALE | 15 |
| SOURCE_ERROR | 15 |
| METADATA_INCOMPLETE | 1 |
| **Total** | **79** |

The 15 source-error IDs are 451305, 908001, 450701, 450502, 440201, 901503, 908002, 981702, 980601, 902602, 014500, 290113, 270101, 530101, 010402. These are not labeled live. The stale and blocked station IDs, reasons, measurements, receive times, and forecast gates are in the station CSV evidence.

Dai Ngai 039812 appears in the public observation feed with its measured and received UTC timestamps. It has no forecast because it has no verified station-specific benchmark.

Forecasts remain ready only for 039801 and 019803, with horizons 15, 60, and 360 minutes. Model version: mekong-ridge-15m-step1-144988bd250f; current stored forecast generation at the API capture was 2026-11-22T20:10:47Z. No new model was trained or promoted. Threshold warnings, exceedance probabilities, and 80%/95% intervals remain disabled/unverified.

Evidence files on Windows:

- artifacts\mrc\portfolio_demo\acceptance\2026-11-23\public-all\public-overview-20261122T202142Z.json — SHA-256 c671d66f0da0cf75ac2acc30233bfecf87a9d4971bb8c3b6e9691f14053ce26e.
- artifacts\mrc\portfolio_demo\acceptance\2026-11-23\public-all\station-status-20261122T202142Z.csv — SHA-256 4e5402488dc87959f74e171d2613ebefe950ecc282de22ea63ce7a5a4b9d25bf.
- artifacts\mrc\portfolio_demo\acceptance\2026-11-23\public-all\public-all-evidence-20261122T202142Z.json — HTTP/CORS checks and evidence hashes.
- artifacts\mrc\portfolio_demo\acceptance\2026-11-23\public-all\pytest-full-catalog-windows11.log — 70 passed, 2 dependency deprecation warnings; compile and git diff --check also passed.

## Public surfaces

The existing Tailscale Funnel still maps HTTPS 8443 to loopback 127.0.0.1:8100. Its root now serves the corrected dashboard from the Windows checkout, and its read-only API returns all 79 stations:

- Current full-catalog dashboard: https://[private host][API port redacted]/
- API: https://[private host][API port redacted]/v1/public/overview

HTTP checks from the Windows host at capture time: /, /config.js, /assets/app.js, /assets/app.css, /healthz, and /v1/public/overview returned 200; approved GitHub Pages CORS preflight returned 204; an unapproved origin returned 403; /admin and /docs returned 404; POST to the overview returned 405. These are HTTP checks, not GUI/browser acceptance. No independent non-tailnet client or desktop/mobile screenshot was run.

GitHub Pages still serves HTTP 200 at https://n22dccn196.github.io/Mekong/, but remote gh-pages remains 555e26dfd91e72d962f3445d9d8461f361f3e60a. The corrected static frontend is prepared and committed locally as 0d68162879fd9a37ebe5cc6f65a92bd25b0a900f; only index.html, assets/app.js, and assets/app.css are in that candidate. main was not changed and no force-push was attempted.

Publishing the Pages candidate is BLOCKED: on the Windows 11 account [Windows host]\UeSer, gh auth status reports the n22dccn196 token invalid, and an HTTPS push dry-run cannot obtain credentials. The Pages API settings endpoint also returned 404 under this invalid login; the live Pages URL and public gh-pages commit were still readable. The already-public Funnel dashboard above serves the corrected UI and all 79 stations while Pages credentials are restored.

To finish the Pages update from Windows 11 PowerShell, run:
gh auth login --hostname github.com --git-protocol https --web
Complete GitHub's device login locally, then check gh auth status. Do not paste a token into chat. After that, push the prepared gh-pages candidate as a normal fast-forward to refs/heads/gh-pages; verify the remote SHA and Pages assets. The local candidate is already committed.

## Runtime and rollback

- MekongPortfolioDemoReadOnlyApi: Running, bound to loopback 127.0.0.1:8100.
- MekongMRCRecentCollector: Ready, 15-minute schedule, limited task principal; its action calls RunPortfolioCycle.ps1, which now reads the 79 station IDs from rights_manifest.json. The full-catalog cycle script completed successfully manually; the next scheduled run is expected to use the same manifest.
- MekongPortfolioPrivatePreview: unchanged and Running; Serve 8444 remains tailnet-only.
- Funnel 8443 remains public and points only to the read-only API service. No WSL, Docker, reboot, new service, or Windows 10 changes.

API/scope rollback: restore artifacts\mrc\portfolio_demo\acceptance\2026-11-23\pre-full-catalog-public\rights_manifest.before.json to artifacts\mrc\portfolio_demo\rights_manifest.json, then restart MekongPortfolioDemoReadOnlyApi. This restores the prior two-station public API allowlist. The benchmark manifest is untouched. The collector uses the active rights_manifest.json, so its next cycle also returns to those IDs.

Pages rollback after it is published: create a normal revert commit for 0d68162879fd9a37ebe5cc6f65a92bd25b0a900f and push it; do not force-push. Current remote Pages SHA is still 555e26dfd91e72d962f3445d9d8461f361f3e60a.


## Scheduled-task follow-up — 2026-11-22T20:29Z

The 15-minute Scheduled Task ran while no SSH command was active. It read the 79-ID rights manifest and completed 20261122T202541Z from 20:25:41Z to 20:28:21Z with task result 0:

- 79 selected; 64 successful; 15 failed payload/measurement validation.
- 50 new points; 177,311 unchanged; 0 corrected; 0 duplicate; 0 missing timestamps.
- 25 consecutive measurement-progression proofs.
- Forecast refresh completed. It emitted no forecast rows because Chau Doc and Tan Chau had only one new measured timestamp since the previous accepted origin; the current live-verification gate correctly kept their forecasts hidden.

The latest public API capture at 20:29:33Z still returned 79 unique IDs. Current statuses: 25 LIVE_VERIFIED, 2 LIVE_AWAITING_NEXT_MEASUREMENT, 25 LIVE_BLOCKED, 11 STALE, 15 SOURCE_ERROR, 1 METADATA_INCOMPLETE. Forecast count is currently zero. This supersedes the 20:21Z snapshot above for current forecast visibility.

Dai Ngai 039812 is LIVE_VERIFIED at measured 20:15Z, received 20:26:27Z; it has no station-specific benchmark. Chau Doc 039801 and Tan Chau 019803 measured 20:15Z and are waiting for another new timestamp; their forecasts are hidden. No fixture/replay data was used.

New Windows evidence:
- public-overview-20261122T202934Z.json — SHA-256 0cda449ad8f8c07262ecda8592744d44486fa70bc254dda6c700f941994e247c.
- station-status-20261122T202934Z.csv — SHA-256 31740d603ccaf2d2d7179c9de43565eb5aef5c5a5cb60d4ff51a4927621884f6.
- public-all-evidence-20261122T202934Z.json — SHA-256 084709f4bf17097202deedc6727a2778473292dd9c20243eeecefbdfa7c54b5f.

All route, CORS, admin, POST, and Pages HTTP checks in this capture matched the results above. GitHub Pages remains on its old remote branch SHA until GitHub HTTPS auth is restored; the current all-catalog dashboard is available from the Funnel root URL listed above.

## Publication follow-up — 2026-11-23

This addendum supersedes the earlier Pages authentication blocker and older API capture.

- User pushed normally; remote gh-pages and Windows gh-pages-worktree both resolve to 0d68162879fd9a37ebe5cc6f65a92bd25b0a900f. Worktree is clean. Project HEAD before this report edit: 046ecb7a4c622f1202e2c7aaecce0a1364953508.
- Windows HTTP: Pages root, config.js, app.js, app.css all 200. config.js points to the Funnel URL.
- Existing API Scheduled Task was stopped; Start-ScheduledTask restarted it. A later SSH session confirmed it Running and loopback responsive. Funnel remains HTTPS 8443 to 127.0.0.1:8100. Funnel health and overview returned 200; 79 unique station IDs. Admin/docs 404; POST 405; approved Pages CORS 204; unapproved origin 403.
- Capture 2026-11-22T20:58:02.780Z, server 20:58:01Z, cadence 15 min, freshness limit 30 min. Counts: 37 LIVE_VERIFIED, 19 STALE, 15 SOURCE_ERROR, 7 LIVE_BLOCKED, 1 METADATA_INCOMPLETE.
- Chau Doc 039801 and Dai Ngai 039812 measured 20:45Z; received 20:56:24Z and 20:56:28Z; unit m. Zero forecast outputs: 039801 awaited a matching forecast refresh; 039812 lacked a verified station benchmark.
- Collector task Running, last start 20:55:41Z, next 21:10:40Z. API task Running, last start 20:54:06Z.
- Independent non-tailnet check NOT_RUN. Browser verification and screenshots BLOCKED because browser control failed before page inspection; this was not a site permission denial. No visual acceptance is claimed.
- Pages: https://n22dccn196.github.io/Mekong/. API: https://[private host][API port redacted]/v1/public/overview. Stop Funnel with tailscale funnel --https=8443 off. Pages rollback is a normal revert to prior SHA 555e26dfd91e72d962f3445d9d8461f361f3e60a and normal push.

### New live snapshot — 2026-11-22T21:03:28Z

This later API capture supersedes the 20:58 forecast count above. It still returned 79 unique stations: 39 LIVE_VERIFIED, 18 STALE, 15 SOURCE_ERROR, 6 LIVE_BLOCKED, and 1 METADATA_INCOMPLETE. The read-only frontend JavaScript contains automatic refresh logic (setInterval); browser rendering and visual refresh were not verified.

Forecasts were READY for Chau Doc 039801 and Tan Chau 019803. Each had three POINT_FORECAST_VERIFIED outputs at 15, 60, and 360 minutes, generated at 20:58:21Z, using the existing Ridge model versions. Both latest measurements were at 20:45Z; received at 20:56:24Z and 20:56:20Z. No exceedance probabilities or 80%/95% intervals were exposed. Dai Ngai 039812 remained LIVE_VERIFIED for observations and NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK for forecasts.
