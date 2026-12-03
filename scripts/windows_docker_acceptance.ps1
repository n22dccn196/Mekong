$ErrorActionPreference = 'Stop'
$repo = 'C:\Users\Admin\CodexProjects\MekongMLOps'
Set-Location $repo
$py = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Windows virtualenv Python not found: $py" }
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$transcript = Join-Path $repo 'reports\windows_docker_acceptance_20261120.log'
Start-Transcript -Path $transcript -Force | Out-Null
try {
  Write-Output "repo=$repo"
  Write-Output "branch=$(git branch --show-current) head=$(git rev-parse HEAD)"
  $urls = @(
    'http://127.0.0.1:8000/health',
    'http://127.0.0.1:5000/health',
    'http://127.0.0.1:9090/-/ready',
    'http://127.0.0.1:3000/api/health'
  )
  foreach ($url in $urls) {
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
      try { $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5; $ready = $true; break }
      catch { Start-Sleep -Seconds 2 }
    }
    if (-not $ready) { throw "Service did not become ready: $url" }
    Write-Output "READY $url"
  }

  $fixture = "artifacts\windows-docker-fixture-$stamp.csv"
  $runDir = "artifacts\windows-docker-acceptance-$stamp"
  $batchPath = "artifacts\windows-docker-batch-$stamp.csv"
  & $py -m mekong_mlops.synthetic --output $fixture --seed 20261125 --stations 4 --periods 1200
  if ($LASTEXITCODE -ne 0) { throw 'Synthetic fixture generation failed' }

  $statusBefore = (& $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry status | ConvertFrom-Json)
  if ($LASTEXITCODE -ne 0) { throw 'Could not read registry status before acceptance' }
  $previousVersion = $statusBefore.serving_model_version
  if ([string]::IsNullOrWhiteSpace($previousVersion)) { throw 'No active model exists to restore after the acceptance promotion' }
  Write-Output "ACTIVE_BEFORE=$previousVersion"

  $env:MLFLOW_TRACKING_URI = 'http://127.0.0.1:5000'
  $env:MLFLOW_REGISTRY_URI = 'http://127.0.0.1:5000'
  & $py -m mekong_mlops.pipeline --data $fixture --output $runDir --source-type fixture
  if ($LASTEXITCODE -ne 0) { throw 'Fixture training / MLflow logging failed' }
  $benchmark = Get-Content -Raw (Join-Path $repo "$runDir\benchmark.json") | ConvertFrom-Json
  if ($benchmark.mlflow.status -ne 'LOGGED_AND_REGISTERED') { throw "Unexpected MLflow status: $($benchmark.mlflow.status)" }
  $modelVersion = $benchmark.training.model_version
  $runId = $benchmark.mlflow.run_id
  $mlflowRun = Invoke-RestMethod -Uri "http://127.0.0.1:5000/api/2.0/mlflow/runs/get?run_id=$runId" -TimeoutSec 20
  if ($mlflowRun.run.info.status -ne 'FINISHED') { throw "MLflow run is not FINISHED: $runId" }
  Write-Output "MLFLOW_RUN=$runId STATUS=$($mlflowRun.run.info.status) MODEL=$modelVersion"

  $promoteOut = & $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry promote --model "$runDir\model.joblib" --smoke-data $fixture 2>&1
  if ($LASTEXITCODE -ne 0) { throw "Promotion failed: $($promoteOut -join ' ')" }
  $promote = ($promoteOut -join "`n") | ConvertFrom-Json
  if ($promote.status -ne 'PASSED') { throw "Promotion status was not PASSED: $($promote.status)" }
  $promote | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 'reports\windows_docker_promote.json'
  Write-Output "PROMOTE=$modelVersion smoke=$($promote.smoke.status) finite=$($promote.smoke.finite_prediction)"

  $health = $null
  for ($i = 0; $i -lt 20; $i++) {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 8
    if ($health.model_version -eq $modelVersion) { break }
    Start-Sleep -Seconds 1
  }
  if ($health.model_version -ne $modelVersion -or $health.status -ne 'ok') { throw "API did not reload promoted model: $($health | ConvertTo-Json -Compress)" }

  & $py -m mekong_mlops.batch --input $fixture --output $batchPath --model "$runDir\model.joblib"
  if ($LASTEXITCODE -ne 0) { throw 'Batch inference failed' }
  $status = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/status' -TimeoutSec 10
  $station = @(Import-Csv $fixture | Where-Object { $_.station_id -eq 'SYN-01' } | Sort-Object { [DateTimeOffset]::Parse($_.timestamp).UtcDateTime })
  $n = [int]$status.forecast_contract.minimum_history_observations
  $observations = @($station | Select-Object -Last $n | ForEach-Object { [ordered]@{ timestamp=$_.timestamp; water_level=[double]$_.water_level; unit=$_.unit } })
  if ($observations.Count -ne $n) { throw "Expected $n API history rows, found $($observations.Count)" }
  $payload = @{ station_id='SYN-01'; forecast_at=$observations[-1].timestamp; observations=$observations } | ConvertTo-Json -Depth 10 -Compress
  $apiForecast = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/v1/forecast' -Method Post -ContentType 'application/json' -Body $payload -TimeoutSec 20
  $batchForecast = Import-Csv $batchPath | Where-Object { $_.station_id -eq 'SYN-01' }
  if (-not $batchForecast) { throw 'Batch output did not include SYN-01' }
  $delta = [math]::Abs([double]$apiForecast.predicted_water_level - [double]$batchForecast.predicted_water_level)
  if ($delta -gt 1e-12 -or $apiForecast.model_version -ne $modelVersion -or $apiForecast.data_version -ne $batchForecast.data_version -or $apiForecast.target_at -ne $batchForecast.target_at) {
    throw "API/batch parity failed: delta=$delta api=$($apiForecast|ConvertTo-Json -Compress) batch=$($batchForecast|ConvertTo-Json -Compress)"
  }
  Write-Output "BATCH_API_PARITY=PASS delta=$delta target=$($apiForecast.target_at) model=$modelVersion"

  $invalidModel = "artifacts\windows-invalid-model-$stamp.bin"
  Set-Content -Path $invalidModel -Value 'not a serialized model artifact' -Encoding ASCII
  $activeBeforeReject = (& $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry status | ConvertFrom-Json).serving_model_version
  $rejectCapture = "artifacts\windows-invalid-artifact-rejection-$stamp.log"
  $savedErrorActionPreference = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $rejectOut = & $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry promote --model $invalidModel --smoke-data $fixture 2>&1
  $rejectCode = $LASTEXITCODE
  $ErrorActionPreference = $savedErrorActionPreference
  $activeAfterReject = (& $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry status | ConvertFrom-Json).serving_model_version
  Remove-Item -LiteralPath $invalidModel -Force
  if ($rejectCode -ne 2 -or $activeAfterReject -ne $activeBeforeReject) { throw "Invalid artifact was not safely rejected: exit=$rejectCode active=$activeAfterReject" }
  Write-Output "INVALID_ARTIFACT=REJECTED exit=$rejectCode active_preserved=$activeAfterReject"

  $dupePayload = @{ station_id='SYN-01'; forecast_at=$observations[-1].timestamp; observations=@($observations + @($observations[-1])) } | ConvertTo-Json -Depth 10 -Compress
  $invalidStatus = 0
  try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/v1/forecast' -Method Post -ContentType 'application/json' -Body $dupePayload -TimeoutSec 10 }
  catch { if ($_.Exception.Response) { $invalidStatus = [int]$_.Exception.Response.StatusCode } else { throw } }
  if ($invalidStatus -ne 422) { throw "Expected invalid duplicate forecast to return HTTP 422, got $invalidStatus" }
  Write-Output 'INVALID_REQUEST=HTTP_422'

  $encodedQuery = [uri]::EscapeDataString('mekong_http_errors_total{status="422"}')
  $counter = $null
  for ($i=0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 2
    $queryResult = Invoke-RestMethod -Uri "http://127.0.0.1:9090/api/v1/query?query=$encodedQuery" -TimeoutSec 10
    if ($queryResult.data.result.Count -gt 0) { $counter = $queryResult.data.result[0].value[1]; break }
  }
  if ($null -eq $counter -or [double]$counter -lt 1) { throw 'Prometheus did not scrape the fixture HTTP 422 counter' }
  $alertState = $null
  for ($i=0; $i -lt 20; $i++) {
    $rules = Invoke-RestMethod -Uri 'http://127.0.0.1:9090/api/v1/rules?type=alert' -TimeoutSec 10
    $states = @($rules.data.groups | ForEach-Object { $_.rules } | Where-Object { $_.name -eq 'MekongFixtureErrorTrafficDetected' } | Select-Object -ExpandProperty state)
    if ($states.Count -gt 0) { $alertState = $states[0] }
    if ($alertState -eq 'firing') { break }
    Start-Sleep -Seconds 2
  }
  if ($alertState -ne 'firing') { throw "Expected fixture alert firing within 40 seconds, got $alertState" }
  Write-Output "PROMETHEUS=PASS errors_422=$counter alert=$alertState"

  $dashboard = Invoke-RestMethod -Uri 'http://127.0.0.1:3000/api/dashboards/uid/mekong-local-api' -TimeoutSec 15
  $panelCount = @($dashboard.dashboard.panels).Count
  if ($panelCount -lt 4) { throw "Expected four Grafana panels, got $panelCount" }
  Write-Output "GRAFANA=PASS uid=mekong-local-api panels=$panelCount"

  $rollbackOut = & $py -m mekong_mlops.registry_cli --registry-dir artifacts/registry rollback --to $previousVersion --smoke-data $fixture 2>&1
  if ($LASTEXITCODE -ne 0) { throw "Rollback failed: $($rollbackOut -join ' ')" }
  $rollback = ($rollbackOut -join "`n") | ConvertFrom-Json
  if ($rollback.status -ne 'PASSED') { throw "Rollback status was not PASSED: $($rollback.status)" }
  $rollback | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 'reports\windows_docker_rollback.json'
  $healthAfterRollback = $null
  for ($i = 0; $i -lt 20; $i++) {
    $healthAfterRollback = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 8
    if ($healthAfterRollback.model_version -eq $previousVersion) { break }
    Start-Sleep -Seconds 1
  }
  if ($healthAfterRollback.model_version -ne $previousVersion -or $healthAfterRollback.status -ne 'ok') { throw 'API did not reload the rollback target' }
  Write-Output "ROLLBACK=PASS restored=$previousVersion"

  $receipt = [ordered]@{
    date=(Get-Date -Format 'yyyy-MM-dd HH:mm:ss K');
    target='Windows 10 / Docker Desktop Linux Engine';
    branch=(git branch --show-current); head=(git rev-parse HEAD);
    fixture=$fixture; fixture_seed=20261125; source_type='fixture';
    mlflow_run_id=$runId; mlflow_run_status=$mlflowRun.run.info.status;
    model_version=$modelVersion; previous_model_version=$previousVersion;
    ridge_mae=$benchmark.evaluation.overall.ridge.mae; persistence_mae=$benchmark.evaluation.overall.persistence.mae;
    data_version=$benchmark.data.data_version; batch_api_abs_difference=$delta;
    api_reject_http_status=$invalidStatus; prometheus_422_counter=$counter; alert_state=$alertState;
    grafana_panel_count=$panelCount; rollback_restored=$healthAfterRollback.model_version;
    statuses=[ordered]@{docker_build='PASS';compose_up='PASS';health='PASS';mlflow_http_tracking='PASS';batch_api='PASS';invalid_artifact='PASS';prometheus='PASS';grafana='PASS';rollback='PASS';browser_ui='NOT_RUN_REVIEW_DENIED';screenshot='NOT_CREATED';real_mrc_data='NOT_RUN';github_actions='NOT_RUN'}
  }
  $receipt | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 'reports\WINDOWS_DOCKER_ACCEPTANCE.json'
  Write-Output "RECEIPT=reports\WINDOWS_DOCKER_ACCEPTANCE.json"
}
finally {
  Stop-Transcript | Out-Null
}
