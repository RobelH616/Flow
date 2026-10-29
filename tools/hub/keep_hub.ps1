# Keeps the Study Hub running in the background (started at logon by keep_hub.vbs in the Startup folder, and by the
# Study Hub app shortcut whenever the hub isn't up).
# If the hub stops for any reason (crash, low memory) it is restarted after 5 seconds; if it stops ANSWERING for
# about a minute while still running (frozen), it is killed and restarted too.
# Log: .hub\hub.log (watchdog events) + .hub\hub.out.log (the hub's own output; the previous run's is .prev.log)
$vault = Split-Path (Split-Path $PSScriptRoot)
Set-Location $vault
$log = Join-Path $vault ".hub\hub.log"
$out = Join-Path $vault ".hub\hub.out.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
# one watchdog only (the Startup shortcut, the app shortcut and Start Study Hub.bat can all start one)
$mutex = New-Object System.Threading.Mutex($false, "Local\UniVaultStudyHubWatchdog")
if (-not $mutex.WaitOne(0)) { exit }

function Say($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File $log -Append -Encoding utf8 }
function Test-Hub {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 "http://127.0.0.1:8765/static/manifest.webmanifest" -ErrorAction Stop | Out-Null; return $true }
    catch { return $false }
}

while ($true) {
    if (Test-Hub) { Start-Sleep 30; continue }   # another copy (e.g. started by hand) is already serving
    foreach ($f in @($out, "$out.err")) { if (Test-Path $f) { Move-Item -Force $f ($f -replace '\.log', '.prev.log') } }
    Say "starting hub"
    $p = Start-Process -FilePath "$env:USERPROFILE\.local\bin\uv.exe" -ArgumentList "run", "tools\hub\hub.py", "--lan" `
        -WorkingDirectory $vault -WindowStyle Hidden -PassThru -RedirectStandardOutput $out -RedirectStandardError "$out.err"
    $null = $p.Handle   # keeps the handle, so ExitCode is readable after it exits
    $started = Get-Date; $fails = 0
    while (-not $p.HasExited) {
        Start-Sleep 20
        if (Test-Hub) { $fails = 0 }
        elseif (((Get-Date) - $started).TotalSeconds -gt 120) { $fails++ }   # give it 2 minutes to start up first
        if ($fails -ge 3) {
            Say "hub not answering for a minute: restarting it"
            taskkill /PID $p.Id /T /F | Out-Null
            break
        }
    }
    $p.WaitForExit(10000) | Out-Null
    Say "hub stopped (exit $($p.ExitCode)), restarting in 5 s"
    Start-Sleep 5
}
