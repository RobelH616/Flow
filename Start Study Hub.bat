@echo off
rem Opens the Study Hub. It normally runs in the background already (task "Uni Vault - Study Hub",
rem started at logon). If it isn't running, this starts it here: leave this window open.
cd /d "%~dp0"
start "" http://127.0.0.1:8765
curl -s -o nul http://127.0.0.1:8765/ && exit /b
uv run tools\hub\hub.py --lan
