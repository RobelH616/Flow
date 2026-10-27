# One-time setup: run the Study Hub in the background from every logon, restarting it if it stops.
# Puts a shortcut to keep_hub.vbs in your Startup folder (no admin needed) and starts it now.
# Undo: delete "Study Hub.lnk" from shell:startup
$vbs = Join-Path $PSScriptRoot "keep_hub.vbs"
$startup = [Environment]::GetFolderPath("Startup")
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $startup "Study Hub.lnk"))
$s.TargetPath = "wscript.exe"
$s.Arguments = "`"$vbs`""
$s.WorkingDirectory = Split-Path (Split-Path $PSScriptRoot)
$s.Description = "Keeps the Study Hub (http://127.0.0.1:8765) running in the background"
$s.Save()
Start-Process wscript.exe -ArgumentList "`"$vbs`""
Write-Host "Study Hub will now run in the background from every logon (and restart itself if it stops)."
