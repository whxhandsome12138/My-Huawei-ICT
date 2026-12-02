@echo off
rem Read-only media server: expose media_share\ over HTTP so the Nexent VM can
rem fetch images/videos for analyze_image / analyze_video (they only accept URLs).
rem ASCII + CRLF on purpose: cmd silently fails on LF-only line endings.
setlocal
set "ROOT=%~dp0..\.."
if "%MEDIA_PORT%"=="" set "MEDIA_PORT=9703"
if not "%~1"=="" set "MEDIA_PORT=%~1"

set "PYW="
if exist "%ROOT%\.venv\Scripts\pythonw.exe" set "PYW=%ROOT%\.venv\Scripts\pythonw.exe"
if not defined PYW if exist "%ROOT%\mcp_server\.venv\Scripts\pythonw.exe" set "PYW=%ROOT%\mcp_server\.venv\Scripts\pythonw.exe"
if not defined PYW (
  echo [launch_media] venv not found under %ROOT% ^(.venv or mcp_server\.venv^) 1>&2
  exit /b 1
)

if not exist "%ROOT%\media_share" mkdir "%ROOT%\media_share"
cd /d "%ROOT%" || exit /b 2
"%PYW%" tools\media_server.py --host 0.0.0.0 --port %MEDIA_PORT% >> media.log 2>&1
exit /b 0
