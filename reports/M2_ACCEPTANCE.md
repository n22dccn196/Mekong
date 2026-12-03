# Mekong MLOps milestone 2 acceptance

**Date:** 2026-11-20 (Asia/Bangkok)

**Scope:** local Docker Compose, deterministic synthetic fixture, API/UI contract, registry, MLflow, Prometheus, and Grafana.

**Evidence status:** fixture engineering path passed; original Mekong-data validation `NOT_RUN`; visual browser acceptance `NOT_RUN` because no browser was available.

## Acceptance summary

The local pipeline trained and evaluated a time-series Ridge model against the persistence baseline, logged it to local MLflow, promoted it after checksum/schema/smoke checks, served matching forecasts from API and batch, and rolled back to the previously active version. A clean isolated Compose checkout repeated the fixture-to-serving path. These results validate local engineering behavior only; they are not Mekong-data results.

The current source workspace remains on branch `milestone-2-mlops-local`, HEAD `d77a8a025793e583aff73d61ac463f1a2dc97568`, with milestone 2 edits that were already uncommitted when work began. No commit was made on that branch, and no remote write was performed. No applicable `AGENTS.md` was found in the repository or checked parent directories.

## Implementation and verification

| Area | Evidence | Result |
|---|---|---|
| Regression | `.venv/bin/python -m pytest -q` | 19 passed; one upstream SQLAlchemy `noload` deprecation warning |
| Source hygiene | `git diff --check` | Passed |
| Compose definition | `docker compose config --quiet` | Passed |
| Image build | `docker compose build` | Passed with the pinned Python base image digest in `Dockerfile` |
| Current Compose services | `docker compose up -d`; `docker compose ps` | API, MLflow, Prometheus, Grafana all running; ports bound to `127.0.0.1` |
| Service readiness | `/health`, MLflow `/health`, Prometheus `/-/ready`, Grafana `/api/health` | HTTP 200 on all four services |
| Batch/API | four batch forecasts and one API forecast on `SYN-01` | Exact forecast value match; matching target, model version, and data version |
| Registry | CLI promote, API reload, CLI rollback, API reload | Passed; prior serving version restored and benchmark still matches |
| Prometheus | query `mekong_http_errors_total{status="422"}` | Counter observed after a deliberate invalid fixture request |
| Alert rule | `/api/v1/rules?type=alert`, `/api/v1/alerts` | `MekongFixtureErrorTrafficDetected` observed `firing` with `evidence="fixture"` |
| Grafana | `/api/dashboards/uid/mekong-local-api` | HTTP 200; four provisioned panels returned |
| Browser interaction | Browser availability check | `NOT_RUN`: browser list was empty; no click-through or screenshot is claimed |

### Clean-checkout Compose acceptance

An isolated detached worktree was assembled from the current implementation snapshot at `/tmp/mekong-m2-clean-acceptance-20261120`, with local acceptance commit `0f25c79cc7d6b25d64fe071ceec90944cd34ad10`. Its regression suite passed 19/19. Docker Compose ran on loopback ports API `18000`, MLflow `15000`, Prometheus `19090`, and Grafana `13000`; all four reported ready. A fixture was generated, trained and logged to that stack's MLflow, promoted, and served through API. Batch and API returned an identical prediction and matching target/model/data versions.

The first isolated launch intentionally exposed the documented install-order dependency: starting Compose before creating `artifacts/registry` caused Docker to create a root-owned bind directory, and the host registry CLI received `PermissionError`. The stack was stopped, the documented `mkdir -p artifacts/registry artifacts/mlflow` setup was applied before Compose, and the clean acceptance was rerun successfully. The temporary stack was stopped and its two temporary Docker volumes were removed with `docker compose -p mekong-m2-clean down -v`. Its MLflow database and fixture artifacts remain under the isolated `/tmp` worktree. The primary Compose stack was left running.

## Fixture benchmark receipt

This benchmark is generated synthetic data, not an MRC snapshot. Source generator: `mekong_mlops/synthetic.py`; seed `20261122`; command:

```bash
.venv/bin/python -m mekong_mlops.synthetic \
  --output /tmp/mekong-m2-acceptance-20261122.csv --seed 20261122
MLFLOW_TRACKING_URI=http://127.0.0.1:5000 \
  .venv/bin/python -m mekong_mlops.pipeline \
    --data /tmp/mekong-m2-acceptance-20261122.csv \
    --output artifacts/m2-acceptance-20261122 --source-type fixture
.venv/bin/python -m mekong_mlops.batch \
  --input /tmp/mekong-m2-acceptance-20261122.csv \
  --output /tmp/mekong-m2-forecasts-20261122.csv \
  --model artifacts/m2-acceptance-20261122/model.joblib
```

| Field | Verified value |
|---|---|
| Source label | `fixture` |
| Rows and stations | 4,800 rows; 4 synthetic stations |
| Time range and cadence | 2024-01-01 00:00 UTC to 2024-01-13 11:45 UTC; 15 minutes |
| Usable records / supervised samples | 4,800 / 4,412 |
| Temporal evaluation | 3/3 folds; 12/12 station-fold pairs; 3,288 scored predictions |
| Ridge | MAE 0.01352740816734145 m; RMSE 0.016925478780835758 m |
| Persistence | MAE 0.015224186352871118 m; RMSE 0.018937481233682916 m |
| Normalized data version | `sha256:5069e99ab8c8f2f6d3e242b92b8d27d9d30b9acbcfda0ec90926eebd9715dc67` |
| Input CSV SHA-256 | `e2117e8eaa6b25f61e4ff08083aee17f30269c270a20c76f7cd3eb4ad6482a21` |
| Model version / artifact SHA-256 | `mekong-ridge-67e77526fd9d2194` / `77bd205b4e6a6796cba7b567b99b395f0babd3c9dc508c9ec4276739c4088265` |
| Benchmark SHA-256 | `e9f2c74e46efb645b0bdb907b7df950b9aaf7e85c4c5efc3ec31fddeea75b231` |
| Data-manifest SHA-256 | `5cd3e6d28f1f3d1be35bcd73940cd91faac7a0446e79528a08d27e4552aef1bd` |
| MLflow receipt | Run `cddbfb1ab01b4a2abdf1bab816ecb6b7`; registered model `MekongWaterLevelRidge`, version `4`; status `LOGGED_AND_REGISTERED` |

