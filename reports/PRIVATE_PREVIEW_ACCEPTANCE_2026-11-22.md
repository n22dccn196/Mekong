# Mekong private preview acceptance and scope audit

Captured: 2026-11-22T14:15:28Z
Host: [Windows host] (Windows 11)
Checkout: D:\\CodexProjects\\MekongMLOps
Base HEAD before these changes: cea212b79b88e778ef41530cfb948bd16af26520 on milestone-2-mlops-local; working tree was clean before implementation.
Latest source scope audit: reports\\CURRENT_STATION_SCOPE_AND_RIGHTS_2026-11-22.csv (47 rows: 35 current selected stations plus 12 not-polled candidates). Raw payloads, database, manifests, and logs remain under ignored artifacts on Windows.

## Status matrix

| Check | Status | Evidence / limit |
|---|---|---|
| Source identity and initial checkout | PASS | Strict SSH host key; HEAD and clean worktree verified before editing. |
| Native regression suite | PASS | Windows Python suite: 68 passed, 2 dependency deprecation warnings, 18.76 seconds. |
| Snapshot atomicity | PASS | Concurrent read/write regression passed; writer uses same-directory temp plus replace retries. |
| Existing internal API | PASS | 127.0.0.1:8100 remained listening under its original process (PID 33364); no restart. |
| Private preview service | PASS | On-demand Scheduled Task MekongPortfolioPrivatePreview, loopback 127.0.0.1:8101 (PID 37644). |
| Preview HTTPS route | PASS | Tailscale Serve status labels 8444 tailnet-only and proxies only to 127.0.0.1:8101. HTTPS GET through that route returned the two authorized station records. |
| Preview read-only surface | PASS | GET /, /app.css, /app.js, /healthz, /v1/preview/references, /v1/preview/overview returned 200; POST overview 405; /docs and /admin 404. |
| Public Pages and Funnel preservation | PASS | Pages URL returned 200; gh-pages remains 555e26dfd91e72d962f3445d9d8461f361f3e60a; main remains fb9b2b041c13f5d2c44f7f63edca0b61b4aec564; Funnel 8443 still proxies to 127.0.0.1:8100 and health returned 200. No public push or config change in this follow-up. |
| Tailnet-only negative test from a separately verified outside-tailnet client | NOT_RUN | This session could reach the node over Tailscale; the selected browser failed before navigation. CLI says tailnet-only, but no independent outside-tailnet denial response was captured. |
| Desktop/mobile visual acceptance and screenshots | BLOCKED | Browser control did not load the preview page; the tab remained at about:blank. No screenshot or visual interaction is claimed. |
| Map/list/chart interaction and mobile layout | NOT_RUN | Code implements synchronized station selection, filters, chart, and responsive CSS; these interactions were not visually accepted in a browser. |
| Two live cycles in the browser | NOT_RUN | Two real collector/API cycles advanced observation timestamps; browser auto-refresh rendering was not observed. |
| MRC archive and threshold-event validation | BLOCKED | Archive transport remains blocked; threshold effective dates and event labels are not verified. |

## Preview and rollback

Preview URL: https://[private host][preview port redacted]/
Loopback preview: http://127.0.0.1:8101/
Public demo remains: https://n22dccn196.github.io/Mekong/ and Funnel API https://[private host][API port redacted]/.

Start: powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\windows\\PortfolioPreview.ps1 Start
Stop preview process: powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\windows\\PortfolioPreview.ps1 Stop
Disable only private Serve 8444: tailscale serve --https=8444 off
These stop commands leave API 8100 and public Funnel 8443 unchanged. Do not publish this preview or replace the Pages/API deployment without review approval.

The dashboard is English and follows the MRC monitoring interaction pattern: select a station from the map or list to open its hydrograph. It uses an original coordinate station plot. It is not a river-routing map, an official flood-extent layer, or a modeled inundation map. The MRC monitoring site describes selecting a station from the map or list to see water-level charts: https://monitoring.mrcmekong.org/.

## Station visibility, metadata, and rights

The actual private-preview overview returned exactly 2 stations. This count is derived from the live endpoint, not hard-coded. The project rights_manifest.json lists only string IDs `019803` and `039801` for preview. Leading zeroes are preserved.

| ID | Station | River | Coordinates | Latest observed value | Measured / received UTC | Forecast state |
|---|---|---|---|---|---|---|
| 019803 | Tan Chau | Mekong | 10.80062, 105.24802 | 1.510 m | 14:00 / 14:11:20 | BLOCKED_INPUT: cadence gap; no forecast shown. |
| 039801 | Chau Doc | Bassac | 10.70528, 105.13351 | 1.532 m | 14:00 / 14:11:24 | READY: verified 15 min, 1 h, and 6 h point horizons, generated 14:12:03Z. |

