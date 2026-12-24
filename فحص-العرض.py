# -*- coding: utf-8 -*-
"""Render check for Multaqa Library.

Run it with the .bat beside it. Nothing is caught: if a step fails, the full
traceback prints so we see the real reason instead of a blank page.
"""
import os
import sqlite3
import struct
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

print('=' * 64)
print('Multaqa Library - render check')
print('=' * 64)
print('python      :', sys.version.replace('\n', ' '))
print('bitness     :', struct.calcsize('P') * 8, 'bit')
print('executable  :', sys.executable)
print('script dir  :', HERE)
print('cwd         :', os.getcwd())

try:
    import importlib.metadata as meta
    print('pypdfium2   :', meta.version('pypdfium2'))
    print('PySide6     :', meta.version('PySide6-Essentials'))
except Exception:
    traceback.print_exc()

try:
    import PIL
    print('Pillow      :', PIL.__version__)
except Exception:
    print('Pillow      : NOT INSTALLED')

import pypdfium2 as pdfium
print('pdfium file :', getattr(pdfium, '__file__', '?'))
print()

import store

folder = Path(store.current_folder())
print('data folder :', folder, '| exists:', folder.is_dir())
db = folder / 'catalog.sqlite3'
print('catalog db  :', db, '| exists:', db.is_file())

book = None
if db.is_file():
    connection = sqlite3.connect(str(db))
    try:
        rows = connection.execute('SELECT title, pages, file FROM books ORDER BY rowid').fetchall()
    finally:
        connection.close()
    print('books in db :', len(rows))
    if rows:
        title, pages, relative = rows[0]
        path = folder / relative
        print('first book  :', title, '|', pages, 'pages')
        print('file path   :', path)
        print('file exists :', path.is_file())
        if path.is_file():
            print('file bytes  :', f'{path.stat().st_size:,}')
            book = path

if book is None:
    found = sorted(folder.glob('books/*/*.pdf'))
    print('pdfs on disk:', len(found))
    if found:
        book = found[0]
        print('using       :', book)
        print('file bytes  :', f'{book.stat().st_size:,}')

if book is None:
    print('')
    print('No PDF found. Download one book from the download page, then run this again.')
    try:
        input('Press Enter to close...')
    except Exception:
        pass
    raise SystemExit(1)

head = Path(book).read_bytes()[:8]
print('first 8 bytes:', head.hex(), head)
print()
print('--- pypdfium2 open (nothing caught below this line) ---')
document = pdfium.PdfDocument(str(book))
print('page count  :', len(document))
page = document[0]
print('page size   :', page.get_size())
print('--- render page 1 ---')
bitmap = page.render(scale=800 / max(1.0, page.get_width()))
print('bitmap      :', bitmap.width, 'x', bitmap.height, '| channels', getattr(bitmap, 'n_channels', '?'))
print('buffer bytes:', f'{len(bytes(bitmap.buffer)):,}')
print()
print('--- the app renderer (main.page_pixmap) ---')
from PySide6.QtWidgets import QApplication

application = QApplication([])
import main

pix = main.page_pixmap(book, 0, 800)
print('pixmap null :', pix.isNull(), '|', pix.width(), 'x', pix.height())
try:
    source = (HERE / 'main.py').read_text(encoding='utf-8', errors='replace')
    print('main.py     :', 'OLD build (still calls to_pil)' if 'to_pil' in source else 'new build (no Pillow needed)')
except Exception:
    pass
if pix.isNull():
    print('')
    print('--- the app renderer returned nothing; repeating its render uncaught ---')
    page.render(scale=800 / max(1.0, page.get_width())).to_pil()
print()
log = Path(store.APP_HOME) / 'errors.log'
print('errors.log  :', log, '| exists:', log.is_file())
if log.is_file():
    print(log.read_text(encoding='utf-8', errors='replace')[-3000:])
print('=' * 64)
try:
    input('Press Enter to close...')
except Exception:
    pass
