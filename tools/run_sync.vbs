' Runs the course-material sync with no window (Task Scheduler: "Uni Vault - check for new course material").
' Output goes to .hub\sync-last.log. See tools/sync_materials.py.
Set fso = CreateObject("Scripting.FileSystemObject")
vault = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
cmd = "cmd.exe /c cd /d """ & vault & """ && """ & CreateObject("WScript.Shell").ExpandEnvironmentStrings("%USERPROFILE%") & "\.local\bin\uv.exe"" run tools\sync_materials.py > .hub\sync-last.log 2>&1"
CreateObject("WScript.Shell").Run cmd, 0, True
