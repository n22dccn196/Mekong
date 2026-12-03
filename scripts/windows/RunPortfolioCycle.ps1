[CmdletBinding()]
param([string]$Python, [string]$RepoRoot)
$ErrorActionPreference = 'Continue'
if (-not $RepoRoot) { $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $Python) { $Python = Join-Path $RepoRoot '.venv\Scripts\python.exe' }
$logDir = Join-Path $RepoRoot 'artifacts\mrc\portfolio_demo\logs'
$logPath = Join-Path $logDir 'collector-cycle.log'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
if ((Test-Path -LiteralPath $logPath) -and (Get-Item -LiteralPath $logPath).Length -gt 4194304) {
    $old = "$logPath.1"
    Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
    Move-Item -LiteralPath $logPath -Destination $old -Force
}
function Write-CycleLog([string]$Message) {
    $stamp = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    Add-Content -LiteralPath $logPath -Value "[$stamp] $Message" -Encoding UTF8
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { Write-CycleLog 'ERROR python missing'; exit 2 }
Set-Location -LiteralPath $RepoRoot
Write-CycleLog "CYCLE_START run_as=$([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)"
$rightsPath = Join-Path $RepoRoot 'artifacts\mrc\portfolio_demo\rights_manifest.json'
try {
    $rights = Get-Content -LiteralPath $rightsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $stationIds = @($rights.station_ids | ForEach-Object { [string]$_ })
    if ($stationIds.Count -eq 0 -or @($stationIds | Where-Object { $_ -notmatch '^\d{6}$' }).Count -gt 0) {
        throw 'rights manifest station IDs must be non-empty six-digit strings'
    }
} catch {
    Write-CycleLog "ERROR invalid public station scope: $($_.Exception.GetType().Name)"
    exit 2
}
$stationIdsArgument = $stationIds -join ','
Write-CycleLog "COLLECTOR_SCOPE station_count=$($stationIds.Count)"
$collectorOutput = & $Python -m mekong_mlops.mrc_telemetry_collector --station-ids $stationIdsArgument --min-interval-seconds 2 2>&1
$collectorExit = $LASTEXITCODE
foreach ($line in $collectorOutput) { Write-CycleLog "COLLECTOR_OUTPUT $line" }
Write-CycleLog "COLLECTOR_EXIT code=$collectorExit"
$forecastOutput = & $Python -m mekong_mlops.portfolio_demo refresh 2>&1
$forecastExit = $LASTEXITCODE
foreach ($line in $forecastOutput) { Write-CycleLog "FORECAST_OUTPUT $line" }
Write-CycleLog "FORECAST_REFRESH_EXIT code=$forecastExit"
Write-CycleLog 'CYCLE_END'
if ($forecastExit -ne 0) { exit $forecastExit }
exit 0
