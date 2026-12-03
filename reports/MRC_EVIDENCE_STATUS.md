# MRC implementation evidence status

**Run date:** 2026-11-21. **Target:** Windows DESKTOP-DO2361C, project mekong-mlops-win. **Source type:** one official MRC public bulletin replay.

| Work item | Status | Evidence |
|---|---|---|
| M2 dirty checkout baseline and rollback | COMPLETE | C:\Users\Admin\CodexProjects\MekongMLOps.baseline-m2-20261120; 291 non-cache files hash-matched; SQLite online backup passed integrity check. Final comparison re-hashed 130 baseline files: only the five intended mixed MRC files changed; no other baseline file delta. |
| Public bulletin source request | RUN once | HTTP 200, 40,700 bytes. report_date=2026-11-15, fetched 2026-11-20; 21/23 observation rows and 21/23 published-forecast rows. Raw file and manifests remain under artifacts/mrc/. |
| HYCOS 15-minute telemetry API | BLOCKED | One unauthenticated Windows GET returned HTTP 401. No Bearer token used. |
| Historical MRC train export | BLOCKED | No dataset-specific license/export/catalog ID and no accessible authorized response. |
| MRC short-term Ridge/persistence | NOT_RUN | No authorized timestamped telemetry. |
| MRC daily Ridge/persistence | NOT_RUN | One date-only bulletin is not a daily historical sequence. |
| 80%/95% intervals | NOT_CALIBRATED | No calibration or holdout data. |
| UI labels and stale gating | IMPLEMENTED / unit-tested | API/UI distinguish live bulletin vs replay, fixture, published bulletin forecast, and blocked local model. Real artifacts require fresh station telemetry matching the latest stored measurement. |
| Worker and source outage handling | IMPLEMENTED / unit-tested | One shared worker follows the published bulletin cadence; SQLite stores replay/live type, station observations, late/corrected rows, fetch state, and receive timestamps. Timestamped telemetry ledger gates real forecasts and scores exact target rows when they arrive. |
| Windows test suite | PASS | compileall succeeded; pytest: 31 passed, 2 third-party MLflow deprecation warnings. Includes native-daily target, telemetry gating, duplicate/late source rows, and post-target scoring. |
| Docker build and service acceptance | BLOCKED_STORAGE | Compose config passes. Build attempt caused Docker WSL ext4 write errors and containerd SIGBUS; D: has 23,179,264 bytes free. No compose up/recreate was run after the error; Docker Desktop auto-restarted the existing containers. See MRC_WINDOWS_RUNTIME_BLOCKER_20261121.md. |
| Browser visual acceptance/screenshot | NOT_RUN | Browser screenshot action was rejected by the security review; no screenshot is claimed. |

This report does not claim real-data model performance or a near-real-time telemetry feed. The bulletin worker is not an HYCOS substitute. The initial GET response latency was not measured; source-latency recording is implemented for the next cadence-aligned live fetch.


## Artifact integrity

- data-manifest.json SHA-256: 9652058429EE530FB9BF5544CE3BADD95998957AC8FD0ED98BAD2A6B5AE728A3
- station-coverage.json SHA-256: 93823217DFE0674E557B9B1DFBCF5CE55A6FA4080EF16138ABD8A3D6A7F1B311
- rfdmc-bulletin-2026-11-20.html SHA-256: 2B1020FE6D2070558B4736871FC6334A833FF1FB604EB4ACC4D7AE8A28E5F0D5
