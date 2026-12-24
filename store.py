"""Local catalog and portable backups. Assets are not stored in the catalog."""
import calendar
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import sys
import tempfile
import uuid
import zipfile
from contextlib import closing
from datetime import date, datetime, timedelta

BASE = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
APP_HOME = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'MultaqaLibrary'
PREFS = APP_HOME / 'location.json'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS books (id TEXT PRIMARY KEY, title TEXT NOT NULL, grade TEXT NOT NULL,
  pages INTEGER NOT NULL CHECK(pages > 0), file TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prices (key TEXT PRIMARY KEY, price INTEGER NOT NULL CHECK(price > 0));
CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
  book_id TEXT, title TEXT NOT NULL, grade TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT '',
  pages INTEGER NOT NULL DEFAULT 0, sheets INTEGER NOT NULL CHECK(sheets > 0),
  price INTEGER NOT NULL CHECK(price > 0), copies INTEGER NOT NULL DEFAULT 1);
'''
# A backup may come from a release that had fewer tables; every listed set is accepted.
ALLOWED_SCHEMAS = (
    {('books', 'table'), ('settings', 'table')},
    {('books', 'table'), ('settings', 'table'), ('prices', 'table')},
    {('books', 'table'), ('settings', 'table'), ('prices', 'table'), ('sales', 'table')},
)
VALID_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\Z')
THEMES = ('dark', 'light', 'auto')
# main.DUPLEX. The store cannot import main, and the sheet arithmetic below is what
# every sales figure in the app is built on, so the word lives here too.
DUPLEX = 'وجهين'
PERIODS = ('today', 'week', 'month', 'custom')
# The week a shop reads starts السبت and ends الجمعة.
WEEK_START = 5


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False)
            f.close()
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)


# ---- sales arithmetic ----------------------------------------------------
def sheets_of(sale):
    """The paper a logged order used, worked out from the book's pages and the
    order's mode. Rows written before that rule was fixed carry a sheet count that
    can be wrong, so the stored field is only a fallback for old rows with no pages."""
    copies = max(1, int(sale.get('copies') or 1))
    pages = int(sale.get('pages') or 0)
    if pages > 0:
        # an old row can have no mode recorded: it was printed the shop's way, duplex
        mode = sale.get('mode') or DUPLEX
        per_copy = math.ceil(pages / 2) if mode == DUPLEX else pages
        return per_copy * copies
    return int(sale.get('sheets') or 0)


def day_of(stamp):
    """The day a sale belongs to, from its stored stamp (YYYY-MM-DDTHH:MM:SS)."""
    return date.fromisoformat(str(stamp)[:10])


def period_days(period, today, first=None, last=None):
    """The first and last day a report covers, both included.

    today is the day the report is being read on, so the day's counter and the
    week/month reports move on their own at midnight. A chosen range is accepted
    in either order.
    """
    if period not in PERIODS:
        raise ValueError('Unknown report period')
    if not isinstance(today, date):
        today = day_of(today)
    if period == 'today':
        return today, today
    if period == 'week':
        start = today - timedelta(days=(today.weekday() - WEEK_START) % 7)
        return start, start + timedelta(days=6)
    if period == 'month':
        start = today.replace(day=1)
        span = calendar.monthrange(today.year, today.month)[1]
        return start, start + timedelta(days=span - 1)
    if first is None or last is None:
        raise ValueError('A chosen range needs both days')
    first = day_of(first)
    last = day_of(last)
    return (first, last) if first <= last else (last, first)


def report(rows):
    """Totals and the per-book lines for the sales rows of one period.

    One line per book: how many times it was sold, how many copies left the shop,
    the paper it used and the money it brought. The biggest earner comes first.
    """
    lines = {}
    for row in rows:
        key = (str(row.get('title') or ''), str(row.get('grade') or ''))
        line = lines.setdefault(key, dict(title=key[0], grade=key[1], jobs=0, copies=0,
                                          sheets=0, total=0))
        line['jobs'] += 1
        line['copies'] += max(1, int(row.get('copies') or 1))
        line['sheets'] += sheets_of(row)
        line['total'] += int(row.get('price') or 0)
    return dict(jobs=len(rows),
                copies=sum(max(1, int(row.get('copies') or 1)) for row in rows),
                sheets=sum(sheets_of(row) for row in rows),
                total=sum(int(row.get('price') or 0) for row in rows),
                lines=sorted(lines.values(), key=lambda line: (-line['total'], line['title'])))


def report_days(rows):
    """The same rows day by day, newest day first, so a month can be read a day at a time."""
    days = {}
    for row in rows:
        day = day_of(row['at'])
        line = days.setdefault(day, dict(day=day, jobs=0, sheets=0, total=0))
        line['jobs'] += 1
        line['sheets'] += sheets_of(row)
        line['total'] += int(row.get('price') or 0)
    return [days[day] for day in sorted(days, reverse=True)]


def current_folder():
    if PREFS.is_file():
        return Path(json.loads(PREFS.read_text(encoding='utf-8'))['data']).resolve()
    portable = BASE / 'data'
    # The previous release stored its folders beside the source or EXE.
    # Honor an existing portable catalog; otherwise default to a writable user folder.
    if (portable / 'catalog.json').exists() or (portable / 'catalog.sqlite3').exists():
        return portable
    return APP_HOME / 'data'


def clean_record(b, legacy=False):
    book_id = str(b['id'])
    if not VALID_ID.fullmatch(book_id):
        raise ValueError('Invalid book identifier')
    path = PurePosixPath(str(b['file']).replace('\\', '/'))
    if legacy and path.parts and path.parts[0] == 'data':
        path = PurePosixPath(*path.parts[1:])
    parts = path.parts
    if len(parts) != 3 or parts[:2] != ('books', book_id) or not re.fullmatch(r'(?:book|[0-9a-f]{32})\.pdf', parts[2]):
        raise ValueError('Invalid PDF location')
    title, grade, pages = str(b['title']).strip(), str(b['grade']).strip(), int(b['pages'])
    if not title or not grade or pages < 1:
        raise ValueError('Incomplete book data')
    return dict(id=book_id, title=title, grade=grade, pages=pages, file=path.as_posix())


class Catalog:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = self.folder / 'catalog.sqlite3'
        self.legacy = self.folder / 'catalog.json'
        (self.folder / 'books').mkdir(exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript(SCHEMA)
            columns = {row[1] for row in db.execute('PRAGMA table_info(sales)')}
            if 'copies' not in columns:
                db.execute('ALTER TABLE sales ADD COLUMN copies INTEGER NOT NULL DEFAULT 1')
            if db.execute("SELECT 1 FROM settings WHERE key='version'").fetchone() is None:
                rate, records = 40, []
                if self.legacy.is_file():
                    old = json.loads(self.legacy.read_text(encoding='utf-8-sig'))
                    rate = int(old.get('rate', 40))
                    records = [clean_record(b, legacy=True) for b in old.get('books', [])]
                if not 1 <= rate <= 2_147_483_647:
                    raise ValueError('Invalid sheet price')
                db.executemany('INSERT INTO books VALUES (:id,:title,:grade,:pages,:file)', records)
                db.executemany('INSERT INTO settings VALUES (?,?)', [('rate', str(rate)), ('theme', 'dark'), ('version', '1')])

    def connect(self):
        conn = sqlite3.connect(self.db)
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.row_factory = sqlite3.Row
        return conn

    def load(self):
        with closing(self.connect()) as db:
            settings = dict(db.execute('SELECT key,value FROM settings').fetchall())
            if settings.get('version') != '1' or settings.get('theme') not in THEMES:
                raise ValueError('Unsupported catalog settings')
            rate = int(settings['rate'])
            if not 1 <= rate <= 2_147_483_647:
                raise ValueError('Invalid sheet price')
            books = [clean_record(b) for b in db.execute('SELECT * FROM books ORDER BY title COLLATE NOCASE,id')]
            return rate, settings['theme'], books

    def settings(self, rate, theme):
        if not 1 <= rate <= 2_147_483_647 or theme not in THEMES:
            raise ValueError('Invalid settings')
        with closing(self.connect()) as db, db:
            db.executemany('UPDATE settings SET value=? WHERE key=?', [(str(rate), 'rate'), (theme, 'theme')])

    # ---- settings that are not the rate/theme pair --------------------
    def get_setting(self, key, default=''):
        """One stored setting, or `default` when this catalog never had that key."""
        with closing(self.connect()) as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (str(key),)).fetchone()
        return row['value'] if row is not None else default

    def set_setting(self, key, value):
        """Store one setting without touching the rate and the theme beside it."""
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (str(key), str(value)))

    def prices(self):
        with closing(self.connect()) as db:
            return {row['key']: int(row['price']) for row in db.execute('SELECT key, price FROM prices')}

    def set_price(self, key, price):
        """Store a hand-set price for one book, or clear it when price is None."""
        if price is not None:
            price = int(price)
            if price < 1:
                raise ValueError('Invalid price')
        with closing(self.connect()) as db, db:
            if price is None:
                db.execute('DELETE FROM prices WHERE key=?', (str(key),))
            else:
                db.execute('INSERT OR REPLACE INTO prices VALUES (?,?)', (str(key), price))

    # ---- sales -------------------------------------------------------
    def add_sale(self, title, sheets, price, mode='', pages=0, book_id=None, grade='', copies=1):
        """Record one sale: a printed order with its sheets, copies and total."""
        sheets, price, copies = int(sheets), int(price), max(1, int(copies))
        if sheets < 1 or price < 1:
            raise ValueError('Invalid sale')
        at = datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                'INSERT INTO sales (at, book_id, title, grade, mode, pages, sheets, price, copies)'
                ' VALUES (?,?,?,?,?,?,?,?,?)',
                (at, book_id, str(title), str(grade), str(mode), int(pages), sheets, price, copies))
            return cursor.lastrowid

    def sales(self, day=None):
        """Sales newest first; `day` as YYYY-MM-DD limits it to that day."""
        query = 'SELECT * FROM sales'
        params = ()
        if day:
            query += ' WHERE at LIKE ?'
            params = (f'{day}%',)
        query += ' ORDER BY id DESC'
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(query, params)]

    def sales_between(self, first, last=None):
        """Sales inside a closed range of days, both included, newest first.

        A sale belongs to the day it was printed on: one made at 23:59 sits in that
        day, and the first one after midnight opens the next day at zero.
        """
        first = day_of(first)
        last = day_of(last or first)
        if last < first:
            first, last = last, first
        # the upper bound is the start of the day after the last one, so every second
        # of that day is inside the range whatever its stored precision
        until = (last + timedelta(days=1)).isoformat()
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM sales WHERE at >= ? AND at < ? ORDER BY id DESC',
                (first.isoformat(), until))]

    def path(self, book):
        candidate = (self.folder / clean_record(book)['file']).resolve()
        if not candidate.is_relative_to(self.folder):
            raise ValueError('PDF is outside the data folder')
        return candidate

    def store(self, source, title, grade, pages, book_id=None):
        key = book_id or str(uuid.uuid4())
        relative = f'books/{key}/{uuid.uuid4().hex}.pdf'
        record = clean_record(dict(id=key, title=title, grade=grade, pages=pages, file=relative))
        dest = self.path(record)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(source, dest)
            with closing(self.connect()) as db, db:
                previous = db.execute('SELECT * FROM books WHERE id=?', (key,)).fetchone()
                db.execute('INSERT OR REPLACE INTO books VALUES (:id,:title,:grade,:pages,:file)', record)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        if previous:
            self._discard(previous)

    def adopt(self, source, key, title, grade, pages):
        """Move a downloaded PDF into the library under a stable id."""
        source = Path(source)
        relative = f'books/{key}/{uuid.uuid4().hex}.pdf'
        record = clean_record(dict(id=key, title=title, grade=grade, pages=pages, file=relative))
        dest = self.path(record)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            previous = db.execute('SELECT * FROM books WHERE id=?', (key,)).fetchone()
        try:
            os.replace(source, dest)
        except OSError:
            shutil.copy2(source, dest)
            source.unlink(missing_ok=True)
        try:
            with closing(self.connect()) as db, db:
                db.execute('INSERT OR REPLACE INTO books VALUES (:id,:title,:grade,:pages,:file)', record)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        if previous:
            self._discard(previous)
        return record

    def replace(self, book_id, source, pages, title=None):
        """Put a new PDF in an existing book's place, keeping the old file for undo."""
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM books WHERE id=?', (str(book_id),)).fetchone()
        if row is None:
            raise ValueError('Unknown book')
        current = clean_record(dict(row))
        record = clean_record(dict(current, pages=int(pages),
                                   title=(title or current['title']).strip() or current['title']))
        target = self.path(record)
        target.parent.mkdir(parents=True, exist_ok=True)
        backup = target.with_name(f"previous-{datetime.now():%Y%m%d-%H%M%S}.pdf")
        had_file = target.is_file()
        if had_file:
            os.replace(target, backup)
        try:
            shutil.copy2(source, target)
        except Exception:
            if had_file:
                os.replace(backup, target)
            raise
        try:
            with closing(self.connect()) as db, db:
                db.execute('UPDATE books SET title=?, pages=?, file=? WHERE id=?',
                           (record['title'], record['pages'], record['file'], record['id']))
        except Exception:
            target.unlink(missing_ok=True)
            if had_file:
                os.replace(backup, target)
            raise
        return dict(record, backup=str(backup) if had_file else '')

    def restore_replaced(self, book_id, backup, pages, title):
        """Undo a replacement: the previous file and page count go back."""
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM books WHERE id=?', (str(book_id),)).fetchone()
        if row is None:
            raise ValueError('Unknown book')
        current = clean_record(dict(row))
        backup = Path(backup)
        if not backup.is_file():
            raise ValueError('النسخة السابقة غير موجودة')
        target = self.path(current)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(backup, target)
        record = clean_record(dict(current, pages=int(pages), title=title or current['title']))
        with closing(self.connect()) as db, db:
            db.execute('UPDATE books SET title=?, pages=?, file=? WHERE id=?',
                       (record['title'], record['pages'], record['file'], record['id']))
        return record

    def _discard(self, record):
        try:
            file = self.path(record)
            file.unlink(missing_ok=True)
            try:
                file.parent.rmdir()
            except OSError:
                pass
        except (OSError, ValueError):
            # A viewer may still hold the replaced version; leave the old file untouched.
            pass

    def delete(self, record):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM books WHERE id=?', (record['id'],))
        self._discard(record)

    def _snapshot(self, dest):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / 'books').mkdir(exist_ok=True)
        with closing(self.connect()) as source, closing(sqlite3.connect(dest / self.db.name)) as copy:
            source.backup(copy)
        snapshot = Catalog(dest)
        for record in snapshot.load()[2]:
            out = snapshot.path(record)
            out.parent.mkdir(exist_ok=True)
            shutil.copy2(self.path(record), out)
        return snapshot

    def backup(self, target):
        target = Path(target).resolve()
        if target.suffix.lower() != '.zip' or target.is_relative_to(self.folder):
            raise ValueError('Choose a ZIP file outside the data folder')
        with tempfile.TemporaryDirectory(prefix='.multaqa-backup-', dir=target.parent) as staging:
            base = Path(staging)
            snapshot = self._snapshot(base / 'data')
            archive = base / 'backup.zip'
            with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
                z.write(snapshot.db, snapshot.db.name)
                for book in snapshot.load()[2]:
                    z.write(snapshot.path(book), book['file'])
            os.replace(archive, target)

    def restore(self, archive):
        parent = self.folder.parent
        with tempfile.TemporaryDirectory(prefix='.multaqa-restore-', dir=parent) as stage:
            staged = Path(stage) / 'data'
            staged.mkdir()
            with zipfile.ZipFile(archive) as z:
                names = z.namelist()
                if len(set(names)) != len(names) or self.db.name not in names:
                    raise ValueError('Not a Multaqa backup')
                def extract_entry(name):
                    dest = staged / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(name) as entry, dest.open('xb') as out:
                        shutil.copyfileobj(entry, out)
                extract_entry(self.db.name)
                with closing(sqlite3.connect(staged / self.db.name)) as db:
                    db.execute('PRAGMA trusted_schema=OFF')
                    objects = set(db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
                    if objects not in ALLOWED_SCHEMAS:
                        raise ValueError('Unsupported backup schema')
                    if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
                        raise ValueError('Damaged catalog')
                    if db.execute("SELECT value FROM settings WHERE key='version'").fetchone() != ('1',):
                        raise ValueError('Not a supported Multaqa backup')
                candidate = Catalog(staged)
                paths = {b['file'] for b in candidate.load()[2]}
                if set(names) != paths | {self.db.name}:
                    raise ValueError('Backup file list does not match the catalog')
                for name in paths:
                    extract_entry(name)
            old = parent / f'{self.folder.name}-قبل-الاستعادة-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}'
            self.folder.rename(old)
            try:
                staged.rename(self.folder)
            except OSError:
                old.rename(self.folder)
                raise
            return old

    def move_to(self, target):
        target = Path(target).resolve()
        if target == self.folder or target.is_relative_to(self.folder) or self.folder.is_relative_to(target):
            raise ValueError('Choose a new folder outside the current one')
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError('Choose an empty destination')
        with tempfile.TemporaryDirectory(prefix='.multaqa-copy-', dir=target.parent) as stage:
            snapshot = self._snapshot(Path(stage) / 'data')
            if target.exists():
                target.rmdir()
            snapshot.folder.rename(target)
            atomic_json(PREFS, {'data': str(target)})
        return Catalog(target)
