@echo off
chcp 65001 >nul
title فحص مكتبة الملتقى
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" "تشخيص.py"
exit /b 0
:nosetup
echo.
echo شغّل أولاً ملف: تشغيل المكتبة.bat
echo.
pause
exit /b 1
