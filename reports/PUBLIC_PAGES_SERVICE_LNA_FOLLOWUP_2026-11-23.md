# Public Pages service follow-up: browser Local Network Access

Captured: 2026-11-22 23:20 UTC (Windows local time 2026-11-23 06:20, UTC+07:00)
Host: [Windows host], Windows 11. Project and evidence remain on this host.

## Verified deployment state

- Project checkout: `D:\CodexProjects\MekongMLOps`, branch `milestone-2-mlops-local`; source change commit `b874c91c2fa515f14a4b66ae7f18b02642a515e9`. Working tree was clean after that commit.
- Public `gh-pages` remote: `d55e27a9f789ba850c265b996558dc075b67286f` (verify: remote was `d55e27a9f789ba850c265b996558dc075b67286f`? No; authoritative checked SHA is `d55e27a9f789ba850c265b996558dc075b67286f`). The served page references `station-detail-20261123d`; `index`, `config.js`, CSS, and JavaScript each returned HTTP 200 from Windows 11.
- Local demo API at `127.0.0.1:8100` and Funnel HTTPS `[API port redacted]` both responded. API health, station list, and Dai Ngai detail all returned HTTP 200.
- List response: 79 stations, 147,187 bytes; 84 ms loopback and 117 ms via Funnel. Dai Ngai `039812` detail: 15,908 bytes; 25 ms loopback and 41 ms via Funnel. Funnel requests carrying origin `https://n22dccn196.github.io` returned the matching `Access-Control-Allow-Origin` value.
- At API server time `2026-11-22T23:20:32Z`, Dai Ngai returned status `LIVE_VERIFIED`, measurement `2026-11-22T23:00:00Z`, receipt `2026-11-22T23:11:28Z`, age 20.5 minutes. Forecast remains unavailable: `NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK`.
- Current list status counts: 42 `LIVE_VERIFIED`, 15 `SOURCE_ERROR`, 19 `STALE`, 3 `LIVE_BLOCKED`.
- Scheduled task check: MRC recent collector `Ready`, latest result 0; read-only API task `Running`. No service, Funnel, worker, or data changes were made in this follow-up.

## Cause of “Pages 200, service not responding”

The published HTML and backend service were reachable. The failure occurred in the browser: a page from the public GitHub Pages origin attempted to fetch the Funnel API, which the tailnet-connected browser classified as a local-network request and denied. The earlier Windows Edge reproduction reported a Local Network Access denial and `Failed to fetch`. This is distinct from an HTTP 200 check of the static page, and distinct from CORS: the API returns the exact Pages CORS origin when called through Funnel.

The browser automation connection available in this turn could not navigate to the public page, so I could not capture a post-change browser screenshot or inspect its live Console from that connection. The server-side API and static checks above did run on Windows 11. Chrome's current guidance says to query the granular `local-network` permission, connect automatically only when granted, request access after a user gesture when the state is `prompt`, and show site-settings steps when denied; it also says not to add deprecated PNA headers. See [Chrome Local Network Access guidance](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access).

## Fix prepared

Source commit `b874c91c2fa515f14a4b66ae7f18b02642a515e9` adds a browser permission gate:

- When permission is granted, the page connects and keeps its 30-second automatic refresh.
- When permission is `prompt`, the page explains why access is needed and starts the first request only after the user clicks **Connect**.
- When permission is denied, the page shows the site-settings path and a **Check permission** button. Browsers that cannot query this permission also wait for a user click.
- The existing request timeout, retry, in-memory stale display, and forecast hiding on stale data remain in place. No deprecated `Access-Control-Allow-Private-Network` header was added.

Windows 11 regression suite: **77 passed, 2 deprecation warnings**. Log: `D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\acceptance\2026-11-23\station-list-detail\pytest-full-windows11-lna-gate.log`.

## Pages candidate and release state

The static candidate is committed in the isolated Windows Pages worktree:

- Candidate: `6fad558b6c8387a7510bd2a1a0bce3e16281ad4b` (parent is the current public `d55e27a9f789ba850c265b996558dc075b67286f`).
- Candidate asset version: `station-detail-20261123e`.
- Candidate file SHA-256 values and current API checks: `D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\acceptance\2026-11-23\station-list-detail\runtime-and-asset-check.json`.
- A credential-pattern scan of candidate HTML/JS/CSS/config returned zero matches. No config change was made.
- **The candidate has not been pushed yet.** Public Pages still serves version `station-detail-20261123d` at SHA `d55e27a9f789ba850c265b996558dc075b67286f`.

