@echo off
rem HTTPS front door: TLS terminates here, plaintext goes on to Nexent.
rem Needed because browsers only expose the microphone on a secure origin.
rem ASCII + CRLF on purpose: cmd silently fails on LF-only line endings.
cd /d "%~dp0"
if "%~1"=="" (
  C:\Python313\pythonw.exe tls_proxy.py --listen-port 3443 >> tls.log 2>&1
) else (
  C:\Python313\pythonw.exe tls_proxy.py %* >> tls.log 2>&1
)
exit /b 0