@echo off
chcp 65001 >nul
title مكتبة الملتقى - تشخيص
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" "main.py"
echo.
echo إذا ظهر خطأ فوق هذا السطر، صوّره وابعته.
pause
exit /b 0

:nosetup
echo.
echo شغّل أولاً ملف: تشغيل المكتبة.bat
echo.
pause
exit /b 1
