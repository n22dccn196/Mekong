param([ValidateSet('Start','Run','Stop','Status')] [string]$Action='Status')
$ErrorActionPreference='Stop'
$root='D:\CodexProjects\MekongMLOps'
$python=Join-Path $root '.venv\Scripts\python.exe'
$entry=Join-Path $root 'scripts\windows_native_alert_host.py'
Set-Location $root
$verb=$Action.ToLowerInvariant()
& $python $entry $verb
exit $LASTEXITCODE
