@echo off
cd /d "%~dp0"
set RELAY_PORT=9710
set RELAY_UPSTREAM=wss://dashscope.aliyuncs.com
set RELAY_LOG=%~dp0relay.log
start "" /b C:\Python313\pythonw.exe ws_relay.py
