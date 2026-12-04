# Starts the orchestrator (sub-agent 00) hidden at every logon: http://127.0.0.1:8780
# Remove with:  Unregister-ScheduledTask -TaskName "Sub-Agent 00 - Orchestrator" -Confirm:$false
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = Join-Path $dir ".venv\Scripts\pythonw.exe" | Resolve-Path
$action  = New-ScheduledTaskAction -Execute $pyw -Argument "-m orchestrator run" -WorkingDirectory $dir
# At logon, plus every 10 min (IgnoreNew): if the orchestrator (and so the supervisor) dies, it comes
# back by itself within 10 minutes. It was found dead from 19 Nov ~20:20 to 20 Nov 12:40 unnoticed.
$repeat  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$trigger = @((New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME), $repeat)
$set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "Sub-Agent 00 - Orchestrator" -Action $action -Trigger $trigger -Settings $set -Description "Sub-agents orchestrator: overview of every agent + homepage on port 8780" -Force | Out-Null
Start-ScheduledTask -TaskName "Sub-Agent 00 - Orchestrator"
Write-Host "Orchestrator running: http://127.0.0.1:8780"
