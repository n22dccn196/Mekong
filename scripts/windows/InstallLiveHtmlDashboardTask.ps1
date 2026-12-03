[CmdletBinding()]
param(
    [ValidateSet('Install', 'Start', 'Stop', 'Status', 'Remove')]
    [string]$Action = 'Install',
    [string]$RepoRoot = 'D:\CodexProjects\Mekong-Public-Dashboard-20261128',
    [string]$Python = 'D:\CodexProjects\MekongMLOps\.venv\Scripts\python.exe',
    [int]$Port = 8102
)

$ErrorActionPreference = 'Stop'
$taskName = 'MekongLiveHtmlDashboard'

if ($Action -eq 'Remove') {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed only scheduled task $taskName if it existed."
    exit 0
}

if ($Action -eq 'Stop') {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Write-Output "Stopped only scheduled task $taskName if it was running."
    exit 0
}

if ($Action -eq 'Status') {
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (-not $task) { Write-Output "Task $taskName is not installed."; exit 1 }
    $task | Select-Object TaskName, State
    Get-ScheduledTaskInfo -TaskName $taskName | Select-Object LastRunTime, LastTaskResult, NextRunTime
    Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object LocalAddress, LocalPort, OwningProcess
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec 10
        Write-Output ("HTTP=" + [int]$response.StatusCode + " CONTENT_TYPE=" + $response.Headers['Content-Type'])
    } catch { Write-Output ("HTTP_CHECK_FAILED=" + $_.Exception.GetType().Name) }
    exit 0
}

if (-not (Test-Path -LiteralPath $RepoRoot -PathType Container)) { throw "Repository not found: $RepoRoot" }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Python not found: $Python" }
$module = Join-Path $RepoRoot 'mekong_mlops\live_dashboard_server.py'
if (-not (Test-Path -LiteralPath $module -PathType Leaf)) { throw "Live HTML server module not found: $module" }

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($Action -eq 'Install') {
    if ($existing) { throw "Task $taskName already exists. Inspect it before replacing it." }
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    if ($listener) { throw "Port $Port already has a listener; refusing to replace or stop it." }
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $arguments = "-m mekong_mlops.live_dashboard_server serve --repo-root `"$RepoRoot`" --host 127.0.0.1 --port $Port"
    $taskAction = New-ScheduledTaskAction -Execute $Python -Argument $arguments -WorkingDirectory $RepoRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
    $principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $taskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description 'Serve the public Mekong dashboard as HTML from the Windows-local snapshot; no JSON API routes.' | Out-Null
    Start-ScheduledTask -TaskName $taskName
    Start-Sleep -Seconds 2
    Write-Output "Installed and started $taskName as $identity on loopback port $Port."
    Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State
    Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess
    exit 0
}

if (-not $existing) { throw "Task $taskName is not installed; run Install first." }
if ($Action -eq 'Start') {
    Start-ScheduledTask -TaskName $taskName
    Start-Sleep -Seconds 2
    Write-Output "Started $taskName."
    Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State
    Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess
}
