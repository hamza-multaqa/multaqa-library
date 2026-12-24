# -*- coding: utf-8 -*-
"""تحديث البرنامج نفسه: نسخة أحدث تنزل من رابط ثابت وتنبدّل بلا ما يمسك البرنامج.

The shop runs this app on several counters, so a new build has to reach all of them
without anyone carrying a folder around. On startup the app asks one fixed HTTPS
address for a small JSON manifest, compares the version it names with this build's,
downloads the new EXE, checks the sha256 the manifest declares, and then hands the
swap to a tiny batch file that waits for this process to exit.

Everything here is best effort. No internet, a dead link, a bad manifest or a folder
that refuses the new file must leave the app starting exactly as it was: every
failure is a sentence, never a half-installed program.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import store

# Put the manifest address here once: every machine that has never been told a URL
# in الإعدادات asks this one, so a new PC needs no setup at all. Empty means off.
DEFAULT_MANIFEST_URL = 'https://github.com/hamza-multaqa/multaqa-library/releases/latest/download/update.json'

CHECK_TIMEOUT = 10                  # seconds to wait for the manifest itself
DOWNLOAD_TIMEOUT = 30               # per read while the EXE comes down
CHUNK = 256 * 1024
MAX_BYTES = 400 * 1024 * 1024       # a onefile build is ~60 MB; anything near this is wrong
USER_AGENT = 'MultaqaLibrary-updater'
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
VERSION_RE = re.compile(r'[^0-9A-Za-z._-]+')

# The swap runs in its own console-free process, so it stays pure ASCII: paths travel
# as command-line arguments (Windows passes those as Unicode) instead of as file text.
SWAP_BAT = r'''@echo off
rem Multaqa Library: replace the running EXE with the downloaded one.
rem arguments: "<target exe>" "<new exe>" <pid> <relaunch 0|1> "<log>"
setlocal EnableExtensions
set "TARGET=%~1"
set "NEW=%~2"
set "PID=%~3"
set "RELAUNCH=%~4"
set "LOG=%~5"
set "NAME=%~nx1"
set "STAGE=%TARGET%.new"
set "OLD=%TARGET%.previous.exe"
call :say "start pid=%PID% name=%NAME%"
if not exist "%NEW%" ( call :say "missing download" & goto :fail )

rem The running EXE keeps itself locked, so its disappearance is the signal to go.
set /a tries=0
:wait
tasklist /FI "IMAGENAME eq %NAME%" /NH 2>nul | findstr /I /C:"%NAME%" >nul
if errorlevel 1 goto :free
set /a tries+=1
if %tries% GEQ 90 ( call :say "app still running after 90s" & goto :fail )
>nul ping -n 2 127.0.0.1
goto :wait

:free
>nul ping -n 2 127.0.0.1

rem Keep the build we are replacing, then stage the new one beside the target.
copy /y "%TARGET%" "%OLD%" >nul 2>nul
if exist "%STAGE%" del /f /q "%STAGE%" >nul 2>nul
copy /y "%NEW%" "%STAGE%" >nul
if errorlevel 1 ( call :say "cannot write beside the exe" & goto :fail )

rem One rename puts the new file in place. If it fails, the old build is untouched.
set /a swaps=0
:swap
move /y "%STAGE%" "%TARGET%" >nul 2>nul
if not errorlevel 1 goto :done
set /a swaps+=1
if %swaps% GEQ 5 ( call :say "swap failed" & goto :fail )
>nul ping -n 2 127.0.0.1
goto :swap

:done
call :say "replaced ok"
del /f /q "%NEW%" >nul 2>nul
if "%RELAUNCH%"=="1" start "" "%TARGET%"
exit /b 0

:fail
call :say "FAILED"
if exist "%STAGE%" del /f /q "%STAGE%" >nul 2>nul
if "%RELAUNCH%"=="1" if exist "%TARGET%" start "" "%TARGET%"
exit /b 1

:say
>>"%LOG%" echo [%DATE% %TIME%] %~1
exit /b 0
'''


class UpdateError(Exception):
    """A sentence in Arabic that is safe to show in the app."""


# --------------------------------------------------------------------- versions
def version_tuple(text):
    """'v1.2.3' and '1.2' become numbers, so 1.10 is newer than 1.9."""
    parts = []
    for piece in str(text or '').strip().lstrip('vV').split('.'):
        digits = ''.join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(remote, current):
    """True when `remote` names a later build than `current`."""
    first, second = version_tuple(remote), version_tuple(current)
    width = max(len(first), len(second))
    return first + (0,) * (width - len(first)) > second + (0,) * (width - len(second))


def safe_name(text):
    return VERSION_RE.sub('-', str(text or '').strip()) or 'new'


# --------------------------------------------------------------------- places
def running_exe():
    """The EXE that is actually running, or None when this is the source tree."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve()
    return None


def updates_dir():
    folder = store.APP_HOME / 'updates'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def log_path():
    return store.APP_HOME / 'update.log'


def note(text):
    """Append one line to update.log: the only place a failed swap is visible."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(f'{text}\n')
    except Exception:
        pass


# --------------------------------------------------------------------- manifest
def parse_manifest(raw):
    """Accept a manifest only when it can be trusted: a version, https and a hash."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise UpdateError('ملف التحديث مو مقروء')
    try:
        data = json.loads(raw)
    except ValueError:
        raise UpdateError('ملف التحديث مو مقروء')
    if not isinstance(data, dict):
        raise UpdateError('ملف التحديث مو مقروء')
    version = str(data.get('version') or '').strip()
    url = str(data.get('url') or '').strip()
    digest = str(data.get('sha256') or '').strip().lower()
    if not version:
        raise UpdateError('ملف التحديث بلا رقم نسخة')
    if not url.lower().startswith('https://'):
        raise UpdateError('رابط التنزيل لازم يكون https')
    if not SHA_RE.match(digest):
        raise UpdateError('ملف التحديث بلا بصمة صحيحة')
    try:
        size = int(data.get('size') or 0)
    except (TypeError, ValueError):
        size = 0
    return dict(version=version, url=url, sha256=digest, size=size,
                notes=str(data.get('notes') or '').strip())


