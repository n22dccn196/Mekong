# Mekong Signals — handoff: public page does not match the three Display samples

**Prepared:** 2026-12-03
**Status:** `VISUAL_ACCEPTANCE_FAILED`; investigation and correction remain open.
**Handoff target:** existing Luna task `01a21558-6ab2-7321-bfdc-39ff71bbd625` (“Mekong Signals — khôi phục demo và đóng gói CV”), model `gpt-6-luna`.
**Workspace:** `/home/faai/Desktop/CV`; live project/runtime and data are on Windows 11.

## Purpose

The user tested the public Mekong Signals page and reported that its interface does not match the three agreed sample designs. This handoff records the decisions, verified evidence, unresolved observations, release gates, and the next work for Luna. The exact URL, device/browser, network, selected station, and screenshot from the user's test have not been supplied, so this document does not infer which visual element failed.

## Current decision and release status

- The user selected **all three** Display concepts for one selected-station page, in this order: (1) station photo with live overlay, (2) MRC cross-section, and (3) separate MRC official and Mekong Signals research forecast panels.
- Treat the user's report as a failed visual acceptance. The HTTP checks and earlier functional checks do not override that result.
- Do not publish the prepared GitHub Pages redirect, withdraw the existing public API or preview route, or finalize the CV PDF and portfolio ZIP until the corrected page passes the user's outside-tailnet acceptance and the required dependency checks.
- The user's previously recorded permission covers public dashboard display of the station-photo source, MRC cross-section, and MRC forecast data. The user said the supporting rights documents are confidential. Do not ask for or copy those documents. This permission does not provide missing station mappings, geometry, datum, calibration, or image assets, and does not automatically extend to CSV/PNG exports or portfolio screenshots.
- The sample review dated 2026-11-28 contains earlier “rights pending” wording. The later user attestation recorded in `MEKONG_LIVE_HTML_LUNA_HANDOFF_2026-11-28.md` supersedes that wording for the dashboard display scope above.

## Three target designs

Reference images are in `/home/faai/Desktop/CV/MRC_DISPLAY_REVIEW_2026-11-28/samples/`.

1. **`sample_01_station_photo_live_overlay.png` — station photo.** Show a correctly mapped station photograph and a separate, readable live telemetry/forecast overlay. Preserve the image capture date as unknown if the source does not state it. Do not draw or imply that the live level aligns with the photographed waterline unless there is verified calibration.
2. **`sample_02_mrc_cross_section.png` — MRC schematic cross-section.** Show the MRC profile, source marker, labels, units and explicit schematic/illustrative caveats. The reviewed source supplied 30 coordinate pairs but did not state coordinate units or vertical datum. Keep the water marker separate from the profile unless a defensible calibration is established; do not imply surveyed or engineering geometry.
3. **`sample_03_mrc_and_research_forecasts.png` — distinct forecasts.** Show official MRC forecast and research-model forecast in separate panels, each with its own source, date/target-time precision, horizon, and freshness. Keep date-only MRC values date-only when no issue timestamp is supplied. Do not combine their axes or present an old research forecast as current during `WAITING_FOR_FORECAST_REFRESH`.

The sample page and source notes are in:

- `MRC_DISPLAY_REVIEW_2026-11-28/MRC_DISPLAY_SAMPLE_COMPARISON.md`
- `MRC_DISPLAY_REVIEW_2026-11-28/MRC_DISPLAY_REVIEW_REPORT_2026-11-28.md`
- `MRC_DISPLAY_REVIEW_2026-11-28/display_sample_manifest.json`

## Latest evidence and limits

### User-reported result

- The user reported that the checked page does not match the three samples.
- The user has not identified the exact URL they checked, whether the device was outside Tailscale, selected station, browser/device, local test time, or the mismatching blocks. No user screenshot or Console/Network capture is attached to this handoff.

### Luna's latest read-only inspection

