# -*- coding: utf-8 -*-
"""Printing part of a book: the pages asked for, priced on those pages."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PdfReader, PdfWriter
from PySide6.QtCore import Qt
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import main as app_main
import store
import theme


class _Catalog:
    """Stands in for the catalogue: the book we look at lives in a temp file."""

    def __init__(self, catalog, path):
        self.catalog = catalog
        self._path = path

    def __getattr__(self, name):
        return getattr(self.catalog, name)

    def path(self, book):
        return self._path


class FakeApp:
    """Only what the viewer and the sale row touch."""

    price_for = app_main.App.price_for
    sheets_for = app_main.App.sheets_for
    record_sale = app_main.App.record_sale

    def __init__(self, catalog, path, mode=app_main.DUPLEX, rate=40):
        self.catalog = _Catalog(catalog, path)
        self.prices = {}
        self.rate = rate
        self.mode = mode
        self.colors = theme.DARK
        self.print_cache = {}
        self.routed = []
        self.route = self.routed.append


class ParseTest(unittest.TestCase):
    def test_empty_is_the_whole_book(self):
        self.assertEqual(len(app_main.parse_pages('', 24)), 24)
        self.assertEqual(len(app_main.parse_pages('   ', 24)), 24)

    def test_single_range_and_list(self):
        self.assertEqual(app_main.parse_pages('3', 24), [2])
        self.assertEqual(app_main.parse_pages('5-12', 24), list(range(4, 12)))
        self.assertEqual(app_main.parse_pages('5–12', 24), list(range(4, 12)))
        self.assertEqual(app_main.parse_pages('3، 7-9', 24), [2, 6, 7, 8])
        self.assertEqual(app_main.parse_pages('7, 3', 24), [2, 6])

    def test_arabic_digits_read_the_same(self):
        self.assertEqual(app_main.parse_pages('٥-١٢', 24), list(range(4, 12)))

    def test_an_open_end_reaches_the_edge(self):
        self.assertEqual(app_main.parse_pages('5-', 24), list(range(4, 24)))
        self.assertEqual(app_main.parse_pages('-3', 24), [0, 1, 2])

    def test_a_page_outside_the_book_is_refused(self):
        with self.assertRaises(app_main.PageRangeError):
            app_main.parse_pages('40', 24)
        with self.assertRaises(app_main.PageRangeError):
            app_main.parse_pages('20-30', 24)

    def test_a_backwards_range_is_refused(self):
        with self.assertRaises(app_main.PageRangeError):
            app_main.parse_pages('12-5', 24)

    def test_words_are_refused(self):
        for text in ('abc', 'خمسة', '5--7', '-'):
            with self.assertRaises(app_main.PageRangeError):
                app_main.parse_pages(text, 24)

    def test_the_selection_is_read_back_as_runs(self):
        self.assertEqual(app_main.page_blocks(app_main.parse_pages('5-8، 12', 24)), [(5, 8), (12, 12)])


class ViewerPrintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pdf = self.base / 'كتاب.pdf'
        writer = PdfWriter()
        for _ in range(24):
            writer.add_blank_page(width=432, height=580)
        with self.pdf.open('wb') as out:
            writer.write(out)
        self.catalog = store.Catalog(self.base / 'data')
        self.app = FakeApp(self.catalog, self.pdf)
        self.book = {'id': 'b1', 'title': 'كتاب اختبار', 'grade': 'الرابع العلمي', 'pages': 24}
        self.viewer = app_main.ViewerPage(self.app)
        self.viewer.show_book(self.book)
        self.addCleanup(self.close_viewer)

    def close_viewer(self):
        self.viewer.deleteLater()
        self.qapp.processEvents()

    def printer(self, name):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(self.base / name))
        return printer

    def run_print(self, name='out.pdf'):
        printer = self.printer(name)
        self.viewer.direct_printer = lambda book: printer
        self.viewer.print_book()
        deadline = time.time() + 20
        while self.viewer.printing and time.time() < deadline:
            self.qapp.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.viewer.printing, 'the print did not finish')
        self.qapp.processEvents()
        return Path(self.base / name)

    def test_a_chapter_prints_and_is_priced_on_its_pages(self):
        self.viewer.range_box.setText('5-12')
        out = self.run_print()
        self.assertEqual(len(PdfReader(str(out)).pages), 8)
        sale = self.catalog.sales()[0]
        self.assertEqual((sale['pages'], sale['sheets'], sale['price']), (8, 4, 160))

    def test_an_empty_field_still_prints_the_whole_book(self):
        out = self.run_print()
        self.assertEqual(len(PdfReader(str(out)).pages), 24)
        sale = self.catalog.sales()[0]
        self.assertEqual((sale['pages'], sale['sheets'], sale['price']), (24, 12, 480))

    def test_a_hand_set_price_applies_to_the_whole_book_only(self):
        self.app.prices = {'b1': 5000}
        self.viewer.range_box.setText('5-8')
        self.run_print()
        self.assertEqual(self.catalog.sales()[0]['price'], 80)   # 2 sheets x 40
        self.viewer.range_box.setText('')
        self.run_print('whole.pdf')
        self.assertEqual(self.catalog.sales()[0]['price'], 5000)

    def test_single_sided_counts_pages_not_sheets(self):
        self.app.mode = app_main.SIMPLEX
        self.viewer.range_box.setText('1-5')
        self.run_print()
        sale = self.catalog.sales()[0]
        self.assertEqual((sale['pages'], sale['sheets'], sale['price']), (5, 5, 200))

    def test_a_bad_range_prints_nothing_and_says_why(self):
        self.viewer.range_box.setText('40')
        self.viewer.direct_printer = lambda book: self.printer('never.pdf')
        self.viewer.print_book()
        self.assertFalse(self.viewer.printing)
        self.assertFalse((self.base / 'never.pdf').exists())
        self.assertEqual(self.catalog.sales(), [])
        self.assertIn('مو موجودة', self.viewer.range_note.text())

    def test_the_note_quotes_the_selection(self):
        self.viewer.range_box.setText('5-12')
        note = self.viewer.range_note.text()
        self.assertIn('الصفحات 5 إلى 12', note)
        self.assertIn('8 صفحة', note)
        self.assertIn('4 ورقة', note)
        self.assertIn('160', note)

    def test_arabic_digits_are_kept_in_the_digits_that_read_as_typed(self):
        self.viewer.range_box.setText('٥-١٢')
        self.assertEqual(self.viewer.range_box.text(), '5-12')
        self.assertEqual(self.viewer.picked_pages(), list(range(4, 12)))


class StripAndArrowsTest(unittest.TestCase):
    """The pages beside the book answer a click, and the arrows go the way he asked."""

    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pdf = self.base / 'كتاب.pdf'
        writer = PdfWriter()
        for _ in range(9):
            writer.add_blank_page(width=432, height=580)
        with self.pdf.open('wb') as out:
            writer.write(out)
        self.catalog = store.Catalog(self.base / 'data')
        self.app = FakeApp(self.catalog, self.pdf)
        self.viewer = app_main.ViewerPage(self.app)
        self.viewer.resize(900, 620)
        self.viewer.show()
        self.viewer.show_book({'id': 'b1', 'title': 'كتاب', 'grade': 'الرابع', 'pages': 9})
        self.qapp.processEvents()
        self.addCleanup(self.close)

    def close(self):
        self.viewer.deleteLater()
        self.qapp.processEvents()

    def test_clicking_a_page_in_the_strip_opens_it(self):
        self.assertEqual(self.viewer.index, 0)
        QTest.mouseClick(self.viewer.thumbs[4]['holder'], Qt.LeftButton)
        self.qapp.processEvents()
        self.assertEqual(self.viewer.index, 4)
        self.assertEqual(self.viewer.page_label.text(), '5 / 9')

    def test_the_page_it_is_on_is_outlined_in_the_strip(self):
        QTest.mouseClick(self.viewer.thumbs[2]['holder'], Qt.LeftButton)
        self.qapp.processEvents()
        self.assertIn('border', self.viewer.thumbs[2]['holder'].styleSheet())
        self.assertEqual(self.viewer.thumbs[0]['holder'].styleSheet(), '')

    def test_the_right_arrow_advances_and_the_left_one_goes_back(self):
        self.viewer.setFocus()
        QTest.keyClick(self.viewer, Qt.Key_Right)
        self.assertEqual(self.viewer.index, 1)
        QTest.keyClick(self.viewer, Qt.Key_Right)
        self.assertEqual(self.viewer.index, 2)
        QTest.keyClick(self.viewer, Qt.Key_Left)
        self.assertEqual(self.viewer.index, 1)

    def test_turning_does_not_run_off_the_ends(self):
        for _ in range(20):
            self.viewer.turn(1)
        self.assertEqual(self.viewer.index, 8)
        for _ in range(20):
            self.viewer.turn(-1)
        self.assertEqual(self.viewer.index, 0)


class SharpnessTest(unittest.TestCase):
    """The page must be drawn at the size it is shown, not a small one stretched."""

    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pdf = self.base / 'كتاب.pdf'
        writer = PdfWriter()
        for _ in range(6):
            writer.add_blank_page(width=432, height=580)
        with self.pdf.open('wb') as out:
            writer.write(out)
        self.catalog = store.Catalog(self.base / 'data')
        self.app = FakeApp(self.catalog, self.pdf)
        self.viewer = app_main.ViewerPage(self.app)
        self.viewer.resize(900, 620)
        self.viewer.show_book({'id': 'b1', 'title': 'كتاب', 'grade': 'الرابع', 'pages': 6})
        self.qapp.processEvents()
        self.addCleanup(self.close_viewer)

    def close_viewer(self):
        self.viewer.deleteLater()
        self.qapp.processEvents()

    def width_at(self, zoom):
        self.viewer.zoom_level = zoom
        self.viewer.draw()
        self.qapp.processEvents()
        pix = self.viewer.stage.pixmap()
        return pix.width() / max(1.0, pix.devicePixelRatio())

    def test_zooming_in_actually_makes_the_page_bigger(self):
        fit = self.width_at(100)
        double = self.width_at(200)
        self.assertGreater(double, fit * 1.8)
        self.assertLess(double, fit * 2.2)

    def test_the_pixmap_is_never_stretched_up(self):
        for zoom in (60, 100, 200, 350):
            width = self.width_at(zoom)
            pix = self.viewer.stage.pixmap()
            shown = pix.deviceIndependentSize().width()
            self.assertLessEqual(abs(shown - width), 2, f'zoom {zoom} is stretched')

    def test_fit_brings_the_whole_page_back(self):
        self.width_at(300)
        self.viewer.fit()
        self.qapp.processEvents()
        self.assertEqual(self.viewer.zoom_level, 100)
        self.assertEqual(self.viewer.zoom_label.text(), '100%')


if __name__ == '__main__':
    unittest.main()
