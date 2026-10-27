' Starts the Study Hub watchdog (keep_hub.ps1) with no window. A shortcut to this file sits in the
' Windows Startup folder, so the hub comes back at every logon and restarts itself if it ever stops.
Set fso = CreateObject("Scripting.FileSystemObject")
script = fso.GetParentFolderName(WScript.ScriptFullName) & "\keep_hub.ps1"
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & script & """", 0, False
