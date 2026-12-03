[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Start', 'Stop', 'Status', 'Remove')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
$RepoRoot = 'D:\CodexProjects\MekongMLOps'
$TaskName = 'MekongPortfolioPrivatePreview'
$Port = 8101
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$PreviewDir = Join-Path $RepoRoot 'artifacts\mrc\portfolio_demo\preview'
$PidPath = Join-Path $PreviewDir 'preview.pid'
$LogDir = Join-Path $RepoRoot 'artifacts\mrc\portfolio_demo\logs'

function Get-PreviewListener {
    Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

function Test-PreviewHealth {
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 2
        return $response.status -eq 'UP' -and $response.scope -eq 'tailnet-preview'
    } catch {
        return $false
    }
}

function Get-PreviewProcess([int]$ProcessId) {
    Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
}

function Test-OwnedPreviewTask($Task) {
    return $Task -and $Task.Actions.Count -eq 1 -and $Task.Actions[0].Execute -eq $Python -and $Task.Actions[0].Arguments -match 'mekong_mlops.preview_server'
}

function Stop-OwnedPreview {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        if (-not (Test-OwnedPreviewTask $task)) { throw "Refusing to stop unrelated task $TaskName." }
        if ($task.State -eq 'Running') { Stop-ScheduledTask -TaskName $TaskName }
    }
    $listener = Get-PreviewListener
    if ($listener) {
        $processId = [int]$listener.OwningProcess
        $process = Get-PreviewProcess $processId
        if (-not $process -or $process.CommandLine -notmatch 'mekong_mlops.preview_server') {
            throw "Refusing to stop unrelated listener PID $processId on port $Port."
        }
        Stop-Process -Id $processId -Force
    }
    for ($attempt = 0; $attempt -lt 20 -and (Get-PreviewListener); $attempt++) {
        Start-Sleep -Milliseconds 250
    }
    if (Get-PreviewListener) { throw "Preview listener on port $Port did not stop." }
    Remove-Item $PidPath -Force -ErrorAction SilentlyContinue
}

switch ($Action) {
    'Status' {
        $listener = Get-PreviewListener
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        [pscustomobject]@{
            TaskName = $TaskName
            TaskState = if ($task) { [string]$task.State } else { 'NotRegistered' }
            Listener = [bool]$listener
            ProcessId = if ($listener) { $listener.OwningProcess } else { $null }
            Health = Test-PreviewHealth
            LoopbackUrl = "http://127.0.0.1:$Port/"
            Log = Join-Path $LogDir 'private-preview.log'
        } | ConvertTo-Json -Compress
    }
    'Start' {
        if (-not (Test-Path $Python)) { throw "Windows venv Python is missing: $Python" }
        if (Test-PreviewHealth) { Write-Output "Preview already healthy on 127.0.0.1:$Port."; return }
        $listener = Get-PreviewListener
        if ($listener) { throw "Loopback port $Port is occupied by a process that is not the Mekong preview." }
        New-Item -ItemType Directory -Force -Path $PreviewDir,$LogDir | Out-Null
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            if (-not (Test-OwnedPreviewTask $task)) { throw "Refusing to modify unrelated task $TaskName." }
        } else {
            $arguments = '-m mekong_mlops.preview_server --repo-root "' + $RepoRoot + '"'
            $taskAction = New-ScheduledTaskAction -Execute $Python -Argument $arguments -WorkingDirectory $RepoRoot
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            $principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Principal $principal -Settings $settings -Description 'On-demand loopback-only Mekong MLOps tailnet preview' | Out-Null
        }
        Start-ScheduledTask -TaskName $TaskName
        $healthy = $false
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            Start-Sleep -Milliseconds 500
            if (Test-PreviewHealth) { $healthy = $true; break }
        }
        if (-not $healthy) {
            Stop-OwnedPreview
            throw "Preview did not become healthy on 127.0.0.1:$Port. Check $LogDir\private-preview.log and Task Scheduler history."
        }
        $listener = Get-PreviewListener
        if ($listener) { Set-Content -Path $PidPath -Value $listener.OwningProcess -Encoding ASCII }
        Write-Output "Preview task $TaskName is running on http://127.0.0.1:$Port/."
    }
    'Stop' {
        Stop-OwnedPreview
        Write-Output "Stopped private preview $TaskName."
    }
    'Remove' {
        Stop-OwnedPreview
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            if (-not (Test-OwnedPreviewTask $task)) { throw "Refusing to remove unrelated task $TaskName." }
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        }
        Write-Output "Removed private preview task $TaskName."
    }
}
