# -*- coding: utf-8 -*-
"""Printing a book must put the order in the sales log by itself."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PdfReader, PdfWriter
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication

import main as app_main
import store


class Wrapped:
    """Stand-in for the app: the print path only needs these."""

    def __init__(self, catalog, path, mode):
        self.catalog = _Catalog(catalog, path)
        self.prices = {}
        self.rate = 40
        self.mode = mode
        self.record_sale = app_main.App.record_sale.__get__(self)


class _Catalog:
    def __init__(self, catalog, path):
        self.catalog = catalog
        self._path = path

    def __getattr__(self, name):
        return getattr(self.catalog, name)

    def path(self, book):
        return self._path


class PrintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pdf = self.base / 'كتاب.pdf'
        writer = PdfWriter()
        for _ in range(21):
            writer.add_blank_page(width=432, height=580)
        with self.pdf.open('wb') as out:
            writer.write(out)
        self.catalog = store.Catalog(self.base / 'data')

    def book(self):
        return {'id': 'b1', 'title': 'كتاب اختبار', 'grade': 'الرابع الأدبي', 'pages': 21}

    def printer(self, name):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(self.base / name))
        return printer

    def test_duplex_order_writes_one_sale_with_copies(self):
        app = Wrapped(self.catalog, self.pdf, app_main.DUPLEX)
        ok = app_main.print_book(app, self.book(), app_main.DUPLEX,
                                 printer=self.printer('out.pdf'), copies=3)
        self.assertTrue(ok)
        pages = PdfReader(str(self.base / 'out.pdf')).pages
        self.assertEqual(len(pages), 21)
        box = pages[0].mediabox
        self.assertAlmostEqual(float(box.width), 595.28, delta=1.5)
        self.assertAlmostEqual(float(box.height), 841.89, delta=1.5)
        sales = self.catalog.sales()
        self.assertEqual(len(sales), 1)
        sale = sales[0]
        self.assertEqual(sale['copies'], 3)
        self.assertEqual(sale['sheets'], 33)
        self.assertEqual(sale['price'], 1320)
        self.assertEqual(sale['mode'], app_main.DUPLEX)

    def test_single_copy_and_manual_price(self):
        app = Wrapped(self.catalog, self.pdf, app_main.SIMPLEX)
        app.prices = {'b1': 5000}
        ok = app_main.print_book(app, self.book(), app_main.SIMPLEX,
                                 printer=self.printer('out2.pdf'))
        self.assertTrue(ok)
        sale = self.catalog.sales()[0]
        self.assertEqual((sale['copies'], sale['sheets'], sale['price']), (1, 21, 5000))

    def test_wide_pages_print_landscape_on_a4(self):
        wide = self.base / 'عريض.pdf'
        writer = PdfWriter()
        for _ in range(4):
            writer.add_blank_page(width=842, height=595)
        with wide.open('wb') as out:
            writer.write(out)
        app = Wrapped(self.catalog, wide, app_main.DUPLEX)
        ok = app_main.print_book(app, self.book(), app_main.DUPLEX,
                                 printer=self.printer('wide.pdf'), copies=1)
        self.assertTrue(ok)
        box = PdfReader(str(self.base / 'wide.pdf')).pages[0].mediabox
        self.assertAlmostEqual(float(box.width), 841.89, delta=1.5)
        self.assertAlmostEqual(float(box.height), 595.28, delta=1.5)


if __name__ == '__main__':
    unittest.main()
