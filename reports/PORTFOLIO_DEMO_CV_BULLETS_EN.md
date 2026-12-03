# English CV bullets: Mekong portfolio demo

## Applied AI Engineer

Built a real-data Mekong water-level demo that collects MRC telemetry, validates station metadata and freshness, and automatically serves short-horizon predictions with stale-input safeguards. A real forecast is currently gated to Chau Doc (039801); Tan Chau (019803) is correctly withheld while its 15-minute input window has a gap.

## ML Engineer

Evaluated direct-horizon Ridge against persistence on the same locked chronological holdout rows for MRC station 039801. Ridge reduced holdout MAE from 0.0289 to 0.0060 m at 15 minutes, 0.1137 to 0.0338 m at 1 hour, and 0.4943 to 0.2553 m at 6 hours; 80% and 95% intervals remain hidden because calibration gates did not pass.

## AI Platform Engineer

Implemented a native Windows collection and serving path with a registered 15-minute Scheduled Task, single-run locking, bounded rotating logs, a loopback-only read API, CORS allowlisting, read-only routes, and stale-data states. The Windows suite passes 61 tests, including existing local model-registry promotion and rollback checks; public Pages/Funnel release awaits platform authentication and node-scoped Funnel approval.