For these two PMFM stations, MRC lists zero gauge at 0 m MSL and states the Viet Nam national datum is Hondau. The telemetry measurement objects themselves do not include unit, datum, separate timezone, or quality-flag metadata; their timestamp strings carry `Z`. The preview labels water levels in metres based on the verified MRC station display/PMFM context and identifies metadata provenance. MRC PMFM source: https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/.

Current API forecasts for 039801: 15 min = 1.468285 m at 14:15Z; 1 h = 1.294009 m at 15:00Z; 6 h = 1.304179 m at 20:00Z. Model version: mekong-ridge-15m-step1-144988bd250f. These are research point forecasts, not official warnings.

Station 039812 Dai Ngai was checked early and is collected in the recent-feed scope. Its MRC catalog metadata gives Bassac, 9.734, 106.074, HYCOS, RADAR; the current measurement payload does not carry unit/datum/quality-flag fields. It is not shown because 039812 is absent from rights_manifest.station_ids. The other five successful Vietnamese collection records also outside preview rights are 019804 My Thuan, 039803 Can Tho, 902601 Phung Hiep, and 985203 Vam Kenh; 985203 was stale at receive. Their observation availability does not grant preview display rights.

Current Vietnamese target inventory is 17 IDs. Seven returned measurements in run 20261122T141042Z: 019803, 019804, 039801, 039803, 039812, 902601, 985203. Ten returned HTTP 200 without measurements: 440201 Kontum, 450502 Giang Son, 450701 Duc Xuyen, 451305 Ban Don, 901503 Long Dinh, 902602 Vi Thanh, 908001 Cho Lach, 908002 My Hoa, 980601 Vam Nao, 981702 Tra Vinh. They are not counted as visible stations.

The collector selected 18 verified upstream candidates using the official RFMMC crosswalk plus station ID/name/country/river and north-of-target location. Hydraulic influence and out-of-sample forecast utility remain unverified, so none are displayed or used as new model inputs. IDs: 010501, 011201, 011901, 011903, 012002, 012703, 013101, 013102, 013401, 013402, 013801, 013901, 014501, 014901, 019802, 019806, 033401, 033402.

Twelve same-river-north candidates were not polled in the current scope because they are outside the curated official RFMMC forecast crosswalk: 010402 Xieng Kok, 010701 Ban Xanghai, 010901 Pak Beng, 011501 Ban Pakhoung, 012702 Bueng Kan, 013501 Khemarat, 013601 Amnat Chareon, 013806 Ban Mai Singsamphan, 013903 Pha Phin, 013905 Don Sahong, 014003 Koh Key, 092600 Jinghong. Earlier stored data does not mean current polling or display authorization.

Project preview rights do not extend beyond the two IDs in the manifest. The user-attested manifest is not an MRC-issued reuse license; independent MRC rights remain NOT_ASSESSED. No station scope was widened.

## Live collection evidence

Collector task: MekongMRCRecentCollector, 15-minute schedule; latest task result 0. Data stayed on Windows under artifacts\\mrc\\telemetry\\recent.

| Run | Finished UTC | Selected / HTTP 200 with measurements / failed | New / unchanged / corrected / duplicate / missing-time rows | Increasing-measurement proofs |
|---|---|---|---|---|
| 20261122T135542Z | 13:56:52.783 | 35 / 25 / 10 | 24 / 72013 / 0 / 0 / 0 | 20 stations |
| 20261122T141042Z | 14:11:53.106 | 35 / 25 / 10 | 21 / 72011 / 0 / 0 / 0 | 21 stations |

Tan Chau and Chau Doc each advanced from 13:45Z to 14:00Z across these cycles. Receipts advanced from 13:56:20Z/13:56:24Z to 14:11:20Z/14:11:24Z. Collector timestamp progression is verified; this does not establish MRC reuse rights or operational flood-warning fitness. Collector manifest records usage_rights NOT_ASSESSED and operational_live_enabled=false.

## Forecast, thresholds, official products, and archive

The existing locked mrc-water-level-v1 holdout report for 039801 uses the same valid rows for persistence and Ridge: 15 min n=436, Ridge MAE 0.006006 m vs persistence 0.028878 m; 1 h n=435, 0.033832 m vs 0.113726 m; 6 h n=432, 0.255312 m vs 0.494301 m. No retraining was run. Only these pre-verified point-forecast horizons remain eligible; 019803 is blocked by a cadence gap.

80% intervals remain NOT_VERIFIED and hidden; 95% intervals remain NOT_CALIBRATED and hidden. Flood thresholds have no verified effective date in the project evidence. Observed-vs-forecast exceedance labeling, event count, false alarms, misses, and lead time remain BLOCKED/NOT_RUN. No threshold signal is emitted.

MRC weekly bulletin: issue date 2026-11-15, listed validity dates 2026-11-16 to 2026-11-23, no issue time on the inspected source. The preview shows the date range and current date-only state, and links to the source; it does not copy bulletin values. At the current UTC date 2026-11-22 it reports WITHIN_LISTED_DATES. Date-only expiry logic is tested before, on, and after expiry. Source: https://ffw.mrcmekong.org/bulletin.php.

