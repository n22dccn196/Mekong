$ErrorActionPreference = 'Stop'
$root = 'C:\Users\Admin\CodexProjects\MekongMLOps'
Set-Location -LiteralPath $root
$python = Join-Path $root '.venv\Scripts\python.exe'
$work = Join-Path $root 'artifacts\windows-acceptance-20261120'
$fixture1 = Join-Path $work 'fixture-seed-20261120.csv'
$fixture2 = Join-Path $work 'fixture-seed-20261121.csv'
$run1 = Join-Path $work 'run-seed-20261120'
$run2 = Join-Path $work 'run-seed-20261121'
$registry = Join-Path $work 'registry'
$log = Join-Path $root 'reports\windows_fixture_acceptance_20261120.log'
if (Test-Path -LiteralPath $work) { throw "Acceptance output path already exists: $work" }
Start-Transcript -Path $log -Force | Out-Null
try {
    New-Item -ItemType Directory -Force -Path $work,$run1,$run2,$registry | Out-Null
    $env:MLFLOW_TRACKING_URI = 'sqlite-local'
    $env:MEKONG_MLFLOW_DIR = (Join-Path $work 'mlflow-local')
    & $python -m mekong_mlops.synthetic --output $fixture1 --seed 20261120
    if ($LASTEXITCODE -ne 0) { throw "fixture generation 1 exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.pipeline --data $fixture1 --output $run1 --source-type fixture
    if ($LASTEXITCODE -ne 0) { throw "training 1 exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.synthetic --output $fixture2 --seed 20261121
    if ($LASTEXITCODE -ne 0) { throw "fixture generation 2 exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.pipeline --data $fixture2 --output $run2 --source-type fixture
    if ($LASTEXITCODE -ne 0) { throw "training 2 exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.batch --input $fixture1 --output (Join-Path $work 'batch-forecasts.csv') --model (Join-Path $run1 'model.joblib')
    if ($LASTEXITCODE -ne 0) { throw "batch scoring exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.registry_cli --registry-dir $registry promote --model (Join-Path $run1 'model.joblib') --smoke-data $fixture1
    if ($LASTEXITCODE -ne 0) { throw "first promotion exit=$LASTEXITCODE" }
    $firstVersion = (Get-Content -LiteralPath (Join-Path $registry 'serving.json') | ConvertFrom-Json).model_version
    & $python -m mekong_mlops.registry_cli --registry-dir $registry promote --model (Join-Path $run2 'model.joblib') --smoke-data $fixture2
    if ($LASTEXITCODE -ne 0) { throw "second promotion exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.registry_cli --registry-dir $registry rollback --to $firstVersion --smoke-data $fixture1
    if ($LASTEXITCODE -ne 0) { throw "rollback exit=$LASTEXITCODE" }
    & $python -m mekong_mlops.registry_cli --registry-dir $registry status
    if ($LASTEXITCODE -ne 0) { throw "registry status exit=$LASTEXITCODE" }
    foreach ($runPath in @($run1,$run2)) {
        $report = Get-Content -LiteralPath (Join-Path $runPath 'benchmark.json') | ConvertFrom-Json
        Write-Output ("BENCHMARK source={0} rows={1} stations={2} folds={3} ridge_mae={4} persistence_mae={5} mlflow={6} data_version={7}" -f $report.data.source_type,$report.data.input_records,$report.data.station_count,$report.evaluation.folds_scored,$report.evaluation.overall.ridge.mae,$report.evaluation.overall.persistence.mae,$report.mlflow.status,$report.data.data_version)
    }
    Write-Output ("ROLLBACK_ACTIVE_VERSION={0}" -f (Get-Content -LiteralPath (Join-Path $registry 'serving.json') | ConvertFrom-Json).model_version)
    Write-Output 'WINDOWS_FIXTURE_ACCEPTANCE_PASS'
}
finally {
    Stop-Transcript | Out-Null
}
