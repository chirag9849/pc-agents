# Starts the Guardian hidden at every logon (Task Scheduler, current user, no admin).
# Remove with:  Unregister-ScheduledTask -TaskName "Sub-Agent 01 - Outlook and Tasks Guardian" -Confirm:$false
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = Join-Path $dir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { Write-Error "Run first:  python -m venv .venv; .venv\Scripts\pip install -r requirements.txt"; exit 1 }
$action  = New-ScheduledTaskAction -Execute $pyw -Argument "-m guardian run" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "Sub-Agent 01 - Outlook and Tasks Guardian" -Action $action -Trigger $trigger -Settings $set -Description "Orchestrator sub-agent 01" -Force | Out-Null
Start-ScheduledTask -TaskName "Sub-Agent 01 - Outlook and Tasks Guardian"
Write-Host "Guardian running. Dashboard: http://127.0.0.1:8781/"