The checksum-verified local outputs are under ignored `artifacts/m2-acceptance-20261122/`; the raw CSV and batch output are under `/tmp`. Neither is added to Git or Docker image context.

## Model promotion and rollback

Before the test, the main Compose API served fixture model `mekong-ridge-99054f2bd55878f4`. CLI promotion of `mekong-ridge-67e77526fd9d2194` passed schema, checksum, and a finite 15-minute smoke forecast. The API then returned the new version; `/api/status` reported `matches_serving_model=true` for its benchmark and data version. The API forecast on 97 observations exactly matched the batch result (absolute prediction difference `0.0`). A duplicate timestamp request returned HTTP 422.

CLI rollback to `mekong-ridge-99054f2bd55878f4` then passed the same smoke check. The serving pointer and API returned to that version, and `/api/status` again reported `matches_serving_model=true`. The promoted `mekong-ridge-67e77526fd9d2194` remains registered for audit; no prior registry version or data was deleted.

## UI forecast-history defect fixed

The first UI-equivalent API attempt returned HTTP 422 because the page generated 96 observations while the `level_lag_96` feature requires 97 observations, including the value at the origin. The fix adds `MINIMUM_HISTORY_OBSERVATIONS = max(DEFAULT_LAG_STEPS) + 1`, exposes it through `/api/status`, and makes the page use that contract. Automated tests now assert that the API reports 97, that a 97-point request forecasts successfully, and that the UI reads the API contract. The rebuilt main Compose API accepted the 97-point request and matched batch exactly. A real browser click was not possible in this environment.

## MRC source and original-data status

`SOURCE_AUDIT.md` contains the upstream source route trace, legacy timestamp transformations, local search scope, and count reconciliation. The 2026-11-20 official-source follow-up is recorded there as well:

- MRC's official Swagger route list documents hydromet station catalog and measurement routes, but the searchable documentation did not expose response schema, units, time semantics, cadence, limits, or API authorization.
- The official Data Portal Terms of Service distinguish visitor metadata access from registered-user downloads/purchases; fees depend on dataset category and account type. The specific API data reuse grant remains `UNKNOWN`.
- Workspace connection to `data-services.mrcmekong.org` failed before an HTTP response with `Errno 113: No route to host`. No `401` or `403` was received; no credentials were tried.
- No MRC metadata or measurements were downloaded. Real-data benchmark is `NOT_RUN`.
- The prior candidate search found no matching original project CSV/JSON or benchmark log in the checked checkout, CV/Downloads paths, or mounted media. `/mnt/327GB` and `/mnt/580GB` autofs entries were not counted as mounted sources.
- Reported counts 182,550, 264K+, 192K+, and 79 stations remain tied to different unverified sources and are not reconciled.

The local snapshot needs documented station identifiers, timestamp zone, water-level units, cadence, permitted use, and source checksum before it can be labeled `pilot` or `real`. Until then, fixture metrics must not be used as Mekong performance claims.

## Browser and remaining limitations

The in-app browser runtime reported “No browser is available”; its browser list was empty. Therefore there is no screenshot, visual layout check, or interactive button-click receipt. HTTP checks did confirm that `/` returns the page, `/api/status` publishes the history requirement, and the API forecast call follows the same payload contract, but those checks do not prove visual browser behavior.

## Tailscale web access

The initial cause was confirmed: Compose published the API/UI only on `127.0.0.1:8000`, and `tailscale serve status` showed no Serve configuration. A direct request to `100.81.145.125:8000` was refused before the fix. Tailscale Serve could not be configured because the daemon denied the unprivileged account and `sudo` required a password. No Serve configuration was changed.

An optional Compose overlay was added so this host can keep the local loopback binding and add a second API/UI binding on its Tailscale address. The host-specific `.env` and `compose.tailscale.yaml` are ignored by Git; the tracked examples are `.env.example` and `compose.tailscale.yaml.example`. Current access URL: `http://100.81.145.125:8000/`.

After starting the API with the overlay, `docker compose ps` showed both `127.0.0.1:8000` and `100.81.145.125:8000`. HTTP requests to `/health`, `/`, and `/api/status` on the Tailscale IP returned 200. The host was online in Tailscale; `[Windows host]` was online and a Tailscale ping reached it through DERP. An HTTP request from that peer was not run, so the remote browser path still needs confirmation from the client device. MLflow, Prometheus, and Grafana remain bound to loopback; their status-page links are not remote links. The web/API has no application login; tailnet access rules control who can reach the Tailscale binding.

To return the API to loopback-only, run `docker compose up -d api` without the Tailscale overlay. No GitHub Actions run, cloud deployment, or upstream write was performed. The main Compose stack remains running with fixture model `mekong-ridge-99054f2bd55878f4`. Original Mekong data validation remains the principal evidence gap.
