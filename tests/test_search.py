# -*- coding: utf-8 -*-
"""Search: the pill on the home screen and the box on قائمة الكتب both answer from the
catalogue, for the names he types, with the article he adds and the invisible marks a
keyboard can leave behind."""
import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import theme
from main import find_books, matches_query, normalize, search_words

MANIFEST = theme.ASSETS / 'manifest.csv'


def rows():
    with Path(MANIFEST).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


class FoldTest(unittest.TestCase):
    def test_letters_he_never_types_the_same_way(self):
        self.assertEqual(normalize('الأحياء'), normalize('الاحياء'))
        self.assertEqual(normalize('مدرسة'), normalize('مدرسه'))
        self.assertEqual(normalize('مُتَوَسِّط'), normalize('متوسط'))

    def test_invisible_marks_do_not_become_part_of_the_word(self):
        # a direction mark, a zero-width joiner and a soft hyphen: all invisible, all
        # enough to turn «الاحياء» into a word no book answers to
        for mark in ('\u200f', '\u200e', '\u200b', '\u200d', '\ufeff', '\u00ad'):
            self.assertEqual(search_words(mark + 'الاحياء'), ['الاحياء'])
            self.assertEqual(search_words('الاحياء' + mark), ['الاحياء'])

    def test_punctuation_and_extra_spaces_fall_away(self):
        self.assertEqual(search_words('  الاحياء ؟ '), ['الاحياء'])
        self.assertEqual(search_words('الاحياء، الرياضيات'), ['الاحياء', 'الرياضيات'])


class MatchTest(unittest.TestCase):
    def test_every_word_has_to_land(self):
        book = dict(title='كتاب الاحياء سادس علمي', section='السادس العلمي')
        self.assertTrue(matches_query(book, 'احياء'))
        self.assertTrue(matches_query(book, 'السادس العلمي'))
        self.assertFalse(matches_query(book, 'الاحياء الثالث متوسط'))

    def test_the_article_is_optional_on_both_sides(self):
        self.assertTrue(matches_query(dict(title='احياء سادس'), 'الاحياء'))
        self.assertTrue(matches_query(dict(title='الاحياء سادس'), 'احياء'))


class CatalogueSearchTest(unittest.TestCase):
    def setUp(self):
        self.books = rows()

    def test_the_names_he_types_find_their_books(self):
        self.assertEqual(len(find_books(self.books, 'الاحياء', 200)), 12)
        self.assertEqual(len(find_books(self.books, 'الرياضيات', 200)), 26)
        self.assertEqual(len(find_books(self.books, 'احياء', 200)), 12)

    def test_a_name_typed_with_a_direction_mark_still_finds_it(self):
        self.assertEqual(len(find_books(self.books, '\u200fالاحياء', 200)), 12)

    def test_the_limit_is_the_only_thing_that_trims(self):
        self.assertEqual(len(find_books(self.books, 'الرياضيات', 6)), 6)

    def test_nothing_typed_asks_nothing(self):
        self.assertEqual(find_books(self.books, '   ', 200), [])

    def test_a_word_no_book_has_answers_with_nothing(self):
        self.assertEqual(find_books(self.books, 'زززززز', 200), [])

    def test_letters_run_together_still_find_the_book(self):
        found = find_books(self.books, 'رياضياتاول', 200)
        self.assertTrue(found)
        self.assertIn('رياضيات', found[0]['title'])

    def test_best_match_comes_first(self):
        found = find_books(self.books, 'احياء سادس علمي', 200)
        self.assertTrue(found)
        self.assertIn('سادس', found[0]['title'])


class WindowTest(unittest.TestCase):
    """Both search boxes, driven the way he drives them."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        import store
        self.tmp = tempfile.TemporaryDirectory()
        store.APP_HOME = Path(self.tmp.name) / 'home'
        self.qapp = QApplication.instance() or QApplication([])
        self.catalog = store.Catalog(Path(self.tmp.name) / 'data')

    def tearDown(self):
        self.tmp.cleanup()

    def make_app(self):
        import main
        window = main.App(self.catalog)
        window.resize(1280, 800)
        window.show()
        self.pump()
        return window

    def pump(self, ms=200):
        import time
        end = time.time() + ms / 1000.0
        while time.time() < end:
            self.qapp.processEvents()
            time.sleep(0.01)

    def test_the_pill_answers_from_the_catalogue_alone(self):
        # the pill used to ask the books page, so an answer depended on that page
        # having been built; the catalogue is all it needs now
        window = self.make_app()
        self.assertEqual(len(window.search('الاحياء', 200)), 12)
        window.pages.pop('books', None)
        self.assertEqual(len(window.search('الاحياء', 200)), 12)

    def test_the_pill_lists_rows_typed_on_the_home_screen(self):
        window = self.make_app()
        window.route('home')
        page = window.pages['home']
        page.typed('الاحياء')
        self.assertTrue(page.popup.isVisible())
        self.assertTrue(page.popup.rows)
        self.assertGreaterEqual(len(page.popup.rows), 1)

    def test_an_odd_record_cannot_blank_the_pill_list(self):
        window = self.make_app()
        window.route('home')
        page = window.pages['home']
        popup = page.ensure_popup()
        popup.show_results([{'title': 'بلا قسم'}, {'title': 'كتاب', 'section': 'الأول'}],
                           page.hero.search.mapTo(window, page.hero.search.pos()), 300)
        self.assertEqual(len(popup.rows), 2)

    def test_nothing_found_says_so_instead_of_showing_an_empty_panel(self):
        window = self.make_app()
        window.route('home')
        page = window.pages['home']
        popup = page.ensure_popup()
        popup.show_results([], page.hero.search.mapTo(window, page.hero.search.pos()), 300,
                           total=0, query='زززززز')
        self.assertEqual(popup.rows, [])
        self.assertTrue(popup.isVisible())
        self.assertIn('زززززز', popup.box.itemAt(0).widget().text())

    def test_the_books_box_finds_the_books_for_a_name_he_types(self):
        window = self.make_app()
        window.route('books')
        page = window.pages['books']
        page.search.setText('الاحياء')
        self.assertIn('12', page.count.text())
        self.assertTrue(page.empty.isHidden())

    def test_the_books_box_finds_the_same_books_with_a_direction_mark(self):
        window = self.make_app()
        window.route('books')
        page = window.pages['books']
        page.search.setText('\u200fالاحياء')
        self.assertIn('12', page.count.text())

    def test_clearing_the_books_box_brings_the_whole_shelf_back(self):
        window = self.make_app()
        window.route('books')
        page = window.pages['books']
        page.search.setText('الاحياء')
        page.search.setText('')
        self.assertIn(str(len(window.catalogue())), page.count.text())

    def test_a_name_no_book_has_says_so_on_the_books_page(self):
        window = self.make_app()
        window.route('books')
        page = window.pages['books']
        page.search.setText('زززززز')
        self.assertIn('0', page.count.text())
        self.assertFalse(page.empty.isHidden())


if __name__ == '__main__':
    unittest.main()
