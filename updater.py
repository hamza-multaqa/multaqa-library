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
import base64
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
PS_BODY = r"""
$stage = "$target.new"
$old = "$target.previous.exe"

function Say([string]$text) {
    try {
        Add-Content -LiteralPath $log -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text) -Encoding UTF8
    } catch { }
}

function Finish([string]$state, [string]$step, [string]$message) {
    try {
        $data = [ordered]@{
            state = $state
            step = $step
            message = $message
            version = $version
            at = (Get-Date).ToString('o')
        }
        [IO.File]::WriteAllText($status, ($data | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
    Say ("finish {0}/{1}: {2}" -f $state, $step, $message)
    if ($state -eq 'ok' -and $relaunch) {
        try { Start-Process -FilePath $target } catch { }
    }
    exit 0
}

Say ("helper started: pid=$appPid version=$version")
Say ("target=$target")

# 1. The running EXE keeps its own file open, and Windows refuses every write to a
#    running image with "access denied". The one condition that matters is whether the
#    file can be opened exclusively. A process id is not that condition: it can be gone
#    while the file is still held, and a onefile build has two processes anyway.
$deadline = (Get-Date).AddSeconds(180)
$free = $false
$tries = 0
while ((Get-Date) -lt $deadline) {
    $tries++
    try {
        $probe = [IO.File]::Open($target, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        $probe.Close()
        $free = $true
        break
    } catch {
        if (($tries % 20) -eq 0) { Say ("still held after {0} tries: {1}" -f $tries, $_.Exception.Message) }
        Start-Sleep -Milliseconds 500
    }
}
if (-not $free) {
    # not a failed update: he still has the app open. Try again on the next close.
    Finish 'retry' 'wait' 'البرنامج بعده مفتوح، فما نبدّل الملف. ينعاد المحاولة المرة الجاية.'
}
Say 'the running EXE let go of its file'

# 2. A copy of the new build beside the target, so the last step is a rename inside one
#    folder and never a copy across volumes.
$copied = $false
$lastError = ''
for ($i = 1; $i -le 40; $i++) {
    try {
        Copy-Item -LiteralPath $new -Destination $stage -Force
        $copied = $true
        break
    } catch {
        $lastError = $_.Exception.Message
        if (($i % 10) -eq 0) { Say ("copy attempt {0} failed: {1}" -f $i, $lastError) }
        Start-Sleep -Milliseconds 500
    }
}
if (-not $copied) {
    Finish 'failed' 'copy' ("ما قدرنا نكتب النسخة الجديدة بجانب البرنامج: " + $lastError)
}
Say 'staged beside the target'

# 3. Keep the build being replaced, clear a read-only flag if one is set, then swap.
try { Copy-Item -LiteralPath $target -Destination $old -Force } catch { Say ("backup failed: {0}" -f $_.Exception.Message) }
try { (Get-Item -LiteralPath $target).IsReadOnly = $false } catch { }

$done = $false
$lastError = ''
for ($i = 1; $i -le 40; $i++) {
    try {
        [IO.File]::Replace($stage, $target, $null, $true)
        $done = $true
        break
    } catch {
        $lastError = $_.Exception.Message
        try {
            Move-Item -LiteralPath $stage -Destination $target -Force
            $done = $true
            break
        } catch {
            $lastError = $_.Exception.Message
        }
        if (($i % 10) -eq 0) { Say ("replace attempt {0} failed: {1}" -f $i, $lastError) }
        Start-Sleep -Milliseconds 500
    }
}
if (-not $done) {
    Finish 'failed' 'replace' ("ما قدرنا نبدّل الملف: " + $lastError)
}

# 4. Say what is actually on disk now, so a half-swap cannot pass as done.
try {
    $now = Get-Item -LiteralPath $target
    $want = Get-Item -LiteralPath $new
    if ($now.Length -ne $want.Length) {
        Finish 'failed' 'verify' ("الملف اللي انحط مو نفس الحجم المطلوب: " + $now.Length + " بدل " + $want.Length)
    }
} catch {
    Say ("verify skipped: " + $_.Exception.Message)
}

try { Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue } catch { }
Say 'replaced ok'
Finish 'ok' 'done' 'تم تثبيت التحديث.'
"""


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def helper_script(exe, new_exe, pid, relaunch, version):
    """The whole hand-off as one PowerShell script: paths travel as literals.

    Encoded as UTF-16 and passed with -EncodedCommand, so an Arabic folder never
    meets a console codepage and there is no quoting to get wrong.
    """
    head = ''.join([
        '$target = ' + _ps_quote(exe) + '\n',
        '$new = ' + _ps_quote(new_exe) + '\n',
        '$appPid = ' + str(int(pid)) + '\n',
        '$relaunch = ' + ('$true' if relaunch else '$false') + '\n',
        '$log = ' + _ps_quote(log_path()) + '\n',
        '$status = ' + _ps_quote(status_path()) + '\n',
        '$version = ' + _ps_quote(version) + '\n',
    ])
    return head + PS_BODY


