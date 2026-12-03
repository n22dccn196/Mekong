# Private preview handoff — 79-station catalog

**Evidence date:** 2026-11-23
**Checkout:** [Windows host], D:\CodexProjects\MekongMLOps, branch milestone-2-mlops-local, HEAD c8e7a54221ecc0a9e0c0d3a9c57e16e43f800eef

## Service routes

- Private preview (Tailnet only): [private route withheld from public repository]
- Public API service (existing Funnel route): [private route withheld from public repository]
- GitHub Pages public site: https://n22dccn196.github.io/Mekong/

At final recheck, both Windows health routes returned HTTP 200, the public overview contained 79 records, and GitHub Pages returned HTTP 200. No route, collector, process, public branch, or public website was changed.

## API and history evidence

At the 2026-11-23T10:30:05Z overview snapshot, all 79 unique station IDs matched the station matrix. Status counts were 42 LIVE_VERIFIED, 6 LIVE_BLOCKED, 15 SOURCE_ERROR and 16 STALE. Forecast-status counts were 2 READY, 43 NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK, 18 BLOCKED_NO_MEASUREMENT and 16 STALE. READY means point water-level forecasts, not a 2D flood simulation.

History checks returned:
- 24h: 95 points for Dai Ngai (039812), 99% coverage; 95 points for Chau Doc (039801), 99%; 95 points for Tan Chau (019803), 100%.
- 7d: 656 points/99.7% for 039812; 671/99.9% for 039801; 679/100% for 019803.
- season (30-day view): about 18% coverage for these examples and correctly marked PARTIAL_COVERAGE. Do not present it as complete seasonal history.
- Station 010402 had no records in the requested history period.

The references endpoint reports modeled_depth_status=BLOCKED. Reasons include missing authoritative station-domain polygons, local surveyed terrain/bathymetry, bank/control geometry, verified boundary forcing, and independent georeferenced flood/depth labels. The visual waterline is a station-level display cue, not surveyed water depth or a modeled flood extent.

## Automatic live-cycle evidence

The UI polls every 30 seconds; the Windows collector is scheduled every 15 minutes. Two successive data advances were captured:

| Overview observed (UTC) | Latest measured (UTC) | 039812 received | 039801 received | 019803 received | Collector |
|---|---|---|---|---|---|
| 2026-11-23 10:43:19 | 10:30:00 | 10:41:28 | 10:41:24 | 10:41:20 | Prior cycle |
| 2026-11-23 11:08:20 | 10:45:00 | 10:56:28 | 10:56:24 | 10:56:20 | Scheduled 10:55Z cycle |
| 2026-11-23 11:13:52 | 11:00:00 | 11:11:28 | 11:11:24 | 11:11:20 | Run 11:10:41Z, result 0 |

A confirmation at 11:14:22Z still showed 79 rows, 79 unique IDs, and an exact ID-set match with the matrix. At 11:13:52Z, all three watched records were LIVE_VERIFIED; 039801 and 019803 had point forecasts READY, while 039812 had no station-specific verified benchmark. The READY forecasts are not 2D inundation results.

The retained receipt is artifacts/mrc/portfolio_demo/acceptance/2026-11-23/full-catalog-live-cycle-recheck-20261123T111422Z.json. This verifies API/collector advancement over two cycles. It does not verify browser rendering or a 2D flood forecast.

## Browser acceptance

**Status: BLOCKED_USER_VISUAL_CHECK_REQUIRED.** Navigation through the available in-app browser was stopped by the permission review before the preview page loaded. No DOM inspection or desktop/mobile screenshot was obtained. This report records that exact missing step and does not claim visual acceptance.

Please open the private preview URL above on a Tailnet-connected desktop and mobile device and check:

1. Overview renders all 79 unique stations and does not label a waterline cue as modeled flood depth.
2. Open a station detail; verify current measurement, freshness, units/datum caveats, and point forecast status.
3. Change history to 24h, 7d, and season; confirm available periods and partial-coverage labeling.
4. Inspect threshold display and references; confirm the unavailable/unknown effective date is stated.
5. Confirm the preview refreshes after the next collector update and record the observed measurement time plus receive time.
6. Capture one screenshot per device of overview and one station detail, or send the exact failed URL/action and visible error.

Keep screenshots free of credentials and personal data. The [preview port redacted] route is Tailnet only; use a device connected to the same Tailnet.

## Public route and release status

Remote gh-pages remains 6fad558b6c8387a7510bd2a1a0bce3e16281ad4b; the local gh-pages worktree matched and was clean at recheck. The public site remains at that published state.

**Release gate: HOLD.** Do not replace the public site until browser acceptance passes and a validated live 2D forecast covers all declared scope for at least 6 hours, with a result within 30 minutes after receipt of a complete valid input set. Data rights and protocol thresholds must also pass the companion v2 gate.
