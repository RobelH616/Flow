# Builds senku.exe and makes "senku" open the Study Hub from Start search, the Run box (Win+R) and terminals:
# senku.exe here (Start menu "Senku" shortcut), a copy on the PATH (~\.local\bin), and an App Paths entry.
# Run by install_autostart.ps1. Undo: delete those, and HKCU\Software\Microsoft\Windows\CurrentVersion\App Paths\senku.exe
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$here = $PSScriptRoot
"class HubDir { public const string Path = @`"$here`"; }" | Set-Content -Encoding ascii (Join-Path $env:TEMP "senku_hubdir.cs")
& $csc -nologo -target:winexe "-win32icon:$here\static\icon.ico" "-out:$here\senku.exe" "$here\senku.cs" (Join-Path $env:TEMP "senku_hubdir.cs")
$bin = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Force $bin | Out-Null
Copy-Item -Force "$here\senku.exe" (Join-Path $bin "senku.exe")
Remove-Item -ErrorAction SilentlyContinue (Join-Path $bin "senku.cmd")   # the old one flashed a console window
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\senku.exe"
New-Item -Force $key | Out-Null
Set-ItemProperty $key "(default)" "$here\senku.exe"
Set-ItemProperty $key "Path" $here
