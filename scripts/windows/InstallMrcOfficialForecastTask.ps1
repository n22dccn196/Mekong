[CmdletBinding()]
param(
    [ValidateSet('Install', 'Remove')]
    [string]$Action = 'Install',
    [string]$RepoRoot = 'D:\CodexProjects\MekongMLOps',
    [string]$Python
)
$ErrorActionPreference = 'Stop'
$taskName = 'MekongMRCOfficialForecast'
if ($Action -eq 'Remove') {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed scheduled task $taskName if it existed."
    exit 0
}
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) { throw "Task $taskName already exists. Review it before replacing it." }
$runner = Join-Path $RepoRoot 'scripts\windows\MrcOfficialForecastTask.ps1'
$python = $Python
if (-not $python) { $python = Join-Path $RepoRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $runner -PathType Leaf)) { throw "Task runner not found: $runner" }
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python not found: $python" }
$arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$runner`" -RepoRoot `"$RepoRoot`" -Python `"$python`""
$taskAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -Daily -At '10:15AM'
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description 'Fetch official MRC FFW bulletin at the seasonal update cadence; store a private, revisioned cache.' | Out-Null
Write-Output "Installed $taskName at 10:15 local time; the collector skips network fetches until the MRC seasonal schedule is due."
