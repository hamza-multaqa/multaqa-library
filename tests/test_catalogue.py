# -*- coding: utf-8 -*-
"""The full catalogue: the bundled manifest, its shelves, and the shared-URL cache."""
import csv
import http.server
import sys
import tempfile
from pathlib import Path
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import importer
import theme
from store import Catalog

MANIFEST = theme.ASSETS / 'manifest.csv'


def pages_of(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


class CountingServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), CountingHandler)
        self.payload = b''
        self.hits = 0
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()

    def url(self, name='book.pdf'):
        return f'http://127.0.0.1:{self.server_address[1]}/{name}'


class CountingHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.hits += 1
        data = self.server.payload
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Type', 'application/pdf')
        self.end_headers()
        self.wfile.write(data)


def make_pdf(pages):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=280)
    buffer = Path(tempfile.mkstemp(suffix='.pdf')[1])
    with buffer.open('wb') as handle:
        writer.write(handle)
    data = buffer.read_bytes()
    buffer.unlink()
    return data


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.books = importer.load_manifest(MANIFEST)
        self.rows = pages_of(MANIFEST)

    def test_every_row_loads(self):
        self.assertEqual(len(self.books), 194)
        self.assertEqual(len(self.rows), 194)
        self.assertEqual(sum(book["pages"] for book in self.books), 26_225)
        self.assertTrue(all(book['source_url'].startswith('http') for book in self.books))

    def test_new_columns_are_read(self):
        self.assertEqual(sum(1 for book in self.books if book['track'] == 'متميزين'), 24)
        self.assertEqual({book['variant'] for book in self.books if book['variant']},
                         {'كتاب النشاط', 'كتاب التمرينات'})
        self.assertEqual({book['part'] for book in self.books if book['part']},
                         {'الجزء الأول', 'الجزء الثاني', 'الكتاب كامل + نسخة محلولة', 'الفصل الأول'})
        pages = [book['source_page'] for book in self.books if book['source_page']]
        self.assertEqual(len(pages), 194)
        self.assertTrue(all(page.startswith('http') for page in pages))
        self.assertEqual(sum(1 for book in self.books if book['note']), 3)

    def test_every_cover_resolves(self):
        covers = theme.ASSETS / 'covers'
        for book in self.books:
            self.assertTrue(book['cover'].startswith('covers/'), book['title'])
            self.assertTrue((covers / Path(book['cover']).name).is_file(), book['cover'])
        self.assertEqual(len(list(covers.glob('*.jpg'))), 193)

    def test_sheets_match_the_app_rule(self):
        for book, row in zip(self.books, self.rows):
            self.assertEqual((book['pages'] + 1) // 2, int(row['sheets_duplex']))
            self.assertEqual(book['pages'], int(row['sheets_single']))

    def test_every_book_has_one_shelf(self):
        shelves = importer.sections(self.books)
        self.assertEqual(len(shelves), 21)
        self.assertEqual(sum(entry['count'] for entry in shelves), 194)
        labels = [entry['label'] for entry in shelves]
        for label in labels:
            if label.endswith('متميزين'):
                grade = label.split(importer.TRACK_SEP)[0]
                self.assertEqual(labels.index(label), labels.index(grade) + 1)
        for book in self.books:
            self.assertIn(importer.section_label(book), labels)


class SharedUrlTest(unittest.TestCase):
    """العلمي and الأدبي share one PDF; it must land once and be copied locally."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.catalog = Catalog(self.root / 'data')
        self.server = CountingServer().start()
        self.data = make_pdf(4)
        self.server.payload = self.data
        self.manifest = self.root / 'manifest.csv'
        with self.manifest.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, importer.COLUMNS)
            writer.writeheader()
            for name, grade in (('english-scientific', 'السادس العلمي'), ('english-literary', 'السادس الأدبي')):
                writer.writerow(dict(
                    stage='الإعدادية', grade=grade, subject='اللغة الإنكليزية', title='كتاب الإنكليزية',
                    filename=f'{name}.pdf', pages=4, bytes=len(self.data),
                    size_mb=round(len(self.data) / 1048576, 1), part='', variant='', track='',
                    sheets_single=4, sheets_duplex=2, edition='2027-2026',
                    source_url=self.server.url('english.pdf'),
                    source_page='https://up.mlazemna.com/bkfis/', note='', cover=''))

    def tearDown(self):
        self.server.stop()
        self.temp.cleanup()

    def test_second_book_copies_the_first(self):
        runner = importer.Importer(self.catalog, self.manifest)
        self.assertEqual(len(runner.books), 2)
        for book in runner.books:
            runner.fetch(book, lambda got, total: None)
        self.assertEqual(self.server.hits, 1, 'the shared URL was downloaded twice')
        rate, theme_name, records = self.catalog.load()
        self.assertEqual(len(records), 2)
        for record in records:
            path = self.catalog.path(record)
            self.assertTrue(path.is_file())
            self.assertEqual(path.stat().st_size, len(self.data))
        self.assertTrue(all(runner.status(book) == 'done' for book in runner.books))

    def test_unshared_url_still_downloads(self):
        runner = importer.Importer(self.catalog, self.manifest)
        book = dict(runner.books[0])
        book['source_url'] = self.server.url('other.pdf')
        book['key'] = 'mlz-other'
        runner.fetch(book, lambda got, total: None)
        self.assertEqual(self.server.hits, 1)


if __name__ == '__main__':
    unittest.main()