The SSH session cannot access the interactive `gh` keyring that the user authenticated in PowerShell, so push from PowerShell on **[Windows host] (Windows 11), under `C:\Users\UeSer`** with the already-authenticated `gh` helper. This is a normal fast-forward push; it does not force-push or change `main`:

```powershell
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' -C 'D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\gh-pages-worktree' push https://github.com/n22dccn196/Mekong.git HEAD:refs/heads/gh-pages
```

After GitHub Pages serves version `station-detail-20261123e`, on a browser connected to the tailnet:

1. Open `https://n22dccn196.github.io/Mekong/`.
2. Click **Connect** and allow the browser's Local Network permission prompt.
3. If the browser already set this site's permission to denied, use the site permissions menu -> **Local network** -> **Allow**, return to the page, and click **Check permission**.
4. Confirm the station list appears and timestamps/status update. Dai Ngai may show observations while its forecast stays unavailable until a station-specific benchmark is verified.

If the candidate fails after publication, revert candidate `6fad558b6c8387a7510bd2a1a0bce3e16281ad4b` in the Pages worktree with `git revert --no-edit 6fad558b6c8387a7510bd2a1a0bce3e16281ad4b`, then push the revert commit with the same command. This preserves a non-force-push rollback path.

## Acceptance status

- Native Windows runtime/API: **PASS** for health, list, and detail through loopback and Funnel.
- MRC recent data: **PASS** for the current Dai Ngai observation metadata/status described above; forecast eligibility remains blocked by absent verified benchmark.
- GitHub Pages static host: **PASS** for HTTP 200 on the currently published version `d`.
- Browser Local Network Access flow: **FIX PREPARED; browser retest BLOCKED** pending the candidate push and user-side permission action. The connected browser automation could not navigate in this turn.
- Candidate publication and post-push auto-refresh/UI acceptance: **NOT RUN**; waiting for the user to push the prepared fast-forward candidate.
- Docker, WSL, reboot, Windows 10, and the private API were not changed.


- Frontend JavaScript syntax check: **NOT_RUN** because 
ode.exe is not installed on Windows 11. The Python UI contract test passed; actual browser parsing and interaction remain pending the candidate push and browser permission check.



## Post-push verification (supersedes the pending-push status above)

Checked from Windows 11 at `2026-11-22T23:44:21Z` after the user push:

- Remote `gh-pages` and the Windows Pages worktree both resolve to `6fad558b6c8387a7510bd2a1a0bce3e16281ad4b`.
- GitHub Pages serves `station-detail-20261123e`; page, config, JavaScript, and CSS all returned HTTP 200. The served JavaScript includes `local-network`, `showLocalPermissionGate`, and `connectFromGesture`.
- Funnel station-list API returned HTTP 200 with the exact Pages `Access-Control-Allow-Origin`; it returned 79 station rows.
- At API time `2026-11-22T23:44:19Z`, Dai Ngai `039812` was `LIVE_VERIFIED`, measured at `23:30:00Z`, received at `23:41:28Z`. Forecast remains `NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK`.
- Collector task was `Ready`, last result 0. The deployed service and static asset checks are recorded at `D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\acceptance\2026-11-23\station-list-detail\post-push-pages-check.json`.

Browser interaction is still **NOT_VERIFIED**: no matching dashboard tab was open in the connected browser, and its control connection could not navigate during the prior check. The MRC timestamp advanced from `23:00Z` in the pre-push check to `23:30Z` in this post-push API check, but automatic rendering in the published UI has not been confirmed. On a tailnet-connected browser, use **Connect** and grant Local Network access; if already denied, change this site's Local network permission to **Allow** and click **Check permission**. This browser permission is client-side; no server permission or CORS change is needed.

Updated acceptance state: published static frontend and Funnel API **PASS**; API CORS **PASS**; browser permission/visual rendering/automatic refresh **NOT_VERIFIED** until a browser user completes the permission step and confirms the page displays fresh timestamps. Dai Ngai forecast remains blocked by its missing verified benchmark. No Docker, WSL, reboot, Windows 10, collector, or API configuration change was made.

