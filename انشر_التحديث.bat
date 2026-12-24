@echo off
setlocal EnableExtensions
chcp 65001 >nul
title تجهيز ملف التحديث
cd /d "%~dp0"

set "PY="
for /f "delims=" %%I in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%I"
if not defined PY for /f "delims=" %%I in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%I"
if not defined PY (
  echo ما لقيت Python على الحاسبة.
  pause
  exit /b 1
)

"%PY%" "%~dp0publish_update.py"
pause
exit /b 0
