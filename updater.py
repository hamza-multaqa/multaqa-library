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
from datetime import datetime
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import store

# Put the manifest address here once: every machine that has never been told a URL
# in الإعدادات asks this one, so a new PC needs no setup at all. Empty means off.
DEFAULT_MANIFEST_URL = 'https://github.com/hamza-multaqa/multaqa-library/releases/latest/download/update.json'

CHECK_TIMEOUT = 30                  # seconds to wait for the manifest itself
DOWNLOAD_TIMEOUT = 60               # per read while the EXE comes down
RETRY_PAUSE = 1.0                   # between the two attempts
CHUNK = 256 * 1024
MAX_BYTES = 400 * 1024 * 1024       # a onefile build is ~60 MB; anything near this is wrong
USER_AGENT = 'MultaqaLibrary-updater'
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
VERSION_RE = re.compile(r'[^0-9A-Za-z._-]+')

# What the last hand-off attempt could not do, in one sentence for the screen. Empty
# means it either never tried or it worked.
LAST_ERROR = ''

# The swap runs in its own console-free process, so it stays pure ASCII: paths travel
# as command-line arguments (Windows passes those as Unicode) instead of as file text.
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


def system_proxies():
    """The proxy this machine is set up for: the environment, then the Windows registry."""
    try:
        found = urllib.request.getproxies()
    except Exception:
        return {}
    return {name: value for name, value in found.items() if value}


def blob_as_pem(blob):
    """A certificate blob from the Windows registry as PEM, header and all."""
    try:
        data = bytes(blob)
    except Exception:
        return ''
    if data[:1] != b'\x30' and len(data) > 12 and data[12:13] == b'\x30':
        data = data[12:]              # the registry keeps a short header before the DER
    if data[:1] != b'\x30':
        return ''
    body = base64.encodebytes(data).decode('ascii')
    return '-----BEGIN CERTIFICATE-----\n' + body + '-----END CERTIFICATE-----\n'


def root_certificates(hive, label):
    """Every trusted root in one Windows store, as PEM."""
    if os.name != 'nt':
        return []
    try:
        import winreg
    except Exception:
        return []
    found = []
    try:
        root = winreg.OpenKey(hive,
                              r'Software\Microsoft\SystemCertificates\Root\Certificates')
    except OSError:
        return []
    try:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(root, name + r'\Blob') as key:
                    blob, _ = winreg.QueryValueEx(key, 'Blob')
            except OSError:
                continue
            pem = blob_as_pem(blob)
            if pem:
                found.append(pem)
    finally:
        try:
            root.Close()
        except Exception:
            pass
    note(f'{len(found)} root(s) read from the {label} store')
    return found


def user_root_certificates():
    """The trusted roots in the current user's Windows store."""
    return root_certificates('HKEY_CURRENT_USER', 'user')


def machine_root_certificates():
    """The trusted roots in the whole machine store: where a security suite puts its own.

    Kaspersky installs its interception root machine-wide, so a build that reads only
    the user store cannot see it.
    """
    return root_certificates('HKEY_LOCAL_MACHINE', 'machine')


def system_context():
    """Verification handed to Windows itself, so the same roots the browser uses.

    Kaspersky, and most suites that scan encrypted connections, re-signs every TLS
    connection with its own root. That root lives in the Windows certificate store,
    which the browser trusts and a Python build does not, so the update check was
    refused on a machine whose browser opened the same address happily. truststore
    makes OpenSSL ask Windows to verify, so exactly what this PC trusts is trusted
    here too, including a root that exists only machine-wide.
    """
    try:
        import truststore
    except Exception as error:
        note(f'truststore unavailable: {describe(error)}')
        return None
    try:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception as error:
        note(f'truststore refused: {describe(error)}')
        return None


def bundled_context():
    """The fallback: Python's roots plus every root this PC carries.

    Only used when truststore cannot be used at all. Both Windows hives are read here:
    a security suite usually installs its interception root for the whole machine, and
    a build that reads only the user store misses it.
    """
    context = ssl.create_default_context()
    extra = user_root_certificates() + machine_root_certificates()
    loaded = 0
    for pem in extra:
        try:
            context.load_verify_locations(cadata=pem)
            loaded += 1
        except (ssl.SSLError, ValueError):
            continue
    if loaded:
        note(f'trusted {loaded} certificate(s) from the stores on this PC')
    return context


def ssl_context():
    """The context every request uses: this PC trust, never a blind accept."""
    context = system_context()
    if context is not None:
        note('verifying with the certificate store of this PC')
        return context
    return bundled_context()


def opener():
    """One opener for the manifest and the download: this machine's proxy and roots."""
    return urllib.request.build_opener(
        urllib.request.ProxyHandler(system_proxies()),
        urllib.request.HTTPSHandler(context=ssl_context()))


