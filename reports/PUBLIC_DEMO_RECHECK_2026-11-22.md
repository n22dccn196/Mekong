# Public live demo recheck ΓÇö 2026-11-22

Captured at UTC: 2026-11-22T11:06:39Z
Host: [Windows host]
Checkout: D:\CodexProjects\MekongMLOps

## Checkout and public worktree

SSH succeeded with strict host key checking using the previously verified identity and known-hosts file. Before this report was added, the source checkout was clean at 01b4d9ca85a7b571084f36aad2de9a0bb4c15745 on milestone-2-mlops-local. The static public worktree was clean at root commit 555e26d on gh-pages.

The GitHub remote currently lists main at fb9b2b041c13f5d2c44f7f63edca0b61b4aec564; it has no gh-pages ref. A non-mutating push dry-run from the Windows worktree failed because Git Credential Manager could not persist credentials with wincredman and no password prompt was available. No push was made. The public Pages URL returned HTTP 404 from GitHub Pages (185.199.111.153). Pages publishing source settings remain unverified.

## Funnel and Windows processes

Tailscale Funnel is currently on at https://[private host][API port redacted], proxying to http://127.0.0.1:8100. The separate root route on HTTPS 443 is reported tailnet-only and proxies to port 5179. The Windows listener check showed API 8100 and fixture API 8000 bound to 127.0.0.1; port 8443 is bound on the Tailscale addresses.

Collector task MekongMRCRecentCollector: Ready, last run 2026-11-22 17:55:41 +07:00, next run 18:10:40 +07:00, result 0. Read-only API task MekongPortfolioDemoReadOnlyApi: Running.

A GET to the Funnel URL from the Windows host returned HTTP 200, but resolved/routed to Tailscale IP 100.123.121.119; this is not an outside-tailnet acceptance. No Funnel configuration was changed during this recheck.

## Read-only API and live sample

At API server time 2026-11-22T11:01:54Z, GET /v1/public/overview returned HTTP 200 with source_type=mrc_telemetry. For Chau Doc station 039801:
- status LIVE_VERIFIED; measured 1.824 m at 2026-11-22T10:45:00Z, received 2026-11-22T10:56:24Z; reported age 16.9 minutes.
- live update proof is true for measured times 10:15Z, 10:30Z, 10:45Z and corresponding received times 10:26:24Z, 10:41:24Z, 10:56:24Z.
- forecast generated at 2026-11-22T10:56:54Z; point forecast horizons 15 minutes, 1 hour, and 6 hours are POINT_FORECAST_VERIFIED. The model versions are mekong-ridge-15m-step1-144988bd250f, mekong-ridge-15m-step4-144988bd250f, and mekong-ridge-15m-step24-144988bd250f.
- 80% intervals remain NOT_VERIFIED; 95% intervals remain NOT_CALIBRATED; exceedance probability remains unavailable without a verified station threshold.

GET from the configured Pages origin returned Access-Control-Allow-Origin: https://n22dccn196.github.io. A GET from https://example.org did not return an allow-origin header. POST to the overview route returned 405. /docs, /openapi.json, and /v1/admin returned 404. The public config in the static worktree targets the Funnel HTTPS URL.

## Acceptance state

- Windows native collector/API and live MRC sample: PASS for the checks above.
- Funnel configuration and read-only route from a tailnet Windows client: PASS.
- Public Pages publication: BLOCKED; branch absent and URL 404.
- Outside-tailnet API request: NOT_RUN; current request source was the Windows tailnet node.
- Three-tab/browser visual acceptance: BLOCKED; Pages is not published and connected-browser navigation failed before rendering. No screenshot was captured.
- Public frontend rendering, CORS in a real browser, automatic UI refresh, and two externally observed update cycles: NOT_RUN.
- No model was retrained or promoted. No Docker, WSL, reboot, or Windows 10 change was performed.

## Remaining actions

1. Authenticate GitHub write access for n22dccn196/Mekong through approved Windows GitHub sign-in or connect the GitHub integration. Verify with a non-mutating push dry-run, then publish the existing static worktree to gh-pages without force-push. Confirm Pages source is gh-pages root.
2. From a browser/device outside the tailnet, verify the Pages UI and https://[private host][API port redacted]/v1/public/overview. Observe two real scheduled cycles and confirm both measured and forecast-generated timestamps advance automatically. Keep 80%/95% bands hidden.
3. Stop public API access when required with tailscale funnel --https=8443 off. Stop the native API with scripts\windows\PortfolioDemoTask.ps1 -Action Stop. Pages currently returns 404; there is no published branch to disable.


## Follow-up after user reported GitHub connection

Captured at UTC: @CAPTURED@
At this recheck the Windows checkout was HEAD b3e38f85b4993b59ed632a02171ce1c358d49c37 with a clean working tree. The gh-pages worktree remained clean at 555e26dfd91e72d962f3445d9d8461f361f3e60a.

