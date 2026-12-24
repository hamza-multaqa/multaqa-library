# -*- coding: utf-8 -*-
"""Book import: the bundled manifest and the downloader that fills the library.

The manifest is plain data (one row per book, with the PDF's source URL, size
and page count). Downloads go into the app's own data folder, resume from a
partial file, and are only added to the catalogue after the size and page
count match the manifest.
"""
import csv
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request


COLUMNS = ('stage', 'grade', 'subject', 'title', 'filename', 'pages', 'bytes', 'size_mb', 'part',
           'variant', 'track', 'sheets_single', 'sheets_duplex', 'edition', 'source_url',
           'source_page', 'note', 'cover')
STAGES = ('الابتدائية', 'المتوسطة', 'الإعدادية')
TRACK_SEP = ' — '
USER_AGENT = 'MultaqaLibrary/0.3 (+offline shop library)'
CHUNK = 65536
TIMEOUT = 30


class Cancelled(Exception):
    pass


class ImportError_(Exception):
    """A download that cannot be used: wrong size, wrong page count, bad file."""


def book_key(filename):
    return 'mlz-' + hashlib.sha1(filename.encode('utf-8')).hexdigest()[:12]


def section_label(book):
    """The shelf a book sits on: its grade, plus the track when the row is a متميزين book."""
    track = (book.get('track') or '').strip()
    grade = (book.get('grade') or '').strip()
    return f'{grade}{TRACK_SEP}{track}' if track else grade


def sections(books):
    """Every shelf in catalogue order: stage, then grade as the manifest lists it, متميزين last."""
    grade_order = {}
    for book in books:
        grade_order.setdefault(book['grade'], len(grade_order))
    rows = {}
    for book in books:
        label = section_label(book)
        entry = rows.get(label)
        if entry is None:
            entry = rows[label] = dict(label=label, grade=book['grade'], track=book.get('track', ''),
                                       stage=book.get('stage', ''), count=0, pages=0)
        entry['count'] += 1
        entry['pages'] += book['pages']

    def order(entry):
        stage = STAGES.index(entry['stage']) if entry['stage'] in STAGES else len(STAGES)
        return stage, grade_order.get(entry['grade'], len(grade_order)), 1 if entry['track'] else 0

    return sorted(rows.values(), key=order)


def load_manifest(path):
    """Read the bundled catalogue. Missing or damaged rows are skipped, not fatal."""
    path = Path(path)
    if not path.is_file():
        return []
    books = []
    with path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            if not row or not (row.get('source_url') or '').strip() or not (row.get('filename') or '').strip():
                continue
            try:
                pages = int(str(row.get('pages', '')).strip())
                size = int(str(row.get('bytes', '')).strip())
            except ValueError:
                continue
            if pages < 1 or size < 1:
                continue
            books.append(dict(
                key=book_key(row['filename'].strip()),
                stage=(row.get('stage') or '').strip(),
                grade=(row.get('grade') or '').strip(),
                subject=(row.get('subject') or '').strip(),
                title=(row.get('title') or Path(row['filename']).stem).strip(),
                filename=row['filename'].strip(),
                pages=pages, bytes=size,
                part=(row.get('part') or '').strip(),
                variant=(row.get('variant') or '').strip(),
                track=(row.get('track') or '').strip(),
                edition=(row.get('edition') or '').strip(),
                source_url=row['source_url'].strip(),
                source_page=(row.get('source_page') or '').strip(),
                note=(row.get('note') or '').strip(),
                cover=(row.get('cover') or '').strip(),
            ))
    return books


