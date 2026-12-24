# -*- coding: utf-8 -*-
"""The sales log: nothing erases a sale, the day starts again at midnight, and the
reports add the log up day, week, month or a chosen range."""
import os
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QPushButton

import main as app_main
import store

DAY = date(2026, 12, 24)


def insert(catalog, stamp, title, pages, copies=1, mode=store.DUPLEX, grade='', price=None):
    """A logged sale at a chosen moment, the way the print centre writes one."""
    sheets = (pages + 1) // 2 * copies if mode == store.DUPLEX else pages * copies
    if price is None:
        price = ((pages + 1) // 2 * 40) * copies if mode == store.DUPLEX else pages * 40 * copies
    with closing(catalog.connect()) as db, db:
        cursor = db.execute(
            'INSERT INTO sales (at, book_id, title, grade, mode, pages, sheets, price, copies)'
            ' VALUES (?,?,?,?,?,?,?,?,?)',
            (stamp, 'x', title, grade, mode, pages, sheets, price, copies))
        return cursor.lastrowid


class ReportMathTest(unittest.TestCase):
    """The arithmetic behind every figure a report shows."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.catalog = store.Catalog(Path(self.tmp.name) / 'data')

    def test_money_sheets_jobs_and_copies(self):
        insert(self.catalog, '2026-12-24T09:10:00', 'كتاب أ', 121, copies=1)          # 61 sheets
        insert(self.catalog, '2026-12-24T10:20:00', 'كتاب أ', 121, copies=3)          # 183 sheets
        insert(self.catalog, '2026-12-24T11:30:00', 'كتاب ب', 40, mode='وجه واحد')    # 40 sheets
        rows = self.catalog.sales_between(DAY)
        summary = store.report(rows)
        self.assertEqual(summary['jobs'], 3)
        self.assertEqual(summary['copies'], 5)
        self.assertEqual(summary['sheets'], 61 + 183 + 40)
        self.assertEqual(summary['total'], 2440 + 7320 + 1600)
        # one line per book, biggest earner first
        self.assertEqual([line['title'] for line in summary['lines']], ['كتاب أ', 'كتاب ب'])
        book = summary['lines'][0]
        self.assertEqual((book['jobs'], book['copies'], book['sheets'], book['total']),
                         (2, 4, 244, 9760))

    def test_two_grades_of_one_title_stay_apart(self):
        insert(self.catalog, '2026-12-24T09:00:00', 'كتاب الأحياء', 60, grade='الرابع العلمي',
               price=5000)
        insert(self.catalog, '2026-12-24T09:30:00', 'كتاب الأحياء', 60, grade='الخامس العلمي',
               price=3000)
        lines = store.report(self.catalog.sales_between(DAY))['lines']
        self.assertEqual([line['grade'] for line in lines], ['الرابع العلمي', 'الخامس العلمي'])
        self.assertEqual(sum(line['jobs'] for line in lines), 2)

    def test_sheets_come_from_pages_and_mode_not_the_stored_number(self):
        # an old row whose stored sheet count is wrong is still counted the shop's way
        sale = dict(pages=21, mode=store.DUPLEX, copies=2, sheets=1)
        self.assertEqual(store.sheets_of(sale), 22)
        self.assertEqual(store.sheets_of(dict(sale, mode='وجه واحد')), 42)
        self.assertEqual(store.sheets_of(dict(sale, mode='', pages=21)), 22)
        self.assertEqual(store.sheets_of(dict(pages=0, sheets=9)), 9)

    def test_midnight_closes_the_day(self):
        late = insert(self.catalog, '2026-12-24T23:59:59', 'كتاب أ', 21)
        early = insert(self.catalog, '2026-12-25T00:00:00', 'كتاب ب', 21)
        today = self.catalog.sales_between(*store.period_days('today', DAY))
        self.assertEqual([row['id'] for row in today], [late])
        tomorrow = self.catalog.sales_between(*store.period_days('today', DAY + timedelta(days=1)))
        self.assertEqual([row['id'] for row in tomorrow], [early])
        self.assertEqual(store.report(today)['total'], 440)
        self.assertEqual(store.report(tomorrow)['total'], 440)
        # yesterday's sale is still in the log behind the counter
        self.assertEqual(len(self.catalog.sales()), 2)

    def test_a_sale_stamped_at_the_last_second_is_inside_its_day(self):
        insert(self.catalog, '2026-12-24T23:59:59', 'كتاب', 21)
        self.assertEqual(len(self.catalog.sales_between(DAY, DAY)), 1)
        self.assertEqual(self.catalog.sales_between(DAY, DAY - timedelta(days=1)),
                         self.catalog.sales_between(DAY - timedelta(days=1), DAY))

    def test_week_runs_from_saturday_to_friday(self):
        self.assertEqual(store.period_days('week', DAY), (date(2026, 12, 19), date(2026, 12, 25)))
        self.assertEqual(store.period_days('week', date(2026, 12, 19)),
                         (date(2026, 12, 19), date(2026, 12, 25)))
        self.assertEqual(store.period_days('week', date(2026, 12, 25)),
                         (date(2026, 12, 19), date(2026, 12, 25)))
        self.assertEqual(store.period_days('week', date(2026, 12, 26)),
                         (date(2026, 12, 26), date(2027, 1, 1)))

    def test_month_is_the_whole_month(self):
        self.assertEqual(store.period_days('month', DAY), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual(store.period_days('month', date(2026, 2, 10)),
                         (date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(store.period_days('month', date(2028, 2, 10)),
                         (date(2028, 2, 1), date(2028, 2, 29)))

    def test_a_chosen_range_is_read_in_either_order(self):
        self.assertEqual(store.period_days('custom', DAY, date(2026, 12, 1), date(2026, 12, 10)),
                         (date(2026, 12, 1), date(2026, 12, 10)))
        self.assertEqual(store.period_days('custom', DAY, date(2026, 12, 10), date(2026, 12, 1)),
                         (date(2026, 12, 1), date(2026, 12, 10)))
        with self.assertRaises(ValueError):
            store.period_days('custom', DAY, date(2026, 12, 1), None)
        with self.assertRaises(ValueError):
            store.period_days('year', DAY)

    def test_day_by_day_lines_newest_first(self):
        insert(self.catalog, '2026-12-20T09:00:00', 'كتاب أ', 21)
        insert(self.catalog, '2026-12-22T09:00:00', 'كتاب ب', 41)
        insert(self.catalog, '2026-12-22T10:00:00', 'كتاب ج', 21)
        days = store.report_days(self.catalog.sales_between(date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual([line['day'] for line in days], [date(2026, 12, 22), date(2026, 12, 20)])
        self.assertEqual((days[0]['jobs'], days[0]['sheets']), (2, 21 + 11))

    def test_nothing_in_the_app_can_erase_a_sale(self):
        self.assertFalse(hasattr(store.Catalog, 'delete_sale'))
        self.assertFalse(hasattr(store.Catalog, 'remove_sale'))
        insert(self.catalog, '2026-12-24T09:00:00', 'كتاب', 21)
        # a second open of the catalog reads the same single row back
        self.assertEqual(len(store.Catalog(Path(self.tmp.name) / 'data').sales()), 1)


class ScreenTest(unittest.TestCase):
    """The two screens: the day's counter, and the reports built on the same log."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.catalog = store.Catalog(Path(self.tmp.name) / 'data')
        self.stub = Stub(self.catalog)
        insert(self.catalog, '2026-12-23T10:00:00', 'كتاب أمس', 21)     # yesterday
        insert(self.catalog, '2026-12-24T09:00:00', 'كتاب اليوم', 121)  # today
        insert(self.catalog, '2026-12-21T09:00:00', 'كتاب الأسبوع', 41)  # this week
        insert(self.catalog, '2026-12-02T09:00:00', 'كتاب الشهر', 41)    # this month

    def sales_page(self, day=DAY):
        with patch.object(app_main.SalesPage, 'today', staticmethod(lambda: day)):
            return app_main.SalesPage(self.stub)

    def test_today_counter_resets_at_midnight(self):
        page = self.sales_page()
        self.assertEqual(page.today_total.text(), app_main.money(2440))
        self.assertEqual(page.count_total.text(), '1 عملية')
        self.assertEqual(page.sheets_total.text(), '61 ورقة')
        self.assertEqual(len(self.rows(page)), 1)

        page = self.sales_page()
        with patch.object(app_main.SalesPage, 'today',
                          staticmethod(lambda: DAY + timedelta(days=1))):
            page.watch_day()
        # the new day starts at zero, and yesterday is not counted into it
        self.assertEqual(page.today_total.text(), app_main.money(0))
        self.assertEqual(page.count_total.text(), '0 عملية')
        self.assertEqual(page.sheets_total.text(), '0 ورقة')
        self.assertEqual(self.rows(page), [])
        self.assertTrue(page.empty.isVisibleTo(page))
        # the earlier days are still in the log behind it
        self.assertEqual(page.all_total.text(), app_main.money(2440 + 440 + 840 + 840))
        page.flip_scope()
        self.assertEqual(len(self.rows(page)), 4)

    def test_sales_screen_offers_no_way_to_delete(self):
        page = self.sales_page()
        texts = [button.text() for button in page.findChildren(QPushButton)]
        self.assertNotIn('حذف', texts)
        self.assertIn('التقارير', texts)

    def test_reports_add_the_log_up_for_each_period(self):
        page = self.reports_page()
        self.assertEqual(page.period, 'today')
        self.assertEqual(page.total.text(), app_main.money(2440))
        self.assertEqual(page.jobs.text(), '1 عملية')
        self.assertEqual(page.sheets.text(), '61 ورقة')
        self.assertEqual(page.range_note.text(), f'{app_main.day_label(DAY)} 2026')

        page.set_period('week')      # السبت 19 كانون الأول .. الجمعة 25
        self.assertEqual(page.total.text(), app_main.money(2440 + 440 + 840))
        self.assertEqual(page.jobs.text(), '3 عملية')
        self.assertEqual(page.sheets.text(), f'{61 + 11 + 21:,} ورقة')
        self.assertIn('من', page.range_note.text())

        page.set_period('month')     # كانون الأول كله
        self.assertEqual(page.total.text(), app_main.money(2440 + 440 + 840 + 840))
        self.assertEqual(page.jobs.text(), '4 عملية')
        self.assertEqual(len(page.list.findChildren(QPushButton)), 0)

    def test_a_chosen_range_is_what_he_picks(self):
        page = self.reports_page()
        page.set_period('custom')
        self.assertTrue(page.range_row.isVisibleTo(page))
        page.from_box.setDate(app_main.QDate(2026, 12, 2))
        page.to_box.setDate(app_main.QDate(2026, 12, 2))
        page.refresh()
        self.assertEqual(page.total.text(), app_main.money(840))
        self.assertEqual(page.range_note.text(), f'{app_main.day_label(date(2026, 12, 2))} 2026')
        # a report left open overnight moves on to the new day by itself
        page.set_period('today')
        with patch.object(app_main.ReportsPage, 'today',
                          staticmethod(lambda: DAY + timedelta(days=1))):
            page.watch_day()
        self.assertEqual(page.total.text(), app_main.money(0))

    def reports_page(self, day=DAY):
        with patch.object(app_main.ReportsPage, 'today', staticmethod(lambda: day)):
            return app_main.ReportsPage(self.stub)

    @staticmethod
    def rows(page):
        rows = []
        for index in range(page.list.count()):
            item = page.list.itemAt(index).widget()
            if item is not None:
                rows.append(item)
        return rows


class Stub:
    """What the sales screens need from the window they sit in."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.routes = []

    def sale_sheets(self, sale):
        return store.sheets_of(sale)

    def route(self, name):
        self.routes.append(name)


if __name__ == '__main__':
    unittest.main()
