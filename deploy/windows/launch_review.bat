@echo off
rem Therapist review page: report in, verdict out (feeds the evolution log).
rem ASCII + CRLF on purpose: cmd silently fails on LF-only line endings.
cd /d "%~dp0"
C:\Python313\pythonw.exe "%~dp0..\..\tools\therapist_review.py" %* >> review.log 2>&1
exit /b 0