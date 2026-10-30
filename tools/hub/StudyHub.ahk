#Requires AutoHotkey v2.0
#SingleInstance Force
; Typing "senku" anywhere opens the Study Hub (the typed word is erased). If it's already open (even minimised),
; that window comes straight back to the front; otherwise open_hub.vbs starts the hub if needed and opens it.
; Started at logon by the "Study Hub typing shortcut" in the Startup folder (install_autostart.ps1).
; Change the word on the line below.
SetTitleMatchMode 3   ; exact window title

:*:senku:: {
    for exe in ["msedge.exe", "chrome.exe"] {
        if WinExist("Study Hub ahk_exe " exe) {
            if WinGetMinMax() = -1
                WinRestore()
            WinActivate()
            return
        }
    }
    Run('wscript.exe "' A_ScriptDir '\open_hub.vbs"')
}