MRC Flash Flood Guidance: latest issue found 2026-01-12 00:00Z, stale for this 2026-11-22 review. The preview shows a stale-source label and official link only; no FFG values are integrated. Source: https://ffw.mrcmekong.org/ffg.php.

MRC Swagger documents GET /api/v1/hydromet/station/{station_code}/{startdate}/{enddate}. The one-day 039812 archive attempt timed out at transport and previous TCP/443 checks failed. No archive was downloaded. Result remains BLOCKED_TRANSPORT; request-size limit, data start, resolution, and a 31-day limit are unknown. Recent 15-minute history is not an archive.

## Remaining status and review gate

RESOLVED: previous public-recheck claims that gh-pages was absent, Pages returned 404, and Funnel was off were superseded by verified public branch, Pages HTTP 200, and Funnel 8443 health 200.
BLOCKED: browser visual acceptance, mobile screenshot, external non-tailnet denial probe, MRC reuse rights beyond the two manifest IDs, historical archive transport, threshold effective dates, probability calibration, and hydraulic utility of upstream inputs.
NOT_RUN: visual map/table synchronization, chart interaction, stale/missing-data UI screenshot cases, two-cycle browser auto-refresh observation, public FFG integration, exceedance event metrics, upstream feature benchmark, and map flood extent/depth validation.

Release gate: preview only. The public gh-pages branch, public API process and Funnel 8443 were left unchanged. The only new route is the tailnet-only 8444 preview. Wait for review approval before replacing Pages or the public API.

## Source references

- MRC Monitoring: https://monitoring.mrcmekong.org/
- MRC PMFM station metadata and datum: https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/
- MRC Data API Swagger/archive route: https://data-services.mrcmekong.org/
- MRC weekly bulletin: https://ffw.mrcmekong.org/bulletin.php
- MRC FFG: https://ffw.mrcmekong.org/ffg.php
- Tailscale Serve (tailnet scope and CLI): https://tailscale.com/docs/features/tailscale-serve and https://tailscale.com/docs/reference/tailscale-cli/serve
## Latest live follow-up - 2026-11-22T14:31Z

The 14:15Z captured table above is retained as dated evidence. The latest cycle is run 20261122T142542Z, finished 14:26:52.811Z: 35 selected; 25 with measurements; 10 HTTP 200 without measurements; 25 new points; 72,007 unchanged; 0 corrected, duplicate, or missing-timestamp rows; 19 station progression proofs.

The live preview was checked again at 14:31:17Z and still returned exactly two rights-manifest IDs. Tan Chau 019803 and Chau Doc 039801 both measured 14:15Z; receipts were 14:26:20Z and 14:26:24Z. Chau Doc forecast generation advanced to 14:26:54Z with 15-minute, 1-hour, and 6-hour horizons. Tan Chau remains BLOCKED_INPUT. The 47-row station audit CSV was refreshed from run 20261122T142542Z.

## Approved private-preview retry — 2026-11-22T17:01Z

The user confirmed approval for the private preview review. Before this note, the Windows 11 checkout was at HEAD 4ac503e075feca278e29a20c45ac450d89fc675a with a clean working tree. The verified SSH host key was required.

Windows-native checks at 2026-11-22T16:59:37Z:
- GET /, /healthz, and /v1/preview/overview on 127.0.0.1:8101 each returned HTTP 200.
- The overview reported source_type=mrc_telemetry and status=LIVE with two manifest-authorized station IDs: 019803 and 039801.
- Both latest measured_at_utc values were 2026-11-22T16:45:00Z. Received times were 16:56:19Z and 16:56:23Z. The API reported age 14.6 minutes.
- Forecast generation was 16:56:53Z for the two stations, with verified point horizons of 15 minutes, 1 hour, and 6 hours. This is API evidence, not visual browser acceptance.
- The API and private-preview Scheduled Tasks were Running. The collector task was Ready after a successful run at 16:55:41Z. Tailscale Serve still maps HTTPS 8444 to 127.0.0.1:8101 as tailnet-only. Public Funnel 8443 remains mapped to the separate read-only public API on 8100.

The approved browser retry was made against https://[private host][preview port redacted]/. The browser client blocked navigation before the document loaded and left the tab at its browser error page. Visual review, screenshots, and UI assertions therefore remain BLOCKED. The Windows-local route and live API were verified separately.

The rights manifest remains limited to 019803 and 039801. No station scope, MRC rights declaration, GitHub Pages, public API, or Funnel configuration was changed. This approval is recorded as private-preview review approval; public replacement remains outside this review.

## Latest follow-up

See reports/PRIVATE_PREVIEW_REACCEPTANCE_2026-11-23.md for the Windows 11 re-acceptance. Its live station counts, source status, and preview blocker supersede the current-state claims above.
