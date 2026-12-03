# Mekong portfolio demo acceptance record

Date: 2026-11-22 (UTC)
Windows host: [Windows host]
Checkout: D:\CodexProjects\MekongMLOps
Source revision checked before changes: a9236fc6b2107fac6a7110d9ab4a383557494d77
Branch: milestone-2-mlops-local
Runtime: native Windows Python 3.15.2; no WSL, Docker, reboot, or Windows 10 changes

## Scope and evidence boundary

This is an internal portfolio research demo. The public MRC telemetry endpoint is read with anonymous GET requests. The operator attested authorization for polling, storage, training, evaluation, and public display in rights_manifest.json. No separate MRC-issued license document was supplied. Raw payloads, SQLite, model files, rights configuration, and runtime logs remain under the ignored artifacts directory and are not included in the public gh-pages worktree.

Only stations with matching real-data benchmark artifacts are forecast candidates. No fixture or replay is served as live. Official MRC bulletins, project research signals, and FFG remain separate; bulletins and FFG are not integrated. No station threshold or exceedance probability is configured.

## Real-data collection

Collector run: 20261122T095021Z
Manifest: artifacts\mrc\telemetry\recent\runs\20261122T095021Z\manifest.json
Run summary: 79 catalog stations; 35 selected; 25 successful; 10 failed; 51 new points; 72,004 unchanged; 0 corrected; 0 duplicate payload rows; 0 rows missing timestamps. The collector verified increasing live updates for 21 stations.

Forecast pilot station measurements in the database:
- 019803: observed 09:00Z, 09:15Z, 09:45Z; latest received 09:50:59Z.
- 039801: observed 09:00Z, 09:15Z, 09:45Z; latest received 09:51:03Z.
These are real source timestamps and receipts. The 09:15Z to 09:45Z interval contains a 15-minute gap; the stations are marked LIVE_VERIFIED from repeated advancing measurements, while model input continuity is gated separately. Cadence is therefore observed as 15 minutes with a missed 09:30Z update in this proof window.

At snapshot time 09:52:39Z, both stations were fresh and LIVE_VERIFIED:
- 019803 forecast status BLOCKED_INPUT: the latest 97-row input window contains a cadence gap. No interpolation or forecast is emitted.
- 039801 forecast status READY: three direct Ridge horizons (15 minutes, 1 hour, 6 hours) were emitted from exact-cadence history. Model version suffix: 144988bd250f. Data version: sha256:93c80ea80a278f7ec1ddcb771e0cfac183475129b1851c99e9af144988bd250f.

Three successive scheduled cycles ran after the preceding SSH and port-forward sessions had closed. Run 20261122T101041Z completed at 10:11:53Z: 35 selected, 25 successful, 22 new points, 72,030 unchanged, 0 duplicates, 0 missing timestamps, and 21 stations with verified advancing measurements. Run 20261122T102542Z completed at 10:26:54Z: 35 selected, 25 successful, 28 new points, 72,027 unchanged, 0 duplicates, 0 missing timestamps, and 20 verified advancing stations. Run 20261122T104042Z completed at 10:41:54Z: 35 selected, 25 successful, 21 new points, 72,029 unchanged, 0 duplicates, 0 missing timestamps, and 21 verified advancing stations. A separate SSH session at 10:44:27Z read the loopback API: both stations were LIVE_VERIFIED at measurement time 10:30Z; 039801 had three forecasts generated at 10:41:54Z, while 019803 remained BLOCKED_INPUT. This verifies three unattended cycles after SSH closure. Forecast readiness is limited to 039801.

## Locked benchmark

Protocol: mrc-water-level-v1
Protocol SHA-256: f9a16a1c90a4437bf7b76620cde58ab0993977d874344317feba9d74ecc85d8c
Data version: sha256:93c80ea80a278f7ec1ddcb771e0cfac183475129b1851c99e9af144988bd250f
Source: authorized MRC recent telemetry history for 019803 and 039801.
Model: direct-horizon Ridge; same station/origin/target rows as persistence.

For 039801 holdout:
- 15 minutes, n=436: Ridge MAE 0.006006 m, RMSE 0.007810 m; persistence MAE 0.028878 m, RMSE 0.037311 m.
- 1 hour, n=435: Ridge MAE 0.033832 m, RMSE 0.042765 m; persistence MAE 0.113726 m, RMSE 0.145466 m.
- 6 hours, n=432: Ridge MAE 0.255312 m, RMSE 0.300118 m; persistence MAE 0.494301 m, RMSE 0.589318 m.

The corresponding point-forecast gates passed. 80% intervals are NOT_VERIFIED and hidden; 95% intervals are NOT_CALIBRATED and hidden. Exceedance probabilities are unavailable because station thresholds are not verified. These results do not establish warning skill or official flood-warning status.

## Windows services and local API

Read-only API task: MekongPortfolioDemoReadOnlyApi, current user UeSer, Limited run level; listening only at 127.0.0.1:8100. It remained running across subsequent closed SSH commands.
Collector task: MekongMRCRecentCollector, current user UeSer, Limited run level, 15-minute repetition, IgnoreNew, retry settings enabled. Three cycles completed with LastTaskResult 0; next run is scheduled for 10:55:40Z. The task action runs scripts\windows\RunPortfolioCycle.ps1, which collects then refreshes the saved forecast snapshot. Collector's internal HTTP request spacing remains 2 seconds; the task controls the 15-minute poll schedule.

