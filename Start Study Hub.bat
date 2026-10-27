@echo off
rem Opens the Study Hub. The hub runs in the background (keep_hub.vbs, started at every logon from the
rem Startup folder) and restarts itself if it ever stops. This makes sure the watchdog is running, then opens it.
cd /d "%~dp0"
start "" wscript.exe "%~dp0tools\hub\keep_hub.vbs"
for /l %%i in (1,1,30) do (
  curl -s -o nul http://127.0.0.1:8765/ && goto open
  timeout /t 1 /nobreak >nul
)
:open
start "" http://127.0.0.1:8765
