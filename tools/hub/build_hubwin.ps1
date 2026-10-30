# Builds hubwin.exe (taskbar identity for the Study Hub window; see hubwin.cs). Run by install_autostart.ps1.
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc -nologo -target:winexe "-out:$PSScriptRoot\hubwin.exe" "$PSScriptRoot\hubwin.cs"
