# Keeps the Study Hub running in the background (started at logon by keep_hub.vbs in the Startup folder).
# If the hub stops for any reason (crash, low memory), it is restarted after 15 seconds.
# Log: .hub\hub.log
$vault = Split-Path (Split-Path $PSScriptRoot)
Set-Location $vault
$log = Join-Path $vault ".hub\hub.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
# one watchdog only (the Startup shortcut and Start Study Hub.bat can both start one)
$mutex = New-Object System.Threading.Mutex($false, "Local\UniVaultStudyHubWatchdog")
if (-not $mutex.WaitOne(0)) { exit }
while ($true) {
    try {
        $c = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://127.0.0.1:8765/ -ErrorAction Stop
        Start-Sleep 60  # another copy (e.g. Start Study Hub.bat) is already serving
        continue
    } catch {}
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') starting hub" | Out-File $log -Append -Encoding utf8
    & "$env:USERPROFILE\.local\bin\uv.exe" run tools\hub\hub.py --lan *>&1 | Out-File $log -Append -Encoding utf8
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') hub stopped (exit $LASTEXITCODE), restarting in 15 s" | Out-File $log -Append -Encoding utf8
    Start-Sleep 15
}
