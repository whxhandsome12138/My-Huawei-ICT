@echo off
rem Launch the capture-quality MCP server (capture_mcp/server.py) without a console window.
rem ASCII + CRLF on purpose: cmd silently fails on LF-only line endings.
setlocal
set "ROOT=%~dp0..\.."
if "%CAPTURE_PORT%"=="" set "CAPTURE_PORT=9702"
rem Optional first argument overrides the port (the watchdog passes its -CapturePort in).
if not "%~1"=="" set "CAPTURE_PORT=%~1"

set "PYW="
if exist "%ROOT%\capture_mcp\.venv\Scripts\pythonw.exe" set "PYW=%ROOT%\capture_mcp\.venv\Scripts\pythonw.exe"
if not defined PYW (
  echo [launch_capture] venv not found under %ROOT%\capture_mcp\.venv 1>&2
  exit /b 1
)

cd /d "%ROOT%\capture_mcp" || exit /b 2
"%PYW%" server.py --host 0.0.0.0 --port %CAPTURE_PORT% >> server.log 2>&1
exit /b 0
