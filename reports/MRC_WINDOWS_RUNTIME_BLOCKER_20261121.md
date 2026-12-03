# Windows Docker acceptance blocker - 2026-11-21

## What ran

- Target: DESKTOP-DO2361C, checkout C:\Users\Admin\CodexProjects\MekongMLOps, Compose project mekong-mlops-win.
- docker compose -p mekong-mlops-win -f compose.yaml config --quiet passed.
- The build attempt did not reach safe runtime acceptance. Docker Desktop returned Docker Desktop is unable to start; the VM log then recorded EXT4 write I/O errors on /dev/sdd, containerd SIGBUS, and failure while extracting a layer.
- WSL registry metadata places the Docker Desktop distro at D:\DockerDesktopData\DockerDesktopWSL\main. At the check, D: had 23,179,264 bytes free; C: had about 149 GB free. docker system df reported 86.95 GB of images, 5.734 GB build cache, and 829.5 MB in local volumes.
- Docker registered mekong-mlops-local:milestone-2 as sha256:f5b1c8a523f38e19ac7389830b26438f4aaebcc47d3349759ff31cb09f15d5b5 at 2026-11-20T17:15:01Z during the attempt. Its contents were not started or validated. Running API and MLflow containers still use baseline image sha256:4efe2e39f4a8a67b35ae24a3cfbced72735014f2928399d89b7066c36c8ff17e.
- At the last Docker state check, API, MLflow, and Grafana were running; Prometheus was exited. Docker reported its bind-mount staging path for /etc/prometheus/prometheus.yml was not a file/directory match. The worker service was not created.
- The named volumes mekong-mlops-win_grafana-data and mekong-mlops-win_prometheus-data still exist. No volume, image, or build cache was pruned, and no Docker reset was run.

## Baseline and rollback

- Baseline checkout: C:\Users\Admin\CodexProjects\MekongMLOps.baseline-m2-20261120\checkout.
- Original Git HEAD: d77a8a025793e583aff73d61ac463f1a2dc97568; the dirty M2 tree was copied before MRC edits.
- Baseline image is retained under mekong-mlops-local:baseline-m2-20261120, ID sha256:4efe2e39f4a8a67b35ae24a3cfbced72735014f2928399d89b7066c36c8ff17e.
- Baseline receipt: C:\Users\Admin\CodexProjects\MekongMLOps.baseline-m2-20261120\BASELINE_ROLLBACK.md.
- Do not run docker system prune, remove either named volume, or reset Docker Desktop as part of rollback.

## Next step

Free space on D: or move Docker Desktop's data disk through its supported settings, then verify the M2 containers and volume health before rebuilding. The MRC code and Windows unit tests are complete; image runtime and browser UI acceptance are not claimed.
