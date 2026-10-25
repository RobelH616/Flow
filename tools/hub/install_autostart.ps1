# One-time setup: run the Study Hub in the background from logon, restarting it if it stops.
# Undo: Unregister-ScheduledTask -TaskName "Uni Vault - Study Hub" -Confirm:$false
$script = Join-Path $PSScriptRoot "keep_hub.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable
Register-ScheduledTask -TaskName "Uni Vault - Study Hub" -Action $action -Trigger $trigger -Settings $settings -Force `
    -Description "Keeps the Study Hub (http://127.0.0.1:8765) running in the background" | Out-Null
Start-ScheduledTask -TaskName "Uni Vault - Study Hub"
Write-Host "Study Hub will now run in the background from every logon."
