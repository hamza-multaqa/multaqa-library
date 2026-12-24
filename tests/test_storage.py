import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import pypdfium2 as _pdfium  # noqa: F401
from PySide6.QtGui import QGuiApplication  # noqa: F401
from pypdf import PdfWriter
import store as storage


def fixture(path, count):
    pdf = PdfWriter()
    for _ in range(count):
        pdf.add_blank_page(width=595, height=842)
    with path.open('wb') as out:
        pdf.write(out)


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.data = self.base / 'data'
        self.input = self.base / 'صفحات.pdf'
        fixture(self.input, 5)

    def test_migration_then_replacement_and_delete(self):
        path = self.data / 'books' / 'abc' / 'book.pdf'
        path.parent.mkdir(parents=True)
        fixture(path, 3)
        legacy = dict(rate=65, books=[dict(id='abc', title='كتاب', grade='الأول الابتدائي', pages=3, file='data\\books\\abc\\book.pdf')])
        (self.data / 'catalog.json').write_text(json.dumps(legacy), encoding='utf-8')
        c = storage.Catalog(self.data)
        rate, theme, books = c.load()
        self.assertEqual((rate, theme, len(books)), (65, 'dark', 1))
        self.assertEqual(c.path(books[0]), path)
        c.store(self.input, books[0]['title'], books[0]['grade'], 5, 'abc')
        c.settings(40, 'light')
        c = storage.Catalog(self.data)
        rate, theme, books = c.load()
        self.assertEqual((rate, theme, books[0]['pages']), (40, 'light', 5))
        self.assertEqual(books[0]['id'], 'abc')
        self.assertFalse(path.exists()); self.assertTrue(c.path(books[0]).is_file())
        c.delete(books[0]); self.assertFalse(c.path(books[0]).exists()); self.assertEqual(c.load()[2], [])

    def test_replacing_a_file_keeps_id_shelf_and_manual_price(self):
        catalog = storage.Catalog(self.data)
        catalog.store(self.input, 'كتاب الإسلامية', 'السادس الأدبي', 5)
        record = catalog.load()[2][0]
        catalog.set_price(record['id'], 5000)
        old_file = catalog.path(record)
        self.assertTrue(old_file.is_file())

        replacement = self.base / 'بديل.pdf'
        fixture(replacement, 9)
        catalog.store(replacement, record['title'], record['grade'], 9, book_id=record['id'])

        rate, theme_name, books = catalog.load()
        self.assertEqual(len(books), 1)
        after = books[0]
        self.assertEqual(after['id'], record['id'])
        self.assertEqual(after['title'], record['title'])
        self.assertEqual(after['grade'], record['grade'])
        self.assertEqual(after['pages'], 9)
        self.assertEqual(catalog.prices()[record['id']], 5000)
        self.assertTrue(catalog.path(after).is_file())
        self.assertEqual(catalog.path(after).stat().st_size, replacement.stat().st_size)
        self.assertFalse(old_file.is_file())

        catalog.set_price(record['id'], None)
        self.assertEqual(catalog.prices(), {})

    def test_backup_restore_preserves_old_state_separately(self):
        c = storage.Catalog(self.data)
        c.store(self.input, 'الكيمياء', 'السادس العلمي', 5)
        c.settings(75, 'auto')
        before = c.load()
        backup = self.base / 'نسخة.zip'
        c.backup(backup)
        c.settings(500, 'light'); c.delete(before[2][0])
        previous = c.restore(backup)
        self.assertEqual(c.load(), before)
        self.assertEqual(c.path(before[2][0]).read_bytes(), self.input.read_bytes())
        self.assertEqual(storage.Catalog(previous).load(), (500, 'light', []))

    def test_bad_backup_does_not_replace_data(self):
        c = storage.Catalog(self.data)
        c.store(self.input, 'العربية', 'السادس الأدبي', 5)
        before = c.load()
        backup = self.base / 'bad.zip'
        with zipfile.ZipFile(backup, 'w') as z:
            z.write(c.db, c.db.name)
            z.writestr('../outside.pdf', 'bad')
        with self.assertRaises(ValueError):
            c.restore(backup)
        self.assertEqual(c.load(), before)
        self.assertFalse((self.base / 'outside.pdf').exists())

    def test_location_copies_catalog_and_books(self):
        c = storage.Catalog(self.data)
        c.store(self.input, 'العلوم', 'السادس الابتدائي', 5)
        before = c.load()
        prefs, new = self.base / 'location.json', self.base / 'كتب جديدة'
        new.mkdir()
        with patch.object(storage, 'PREFS', prefs):
            other = c.move_to(new)
            self.assertEqual(storage.current_folder(), new)
        self.assertEqual(before, other.load())
        self.assertTrue(c.path(before[2][0]).is_file())
        self.assertEqual(other.path(before[2][0]).read_bytes(), self.input.read_bytes())

    def test_missing_pdf_cannot_make_incomplete_backup(self):
        c = storage.Catalog(self.data)
        c.store(self.input, 'الكتاب', 'الأول المتوسط', 5)
        c.path(c.load()[2][0]).unlink()
        backup = self.base / 'backup.zip'
        with self.assertRaises(FileNotFoundError):
            c.backup(backup)
        self.assertFalse(backup.exists())


    def test_book_price_override_survives_backup_and_restore(self):
        self.input.rename(self.base / 'a.pdf')
        c = storage.Catalog(self.data)
        c.store(self.base / 'a.pdf', 'كتاب', 'السادس الأدبي', 5)
        key = c.load()[2][0]['id']
        self.assertEqual(c.prices(), {})
        c.set_price(key, 4000)
        self.assertEqual(c.prices(), {key: 4000})
        self.assertEqual(storage.Catalog(self.data).prices(), {key: 4000})
        archive = self.base / 'backup.zip'
        c.backup(archive)
        c.set_price(key, None)
        self.assertEqual(c.prices(), {})
        old = c.restore(archive)
        self.assertTrue(old.is_dir())
        self.assertEqual(storage.Catalog(self.data).prices(), {key: 4000})

    def test_sales_log_keeps_copies_and_days_apart(self):
        c = storage.Catalog(self.data)
        first = c.add_sale('كتاب أ', 11, 440, mode='وجهين', pages=21, grade='الرابع الأدبي')
        second = c.add_sale('كتاب أ', 33, 1320, mode='وجهين', pages=21, copies=3)
        third = c.add_sale('كتاب ب', 21, 840, mode='وجه واحد', pages=21)
        rows = c.sales()
        self.assertEqual([r['id'] for r in rows], [third, second, first])
        self.assertEqual([r['copies'] for r in rows], [1, 3, 1])
        self.assertEqual(rows[1]['price'], 1320)
        self.assertEqual(rows[1]['sheets'], 33)
        self.assertEqual(storage.Catalog(self.data).sales(), rows)
        # the log is a record: nothing in the store takes a sale out of it
        self.assertFalse(hasattr(storage.Catalog, 'delete_sale'))
        self.assertEqual(len(c.sales()), 3)

    def test_sales_filtered_by_day_and_kept_in_backup(self):
        c = storage.Catalog(self.data)
        c.add_sale('كتاب', 11, 440, mode='وجهين', pages=21)
        day = c.sales()[0]['at'][:10]
        self.assertEqual(len(c.sales(day=day)), 1)
        self.assertEqual(c.sales(day='1999-01-01'), [])
        archive = self.base / 'backup.zip'
        c.backup(archive)
        before = c.sales()
        c.add_sale('كتاب بعد النسخة', 5, 200)
        self.assertEqual(len(c.sales()), 2)
        c.restore(archive)
        self.assertEqual(storage.Catalog(self.data).sales(), before)


if __name__ == '__main__':
    unittest.main()
