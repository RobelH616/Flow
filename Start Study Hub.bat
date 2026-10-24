@echo off
rem Starts the Study Hub. Leave this window open; close it to stop the hub.
cd /d "%~dp0"
start "" http://127.0.0.1:8765
uv run tools\hub\hub.py --lan
