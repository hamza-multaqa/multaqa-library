@echo off
chcp 65001 >nul
title مكتبة الملتقى
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if defined PY goto havepython
where python >nul 2>nul && set "PY=python"
:havepython
if not defined PY goto nopython

if exist ".venv\Scripts\pythonw.exe" goto run

echo.
echo أول تشغيل: راح يجهّز البرنامج مرة واحدة.
echo هذا التجهيز يحتاج إنترنت مرة واحدة فقط، وبعدها يشتغل بلا إنترنت.
echo.
%PY% -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed

:run
start "" ".venv\Scripts\pythonw.exe" "main.py"
exit /b 0

:nopython
echo.
echo ما لقيت Python على الحاسبة.
echo نزّل Python 3.10 أو أحدث من python.org وشغّل المثبّت،
echo وفعّل خيار Add python.exe to PATH قبل ما تضغط Install.
echo بعدها اضغط على هذا الملف مرة ثانية.
echo.
pause
exit /b 1

:failed
echo.
echo صار خطأ أثناء التجهيز.
echo تأكد من الاتصال بالإنترنت، وبعدها اضغط على هذا الملف مرة ثانية.
echo إذا تكرر الخطأ، شغّل ملف: تشغيل مع رسائل الأخطاء.bat
echo.
pause
exit /b 1
