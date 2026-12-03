# Windows Docker acceptance

**Date:** 2026-11-20 (Asia/Bangkok)  
**Target:** `DESKTOP-DO2361C`, Windows 10 Pro build 19045  
**Checkout:** `C:\Users\Admin\CodexProjects\MekongMLOps`  
**Branch / baseline:** `milestone-2-mlops-local` / `d77a8a025793e583aff73d61ac463f1a2dc97568`

## Docker Desktop and services

Docker Desktop 4.74.0 and Linux Engine 29.4.3 are running. Compose project `mekong-mlops-win` is running four containers. API/UI, MLflow, Prometheus, and Grafana bind to Windows loopback ports 8000, 5000, 9090, and 3000. Direct SSH access to the Windows Docker credential helper failed because SSH has no interactive logon session; the existing Ubuntu WSL integration reached the same Docker Desktop Engine, so the build and Compose commands used that integration with an empty temporary Docker config. The original Docker config, Windows credential store, and WSL/backend settings were not changed.

The image build passed using the pinned base `python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`. Live checks returned HTTP 200 from API `/health`, MLflow `/health`, Prometheus `/-/ready`, and Grafana `/api/health`. Grafana reported version 13.3.0. The API currently serves the restored model `mekong-ridge-99054f2bd55878f4` with health `ok`.

## Acceptance results

The Windows Python 3.14 regression suite passed **19 tests**, with two dependency deprecation warnings. The Docker runtime uses Python 3.12. Compose configuration validation and the Docker build passed. End-to-end fixture acceptance used the HTTP MLflow service in the running Compose stack, not the earlier local-SQLite fallback.

Final fixture receipt: seed `20261125`, source `fixture`, 4,800 rows across four synthetic stations, three temporal folds, 12/12 station-fold pairs, and 3,288 scored predictions. Ridge MAE was `0.013882191752603464 m`; persistence MAE was `0.015421482331065398 m`. These are synthetic engineering results, not Mekong-data performance. Data version: `sha256:6870dd61aceeeb697163f46857c200456a4194318f41ce6104f8ce57801bc2a5`. MLflow run `f980f6fbf938415f8883795eb90d2693` finished and registered model `mekong-ridge-a688ca65e64d5a99`.

- Registry CLI promotion passed its checksum, schema, and finite-forecast smoke checks; the API reloaded the promoted artifact.
- Four batch forecasts were produced. API and batch matched for `SYN-01` with zero absolute difference at target `2024-01-13T12:00:00+00:00`.
- A deliberately invalid model artifact was rejected with exit code 2; the serving pointer stayed on the promoted candidate.
- A duplicate-timestamp API request returned HTTP 422. Prometheus scraped the 422 counter (`1`) and the `MekongFixtureErrorTrafficDetected` fixture alert reached `firing` after the next scrape/evaluation cycle.
- Grafana dashboard `mekong-local-api` returned all four provisioned panels.
- CLI rollback passed and restored `mekong-ridge-99054f2bd55878f4`; the API returned to health `ok`.

The full receipt is `reports/WINDOWS_DOCKER_ACCEPTANCE.json`. The transcript is `reports/windows_docker_acceptance_20261120.log`; build and service logs are under `reports/windows_docker_*_20261120.log`. Re-run the Windows acceptance with `powershell -ExecutionPolicy Bypass -File scripts\windows_docker_acceptance.ps1` from the checkout root.

## Windows-specific fixes made during acceptance

The training version identity now includes the Python runtime version. This prevents a Windows Python 3.14 model and a container Python 3.12 model from receiving the same model version when their serialized artifact checksums differ. The runtime version is recorded in training metadata and the model artifact.

Registry staging folders now inherit their Windows parent ACL. A staging folder created with owner-only ACL could not be read by the Linux API container after promotion; the updated path was verified by creating and serving a fresh fixture model through the bind mount. Python output encoding is set to UTF-8 in the acceptance script so MLflow's Unicode run links do not turn a completed registry operation into a reported logging failure.

## UI and data limits

The page route returned HTTP 200, but browser form interaction, visual verification, and a screenshot are **NOT_RUN**. The browser security policy refused access to the SSH-forwarded local URL `http://127.0.0.1:18000/`, reporting that permission was declined. No alternate browser or indirect browser path was used. To complete the visual check on the Windows machine, open `http://127.0.0.1:8000/` and select **Run fixture forecast**.

Original Mekong/MRC data validation remains **NOT_RUN**. The candidate `KHDLv2` files still lack verified provenance, reuse rights, station mapping, units, and timezone metadata. GitHub Actions is **NOT_RUN**. No push, PR, cloud deployment, upstream write, or credential use occurred.
