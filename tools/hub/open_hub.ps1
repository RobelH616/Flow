# Opens the Study Hub as an app window (the "Study Hub" Start menu / desktop / taskbar shortcut runs this through
# open_hub.vbs, so no console flashes up). If the hub isn't running it starts it (keep_hub.vbs: one watchdog only)
# and waits; if it still can't start, it says why instead of showing a blank "can't connect" page.
$vault = Split-Path (Split-Path $PSScriptRoot)
$url = "http://localhost:8765/"
$log = Join-Path $vault ".hub\hub.log"

function Test-Hub {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:8765/static/manifest.webmanifest" -ErrorAction Stop | Out-Null; return $true }
    catch { return $false }
}

if (-not (Test-Hub)) {
    Start-Process wscript.exe -ArgumentList "`"$(Join-Path $PSScriptRoot 'keep_hub.vbs')`""
    $deadline = (Get-Date).AddSeconds(90)
    while (-not (Test-Hub) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 700 }
}

if (-not (Test-Hub)) {
    Add-Type -AssemblyName System.Windows.Forms
    $tail = if (Test-Path $log) { (Get-Content $log -Tail 12 -Encoding utf8) -join "`n" } else { "(no log yet)" }
    [System.Windows.Forms.MessageBox]::Show("The Study Hub didn't start within 90 seconds.`n`nLast lines of .hub\hub.log:`n$tail`n`nIt keeps retrying in the background: try the shortcut again in a minute.",
        "Study Hub", "OK", "Warning") | Out-Null
    exit 1
}

# its own app window (no tabs or address bar), with the hub's icon; localhost so the microphone works
$browsers = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
              "$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")
$b = $browsers | Where-Object { Test-Path $_ } | Select-Object -First 1
# its own taskbar button ("Study Hub", the hub's icon, pinnable) instead of being grouped under Edge: hubwin.cs
function Brand { & (Join-Path $PSScriptRoot "hubwin.exe") window (Join-Path $PSScriptRoot "static\icon.ico") "wscript.exe `"$(Join-Path $PSScriptRoot 'open_hub.vbs')`"" | Out-Null }
# already open: bring that window to the front instead of opening a second one
$open = Get-Process msedge, chrome -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -eq "Study Hub" } | Select-Object -First 1
if ($open) {
    Add-Type -Namespace W -Name U -MemberDefinition '[DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int n); [DllImport("user32.dll")] public static extern bool SetForegroundWindow(System.IntPtr h);'
    [W.U]::ShowWindow($open.MainWindowHandle, 9) | Out-Null   # restore if minimised
    [W.U]::SetForegroundWindow($open.MainWindowHandle) | Out-Null
    Brand
    exit 0
}
# the app window has no tabs or address bar; then full screen (F11 leaves it). A running Edge ignores
# --start-fullscreen (it reuses the window's last size), so the window is maximised and sent F11 once it appears.
if ($b) {
    Start-Process $b -ArgumentList "--app=$url"
    $w = $null
    for ($i = 0; $i -lt 40 -and -not $w; $i++) {
        Start-Sleep -Milliseconds 250
        $w = Get-Process msedge, chrome -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -eq "Study Hub" } | Select-Object -First 1
    }
    if ($w) {
        Brand
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -Namespace W -Name F -MemberDefinition '[DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int n); [DllImport("user32.dll")] public static extern bool SetForegroundWindow(System.IntPtr h); [DllImport("user32.dll")] public static extern System.IntPtr GetForegroundWindow();'
        [W.F]::ShowWindow($w.MainWindowHandle, 3) | Out-Null   # maximise
        [W.F]::SetForegroundWindow($w.MainWindowHandle) | Out-Null
        Start-Sleep -Milliseconds 300
        if ([W.F]::GetForegroundWindow() -eq $w.MainWindowHandle) { [System.Windows.Forms.SendKeys]::SendWait("{F11}") }
    }
}
else { Start-Process $url }
