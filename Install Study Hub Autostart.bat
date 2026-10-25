@echo off
rem One-time setup: keeps the Study Hub running in the background from every logon.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\hub\install_autostart.ps1"
pause
