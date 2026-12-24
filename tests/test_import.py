import csv
import http.server
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PdfWriter
import importer
from store import Catalog

COLUMNS = ('stage', 'grade', 'subject', 'title', 'filename', 'pages', 'bytes', 'size_mb', 'part',
           'variant', 'track', 'sheets_single', 'sheets_duplex', 'edition', 'source_url',
           'source_page', 'note', 'cover')


def make_pdf(pages, width=200, height=280, blob=0):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=width, height=height)
    if blob:
        writer.add_attachment('data.bin', b'\0' * blob)
    buffer = Path(tempfile.mkstemp(suffix='.pdf')[1])
    with buffer.open('wb') as handle:
        writer.write(handle)
    data = buffer.read_bytes()
    buffer.unlink()
    return data


class RangeServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), RangeHandler)
        self.files = {}
        self.ignore_ranges = False
        self.slow = False
        self.delay = 0
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    def url(self, name):
        return f'http://127.0.0.1:{self.server_address[1]}/{name}'

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


class RangeHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.server.files.get(self.path.lstrip('/'))
        if data is None:
            self.send_error(404)
            return
        start = 0
        header = self.headers.get('Range')
        if header and header.startswith('bytes=') and not self.server.ignore_ranges:
            start = int(header[6:].split('-')[0])
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{len(data) - 1}/{len(data)}')
        else:
            self.send_response(200)
        body = data[start:]
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Accept-Ranges', 'none' if self.server.ignore_ranges else 'bytes')
        self.end_headers()
        if self.server.slow:
            import time
            for i in range(0, len(body), 4096):
                self.wfile.write(body[i:i + 4096])
                self.wfile.flush()
                if getattr(self.server, 'delay', 0):
                    time.sleep(self.server.delay)
        else:
            self.wfile.write(body)


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.server = RangeServer().start()
        self.catalog = Catalog(self.root / 'data')
        self.books = [
            dict(name='islamic', title='كتاب الإسلامية', grade='السادس الأدبي', pages=5),
            dict(name='history', title='كتاب التاريخ', grade='السادس الأدبي', pages=3),
        ]
        for book in self.books:
            book['data'] = make_pdf(book['pages'])
            self.server.files[book['name'] + '.pdf'] = book['data']
        self.manifest = self.root / 'manifest.csv'

    def tearDown(self):
        self.server.stop()
        self.temp.cleanup()

    def write_manifest(self, **overrides):
        with self.manifest.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, COLUMNS)
            writer.writeheader()
            for book in self.books:
                row = dict(stage='الإعدادية', grade=book['grade'], subject='مادة', title=book['title'],
                           filename=book['name'] + '.pdf', pages=book['pages'], bytes=len(book['data']),
                           size_mb=round(len(book['data']) / 1048576, 1), part='', sheets_single=book['pages'],
                           sheets_duplex=(book['pages'] + 1) // 2, edition='2027-2026',
                           source_url=self.server.url(book['name'] + '.pdf'), cover='')
                row.update(overrides)
                writer.writerow(row)

    def importer(self):
        return importer.Importer(self.catalog, self.manifest)

    def test_manifest_is_data(self):
        self.write_manifest()
        books = importer.load_manifest(self.manifest)
        self.assertEqual([b['title'] for b in books], ['كتاب الإسلامية', 'كتاب التاريخ'])
        self.assertEqual(books[0]['pages'], 5)
        self.assertTrue(books[0]['key'].startswith('mlz-'))
        self.assertNotEqual(books[0]['key'], books[1]['key'])

    def test_download_adds_books_and_never_twice(self):
        self.write_manifest()
        runner = self.importer()
        for book in runner.books:
            runner.fetch(book, lambda got, total: None)
        rate, theme, records = self.catalog.load()
        self.assertEqual(len(records), 2)
        for record, book in zip(sorted(records, key=lambda r: r['title']), sorted(runner.books, key=lambda b: b['title'])):
            path = self.catalog.path(record)
            self.assertTrue(path.is_file())
            self.assertEqual(path.stat().st_size, book['bytes'])
            self.assertEqual(record['pages'], book['pages'])
        self.assertEqual({b['key'] for b in runner.books}, {r['id'] for r in records})
        self.assertTrue(all(runner.status(book) == 'done' for book in runner.books))
        # a second pass has nothing left to fetch
        self.assertEqual([b for b in runner.books if runner.status(b) != 'done'], [])

    def test_resume_after_interruption(self):
        self.write_manifest()
        self.server.slow = True
        runner = self.importer()
        book = runner.books[0]
        runner.cancel.set()
        with self.assertRaises(importer.Cancelled):
            runner.fetch(book, lambda got, total: None)
        part = runner.staging / f"{book['key']}.part"
        self.assertTrue(part.is_file())
        first = part.stat().st_size
        self.assertLess(first, book['bytes'])
        runner.cancel.clear()
        self.server.slow = False
        runner.fetch(book, lambda got, total: None)
        self.assertFalse(part.exists())
        records = self.catalog.load()[2]
        self.assertEqual(len(records), 1)
        self.assertEqual(self.catalog.path(records[0]).stat().st_size, book['bytes'])

    def test_resume_when_server_ignores_range(self):
        self.write_manifest()
        runner = self.importer()
        book = runner.books[0]
        runner.staging.mkdir(parents=True, exist_ok=True)
        (runner.staging / f"{book['key']}.part").write_bytes(self.books[0]['data'][:2000])
        self.server.ignore_ranges = True
        runner.fetch(book, lambda got, total: None)
        self.assertEqual(self.catalog.path(self.catalog.load()[2][0]).stat().st_size, book['bytes'])

    def test_wrong_size_fails_and_retries(self):
        self.write_manifest()
        runner = self.importer()
        book = runner.books[0]
        self.server.files['islamic.pdf'] = self.books[0]['data'][:len(self.books[0]['data']) // 2]
        with self.assertRaises(importer.ImportError_):
            runner.fetch(book, lambda got, total: None)
        runner.fail(book, 'ناقص')
        self.assertEqual(runner.status(book), 'failed')
        self.assertEqual(self.catalog.load()[2], [])
        self.server.files['islamic.pdf'] = self.books[0]['data']
        runner.fetch(book, lambda got, total: None)
        self.assertEqual(runner.status(book), 'done')
        self.assertEqual(len(self.catalog.load()[2]), 1)

    def test_page_count_mismatch_is_rejected(self):
        self.write_manifest(pages='9')
        runner = self.importer()
        book = runner.books[0]
        with self.assertRaises(importer.ImportError_):
            runner.fetch(book, lambda got, total: None)
        self.assertEqual(self.catalog.load()[2], [])
        self.assertFalse((runner.staging / f"{book['key']}.part").exists())

    def test_missing_source_is_reported(self):
        self.write_manifest()
        runner = self.importer()
        book = runner.books[0]
        self.server.files.pop('islamic.pdf')
        with self.assertRaises(importer.ImportError_):
            runner.fetch(book, lambda got, total: None)


if __name__ == '__main__':
    unittest.main()