The latest readable answer in task `01a21558-6ab2-7321-bfdc-39ff71bbd625` recorded:

- Browser acceptance as `FAILED for visual mismatch`.
- The page defaults to Châu Đốc `039801`. The inspected station asset bundle has no photo mapped to that station, so a “no station-specific photo” message there is expected.
- Tân Châu `019803` has a photo mapping, and the inspected photo URL returned HTTP 200. HTTP 200 alone does not prove that the photo rendered in the user's browser.
- The photo `<img>`, profile SVG, and forecast content are created by client-side JavaScript. Static/server HTML inspection therefore cannot establish whether the JavaScript ran or whether lazy loading completed.
- The in-app browser was blocked with `ERR_BLOCKED_BY_CLIENT`; Luna could not obtain an actual rendered comparison, browser Console, or Network capture. Luna made no code change based on an unverified cause.
- Luna requested a user retest of Tân Châu at the exact URL below, followed by Châu Đốc. This is still the cleanest reproducible starting point unless the user supplies a different URL from their original check.

### Windows and endpoint snapshot (recheck before changing anything)

These are dated observations from the Luna read on 2026-11-28, not a live status guarantee for 2026-12-03:

- Windows host: `[Windows host]`; project checkout: `D:\CodexProjects\MekongMLOps`.
- Base Git HEAD: `c8e7a54221ecc0a9e0c0d3a9c57e16e43f800eef`. Existing dirty UI, matrix, and 2D report changes were preserved. Do not reset, clean, or overwrite them.
- Routes observed: public HTML `10000 → 8102`; older public API `8443 → 8100`; private preview `8444 → 8101`.
- Public live HTML URL: <https://[private host]:10000/>.
- UI marker: `live-html-20261128a`. `portfolio_ui/assets/live-app.js` SHA-256: `f47597abd687c2f3e730f68f1027a50c4e9843bd0f9fd6753c13469f2a058a26`.
- HTML and JavaScript returned HTTP 200 in that check. The served JavaScript inspection found no API-call primitives or API paths; API/health/config paths tested on port 10000 returned 404. These results establish endpoint/source properties at that check, not successful browser rendering or visual acceptance.
- At the latest inspected snapshot, both station observations were `LIVE_VERIFIED`. For `039801`, the 05:30Z measurement arrived at 05:41:58Z, just after the 05:41:56Z HTML snapshot. For `019803`, the 05:30Z measurement arrived at 05:41:50Z and appeared in the 05:42:16Z snapshot.
- In that snapshot, the MRC weekly bulletin was marked current for 2026-11-24 through 2026-11-30, date-only, with no issue time supplied. The research forecast was `WAITING_FOR_FORECAST_REFRESH`; the previous forecast was hidden.
- A separate dated source review reported 79 catalog stations, with 61 measurements and 18 `NODATA` responses over its four collection cycles. A 79-station catalogue is not evidence that all 79 currently have measurements, mapped display assets, or eligible forecasts.

## Required next work for Luna