def describe(error):
    """The failure with the cause inside it: a URLError keeps its real reason nested."""
    reason = getattr(error, 'reason', None)
    if reason is not None and reason is not error:
        return f'{type(error).__name__}: {error} ({type(reason).__name__}: {reason})'
    return f'{type(error).__name__}: {error}'


def certificate_reason(error):
    """Everything a certificate failure says about itself, in one lowercase line.

    A URLError keeps the real SSLCertVerificationError one level down, and that one
    carries the sentence that names the fix: expired, self-signed, wrong host.
    """
    parts = []
    seen = error
    for _ in range(3):
        if seen is None:
            break
        for attr in ('verify_message', 'strerror'):
            value = getattr(seen, attr, None)
            if isinstance(value, str):
                parts.append(value.lower())
        seen = getattr(seen, 'reason', None)
    parts.append(describe(error).lower())
    return ' '.join(parts)


def certificate_sentence(error):
    """Which certificate failure this is, in the words that say what to do about it."""
    reason = certificate_reason(error)
    if 'expired' in reason or 'not yet valid' in reason or 'notyetvalid' in reason:
        now = datetime.now().strftime('%Y-%m-%d %H:%M')
        return (f'ساعة الحاسبة مو مضبوطة — الحاسبة تقول {now}. '
                'صحّح التاريخ والوقت من ويندوز وأعد المحاولة.')
    if 'hostname' in reason or 'wrong host' in reason or 'ip address mismatch' in reason:
        return 'الاتصال يمر عبر وسيط يغيّر الشهادة — شبكة أو برنامج حماية يفحص الاتصال.'
    if ('self-signed' in reason or 'self signed' in reason or 'local issuer' in reason
            or 'unable to get' in reason or 'unknown ca' in reason):
        return ('شهادة الأمان مو موثوقة على هذي الحاسبة — شغّل البرنامج كمسؤول مرة، '
                'أو خلّي برنامج الحماية يسمح له بالاتصال.')
    return 'شهادة الأمان مرفوضة — جرّب تصحيح تاريخ الحاسبة، أو اسمح للبرنامج ببرنامج الحماية.'


def connection_sentence(error):
    """One Arabic sentence that names what actually went wrong."""
    text = describe(error).lower()
    if 'certificate' in text or 'ssl' in text:
        return certificate_sentence(error)
    if 'timed out' in text or 'timeout' in text:
        return 'الاتصال بطيء وانتهت المدة — جرّب بعد شوي.'
    if 'name or service' in text or 'getaddrinfo' in text or 'nodename' in text:
        return 'ما لقينا عنوان الرابط — يمكن DNS أو إنترنت.'
    if 'tunnel' in text or 'proxy' in text or '407' in text:
        return 'الوكيل (proxy) رفض الاتصال.'
    return 'ما قدرنا نوصل لرابط التحديث — التفاصيل بدفتر update.log.'


def fetch(url, timeout=None):
    """Read and validate the manifest, asking twice before giving up.

    A shop PC behind a proxy, a filtering DNS or a security suite that inspects HTTPS
    fails here in ways that look identical from the outside, so every attempt writes its
    own exception to update.log and the sentence on screen names the cause.
    """
    last = None
    for attempt in (1, 2):
        request = Request(url, headers={'User-Agent': USER_AGENT, 'Cache-Control': 'no-cache'})
        try:
            with opener().open(request, timeout=timeout or CHECK_TIMEOUT) as response:
                status = getattr(response, 'status', None)
                if status not in (None, 200):
                    note(f'manifest answered {status}: {url}')
                    raise UpdateError(f'رابط التحديث رجّع {status} — تأكد إنه صحيح ومفتوح.')
                raw = response.read(64 * 1024)
            return parse_manifest(raw)
        except UpdateError:
            raise
        except HTTPError as error:
            note(f'manifest answered {error.code}: {url}')
            raise UpdateError(f'رابط التحديث رجّع {error.code} — تأكد إنه صحيح ومفتوح.')
        except (URLError, OSError, ValueError) as error:
            last = error
            note(f'manifest attempt {attempt} failed: {describe(error)}')
            if attempt == 1:
                time.sleep(RETRY_PAUSE)
    note(f'manifest unreachable: {describe(last)} | '
         f'proxy={system_proxies() or "none"} | url={url}')
    raise UpdateError(connection_sentence(last))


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
    last = None
    for attempt in (1, 2):
        digest = hashlib.sha256()
        total = 0
        request = Request(release['url'], headers={'User-Agent': USER_AGENT})
        try:
            with opener().open(request, timeout=DOWNLOAD_TIMEOUT) as response, \
                    part.open('wb') as out:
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
            return target
        except UpdateError:
            part.unlink(missing_ok=True)
            raise
        except (URLError, OSError, ValueError) as error:
            part.unlink(missing_ok=True)
            last = error
            note(f'download attempt {attempt} failed: {describe(error)}')
            if attempt == 1:
                time.sleep(RETRY_PAUSE)
    note(f'download failed: {describe(last)} | proxy={system_proxies() or "none"}')
    raise UpdateError(connection_sentence(last))