class Importer:
    """Download state for the bundled catalogue, kept in the data folder."""

    def __init__(self, catalog, manifest_path):
        self.catalog = catalog
        self.books = load_manifest(manifest_path)
        self.folder = Path(catalog.folder)
        self.state_file = self.folder / 'import.json'
        self.staging = self.folder / 'downloads'
        self.state = self._read_state()
        self.lock = threading.Lock()
        self.progress = {}
        self.cancel = threading.Event()
        self.running = False

    # ---- state -------------------------------------------------------
    def _read_state(self):
        try:
            data = json.loads(self.state_file.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_state(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        pending = self.state_file.with_suffix('.tmp')
        pending.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(pending, self.state_file)

    def present(self):
        return {book['id'] for book in self.catalog.load()[2]}

    def status(self, book, present=None):
        present = self.present() if present is None else present
        if book['key'] in present:
            return 'done'
        with self.lock:
            entry = self.state.get(book['key']) or {}
        if self.progress.get(book['key']):
            return 'running'
        if entry.get('status') == 'failed':
            return 'failed'
        return 'pending'

    def partial_bytes(self, book):
        part = self.staging / f"{book['key']}.part"
        try:
            return part.stat().st_size
        except OSError:
            return 0

    def error_for(self, book):
        with self.lock:
            return (self.state.get(book['key']) or {}).get('error', '')

    # ---- download ----------------------------------------------------
    def url_index(self):
        """URL -> the key of a book already downloaded from it, so a shared file lands once."""
        with self.lock:
            entries = dict(self.state)
        index = {}
        for key, entry in entries.items():
            if entry.get('status') == 'done' and entry.get('url'):
                index.setdefault(entry['url'], key)
        return index

    def shared_copy(self, book):
        """The local PDF of a book with the same source URL, or None when there is none."""
        key = self.url_index().get(book['source_url'])
        if not key or key == book['key']:
            return None
        for record in self.catalog.load()[2]:
            if record['id'] != key:
                continue
            path = self.catalog.path(record)
            return path if path.is_file() else None
        return None

    def fetch(self, book, on_progress):
        """Download one book, resuming a partial file, then add it to the catalogue.

        Books that share a source URL (العلمي and الأدبي use the same PDF for the shared
        subjects) are copied from the copy already on disk instead of downloaded again.
        """
        self.staging.mkdir(parents=True, exist_ok=True)
        part = self.staging / f"{book['key']}.part"
        shared = self.shared_copy(book)
        if shared is not None:
            part.unlink(missing_ok=True)
            try:
                os.link(shared, part)
            except OSError:
                import shutil
                shutil.copy2(shared, part)
            return self._finish(book, part)
        have = part.stat().st_size if part.exists() else 0
        if have > book['bytes']:
            part.unlink(missing_ok=True)
            have = 0
        if have == book['bytes']:
            return self._finish(book, part)
        request = urllib.request.Request(book['source_url'], headers={'User-Agent': USER_AGENT})
        if have:
            request.add_header('Range', f'bytes={have}-')
        try:
            response = urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as error:
            if error.code == 416 and have:
                part.unlink(missing_ok=True)
                raise ImportError_('الملف الجزئي غير صالح، أعد المحاولة من البداية.')
            raise ImportError_(f'الخادم رفض الطلب ({error.code}).')
        except (urllib.error.URLError, OSError) as error:
            raise ImportError_(f'تعذّر الاتصال بالخادم: {error}')
        with response:
            code = response.getcode()
            if have and code != 206:
                have = 0
                part.unlink(missing_ok=True)
            mode = 'ab' if have else 'wb'
            on_progress(have, book['bytes'])
            with part.open(mode) as out:
                while True:
                    if self.cancel.is_set():
                        raise Cancelled()
                    block = response.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    have += len(block)
                    on_progress(have, book['bytes'])
                out.flush()
                os.fsync(out.fileno())
        if have != book['bytes']:
            raise ImportError_(f'الحجم ناقص: وصل {have:,} من {book["bytes"]:,} بايت.')
        return self._finish(book, part)

    def _finish(self, book, part):
        if part.stat().st_size != book['bytes']:
            part.unlink(missing_ok=True)
            raise ImportError_('حجم الملف لا يطابق القائمة.')
        pages = pdf_pages(part)
        if pages != book['pages']:
            part.unlink(missing_ok=True)
            raise ImportError_(f'عدد الصفحات {pages or 0:,} لا يطابق القائمة ({book["pages"]:,}).')
        self.catalog.adopt(part, book['key'], book['title'], book['grade'], book['pages'])
        with self.lock:
            self.state[book['key']] = {'status': 'done', 'at': time.strftime('%Y-%m-%dT%H:%M:%S'),
                                       'url': book['source_url']}
            self._write_state()
        return True

    def fail(self, book, message):
        with self.lock:
            self.state[book['key']] = {'status': 'failed', 'error': message,
                                       'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
            self._write_state()


def pdf_pages(path):
    """Page count with pypdfium2 (Apache-2.0 / BSD-3-Clause), the same renderer the app uses."""
    try:
        import pypdfium2 as pdfium
        return len(pdfium.PdfDocument(str(path)))
    except Exception:
        return None
