[CmdletBinding()]
param(
    [ValidateSet('Plan', 'Status', 'Install', 'Start', 'Stop', 'Remove')]
    [string]$Action = 'Plan',
    [ValidateRange(15, 1440)]
    [int]$IntervalMinutes = 15,
    [string]$TaskName = 'MekongMRCRecentCollector',
    [string]$RunAs,
    [switch]$RightsVerified,
    [switch]$PollingIntervalVerified,
    [switch]$RunAccountVerified
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repo '.venv\Scripts\python.exe'
$cycleScript = Join-Path $PSScriptRoot 'RunPortfolioCycle.ps1'
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if (-not $RunAs) { $RunAs = $currentUser }
$artifactRoot = Join-Path $repo 'artifacts\mrc\telemetry\recent'
$logPath = Join-Path $repo 'artifacts\mrc\portfolio_demo\logs\collector-cycle.log'

function Assert-VerifiedGates {
    if (-not $RightsVerified -or -not $PollingIntervalVerified -or -not $RunAccountVerified) {
        throw 'Install/Start requires explicit verification of MRC usage rights, polling frequency, and run-account feed/config access.'
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python venv not found: $python" }
    if ($RunAs -ne $currentUser) { throw "This draft supports only the current Windows identity ($currentUser) with an interactive token. Review a least-privilege account design before using another identity." }
}

switch ($Action) {
    'Plan' {
        [pscustomobject]@{
            task_name = $TaskName
            registered = [bool](Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)
            checkout = $repo
            python = $python
            run_as = $RunAs
            log_path = $logPath
            cadence_minutes = $IntervalMinutes
            multiple_instances = 'IgnoreNew'
            task_logon = 'Interactive current-user token; SSH-close survival not yet verified'
            start_stop_rollback = 'Use this script with Start, Stop, or Remove'
            rights_gate = [bool]$RightsVerified
            cadence_gate = [bool]$PollingIntervalVerified
            account_gate = [bool]$RunAccountVerified
            writes_only_to = @($artifactRoot, (Join-Path $repo 'artifacts\mrc\portfolio_demo\live'), (Join-Path $repo 'artifacts\mrc\portfolio_demo\logs'))
        } | Format-List
    }
    'Status' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if (-not $task) { Write-Output "NOT_REGISTERED: $TaskName"; break }
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        [pscustomobject]@{ task_name = $TaskName; state = $task.State; last_run = $info.LastRunTime; last_result = $info.LastTaskResult; next_run = $info.NextRunTime; run_as = $task.Principal.UserId } | Format-List
    }
    'Install' {
        Assert-VerifiedGates
        if ($IntervalMinutes -lt 15) { throw 'Polling may not be configured below the observed 15-minute cadence.' }
        $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes($IntervalMinutes) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 8) -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 2)
        $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $arguments = '-NoProfile -ExecutionPolicy Bypass -File ' + $cycleScript + ' -RepoRoot ' + $repo + ' -Python ' + $python
        $actionSpec = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $repo
        $principal = New-ScheduledTaskPrincipal -UserId $RunAs -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $actionSpec -Trigger $trigger -Settings $settings -Principal $principal -Description 'MRC recent telemetry collector; native Windows; single-writer lock enabled.' -Force | Out-Null
        Write-Output "REGISTERED: $TaskName. The task has not been started."
    }
    'Start' {
        Assert-VerifiedGates
        if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) { throw "Task is not registered: $TaskName" }
        Start-ScheduledTask -TaskName $TaskName
        Write-Output "START_REQUESTED: $TaskName"
    }
    'Stop' {
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
            Write-Output "STOP_REQUESTED: $TaskName"
        } else { Write-Output "NOT_REGISTERED: $TaskName" }
    }
    'Remove' {
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Output "REMOVED: $TaskName"
        } else { Write-Output "NOT_REGISTERED: $TaskName" }
    }
}
