[CmdletBinding()]
param(
    [string]$RepoRoot = 'D:\CodexProjects\MekongMLOps',
    [string]$Python
)
$ErrorActionPreference = 'Stop'
if (-not $Python) { $Python = Join-Path $RepoRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Python not found: $Python" }
$logDir = Join-Path $RepoRoot 'artifacts\mrc\portfolio_demo\logs'
$logPath = Join-Path $logDir 'official-forecast-collector.log'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Set-Location -LiteralPath $RepoRoot
$stamp = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
$output = & $Python -m mekong_mlops.mrc_official_forecast refresh --repo-root $RepoRoot 2>&1
$exitCode = $LASTEXITCODE
Add-Content -LiteralPath $logPath -Value "[$stamp] EXIT=$exitCode $($output -join ' ')" -Encoding UTF8
exit $exitCode
