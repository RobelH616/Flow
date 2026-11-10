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

; ---------------------------------------------------------------- Study Mode: hold the hub window during a focus block
; The hub writes .hub\focus\lock.json on every heartbeat of a focus block: {"block": true, "beat": <unix seconds>}.
; While that says block AND is under 15 seconds old, the Study Hub window is kept on top and in front, and the keys
; that switch away from it do nothing. It FAILS OPEN: if the hub stops, the session ends, a break starts, or the file
; can't be read, the lock is stale within 15 seconds and everything is released. Ctrl+Alt+Del always works.
; Ctrl+Alt+Shift+Q releases it by hand for two minutes (the session itself still counts you as away).
LockFile := A_ScriptDir "\..\..\.hub\focus\lock.json"
FocusLocked := false
ReleasedUntil := 0
SetTimer(CheckFocusLock, 1000)

UnixNow() {
    return DateDiff(A_NowUTC, "19700101000000", "Seconds")
}

HubWindow() {
    for exe in ["msedge.exe", "chrome.exe"] {
        id := WinExist("Study Hub ahk_exe " exe)
        if id
            return id
    }
    return 0
}

CheckFocusLock() {
    global FocusLocked, ReleasedUntil
    locked := false
    try {
        txt := FileRead(LockFile, "UTF-8")
        if RegExMatch(txt, '"block":\s*true') && RegExMatch(txt, '"beat":\s*(\d+)', &m)
            locked := (UnixNow() - Integer(m[1])) < 15
    }
    if UnixNow() < ReleasedUntil
        locked := false
    id := HubWindow()
    if !id
        locked := false          ; nothing to hold: never block keys with no hub window to be in
    if locked {
        try {
            WinSetAlwaysOnTop(1, id)
            if WinGetMinMax(id) = -1
                WinRestore(id)
            if !WinActive(id)
                WinActivate(id)
        }
    } else if FocusLocked && id {
        try WinSetAlwaysOnTop(0, id)
    }
    FocusLocked := locked
}

^!+q:: {
    global ReleasedUntil, FocusLocked
    ReleasedUntil := UnixNow() + 120
    FocusLocked := false
    id := HubWindow()
    if id
        try WinSetAlwaysOnTop(0, id)
}

#HotIf FocusLocked
!Tab::return
!+Tab::return
#Tab::return
LWin::return
RWin::return
!F4::return
^Esc::return
!Esc::return
#HotIf
