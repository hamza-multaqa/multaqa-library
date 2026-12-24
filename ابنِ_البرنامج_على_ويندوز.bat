@echo off
setlocal EnableExtensions
chcp 65001 >nul
title بناء مكتبة الملتقى
cd /d "%~dp0"

rem ===== مفسّر Python واحد لكل الخطوات: نختاره مرة ونستعمله للتنزيل والفحص والتشغيل =====
set "PY="
for /f "delims=" %%I in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%I"
if not defined PY for /f "delims=" %%I in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%I"
if not defined PY goto nopython

echo المفسّر المستخدم: "%PY%"
"%PY%" -c "import sys;print('النسخة:', sys.version.split()[0])"
if errorlevel 1 goto failed
"%PY%" -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)"
if errorlevel 1 goto oldpython

echo.
echo تنزيل الحزم على نفس المفسّر...
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller
if errorlevel 1 goto pipfailed

echo.
echo التأكد إن الحزم تنفتح على نفس المفسّر قبل البناء...
"%PY%" -c "import PySide6, pypdfium2, PyInstaller"
if errorlevel 1 goto imports

echo.
echo بناء البرنامج...
"%PY%" -m PyInstaller --noconfirm --clean --windowed --onefile --noupx --name MultaqaLibrary --icon "assets\logo.ico" --add-data "assets;assets" --collect-all pypdfium2 main.py
if errorlevel 1 goto buildfailed

echo.
echo تم البناء: dist\MultaqaLibrary.exe
echo خلي الـ EXE جنب مجلد بياناتك إذا تريد تنقل مكتبة قديمة.
pause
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

:oldpython
echo.
echo نسخة Python قديمة: تحتاج 3.10 أو أحدث.
echo المفسّر: "%PY%"
echo.
pause
exit /b 1

:pipfailed
echo.
echo فشل تنزيل الحزم. تأكد من الاتصال بالإنترنت وبعدها أعد المحاولة.
echo.
pause
exit /b 1

:imports
echo.
echo المشكلة: الحزم (PySide6 / pypdfium2) ما تنفتح على نفس نسخة Python اللي راح تشغّل البرنامج.
echo المفسّر: "%PY%"
echo جرّب الأمر التالي بنفس نافذة الأوامر وبعدها أعد المحاولة:
echo    "%PY%" -m pip install --force-reinstall -r requirements.txt
echo.
pause
exit /b 1

:buildfailed
echo.
echo فشل البناء. صوّر الرسائل اللي فوق وابعتها.
echo.
pause
exit /b 1

:failed
echo.
echo صار خطأ. صوّر الرسائل اللي فوق وابعتها.
echo.
pause
exit /b 1
