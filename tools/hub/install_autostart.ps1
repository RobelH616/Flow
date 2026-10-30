# One-time setup (Install Study Hub Autostart.bat): makes the Study Hub an app on this PC.
# - "Study Hub" in the Start menu and on the desktop (right-click → Pin to taskbar): opens it in its own window,
#   starting the hub first if it isn't running (open_hub.vbs);
# - starts the hub in the background at every logon, restarting it if it stops or freezes (keep_hub.vbs).
# No admin needed. Undo: delete the three "Study Hub.lnk" shortcuts (Start menu, desktop, shell:startup).
$vault = Split-Path (Split-Path $PSScriptRoot)
$icon = Join-Path $PSScriptRoot "static\icon.ico"
$sh = New-Object -ComObject WScript.Shell
function Link($folder, $vbs, $desc) {
    $s = $sh.CreateShortcut((Join-Path $folder "Study Hub.lnk"))
    $s.TargetPath = "$env:WINDIR\System32\wscript.exe"
    $s.Arguments = "`"$(Join-Path $PSScriptRoot $vbs)`""
    $s.WorkingDirectory = $vault
    $s.IconLocation = "$icon,0"
    $s.Description = $desc
    $s.Save()
}
Link ([Environment]::GetFolderPath("Programs")) "open_hub.vbs" "Open the Study Hub"
Link ([Environment]::GetFolderPath("Desktop")) "open_hub.vbs" "Open the Study Hub"
# its own taskbar identity: the window and these shortcuts share one app ID (hubwin.cs), so it's "Study Hub" on the
# taskbar with its own icon, not one more Edge window
& (Join-Path $PSScriptRoot "build_hubwin.ps1")
foreach ($f in [Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop")) {
    & (Join-Path $PSScriptRoot "hubwin.exe") shortcut (Join-Path $f "Study Hub.lnk") | Out-Null
}
# typing "senku" anywhere opens it (AutoHotkey, if installed: tools/hub/StudyHub.ahk, started at logon)
$ahk = Join-Path $env:LOCALAPPDATA "Programs\AutoHotkey\v2\AutoHotkey64.exe"
if (Test-Path $ahk) {
    $s = $sh.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Startup")) "Study Hub typing shortcut.lnk"))
    $s.TargetPath = $ahk; $s.Arguments = "`"$(Join-Path $PSScriptRoot 'StudyHub.ahk')`""; $s.WorkingDirectory = $PSScriptRoot
    $s.Description = "Typing senku opens the Study Hub"; $s.Save()
    Start-Process $ahk -ArgumentList "`"$(Join-Path $PSScriptRoot 'StudyHub.ahk')`""
}
Link ([Environment]::GetFolderPath("Startup")) "keep_hub.vbs" "Keeps the Study Hub (http://localhost:8765) running in the background"
Start-Process wscript.exe -ArgumentList "`"$(Join-Path $PSScriptRoot 'keep_hub.vbs')`""
Write-Host "Study Hub is installed: open it from the Start menu or the desktop (right-click it there to pin it to the taskbar)."
Write-Host "It also starts in the background at every logon and restarts itself if it stops."
