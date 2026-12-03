[CmdletBinding()]
param(
    [ValidateSet('Plan', 'Status', 'Install', 'Start', 'Stop', 'Remove')]
    [string]$Action = 'Plan',
    [string]$TaskName = 'MekongPortfolioDemoReadOnlyApi'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repo '.venv\Scripts\python.exe'
$runAs = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$logPath = Join-Path $repo 'artifacts\mrc\portfolio_demo\logs\readonly-api.log'
switch ($Action) {
    'Plan' {
        [pscustomobject]@{
            task_name = $TaskName
            registered = [bool](Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)
            checkout = $repo
            python = $python
            bind = '127.0.0.1:8100 only'
            cors_origin = 'https://n22dccn196.github.io only'
            run_as = $runAs
            run_level = 'Limited'
            log_path = $logPath
            routes = '/healthz, /v1/public/overview, reviewed static UI assets'
        } | Format-List
    }
    'Status' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if (-not $task) { Write-Output "NOT_REGISTERED: $TaskName"; break }
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        [pscustomobject]@{ task_name = $TaskName; state = $task.State; last_run = $info.LastRunTime; last_result = $info.LastTaskResult; run_as = $task.Principal.UserId; log_path = $logPath } | Format-List
    }
    'Install' {
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python venv not found: $python" }
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $runAs
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        $arguments = '-m mekong_mlops.portfolio_demo serve --host 127.0.0.1 --port 8100 --origin https://n22dccn196.github.io'
        $actionSpec = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $repo
        $principal = New-ScheduledTaskPrincipal -UserId $runAs -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $actionSpec -Trigger $trigger -Settings $settings -Principal $principal -Description 'Read-only Mekong portfolio UI/API bound to loopback only.' -Force | Out-Null
        Write-Output "REGISTERED: $TaskName. Start it with this script; it also starts at user logon."
    }
    'Start' {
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
