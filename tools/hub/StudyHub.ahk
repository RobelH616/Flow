#Requires AutoHotkey v2.0
#SingleInstance Force
; Typing "senku" anywhere opens the Study Hub (the typed word is erased). Started at logon by the
; "Study Hub typing shortcut" in the Startup folder (install_autostart.ps1). Change the word on the line below.

:*:senku:: {
    Run('wscript.exe "' A_ScriptDir '\open_hub.vbs"')
}
