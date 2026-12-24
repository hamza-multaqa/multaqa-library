# -*- coding: utf-8 -*-
"""تجهيز ملف التحديث: يقرأ رقم النسخة من main.py ويبصم الـ EXE المبني.

Run this after «ابنِ_البرنامج_على_ويندوز.bat». It reads the version out of main.py,
hashes dist\\MultaqaLibrary.exe, and writes update.json next to it — the small file the
app asks for at startup to learn that a newer build exists and what to check it against.

Nothing here touches the machines in the shop: publishing is uploading the two files
that this script points at.
"""
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / 'publish.json'
EXE = HERE / 'dist' / 'MultaqaLibrary.exe'
MANIFEST = HERE / 'update.json'
VERSION_RE = re.compile(r"^VERSION\s*=\s*'([^']+)'", re.M)


def updater_default():
    """The URL baked into the app, read from updater.py without importing it."""
    text = (HERE / 'updater.py').read_text(encoding='utf-8')
    match = re.search(r"^DEFAULT_MANIFEST_URL\s*=\s*'([^']*)'", text, re.M)
    return match.group(1) if match else ''


def version():
    match = VERSION_RE.search((HERE / 'main.py').read_text(encoding='utf-8'))
    if not match:
        raise SystemExit('ما لقيت سطر VERSION داخل main.py')
    return match.group(1)


def settings():
    if not CONFIG.is_file():
        raise SystemExit('ماكو ملف publish.json — انسخ publish.sample.json وسمّه publish.json')
    data = json.loads(CONFIG.read_text(encoding='utf-8'))
    repo = str(data.get('repo') or '').strip().strip('/')
    base = str(data.get('base') or '').strip()
    if not repo and not base:
        raise SystemExit('publish.json بلا repo ولا base — حط اسم مستودع GitHub أو عنوان '
                         'استضافة (شوف publish.sample.json)')
    return data, repo, base


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def main():
    if not EXE.is_file():
        raise SystemExit(f'ما لقيت {EXE}\nابنِ البرنامج أول شي بـ ابنِ_البرنامج_على_ويندوز.bat')
    data, repo, base = settings()
    name = version()
    if base:
        base = base if base.endswith('/') else base + '/'
        manifest_url = base + 'update.json'
        exe_url = f'{base}MultaqaLibrary-{name}.exe'
        hosting = f'ارفع الملفين إلى {base}'
    else:
        manifest_url = f'https://github.com/{repo}/releases/latest/download/update.json'
        exe_url = f'https://github.com/{repo}/releases/latest/download/MultaqaLibrary.exe'
        hosting = (f'سوِّ Release جديد بالوسم v{name} بداخل {repo}، '
                   f'وارفع MultaqaLibrary.exe و update.json كمرفقات (assets) بنفس الإصدار.')
    manifest = dict(version=name, url=exe_url, sha256=digest(EXE),
                    size=EXE.stat().st_size, notes=str(data.get('notes') or '').strip(),
                    published=date.today().isoformat())
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('تم تجهيز ملف التحديث')
    print(f'  النسخة: {name}')
    print(f'  البصمة: {manifest["sha256"]}')
    print(f'  الحجم:  {manifest["size"]:,} بايت')
    print()
    print('الخطوات:')
    print(f'  1) {hosting}')
    print(f'  2) تأكد إن رابط التحديث هذا مفتوح بلا تسجيل دخول: {manifest_url}')
    print(f'  3) حطه مرة وحدة بالإعدادات ← التحديثات ← رابط التحديث: {manifest_url}')
    print()
    if updater_default() != manifest_url:
        print('تنبيه: الرابط الافتراضي داخل updater.py غير مطابق. حطه مرة وحدة هناك حتى')
        print('الحاسبات الجديدة ما تحتاج إعداد:')
        print(f'  DEFAULT_MANIFEST_URL = {manifest_url!r}')
        print()
    print('الملفات الجاهزة للرفع:')
    print(f'  {EXE}')
    print(f'  {MANIFEST}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
