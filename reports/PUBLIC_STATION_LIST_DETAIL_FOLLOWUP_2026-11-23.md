# Public station list/detail follow-up — 2026-11-23

Captured from [Windows host] at approximately 2026-11-22 22:50 UTC (Windows local time is UTC+7). This is a follow-up to `PUBLIC_ALL_MRC_STATIONS_ACCEPTANCE_2026-11-23.md`.

## State and scope

- Starting checkout: `8c24e166aa83c6c9be499db627c90b513c1470a4`, branch `milestone-2-mlops-local`, clean. `main` remains `d77a8a025793e583aff73d61ac463f1a2dc97568`.
- Current implementation checkout: `39df253a175996695da4afac812efee6884dc199`, clean. This adds a lightweight station list, authorized station detail, retry/timeout/stale behavior, and visible forecast generation time. It changes no station rights/scope manifest and does not alter the collector or SQLite data.
- API remains Windows-native and loopback-only at `127.0.0.1:8100`; Tailscale Funnel remains HTTPS 8443 to that listener. Private preview 8444 remains tailnet-only. Scheduled tasks observed: `MekongPortfolioDemoReadOnlyApi` Running, `MekongMRCRecentCollector` Ready, `MekongPortfolioPrivatePreview` Ready. Collector last run was `2026-11-23 05:40:41 +07:00`, result 0; next scheduled run was 05:55:40 +07:00.
- GitHub Pages remote `gh-pages` is still `0d68162879fd9a37ebe5cc6f65a92bd25b0a900f`; the public URL and old assets still return HTTP 200. Pages settings API returned 404, so the currently configured source was not independently re-read in this session.
- The prepared Pages candidate is `d55e27a9f789ba850c265b996558dc075b67286f`, a normal fast-forward from `0d68162`. Its worktree is clean. It changes only `index.html`, `assets/app.js`, and `assets/app.css`; `config.js` is preserved. The candidate has not been pushed.

## API and performance

The compatible legacy `/v1/public/overview` still returns its full response. The UI now calls:

- `GET /v1/public/stations` for the 79 station rows, latest measurement, metadata/status and forecast gates. Each row uses a one-record read; no 24-hour history or forecast array is included in the list response.
- `GET /v1/public/stations/{six_digit_station_id}` for the selected station's history and verified forecasts. IDs are treated as strings; `039812` stays zero-padded. The route checks the authorized station manifest and returns 404 for invalid or unauthorized IDs.

Same-run measurements, recorded in `artifacts/mrc/portfolio_demo/acceptance/2026-11-23/station-list-detail/api-performance-and-release-state.json`:

| Route | Loopback TTFB / total | Funnel TTFB / total | Body bytes |
|---|---:|---:|---:|
| Legacy overview | 1,846.6 / 1,847.7 ms | 1,749.2 / 1,751.4 ms | 521,667 |
| Station list (79 rows) | 93.2 / 93.7 ms | 138.9 / 139.7 ms | 146,944 |
| Detail `039812` | 57.9 / 58.1 ms | 52.6 / 52.9 ms | 15,908 |

The list response was 71.8% smaller than the overview and its TTFB was 95.0% lower on loopback and 92.1% lower through Funnel in that run. The 039812 detail included 95 history points. The list response contained zero `history_24h` and zero `forecast` fields for all 79 stations.

CORS preflight from `https://n22dccn196.github.io` returned 204 with the matching allow-origin header; an unapproved origin returned 403. The API is read-only on the public routes.

## Frontend behavior and Windows browser checks

