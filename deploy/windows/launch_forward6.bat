@echo off
rem IPv6 forward (3301 -> Nexent). Separate bat + separate log on purpose:
rem cmd's '>> forward.log' fails when another forward.py already holds the file,
rem which made the IPv6 forward silently never start.
setlocal
set "ROOT=%~dp0..\.."
if "%FWD6_LISTEN%"=="" set "FWD6_LISTEN=3301"
if "%FWD6_TARGET%"=="" set "FWD6_TARGET=192.168.138.128:3000"

set "PYW="
if exist "%ROOT%\.venv\Scripts\pythonw.exe" set "PYW=%ROOT%\.venv\Scripts\pythonw.exe"
if not defined PYW if exist "%ROOT%\mcp_server\.venv\Scripts\pythonw.exe" set "PYW=%ROOT%\mcp_server\.venv\Scripts\pythonw.exe"
if not defined PYW (
  echo [launch_forward6] venv not found under %ROOT% 1>&2
  exit /b 1
)

cd /d "%~dp0" || exit /b 2
set "FWD6_PORT=%FWD6_LISTEN%"
set "FWD6_TGT=%FWD6_TARGET%"
if not "%~1"=="" set "FWD6_PORT=%~1"
if not "%~2"=="" set "FWD6_TGT=%~2"
"%PYW%" forward.py --ipv6 --listen-port %FWD6_PORT% --target %FWD6_TGT% >> forward6.log 2>&1
exit /b 0
