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
# "senku" opens it too: senku.exe (Start menu "Senku", on the PATH, App Paths), built by build_senku.ps1
& (Join-Path $PSScriptRoot "build_senku.ps1")
$s = $sh.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Programs")) "Senku.lnk"))
$s.TargetPath = Join-Path $PSScriptRoot "senku.exe"; $s.WorkingDirectory = $vault; $s.IconLocation = "$icon,0"
$s.Description = "Open the Study Hub"; $s.Save()
Link ([Environment]::GetFolderPath("Startup")) "keep_hub.vbs" "Keeps the Study Hub (http://localhost:8765) running in the background"
Start-Process wscript.exe -ArgumentList "`"$(Join-Path $PSScriptRoot 'keep_hub.vbs')`""
Write-Host "Study Hub is installed: open it from the Start menu or the desktop (right-click it there to pin it to the taskbar)."
Write-Host "It also starts in the background at every logon and restarts itself if it stops."