def versions_dir():
    folder = store.APP_HOME / 'versions'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def staged_exe(version):
    return versions_dir() / safe_name(version) / 'MultaqaLibrary.exe'


def stage(release, progress=None):
    """Download the new build into its own folder and verify it there.

    This is the whole install now. Nothing is ever written beside the running EXE, so
    no file lock, no folder permission and no antivirus rule can block an update.
    """
    target = staged_exe(release['version'])
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size > 0 and sha256_file(target) == release['sha256']:
        note(f'build {release["version"]} was already staged')
        return target
    done = download(release, target, progress)
    note(f'staged {release["version"]} at {done}')
    return done


def installed_versions():
    """Every build sitting in the versions folder, newest first."""
    found = []
    try:
        for folder in versions_dir().glob('*'):
            exe = folder / 'MultaqaLibrary.exe'
            if exe.is_file() and exe.stat().st_size > 0:
                found.append((folder.name, exe))
    except OSError:
        return []
    found.sort(key=lambda item: version_tuple(item[0]), reverse=True)
    return found


def newest_staged(current):
    """The newest build on disk that is genuinely newer than the one running."""
    for version, exe in installed_versions():
        if is_newer(version, current):
            return version, exe
    return None


def handoff_if_newer(current, argv=None):
    """Start the newest build on disk and let the caller exit.

    The running EXE never touches its own folder, so nothing about the install can
    block the update. The guard is the version itself: a build hands off only to
    something strictly newer, and a build that was started by a hand-off never hops
    again, so the chain cannot bounce between two files.
    """
    global LAST_ERROR
    LAST_ERROR = ''
    if running_exe() is None:
        return False
    args = list(argv if argv is not None else sys.argv)
    if any(str(arg).startswith('--handoff') for arg in args):
        return False
    found = newest_staged(current)
    if not found:
        return False
    version, exe = found
    try:
        child = subprocess.Popen([str(exe), '--handoff=' + str(current)], close_fds=True,
                                 cwd=str(Path(exe).parent))
    except OSError as error:
        note(f'hand-off to {version} failed: {error}')
        LAST_ERROR = f'النسخة {version} ما فتحت — بقينا على النسخة الحالية.'
        return False
    # A build that dies the moment it starts must not take the running one down with it:
    # a blocked EXE, a quarantined file or a missing piece would otherwise leave him with
    # nothing on screen at all. Give the new process a moment to prove it is alive.
    poll = getattr(child, 'poll', None)
    if poll is not None:
        deadline = time.time() + 1.5
        while time.time() < deadline:
            code = poll()
            if code is not None:
                note(f'hand-off to {version} exited at once with {code}')
                LAST_ERROR = f'النسخة {version} ما فتحت — بقينا على النسخة الحالية.'
                return False
            time.sleep(0.1)
    note(f'handed off to {version} from {current}')
    return True


def prune_versions(keep=2, running=None):
    """Keep the newest builds and the one running now; anything older goes."""
    folders = installed_versions()
    protected = {name for name, _ in folders[:keep]}
    if running:
        protected.add(Path(running).parent.name)
    for name, exe in folders:
        if name in protected:
            continue
        try:
            shutil.rmtree(exe.parent)
            note(f'removed old build {name}')
        except OSError:
            pass


SHORTCUT_PS = """
$ErrorActionPreference = 'SilentlyContinue'
$target = '@TARGET@'
$desktop = [Environment]::GetFolderPath('Desktop')
$link = Join-Path $desktop 'مكتبة الملتقى.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = $target
$shortcut.WorkingDirectory = (Split-Path $target)
$shortcut.IconLocation = "$target,0"
$shortcut.Description = 'مكتبة الملتقى'
$shortcut.Save()
"""


def ensure_shortcut(target):
    """Put a «مكتبة الملتقى» icon on the desktop pointing at the newest build.

    Best effort: a missing shortcut is a nuisance, never a broken update.
    """
    if os.name != 'nt':
        return False
    try:
        script = SHORTCUT_PS.replace('@TARGET@', str(target).replace("'", "''"))
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                        '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded],
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=20, check=False)
        note(f'desktop shortcut points at {target}')
        return True
    except Exception as error:
        note(f'cannot refresh the desktop shortcut: {error}')
        return False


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