def fetch(url, timeout=CHECK_TIMEOUT):
    """Read and validate the manifest at `url`."""
    request = Request(url, headers={'User-Agent': USER_AGENT, 'Cache-Control': 'no-cache'})
    try:
        with urlopen(request, timeout=timeout) as response:
            status = getattr(response, 'status', None)
            if status not in (None, 200):
                note(f'manifest answered {status}: {url}')
                raise UpdateError(f'رابط التحديث رجّع {status} — تأكد إنه صحيح ومفتوح.')
            raw = response.read(64 * 1024)
    except UpdateError:
        raise
    except (URLError, OSError, ValueError) as error:
        note(f'manifest unreachable: {type(error).__name__}: {error}')
        raise UpdateError('ما قدرنا نوصل لرابط التحديث — يمكن ماكو إنترنت.')
    return parse_manifest(raw)


# --------------------------------------------------------------------- download
def sha256_file(path, limit=None):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def download(release, target, progress=None):
    """Fetch the EXE beside its final name, verify it, then move it into place.

    The download lands in a .part file: a dropped connection, a wrong hash or a full
    disk leaves the previous file — and any working install — exactly as it was.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # One part file per process: two copies of the app open at once must not write
    # into the same half-download.
    part = target.with_name(f'{target.name}.{os.getpid()}.part')
    digest = hashlib.sha256()
    total = 0
    request = Request(release['url'], headers={'User-Agent': USER_AGENT})
    try:
        with urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, part.open('wb') as out:
            expected = int(response.headers.get('Content-Length') or 0) or release.get('size') or 0
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise UpdateError('حجم الملف أكبر من المعتاد — توقفنا')
                digest.update(chunk)
                out.write(chunk)
                if progress and expected:
                    progress(min(99, 100 * total // expected))
        if total == 0:
            raise UpdateError('التنزيل رجع فاضي')
        if digest.hexdigest() != release['sha256']:
            raise UpdateError('الملف المنزّل ما يطابق البصمة — انرفض')
        os.replace(part, target)
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    except (URLError, OSError, ValueError) as error:
        part.unlink(missing_ok=True)
        note(f'download failed: {type(error).__name__}: {error}')
        raise UpdateError('تعذّر تنزيل التحديث')
    return target


def stage(release, progress=None):
    """A verified copy of the new EXE in the data folder, ready to be swapped in."""
    target = updates_dir() / f"MultaqaLibrary-{safe_name(release['version'])}.exe"
    if target.is_file() and target.stat().st_size > 0 and sha256_file(target) == release['sha256']:
        return target
    return download(release, target, progress)


# --------------------------------------------------------------------- swap
def write_swap_script():
    script = updates_dir() / 'apply_update.bat'
    # ASCII only, no BOM: cmd reads this file in the console codepage.
    script.write_bytes(SWAP_BAT.replace('\n', '\r\n').encode('ascii'))
    return script


def apply(new_exe, target=None, relaunch=False):
    """Start the swap and let the caller close the window.

    Returns False when there is nothing safe to swap: running from source, a missing
    download, or a platform without the batch hand-off.
    """
    exe = Path(target) if target else running_exe()
    new_exe = Path(new_exe)
    if exe is None or not exe.is_file() or not new_exe.is_file():
        return False
    if os.name != 'nt':
        return False
    try:
        script = write_swap_script()
    except OSError as error:
        note(f'cannot write the swap script: {error}')
        return False
    command = f'cmd.exe /S /c ""{script}" "{exe}" "{new_exe}" {os.getpid()} ' \
              f'{"1" if relaunch else "0"}" "{log_path()}""'
    note(f'handing over to the swap script (relaunch={bool(relaunch)})')
    try:
        subprocess.Popen(command, creationflags=subprocess.DETACHED_PROCESS
                         | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True,
                         cwd=str(exe.parent))
    except OSError as error:
        note(f'cannot start the swap script: {error}')
        return False
    return True


# --------------------------------------------------------------------- applied
def applied_path():
    return store.APP_HOME / 'applied_update.txt'


def mark_applied(version):
    """Remember which build the swap is putting in place, so the next start can say so.

    Written before the window closes, read once on the next start. If the swap then
    fails, the file names a version this build is not, and the start drops it silently.
    """
    try:
        path = applied_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(version), encoding='utf-8')
    except Exception:
        pass


def take_applied():
    """The version a finished swap installed, once. Empty when there is nothing to say."""
    path = applied_path()
    try:
        if not path.is_file():
            return ''
        version = path.read_text(encoding='utf-8').strip()
        path.unlink(missing_ok=True)
        return version
    except Exception:
        return ''


def clear_leftovers():
    """Drop half-downloads and staged copies left by an update that never finished."""
    exe = running_exe()
    try:
        for part in updates_dir().glob('*.part'):
            part.unlink(missing_ok=True)
    except OSError:
        pass
    if exe is None:
        return
    for leftover in (exe.with_name(exe.name + '.new'),):
        try:
            if leftover.is_file():
                leftover.unlink()
        except OSError:
            pass


def drop_rollback():
    """The new build has been running for a while: the previous copy can go."""
    exe = running_exe()
    if exe is None:
        return
    previous = exe.with_name(exe.name + '.previous.exe')
    try:
        if previous.is_file():
            previous.unlink()
            note('previous build removed')
    except OSError:
        pass
