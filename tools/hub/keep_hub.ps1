# Keeps the Study Hub running in the background (started at logon by the "Uni Vault - Study Hub" task).
# If the hub stops for any reason (crash, low memory), it is restarted after 15 seconds.
# Log: .hub\hub.log
$vault = Split-Path (Split-Path $PSScriptRoot)
Set-Location $vault
$log = Join-Path $vault ".hub\hub.log"
while ($true) {
    try {
        $c = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://127.0.0.1:8765/ -ErrorAction Stop
        Start-Sleep 60  # another copy (e.g. Start Study Hub.bat) is already serving
        continue
    } catch {}
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') starting hub" | Out-File $log -Append -Encoding utf8
    & "$env:USERPROFILE\.local\bin\uv.exe" run tools\hub\hub.py --lan *>> $log
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') hub stopped (exit $LASTEXITCODE), restarting in 15 s" | Out-File $log -Append -Encoding utf8
    Start-Sleep 15
}
