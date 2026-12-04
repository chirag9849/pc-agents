# Starts the cloud publisher hidden at every logon. It keeps your agents site up to date from this PC.
# Needs a secret.json next to this file (deploy_friend.py writes it) holding your site's address and push token.
# Python: by default the Guardian's own venv; pass -Python to use another pythonw.exe.
# Remove with:  Unregister-ScheduledTask -TaskName "Sub-Agents - Cloud Publisher" -Confirm:$false
param([string]$Python = "")
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Python) { $Python = Join-Path $dir "..\..\Outlook and Tasks Guardian skill\.venv\Scripts\pythonw.exe" }
$pyw = Resolve-Path $Python
$action  = New-ScheduledTaskAction -Execute $pyw -Argument "publisher.py" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "Sub-Agents - Cloud Publisher" -Action $action -Trigger $trigger -Settings $set -Description "Pushes the ledger and agent state to your agents site" -Force | Out-Null
Start-ScheduledTask -TaskName "Sub-Agents - Cloud Publisher"
Write-Host "Publisher running."