- Request timeout is 8 seconds through response-body read. A list request is single-flight; selecting a new station aborts and discards the earlier detail response. No browser storage API is used.
- On connection loss, the last successful observations remain only in the current tab, are labelled Stale, and forecasts are hidden. Retry works. The regular 30-second refresh recovered automatically after connectivity returned.
- Microsoft Edge headless on [Windows host] rendered 79 live MRC station rows and detail for `039801`. The selected detail showed measured 22:30 UTC, received 22:41 UTC and forecast generated 22:43 UTC; three verified point forecast cards were present. No uncaught JavaScript exception was recorded.
- The live interaction run passed 12/12 checks: 79 rows, single-flight across five quick Retry clicks, real stale station `985203` without a forecast, rapid selection ending at `019803`, offline Stale behavior, recovery, automatic refresh after connectivity returned, isolated 8-second list timeout, recovery after timeout, 8-second detail timeout with Retry instead of a spinner, successful detail Retry, and no uncaught exceptions. The first combined list-timeout attempt overlapped the 30-second poll; the isolated retest passed.
- Desktop/mobile captures are on Windows under `artifacts/mrc/portfolio_demo/acceptance/2026-11-23/station-list-detail/`: `desktop-forecast.png` and `mobile-forecast.png`. The forecast capture used `039801`; the generated time was visible. The mobile viewport was 390 px wide. `edge-desktop-mobile.json`, `forecast-generated-ui.json`, `ui-behavior-live.json`, `auto-recovery-test.json`, and `list-timeout-test.json` hold the browser evidence.
- Full Windows regression: 76 passed, 2 dependency deprecation warnings. Log: `pytest-full-windows11.log` in the same evidence directory.
- The in-app browser outside the Windows host returned `ERR_BLOCKED_BY_CLIENT` for both the public Pages URL and Funnel. Therefore external/non-tailnet Network Timing, Console, and page acceptance are BLOCKED. Windows Edge results are from the Windows host, not an outside-tailnet client.

## Live-data progression

At API server time `2026-11-22T22:46:42Z`, the catalog contained 79 stations: 46 `LIVE_VERIFIED`, 15 `SOURCE_ERROR`, 15 `STALE`, and 3 `LIVE_BLOCKED`. `039801`, `039812`, and `019803` were live at measured time 22:30 UTC and received around 22:41 UTC. Forecasts were ready for `039801` and `019803`, generated at 22:43:26 UTC. `039812` correctly had no forecast because it lacks a station-specific benchmark.

A previous API capture showed 22:00 UTC for the same three stations, so measurement progression from 22:00 to 22:30 is evidenced. Two post-release MRC measurement updates observed in the rendered public Pages client are **NOT_RUN**: Pages has not yet been updated, and the external browser was blocked. The 30-second UI auto-refresh and reconnect behavior passed against the live API.

## Release blocker and rollback

The Windows 11 `gh` CLI credential is currently invalid in the SSH session (`gh auth status` reported HTTP 401 / invalid token). No token was printed, copied, or stored by this work. Consequently the final Pages candidate was not pushed; the remote branch remains at `0d68162` and the public page still serves old JavaScript.

On **[Windows host] (Windows 11), in PowerShell as `C:\Users\UeSer`**, reauthenticate with:

```powershell
gh auth login --hostname github.com --git-protocol https --web
gh auth status
```

Do not paste a token into chat. After the status is valid, the prepared worktree can be pushed as a non-force fast-forward:

```powershell
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' -C 'D:\CodexProjects\MekongMLOps\artifacts\mrc\portfolio_demo\gh-pages-worktree' push https://github.com/n22dccn196/Mekong.git HEAD:refs/heads/gh-pages
```

Then verify the remote `gh-pages` SHA is `d55e27a9f789ba850c265b996558dc075b67286f`, and check that Pages `/` references `app.js?v=station-detail-20261123d` and `app.css?v=station-detail-20261123d`. Do not force-push.

If the API change needs rollback, on Windows create normal revert commits in reverse order for `39df253`, `32afa39`, `008556d`, and `d9e0946`, then restart `MekongPortfolioDemoReadOnlyApi` and confirm `/healthz` is 200. If the Pages candidate is ever published and needs rollback, normally revert `d55e27a`, `494347c`, and `4b92583` in reverse order and push; do not force-push. Before publication, Pages rollback is simply to leave remote `gh-pages` at `0d68162`.

No Docker/WSL/reboot, Windows 10 change, collector restart, model training, model promotion, rights-manifest change, or data transfer to the controller occurred.
