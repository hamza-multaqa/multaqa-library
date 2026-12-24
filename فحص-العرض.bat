@echo off
chcp 65001 >nul
title Multaqa Library - render check
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" "فحص-العرض.py"
echo.
pause
exit /b 0
:nosetup
echo.
echo .venv not found next to this file.
echo Run the program once first: تشغيل المكتبة.bat
echo.
pause
exit /b 1