def _short_path(path):
    """The 8.3 name, so the batch fallback never carries Arabic through cmd."""
    try:
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 1024):
            return buffer.value
    except Exception:
        pass
    return str(path)


def write_swap_script():
    script = updates_dir() / 'apply_update.bat'
    # ASCII only, no BOM: cmd reads this file in the console codepage.
    script.write_bytes(SWAP_BAT.replace('\n', '\r\n').encode('ascii'))
    return script


def start_powershell_helper(exe, new_exe, relaunch, version):
    try:
        script = helper_script(exe, new_exe, os.getpid(), relaunch, version)
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        command = ('powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass '
                   '-EncodedCommand ' + encoded)
        subprocess.Popen(command, creationflags=subprocess.DETACHED_PROCESS
                         | subprocess.CREATE_NO_WINDOW, close_fds=True,
                         cwd=str(Path(exe).parent))
    except OSError as error:
        note(f'cannot start the powershell helper: {error}')
        return False
    note('powershell helper started')
    return True


def start_batch_helper(exe, new_exe, relaunch):
    try:
        script = write_swap_script()
    except OSError as error:
        note(f'cannot write the swap script: {error}')
        return False
    target, staged, log = _short_path(exe), _short_path(new_exe), _short_path(log_path())
    command = f'cmd.exe /S /c ""{script}" "{target}" "{staged}" {os.getpid()} ' \
              f'{"1" if relaunch else "0"}" "{log}""'
    note('trying the batch fallback')
    try:
        subprocess.Popen(command, creationflags=subprocess.DETACHED_PROCESS
                         | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True,
                         cwd=str(Path(exe).parent))
    except OSError as error:
        note(f'cannot start the swap script: {error}')
        return False
    return True


def grant_folder_rights():
    """Ask Windows once, with a UAC prompt, to let this user write beside the exe.

    Only needed on a machine whose app folder was created by an elevated copy or by
    another account. After it succeeds every update is silent again.
    """
    exe = running_exe()
    if exe is None:
        return False, 'هذا تشغيل من الكود المصدري، فما اكو مجلد برنامج نصلحه.'
    if os.name != 'nt':
        return False, 'هذا مو Windows.'
    folder = str(exe.parent)
    user = os.environ.get('USERNAME', '')
    if not user:
        return False, 'ما عرفنا اسم المستخدم.'
    argument = f'/grant "{user}":(OI)(CI)M /T /C "{folder}"'
    try:
        import ctypes
        code = ctypes.windll.shell32.ShellExecuteW(None, 'runas', 'icacls.exe',
                                                   argument, None, 1)
    except Exception as error:
        note(f'cannot ask for elevation: {error}')
        return False, f'ما قدرنا نطلب صلاحية المدير: {error}'
    if code <= 32:
        note(f'elevation refused or failed: {code}')
        return False, 'انلغى طلب صلاحية المدير، فما انصلح شي.'
    left = write_blocker(exe)
    if left:
        return False, left
    note('folder rights granted')
    return True, 'انصلحت الصلاحيات — التحديث يصير يشتغل لحاله من هنا ورايح.'


def status_path():
    return updates_dir() / 'apply.json'


def write_status(data):
    try:
        path = status_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


def take_apply_result():
    """What the last hand-off ended up doing: read once, by the next start."""
    path = status_path()
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        path.unlink(missing_ok=True)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def write_blocker(exe):
    """An Arabic sentence when the folder will not take a new file, empty when it will.

    Asked before any helper starts: a swap that cannot write beside the exe is a fact
    about the folder, and saying it now beats failing three steps later.
    """
    probe = Path(exe).with_name('.multaqa-write-test')
    try:
        probe.write_bytes(b'ok')
        probe.unlink(missing_ok=True)
        return ''
    except OSError as error:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        detail = str(getattr(error, 'strerror', '') or error)
        return f'مجلد البرنامج ما يسمح بالكتابة ({type(error).__name__}: {detail})'


def apply(new_exe, target=None, relaunch=False, version=''):
    """Hand the swap to a helper and let the caller close the window.

    Returns False when there is nothing safe to swap: running from source, a missing
    download, or a platform that cannot start a helper. Whatever the helper then does
    is written to the status file, and the next start shows it in the app.
    """
    exe = Path(target) if target else running_exe()
    new_exe = Path(new_exe)
    if exe is None or not exe.is_file() or not new_exe.is_file():
        return False
    if os.name != 'nt':
        return False
    blocked = write_blocker(exe)
    if blocked:
        # nothing to hand over: the folder refuses writes, so a helper would only fail
        write_status(dict(state='failed', step='access', message=blocked,
                          version=str(version or '')))
        note(f'cannot write beside the exe: {blocked}')
        return False
    write_status(dict(state='pending', step='start', message='', version=str(version or '')))
    note(f'handing over to the update helper (relaunch={bool(relaunch)}, version={version})')
    if start_powershell_helper(exe, new_exe, relaunch, version):
        return True
    return start_batch_helper(exe, new_exe, relaunch)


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