1. Recheck current Windows processes/tasks, listener and Funnel mappings, repository HEAD and dirty state, current snapshots, and actual served HTML/JavaScript/assets. Preserve all existing files and processes outside the authorized Mekong scope.
2. Obtain the exact user test context if available. If it is not yet available, reproduce first at `https://[private host]:10000/?station_id=019803` and then at `...?station_id=039801`. Use a real browser that can reach the URL. Do not report a successful visual check from an HTTP client, source inspection, hashes, or a static mock.
3. Compare the **rendered page** for Tân Châu with each of the three PNGs. Capture screenshot, selected station, viewport/device, Console, and Network results. Inspect `live-app.js`, the photo request, lazy-loaded blocks, SVG/canvas/DOM, CSS layout, font/image loading, and any blocked requests. Determine which parts are absent, malformed, or simply styled differently before editing.
4. Correct confirmed causes using existing assets and verified data. Do not fabricate mappings, station photos, cross-section units/datum, waterline calibration, official issue timestamps, or forecast values. When data or an asset is unavailable for a station, show the precise unavailable state while preserving the three-block design.
5. Recheck station selection, all nine previously approved dashboard functions, forecast freshness behavior, history/comparison/exports/alerts/recovery, desktop/mobile layout, and browser Network privacy. The browser must not call private/dynamic APIs or expose credentials, raw upstream payloads, or private configuration. Keep prohibited source materials out of exports and portfolio artifacts.
6. Return a before/after comparison against all three reference PNGs, evidence paths, code diff/commit SHA, current live URL, and a concise user retest checklist. Keep acceptance `FAILED` or `PENDING` until the user confirms the outside-tailnet retest passes.
7. Only after acceptance passes: re-audit dependent consumers, prepare the approved Pages redirect and rollback, provide the exact SHA and authorized interactive Windows PowerShell command for publishing, then verify the redirect. Retire the old API/preview exposure only after acceptance and dependency checks; verify the old external routes stop serving while the new HTML continues to update.
8. Finalize `CV_N22DCCN196_Mekong_updated.pdf` and `Mekong_Signals_Portfolio.zip` only after release acceptance and cutover checks. Keep the existing CV/case-study drafts unchanged until that gate passes. Scope performance claims to their evidence; do not claim basin-wide forecast validation or validated 2D flood prediction.

## User retest evidence requested

To make the reproduction exact, ask the user for:

- URL opened, whether the device was connected to Tailscale, and selected station ID.
- Browser and device, viewport if known, and local time of the check.
- Screenshot showing the selected station and all three Display blocks (or the missing block).
- If the page still differs: Console error text and Network status for `live-app.js`, the station photo, and the requests/assets used by cross-section and forecasts. Do not ask the user to send credentials, cookies, or tokens.

## Prepared release artifacts (not yet published)

`MEKONG_LUNA_DRAFTS_2026-11-26/PUBLISH_AND_ACCEPTANCE_STEPS.md` records that these commits were prepared locally and were unpushed at the 2026-11-28 check:

- Pages redirect candidate: `e6869a976fe781102437e49fb5ed30b66d0d7e86`.
- Static maintenance rollback: `8989fe95dae85d72e6f5d54b12c6d33b8413b65e`.
- Verified remote baseline at that time: `6c9b3b6aab8b9b5aa187e5e2991c1a945f4aab06`.

Recheck the remote branch before any push. Do not force-push. Do not assume those commits or the baseline are still current.

## Primary handoff files

- Approved execution and preservation rules: `MEKONG_LIVE_HTML_LUNA_HANDOFF_2026-11-28.md`.
- Last operational state and test checklist: `MEKONG_LUNA_DRAFTS_2026-11-26/HANDOFF_STATUS.md`.
- Publishing/rollback steps: `MEKONG_LUNA_DRAFTS_2026-11-26/PUBLISH_AND_ACCEPTANCE_STEPS.md`.
- Dated dashboard implementation evidence: `MEKONG_LUNA_DRAFTS_2026-11-26/PUBLIC_DASHBOARD_IMPLEMENTATION_STATUS_2026-11-28.md`.
- Three sample images and comparison: `MRC_DISPLAY_REVIEW_2026-11-28/`.
- CV and case-study drafts: `MEKONG_LUNA_DRAFTS_2026-11-26/`; these remain drafts pending acceptance.

## Task continuity

Continue in the existing Luna task `01a21558-6ab2-7321-bfdc-39ff71bbd625` so its Mekong implementation and acceptance history remain together. The latest readable turn in that task is completed; the thread-reading tool reported the overall status as `notLoaded`, so this handoff does not claim that Luna is currently running. The older migration thread `01a1fa48-ea45-7413-8a79-58be6b19de65` is historical and contains prior unrelated work; do not use it as the execution target for this visual correction.