Internal endpoint checks:
- GET /healthz: HTTP 200.
- GET /v1/public/overview: HTTP 200, real MRC source metadata.
- Allowed Pages origin: exact Access-Control-Allow-Origin header present.
- POST /v1/public/overview: HTTP 405.
- Unapproved origin: no Access-Control-Allow-Origin header.
- GET /, /assets/app.js, /assets/app.css: HTTP 200.
- Existing fixture API on 127.0.0.1:8000 remained listening under its original process.

The first task log exposed PowerShell 5.1 mixed-encoding output from native stream redirection and is preserved as collector-cycle-preutf8.log. The corrected RunPortfolioCycle.ps1 logger was exercised on the second and third scheduled cycles: current collector output is valid UTF-8, 0 NUL bytes, with two CYCLE_START and two CYCLE_END markers. The Playwright tool blocked navigation to both the forwarded loopback page and GitHub with ERR_BLOCKED_BY_CLIENT; no visual screenshot or browser-origin rendering acceptance was captured. Node.js is not installed on Windows. Static HTTP and API behavior were checked with curl and the Python regression suite instead.

## Public deployment status

A local orphan gh-pages worktree is prepared at:
D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\gh-pages-worktree

Its root commit is 555e26d and contains only .nojekyll, index.html, config.js, assets/app.js, and assets/app.css. config.js targets https://[private host][API port redacted]. No code, raw telemetry, database, model, rights manifest, SSH data, or logs are present in this branch.

The remote gh-pages branch is not published. A Windows git push --dry-run could not authenticate: Git Credential Manager reported it could not persist credentials with wincredman, and no TTY was available for a username prompt. The control host's default SSH identity was also tested against github.com using a host key matching GitHub's published Ed25519 key; GitHub returned Permission denied (publickey). No other unrelated SSH identities were tried. The local browser tool blocked GitHub navigation. GitHub Pages source settings could not be verified; the public Pages URL did not produce an accessible page.

Tailscale Serve and Funnel status both report No serve config; port 8443 is not listening. Funnel is not active. The node-scoped Funnel permission for 100.123.121.119 is not observable from this device state. Funnel was left off because enabling from an unverified policy could apply a tailnet-wide default. No public internet request has verified forecast timestamps or model versions. Public live demo status: BLOCKED.

To finish publishing:
1. Sign in interactively on Windows with a GitHub account that has write access to n22dccn196/Mekong. The current host does not have gh CLI. Use the GitHub web/device login in a Windows console; do not send credentials or tokens in chat. Then verify gh auth status or Windows Git Credential Manager, and rerun the push dry-run.
2. A tailnet owner/admin/network-admin must grant the funnel node attribute only to this Windows node (Tailscale IP 100.123.121.119), not autogroup:member. Tailscale Funnel also requires HTTPS and MagicDNS to be enabled. After approval, expose only 127.0.0.1:8100 on HTTPS port 8443 and test from an external device.
3. In GitHub repository Settings > Pages, select Deploy from a branch, branch gh-pages, folder /(root). Then test the Pages URL and Funnel backend from outside the tailnet, confirming measured_at_utc and model_version advance on successive real feed cycles.

Start/stop/rollback commands after authorization:
- API task: scripts\windows\PortfolioDemoTask.ps1 -Action Start|Stop|Remove.
- Collector task: scripts\windows\MrcTelemetryTask.ps1 -Action Status|Stop|Start|Remove. Start requires the rights, cadence, and run-account gates.
- Funnel start: tailscale funnel --bg --https=8443 http://127.0.0.1:8100
- Funnel stop: tailscale funnel --https=8443 off
- Public branch rollback: disable Pages source and run tailscale funnel --https=8443 off. Local baseline branch milestone-2-mlops-local remains separate; main was not modified.

## Regression

Windows command: .venv\Scripts\python.exe -m pytest -q
Result: 61 passed, 2 dependency deprecation warnings.

## Follow-up status recheck - 2026-11-22T14:15Z

Later verification supersedes point-in-time statements in this report that GitHub Pages was unavailable, gh-pages was absent, or Funnel was off. The remote gh-pages branch is 555e26dfd91e72d962f3445d9d8461f361f3e60a; main remains fb9b2b041c13f5d2c44f7f63edca0b61b4aec564. Pages returned HTTP 200. Existing public Funnel 8443 still points to loopback API 8100 and health returned HTTP 200. No public branch, Pages setting, API 8100 process, or Funnel 8443 configuration was changed in this follow-up.

Private preview is available at https://[private host][preview port redacted]/; Serve status says tailnet-only and proxies to 127.0.0.1:8101. The actual preview overview returns two authorized stations. Desktop/mobile visual acceptance and screenshots remain BLOCKED because browser navigation did not load a page. Full details and unresolved NOT_RUN/BLOCKED items are in reports\PRIVATE_PREVIEW_ACCEPTANCE_2026-11-22.md.
