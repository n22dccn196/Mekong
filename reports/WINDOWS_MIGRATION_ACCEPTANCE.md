# Windows migration and acceptance record

**Date:** 2026-11-20 (Asia/Bangkok)  
**Target:** DESKTOP-DO2361C, Windows 10 Pro build 19045  
**Checkout:** C:\\Users\\Admin\\CodexProjects\\MekongMLOps  
**Source branch / baseline:** milestone-2-mlops-local / d77a8a025793e583aff73d61ac463f1a2dc97568

## Transfer and preservation

The checkout was streamed directly over SSH to the Windows staging directory, verified, then renamed to the target path. The initial transfer contained 169 files (1,552,721 bytes). SHA-256 verification reported 169 expected / 169 actual, zero missing, and zero mismatches. The sidecar manifest is `C:\Users\Admin\CodexProjects\MekongMLOps.transfer-20261120.sha256`; its digest is `7474a6b670814bd1086d2a4d402d7e5f5955bb6eaec7f0202be18c5669cb9a6d`.

The transferred snapshot preserved the baseline commit, current branch, modified and untracked implementation files, MLflow SQLite database, model registry, and generated artifacts. The original Linux checkout was rechecked against all 169 manifest entries before cleanup: 169 matched, none missing or changed. The host-specific `.env` and `compose.tailscale.yaml` were intentionally excluded from Windows and preserved byte-for-byte in `/home/faai/.config/mekong-mlops-local-only` with directory mode 0700 and file mode 0600. Their contents were not read or transferred. The initial manifest describes the pre-Windows-edit snapshot; later Windows Compose, code, README, acceptance-script, and report changes are intentional.

The Windows checkout remains on `milestone-2-mlops-local` at baseline commit `d77a8a025793e583aff73d61ac463f1a2dc97568`, with implementation changes uncommitted. Repository-local `core.autocrlf=false` preserves LF files. `git diff --check` passes.

## Windows changes and checks

- The Windows Compose file binds host paths under the Windows checkout and fixed Linux paths in containers. MLflow SQLite and artifacts persist under `artifacts/mlflow`; the registry persists under `artifacts/registry`. API, MLflow, Prometheus, and Grafana publish only on loopback ports 8000, 5000, 9090, and 3000.
- `README.md` includes a Windows PowerShell quickstart. `scripts/windows_fixture_acceptance.ps1` retains the isolated local-SQLite fixture path; `scripts/windows_docker_acceptance.ps1` runs the Docker-hosted MLflow acceptance.
- The Windows Python 3.14 regression suite passed 19 tests with two dependency deprecation warnings. Docker build used the pinned Python 3.12 image digest. Compose config validation passed.
- The final Docker-hosted fixture run used seed 20261125, 4,800 rows, four synthetic stations, three temporal folds, 12/12 station-fold pairs, and 3,288 scored predictions. Ridge MAE was 0.013882191752603464 m; persistence MAE was 0.015421482331065398 m. These are fixture engineering results, not Mekong-data performance.
- MLflow run `f980f6fbf938415f8883795eb90d2693` finished and registered model `mekong-ridge-a688ca65e64d5a99`. Promotion, API reload, zero-difference batch/API parity, invalid-artifact rejection, Prometheus scrape and firing fixture alert, four-panel Grafana dashboard, and rollback to `mekong-ridge-99054f2bd55878f4` passed. The current API serves that restored baseline model with health `ok`.
- Full receipt and detailed evidence are in `reports/WINDOWS_DOCKER_ACCEPTANCE.md` and `reports/WINDOWS_DOCKER_ACCEPTANCE.json`.

## Docker Desktop and live stack

Docker Desktop 4.74.0 and Linux Engine 29.4.3 are running on `DESKTOP-DO2361C`. Direct Windows Docker calls over SSH could not access the Windows credential helper because SSH has no interactive logon session. The existing Ubuntu WSL integration reached the same Docker Desktop Engine; build and Compose used it with an empty temporary Docker config. No original Docker config, credential store, WSL/backend setting, or Docker installation was changed.

Compose project `mekong-mlops-win` is running the API, MLflow, Prometheus, and Grafana containers. Each published port binds to Windows `127.0.0.1`. The temporary SSH port-forward used during checks is closed. The user can open the forecast page locally on Windows at `http://127.0.0.1:8000/`.

The HTTP page route returned 200. Browser form interaction, visual inspection, and screenshot are `NOT_RUN`: the browser security policy refused the SSH-forwarded URL `http://127.0.0.1:18000/` and reported permission was declined. No alternate browser or indirect browser path was attempted. Browser acceptance needs a manual check on Windows. GitHub Actions remains `NOT_RUN`.

## Windows data search

The requested legacy path E:\\HK1N3\\KHDL 2\\KHDL is absent. A targeted search of the Windows user Downloads, Documents, Desktop, and CodexProjects found a separate candidate folder at C:\\Users\\Admin\\Downloads\\KHDLv2. It contains 267 files (1,613,022,155 bytes overall); most bytes are in pre-existing model files. Its data subfolder contains 26 station-named train.csv files. Each has 7,671 daily rows spanning 2000-01-01 through 2020-12-31 and columns date, dayofyear, water_level, rainfall, precipitation_sum, temperature_2m_max, and et0_fao_evapotranspiration. The files do not include station_id, timezone, or unit fields.

station_metadata_master.csv has 79 rows and station identifiers, names, coordinates, and threshold fields, but no unit contract or mapping from the 26 training-file names to station IDs. Sampled station names show an encoding problem. The inspected notebook reads these existing train.csv files; its checked cells do not state how they were acquired. Untitled-2.md is a notebook-summary artifact and discusses a leakage issue, but it is not source or licence evidence. app.txt calls MRC's recent-stations telemetry endpoint and Open-Meteo's forecast endpoint; this does not establish the origin or reuse rights for the historical training CSVs.

C:\\Users\\Admin\\Downloads\\MEKONG_DELTA_FEATURES.csv is a separate 17-row province-level feature table, not a water-level time series. Hashes for the 26 candidate training CSVs, station metadata, and this feature table are recorded in reports/WINDOWS_DATA_CANDIDATE_SHA256_20261120.txt (28 files; 7,864,527 bytes; manifest SHA-256 694881b76eb9a9595805853819de11b6906a076d6749a906aab65b7d118865b6).

The KHDLv2 files were not copied into this checkout, labeled real, or benchmarked. Their origin, unit/timezone contract, station mapping, and permitted reuse remain UNKNOWN. No MRC data was downloaded because the official source's response contract and dataset-specific reuse rights remain UNKNOWN. Real-data validation is NOT_RUN. The accepted fixture route remains clearly labeled fixture.

## Cleanup status

After the Windows transfer manifest was verified and the Windows Docker acceptance passed, the four stopped local Mekong containers, their project network, the two project-labeled volumes (`mekong-mlops_grafana-data`, `mekong-mlops_prometheus-data`), and the local `mekong-mlops-local:milestone-2` image tag were removed. No global prune was run and no other Docker project was touched. Docker reported the local image at 1.29 GB; actual disk reclaimed can be lower if layers were shared.

The original local checkout occupied 858 MB and was removed after the 169-file manifest check passed. The two excluded host-specific files were preserved separately at `/home/faai/.config/mekong-mlops-local-only` with private permissions. The Windows working tree and Compose stack remain available. Original Mekong/MRC data validation and GitHub Actions are still `NOT_RUN`.