The stated GitHub connection is not yet usable by this checkout/session: Windows gh auth status reports not authenticated, and a fresh non-mutating push dry-run still fails because wincredman cannot provide credentials in non-interactive SSH. GitHub remote refs still show main only, with no gh-pages branch; Pages still returns HTTP 404. The GitHub integration connection lookup for this session also reports not installed. No push or repository permission change was made.

The local read-only API continued to report Ch├óu ─Éß╗æc 039801 LIVE_VERIFIED from MRC telemetry: measured_at_utc 2026-11-22T11:00:00Z, received_at_utc 2026-11-22T11:11:24Z, forecast_generated_at_utc 2026-11-22T11:11:54Z, live_update_proof=true. Current Funnel status remained on at HTTPS 8443 to 127.0.0.1:8100. This observation remains from the Windows tailnet host, not an outside-tailnet client.


## Follow-up 2 ΓÇö interactive GitHub login vs SSH session

Captured at UTC: 2026-11-22T11:34:36Z

The user supplied PowerShell output from the interactive Windows console showing GitHub CLI logged in as n22dccn196 with repo/workflow scopes; the token value was masked. In the SSH session, gh auth status instead failed with HTTP 401 for the default stored token. A dry-run using the gh credential helper also could not obtain credentials in that SSH session. No token was printed, copied, persisted, or sent through chat. No push was made.

The remote still has no gh-pages ref and Pages still returns HTTP 404. The Pages settings API check from the SSH session was not authoritative because that session's GitHub credential was invalid. The Windows API continued to report station 039801 LIVE_VERIFIED with measured_at_utc 2026-11-22T11:00:00Z, received_at_utc 2026-11-22T11:11:24Z, forecast_generated_at_utc 2026-11-22T11:11:54Z, and live_update_proof=true.

To publish from the already authenticated interactive PowerShell session without changing global Git configuration, run:
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' -C 'D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\gh-pages-worktree' push --dry-run https://github.com/n22dccn196/Mekong.git HEAD:refs/heads/gh-pages
If it reports the expected new gh-pages branch, repeat that command without --dry-run. Then the SSH recheck can verify the ref and Pages URL.


## Follow-up 3 ΓÇö user interactive push dry-run

Captured at UTC: 2026-11-22T11:47:53Z

The user supplied successful output from the interactive PowerShell command targeting this prepared worktree: the dry-run proposed a new gh-pages branch. This is authorization evidence and confirms that GitHub credentials work in that interactive shell; it did not push a ref.

A repeat dry-run over strict SSH to [Windows host] still failed because that SSH session could not obtain credentials. At the SSH check, the remote still listed main only and no gh-pages branch. No push has been made. The actual non-force push must be run in the same interactive PowerShell session that passed the dry-run; afterward verify remote ref, Pages source/URL, and outside-tailnet API/UI separately.


## Follow-up 4 ΓÇö gh-pages publication

Captured at UTC: 2026-11-22T11:57:02Z

The user ran the non-force push from the authenticated PowerShell session. SSH verification found remote gh-pages at 555e26dfd91e72d962f3445d9d8461f361f3e60a, matching the prepared public worktree commit; main remains fb9b2b041c13f5d2c44f7f63edca0b61b4aec564. The public worktree remains clean and contains only .nojekyll, index.html, config.js, assets/app.js, and assets/app.css.

The user supplied Pages configuration output: html_url https://n22dccn196.github.io/Mekong/, source branch gh-pages, path /. The Windows host fetched the public Pages URL from GitHub's public address 185.199.111.153: root, assets/app.js, and assets/app.css each returned HTTP 200. The fetched config.js points to https://[private host][API port redacted]. Pages HTTP/static delivery: PASS.

The Funnel remains on at HTTPS 8443 to 127.0.0.1:8100. The Windows host's request to the Funnel API returned HTTP 200 and current MRC data, but routed to its own Tailscale address. This does not verify an off-tailnet API request. Browser page rendering, UI auto-refresh, screenshot capture, and timestamp progression across two externally observed cycles remain NOT_RUN/BLOCKED because browser navigation was unavailable and no external client was connected. Do not claim full public live-demo acceptance.

No push altered main. No model/data/runtime changes were made. Remaining acceptance input: run the Pages UI and Funnel API from a browser/device outside the tailnet, confirm the Ch├óu ─Éß╗æc timestamps and forecast refresh across two cycles, and capture a screenshot if permitted.


## Follow-up public state - 2026-11-22T14:15Z

Status update: the earlier 11:06Z report of missing gh-pages, Pages HTTP 404, and Funnel off is historical and superseded. Current public checks: Pages HTTP 200; remote gh-pages=555e26dfd91e72d962f3445d9d8461f361f3e60a; main=fb9b2b041c13f5d2c44f7f63edca0b61b4aec564; existing Funnel 8443 health HTTP 200 to 127.0.0.1:8100. No public changes were made in this follow-up.

A private preview runs at https://[private host][preview port redacted]/ through tailnet-only Serve to 127.0.0.1:8101. Browser visual acceptance, screenshots, and an independently verified outside-tailnet denial probe remain BLOCKED/NOT_RUN. See reports\PRIVATE_PREVIEW_ACCEPTANCE_2026-11-22.md.
