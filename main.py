# -*- coding: utf-8 -*-
"""مكتبة الملتقى — PySide6 desktop app for a stationery / photocopy shop.

Offline at runtime: books live in the app's own data folder, the catalogue is SQLite,
and PDF pages are rendered with pypdfium2 (Apache-2.0 / BSD-3-Clause).
"""
import math
import random
import re
import sys
import threading
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import pypdfium2 as pdfium
from PySide6.QtCore import (QBuffer, QDate, QLocale, QObject, QPoint, QPointF, QRectF, QSize,
                            QSizeF, Qt, QThread, QTimer, Signal, qVersion)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QImage,
                           QLinearGradient, QPageLayout, QPageSize, QPainter, QPainterPath,
                           QPalette, QPen, QPixmap, QRadialGradient, QTransform)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QDateEdit, QDialog,
                               QFileDialog, QFrame,
                               QGraphicsDropShadowEffect, QInputDialog, QSpinBox,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

import icons
import importer
import store
import theme
import updater

APP_NAME = 'مكتبة الملتقى'
APP_TAG = 'معاً .. نحو مستقبل أفضل'
VERSION = '1.9'
DUPLEX, SIMPLEX = 'وجهين', 'وجه واحد'
# The calendar the footer writes and every report range is read in.
MONTHS = ['كانون الثاني', 'شباط', 'آذار', 'نيسان', 'أيار', 'حزيران', 'تموز', 'آب',
          'أيلول', 'تشرين الأول', 'تشرين الثاني', 'كانون الأول']
WEEKDAYS = ['الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']
# What a school book needs on A4: text stays crisp at 150 dpi, and every step above it
# costs time the customer at the counter is waiting through.
PRINT_DPI = 150
PRINT_QUALITY = 90

# Search has to match how a shop owner types: fast, so أ إ آ become ا, ة becomes ه,
# ى becomes ي, and the diacritics he never types are dropped on both sides.
AR_FOLD = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ة': 'ه', 'ى': 'ي',
                         'ؤ': 'و', 'ئ': 'ي', 'ـ': '', 'ﻻ': 'لا', 'ﻷ': 'لا', 'ﻹ': 'لا', 'ﻵ': 'لا'})
DIACRITICS = re.compile('[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]')
SPACES = re.compile(r'\s+')


def normalize(text):
    """Fold a search string and a book's fields to the same plain Arabic."""
    text = DIACRITICS.sub('', str(text or ''))
    text = text.translate(AR_FOLD)
    return SPACES.sub(' ', text).strip()


def search_words(text):
    return [word for word in normalize(text).split(' ') if word]


BOOK_FIELDS = ('title', 'section', 'subject', 'grade', 'track', 'part', 'variant', 'note', 'stage')


def matches_query(book, query):
    """Every word has to appear somewhere, so «رياضيات» finds the subject and
    «السادس العلمي» finds the shelf even though the two words live apart."""
    words = search_words(query)
    if not words:
        return True
    haystack = normalize(' '.join(str(book.get(field) or '') for field in BOOK_FIELDS))
    return all(word in haystack for word in words)

# Hero palette. The mockup's rose wordmark is one line to change:
# white-and-gold is ('#FFF7F1', '#E8CFA9') with theme.GOLD for the tagline.
HERO_WORD = ('#FFF3F6', '#E39FB4', '#B24E6F')      # light at the top so it catches light
HERO_WORD_LIGHT = ('#A83B58', '#7B1B36', '#4C0920')
HERO_ART = 'bokeh'   # drawn ground: lattice | sweep | quiet | dust | grain | halo | arabesque | bokeh
HERO_STYLE = 'wedge'   # 'wedge' = diagonal split, 'bleed' = full-bleed photo, right-aligned lockup
HERO_TAG = '#BDA4A4'
# The banner shows the shop's whole lockup, so it does not repeat the name in type.
# Flip this to True to bring the big gradient wordmark back, and drop the lockup image
# from the banner at the same time, or the name appears twice.
HERO_SHOW_WORD = False
HERO_TAG_LIGHT = '#8A3550'
# The window drops the system frame so the app can carry its own maroon title strip.
# Dragging, snapping and resizing are handed to the system, so they keep behaving;
# flip this to False to fall back to the native Windows title bar.
CUSTOM_CHROME = True

# the steps a hand-off can fail at, said the way he would say them
STEP_NAMES = {
    'start': 'بداية التحديث',
    'wait': 'البرنامج كان بعده مفتوح',
    'access': 'صلاحيات مجلد البرنامج',
    'copy': 'كتابة الملف الجديد بجانب البرنامج',
    'replace': 'تبديل الملف',
    'verify': 'التأكد من الملف الجديد',
}
HERO_PHOTO = theme.ASSETS / 'hero.jpg'
# The shop's mark. Drop the artwork in as assets/logo.png (or logo.svg) and every
# screen picks it up: logo_light.png is its light-theme twin. The file is shown whole
# at every size and is never cropped: its left arch runs below the wordmark line, so
# any straight cut slices through the artwork.
LOGO_FULL = {False: ('logo.svg', 'logo.png'), True: ('logo_light.svg', 'logo_light.png')}
ALL = 'جميع الأقسام'
DEFAULT_GRADE = 'السادس الأدبي'
PER_PAGE = 4
GAP = 12
CARD_MIN = 158
COVERS = theme.ASSETS / 'covers'
_CACHE = {}
_COVER_CACHE = {}


def log_error(where, error):
    """Record a swallowed failure where the shop owner can find it and send it on."""
    try:
        path = store.APP_HOME / 'errors.log'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {where}\n')
            handle.write(''.join(traceback.format_exception(type(error), error, error.__traceback__)))
            handle.write('\n')
    except Exception:
        pass
    # Always show the real failure in the console window too: the viewer used to swallow it.
    print(f'\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {where}', file=sys.stderr)
    traceback.print_exception(type(error), error, error.__traceback__, file=sys.stderr)
    sys.stderr.flush()


def qimage_from_bitmap(bitmap):
    """A QImage built straight from a pypdfium2 bitmap's buffer.

    Deliberately no Pillow in this path. The viewer used bitmap.to_pil(), which needs
    Pillow, and a machine without it rendered every page blank without an error.
    """
    width, height, stride = bitmap.width, bitmap.height, bitmap.stride
    data = bytes(bitmap.buffer)
    channels = getattr(bitmap, 'n_channels', 4)
    if channels == 1:
        format_ = QImage.Format_Grayscale8
    elif channels == 3:
        format_ = QImage.Format_BGR888
    else:
        format_ = QImage.Format_ARGB32
    image = QImage(data, width, height, stride, format_)
    return image.copy()


def _load_logo(path):
    if path.suffix.lower() == '.svg':
        try:
            from PySide6.QtSvg import QSvgRenderer
            renderer = QSvgRenderer(str(path))
            box = renderer.defaultSize()
            if box.isEmpty():
                box = QSize(1200, 1200)
            grow = max(1.0, 900.0 / max(1, box.width()))   # keep it sharp at banner size
            image = QImage(round(box.width() * grow), round(box.height() * grow),
                           QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            brush = QPainter(image)
            renderer.render(brush)
            brush.end()
            return QPixmap.fromImage(image)
        except Exception:
            return QPixmap()
    return QPixmap(str(path))


def logo_pixmap(light=False):
    """The whole lockup, never a crop: replaceable files first, the bundled fallback last."""
    order = [theme.ASSETS / name for name in LOGO_FULL[light]]
    order += [theme.ASSETS / name for name in LOGO_FULL[not light]]
    for path in order:
        if path.exists():
            pixmap = _load_logo(path)
            if not pixmap.isNull():
                return pixmap
    return QPixmap(str(theme.ASSETS / ('mark_light.png' if light else 'mark.png')))


ICON_FILE = theme.ASSETS / 'logo.ico'


def app_icon():
    """The shop's mark as the app icon: logo.ico carries it in every Windows size.

    The same file is what PyInstaller stamps on the EXE, so the taskbar, the window
    and the file itself all show one icon; logo.png is only a fallback for a folder
    that lost the ico.
    """
    for path in (ICON_FILE, theme.ASSETS / 'logo.png'):
        if Path(path).exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def cover_pixmap(book):
    """The real cover from assets/covers when the manifest names one that is there.

    A missing column, a missing file or an unreadable image all fall back to the
    drawn book mark, so a half-filled covers folder never breaks the list.
    """
    name = (book.get('cover') or '').strip()
    if not name:
        return None
    path = COVERS / Path(name.replace('\\', '/')).name
    key = str(path)
    if key not in _COVER_CACHE:
        pixmap = QPixmap(key) if path.is_file() else QPixmap()
        _COVER_CACHE[key] = None if pixmap.isNull() else pixmap
    return _COVER_CACHE[key]


def money(value):
    return f'{value:,} د.ع'


class MoneyLabel(QLabel):
    """A price on one line: the digits in Cairo, «د.ع» in Tajawal beside them.

    The word shares the digits' baseline and a share of their size, so the two read as
    one figure. Two separate labels stacked the word on its own smaller line box, which
    lifted it off the baseline and made it look like a footnote to the number."""

    def __init__(self, text, name='FigurePrice'):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.RichText)
        self.setAlignment(Qt.AlignRight)
        self._source = text
        self._built = False

    def build(self):
        number, _, rest = self._source.partition(' ')
        points = self.font().pointSizeF()
        if points <= 0:
            points = 12.0
        word = max(9.0, round(points * 0.72, 1))
        markup = number
        if rest:
            markup += (f'&nbsp;<span style="font-family:\'{theme.FONT}\'; '
                       f'font-size:{word}pt;">{rest}</span>')
        super().setText(markup)
        self._built = True

    def showEvent(self, event):
        super().showEvent(event)
        if not self._built:
            self.build()

    def setText(self, text):
        self._source = text
        self._built = False
        if self.isVisible():
            self.build()


def money_parts(text, name='FigurePrice'):
    return MoneyLabel(text, name)


def papers(pages):
    return math.ceil(pages / 2)


def day_label(value):
    """A day written the way the footer writes today's date: الأربعاء ٢٤ كانون الأول."""
    return f'{WEEKDAYS[value.weekday()]} {value.day} {MONTHS[value.month - 1]}'


def copies_text(copies):
    """How many copies in words a shop reads: one, two, then the figure."""
    if copies <= 1:
        return ''
    if copies == 2:
        return 'نسختان'
    return f'{copies:,} نسخ' if copies <= 10 else f'{copies:,} نسخة'


def elide(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + '…'


def short_title(book):
    """The card name: the manifest title without 'كتاب' and without the grade, which sits under it."""
    text = book['title'].strip()
    if text.startswith('كتاب '):
        text = text[len('كتاب '):].strip()
    for part in (book.get('grade', ''), 'السادس الإعدادي', 'السادس الأدبي', 'السادس العلمي',
                 'الخامس الإعدادي', 'الخامس الأدبي', 'الخامس العلمي'):
        text = text.replace(part, '')
    text = ' '.join(text.split()).strip(' -–')
    return text or book['title']


def crop_photo(path, width, height):
    """Background photo scaled to cover a box, centre-cropped."""
    key = ('photo', str(path), width, height)
    if key in _CACHE:
        return _CACHE[key]
    source = QPixmap(str(path))
    if source.isNull():
        return QPixmap()
    scaled = source.scaled(width, height, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (scaled.width() - width) // 2)
    y = max(0, (scaled.height() - height) // 2)
    out = scaled.copy(x, y, width, height)
    _CACHE[key] = out
    return out


def page_pixmap(path, index=0, width=320):
    """Render one PDF page with pypdfium2."""
    key = ('page', str(path), index, width)
    if key in _CACHE:
        return _CACHE[key]
    try:
        document = pdfium.PdfDocument(str(path))
        if index >= len(document):
            return QPixmap()
        page = document[index]
        scale = width / max(1.0, page.get_width())
        pix = QPixmap.fromImage(qimage_from_bitmap(page.render(scale=scale)))
    except Exception as error:
        # Never cached: the old code stored the empty pixmap, so a single failure kept
        # the page blank for the rest of the session even after the cause was gone.
        log_error(f'page_pixmap({Path(path).name}, page {index + 1})', error)
        return QPixmap()
    _CACHE[key] = pix
    return pix


def shadow(widget, blur=26, dy=8, alpha=None):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(0, 0, 0, alpha if alpha is not None else theme.DARK['shadow']))
    widget.setGraphicsEffect(effect)
    return widget


def tinted(pixmap, color):
    """Recolour a pixmap through its alpha, for the light theme's maroon logo."""
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    painter.fillRect(image.rect(), QColor(color))
    painter.end()
    return QPixmap.fromImage(image)


def label(text, name=None, size=None, bold=False, align=None, wrap=False):
    item = QLabel(text)
    if name:
        item.setObjectName(name)
    if size or bold:
        font = item.font()
        if size:
            font.setPointSizeF(size)
        font.setBold(bold)
        item.setFont(font)
    if align is not None:
        item.setAlignment(align)
    item.setWordWrap(wrap)
    return item


def icon_label(name, size=18, color=theme.GOLD):
    item = QLabel()
    item.setPixmap(icons.pixmap(name, size, color))
    item.setFixedSize(size, size)
    return item


class GradientText(QWidget):
    """A wordmark painted with a vertical gradient fill."""

    def __init__(self, text, size, top, bottom, middle=None, align=Qt.AlignCenter, parent=None):
        super().__init__(parent)
        self.text = text
        self.font = QFont('Tajawal')
        self.font.setPixelSize(size)
        self.font.setBold(True)
        self.top, self.bottom = QColor(top), QColor(bottom)
        self.middle = QColor(middle) if middle else None
        self.align = align
        self.setMinimumHeight(QFontMetrics(self.font).height() + 10)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(self.font)
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, self.top)
        if self.middle is not None:
            gradient.setColorAt(0.42, self.middle)
        gradient.setColorAt(1.0, self.bottom)
        painter.setPen(QPen(QBrush(gradient), 1))
        painter.drawText(self.rect(), int(self.align), self.text)
        painter.end()


class SearchField(QLineEdit):
    """The banner search pill: a soft inner shadow so it reads as a recessed object."""

    moved = Signal(int)
    chosen = Signal()
    dismissed = Signal()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Down, Qt.Key_Up):
            self.moved.emit(1 if key == Qt.Key_Down else -1)
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.chosen.emit()
            return
        if key == Qt.Key_Escape:
            self.dismissed.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        glass = getattr(self, 'search_icon', None)
        if glass is not None:
            self._paint_glass(painter, glass, getattr(self, 'icon_gap', 12))
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        painter.setBrush(Qt.NoBrush)
        for step, alpha in ((0.0, 92), (1.0, 56), (2.0, 30), (3.0, 14)):
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(step, step, -step, -step), radius - step, radius - step)
            painter.setPen(QPen(QColor(0, 0, 0, alpha), 1))
            painter.drawPath(path)
        painter.end()

    def _paint_glass(self, painter, glass, gap):
        """The magnifier travels with the words: while the pill is empty the glass and the
        hint are one pair centred on the pill, and once he types the words run from the
        right while the glass keeps the pill's far end."""
        size = Hero.logical_size(glass)
        width, height = size.width(), size.height()
        metrics = self.fontMetrics()
        block = width + gap
        if self.text() or self.hasFocus():
            x = 18.0
            y = (self.height() - height) / 2.0
            painter.drawPixmap(QRectF(round(x), round(y), width, height), glass,
                               QRectF(glass.rect()))
            return
        words = getattr(self, 'hint', '')
        span = metrics.horizontalAdvance(words)
        left = self.width() / 2.0 - (block + span) / 2.0
        y = (self.height() - height) / 2.0
        painter.drawPixmap(QRectF(round(left), round(y), width, height), glass,
                           QRectF(glass.rect()))
        painter.setPen(getattr(self, 'hint_color',
                               self.palette().color(QPalette.PlaceholderText)))
        painter.drawText(QRectF(left + block, 0, span + 2, self.height()),
                         int(Qt.AlignLeft | Qt.AlignVCenter), words)


class Hero(QWidget):
    """The banner: a photograph (or the drawn shelves) behind the mark, the wordmark,
    the tagline and the search pill. HERO_STYLE picks the composition."""

    STOPS_DARK = ((0.0, '#43111F'), (0.55, '#2B0B16'), (1.0, '#17060D'))
    STOPS_LIGHT = ((0.0, '#FDF6EF'), (0.55, '#F9EDE1'), (1.0, '#F4E6D8'))

    def __init__(self, on_search, light=False, variant=None, on_type=None):
        super().__init__()
        self.light = light
        self.variant = variant or HERO_STYLE
        self.mark = logo_pixmap(light)
        self.photo = QPixmap(str(HERO_PHOTO))
        self._layers = {}
        self.setMinimumHeight(430)
        top, mid, bottom = HERO_WORD_LIGHT if light else HERO_WORD
        bleed = self.variant == 'bleed'
        # in this RTL app Qt mirrors AlignLeft/AlignRight, so AlignLeft draws flush right
        align = Qt.AlignLeft if bleed else Qt.AlignCenter
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        inner = QVBoxLayout()
        inner.setSpacing(2)
        if bleed:
            inner.setContentsMargins(0, 44, 66, 36)
            inner.addStretch(2)
            eyebrow = label('قرطاسية · تصوير · ملازم', align=align)
            eyebrow.setStyleSheet(theme.scale_qss(
                'color: %s; font-size: 12px;' % (HERO_TAG_LIGHT if light else theme.GOLD)))
            inner.addWidget(eyebrow)
            inner.addSpacing(12)
            logo = QLabel()
            logo.setPixmap(self.mark.scaled(*((168, 120) if HERO_SHOW_WORD else (268, 180)),
                                            Qt.KeepAspectRatio, Qt.SmoothTransformation))
            logo.setAlignment(align)
            logo.setFixedHeight(106 if HERO_SHOW_WORD else 156)
            inner.addWidget(logo)
            inner.addSpacing(4 if HERO_SHOW_WORD else 10)
            if HERO_SHOW_WORD:
                inner.addWidget(GradientText(APP_NAME, 62, top, bottom, mid, align=align))
            tag = label(APP_TAG, align=align)
            tag.setStyleSheet(theme.scale_qss(
                f"color: {HERO_TAG_LIGHT if light else HERO_TAG}; font-size: 17px;"))
            inner.addWidget(tag)
            inner.addSpacing(26)
            row = QHBoxLayout()
            self.search = self.pill(light, 54, 430, 500)
            row.addWidget(self.search)
            row.addStretch(1)
            inner.addLayout(row)
            inner.addStretch(3)
            outer.addLayout(inner, 48)
            outer.addStretch(52)
        else:
            # one block: the mark, its line and the search share a single width, a single
            # centre and one rhythm, so the panel reads as a column and not three items
            block = 500
            inner.setContentsMargins(0, 12, 0, 10)
            inner.addStretch(3)
            logo = QLabel()
            shot = self.mark.scaled(*((260, 200) if HERO_SHOW_WORD else (344, 300)),
                                    Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo.setPixmap(shot)
            logo.setAlignment(Qt.AlignCenter)
            logo.setFixedHeight(shot.height())
            lift = QGraphicsDropShadowEffect(logo)
            lift.setBlurRadius(48)
            lift.setOffset(0, 10)
            lift.setColor(QColor(0, 0, 0, 130) if not light else QColor(110, 50, 60, 70))
            logo.setGraphicsEffect(lift)
            self.logo = logo
            inner.addWidget(logo)
            # the banner is the lockup and the search pill, nothing else: the artwork
            # carries the shop's name, so the banner does not repeat it in type
            if HERO_SHOW_WORD:
                inner.addSpacing(10)
                inner.addWidget(GradientText(APP_NAME, 64, top, bottom, mid))
            inner.addSpacing(30)
            row = QHBoxLayout()
            row.addStretch(1)
            self.search = self.pill(light, 62, block, block, centred=True)
            row.addWidget(self.search)
            row.addStretch(1)
            inner.addLayout(row)
            inner.addStretch(6)
            # the block spans the banner and centres itself: the lockup and the
            # search pill both sit on the screen's centre line
            outer.addStretch(1)
            outer.addLayout(inner, 98)
            outer.addStretch(1)
        self.search.returnPressed.connect(lambda: on_search(self.search.text()))
        if on_type is not None:
            self.search.textChanged.connect(on_type)

    def resizeEvent(self, event):
        """The block keeps its proportion to the banner instead of shrinking into a
        corner on a wide window, so the panel stays composed at any size."""
        super().resizeEvent(event)
        logo = getattr(self, 'logo', None)
        if logo is None or not hasattr(self, 'search'):
            return
        width = max(600, self.width())
        self.search.setFixedWidth(max(470, min(560, round(width * 0.44))))
        shot = self.mark.scaled(max(300, min(400, round(width * 0.30))), 420,
                                Qt.KeepAspectRatio, Qt.SmoothTransformation)
        logo.setPixmap(shot)
        logo.setFixedHeight(shot.height())

    @staticmethod
    def pill(light, height, minimum, maximum, centred=False):
        field = SearchField()
        field.setPlaceholderText('ابحث عن كتاب…')
        field.setFixedHeight(height)
        field.setMinimumWidth(minimum)
        field.setMaximumWidth(maximum)
        # the pill stays empty on load: no focus, no caret, until he clicks it
        field.setFocusPolicy(Qt.ClickFocus)
        skin = (' background: rgba(255, 253, 252, 225); border: 1px solid #E0C9D2; color: #2A1620;' if light else
                ' background: rgba(42, 29, 38, 235); border: 1px solid rgba(161, 90, 112, 150); color: #CEBBBB;')
        if centred:
            # a centred field: the magnifier and the hint are one pair, drawn on the
            # pill's centre line by the field itself, so the pair is centred exactly
            glass = icons.pixmap('search', 22, '#BDA4A4' if not light else '#A8812A')
            field.search_icon = glass
            field.icon_gap = 12
            field.icon_size = Hero.logical_size(glass)
            field.hint = 'ابحث عن كتاب…'
            field.hint_color = QColor('#A98F92' if not light else '#8A6A72')
            field.setPlaceholderText('')
            # in this mirrored app AlignLeft is the leading edge, which is the right
            field.setAlignment(Qt.AlignLeft)
            field.setStyleSheet(theme.scale_qss(
                'QLineEdit {' + skin +
                ' border-radius: %dpx; padding: 0 24px; font-size: 15px; }' % (height // 2)))
        else:
            field.setStyleSheet(theme.scale_qss(
                'QLineEdit {' + skin +
                ' border-radius: %dpx; padding: 0 24px; font-size: 15px; }' % (height // 2)))
            # his reference puts the magnifier at the far end of the pill with the
            # placeholder held to the right: trailing is the left side in this RTL app
            field.addAction(icons.icon('search', 22, '#BDA4A4' if not light else '#A8812A'),
                            QLineEdit.TrailingPosition)
        return field

    @staticmethod
    def logical_size(pixmap):
        """A pixmap's size in layout units: the icon is drawn at 2x for a crisp edge, so
        its pixel size is not the size the pill has to reserve for it."""
        ratio = pixmap.devicePixelRatio() or 1.0
        return QSizeF(pixmap.width() / ratio, pixmap.height() / ratio)

    @classmethod
    def at(cls, stops, t):
        """The base colour at a horizontal position, so the fade matches it exactly."""
        for (a, first), (b, second) in zip(stops, stops[1:]):
            span = max(1e-6, b - a)
            if t <= b or b == stops[-1][0]:
                k = min(1.0, max(0.0, (t - a) / span))
                one, two = QColor(first), QColor(second)
                return QColor(round(one.red() + (two.red() - one.red()) * k),
                              round(one.green() + (two.green() - one.green()) * k),
                              round(one.blue() + (two.blue() - one.blue()) * k))
        return QColor(stops[-1][1])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        width, height = rect.width(), rect.height()

        # the banner is a card: everything is clipped to its rounded corners
        card = QPainterPath()
        card.addRoundedRect(rect, 16, 16)
        painter.setClipPath(card)

        # the deep side: maroon at the top falling to near black at the bottom
        base = QLinearGradient(0, 0, 0, height)
        if self.light:
            base.setColorAt(0.0, QColor('#FFFFFF'))
            base.setColorAt(0.55, QColor('#FBF1EA'))
            base.setColorAt(1.0, QColor('#F3E4D6'))
        else:
            base.setColorAt(0.0, QColor('#250813'))
            base.setColorAt(0.52, QColor('#180510'))
            base.setColorAt(1.0, QColor('#160910'))
        painter.fillRect(rect, base)

        if self.variant == 'bleed':
            self.paint_bleed(painter, rect, self.STOPS_LIGHT if self.light else self.STOPS_DARK)
        else:
            self.paint_wedge(painter, rect, self.STOPS_LIGHT if self.light else self.STOPS_DARK)

        # the banner meets the tiles under a soft shadow
        bottom_shade = QLinearGradient(0, rect.bottom() - 40, 0, rect.bottom())
        bottom_shade.setColorAt(0.0, QColor(0, 0, 0, 0))
        bottom_shade.setColorAt(1.0, QColor(0, 0, 0, 24 if self.light else 90))
        painter.fillRect(QRectF(0, rect.bottom() - 40, width, 40), QBrush(bottom_shade))
        self.paint_halo(painter)
        painter.end()

    def paint_halo(self, painter):
        """A quiet glow around the search pill, so it sits on the banner instead of
        looking pasted onto it."""
        pill = getattr(self, 'search', None)
        if pill is None or not pill.isVisible():
            return
        box = QRectF(pill.geometry()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = box.height() / 2
        painter.setBrush(Qt.NoBrush)
        tone = QColor(116, 23, 55)
        for step, alpha in ((1.5, 18), (3.0, 14), (4.5, 10), (6.5, 7), (9.0, 4), (12.0, 2)):
            pen = QPen(QColor(tone.red(), tone.green(), tone.blue(), alpha), 2.0)
            painter.setPen(pen)
            path = QPainterPath()
            path.addRoundedRect(box.adjusted(-step, -step, step, step),
                                radius + step, radius + step)
            painter.drawPath(path)

    def photo_layer(self, width, height):
        """The photograph at full bleed, cached per size: it is only laid down once."""
        key = (width, height)
        cached = self._layers.get(key)
        if cached is not None:
            return cached
        layer = QPixmap(width, height)
        layer.fill(Qt.transparent)
        painter = QPainter(layer)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        self.photo_side(painter, QRectF(0, 0, width, height),
                        self.STOPS_LIGHT if self.light else self.STOPS_DARK)
        painter.end()
        self._layers[key] = layer
        return layer

    def paint_wedge(self, painter, rect, stops):
        """The photograph dissolves into the dark ground: no edge, no line, no shape.

        A long horizontal ramp carries the picture from clear on the left to solid
        ground behind the lockup, with the stops spaced so no step can read as a seam,
        and a soft vertical fall settles the panel into the tiles below.
        """
        if HERO_ART:
            self.paint_art(painter, rect)
            return
        width, height = rect.width(), rect.height()
        painter.drawPixmap(0, 0, self.photo_layer(int(width), int(height)))

        fade = QLinearGradient(0, 0, width, 0)
        if self.light:
            ramp = [(0.00, QColor(255, 250, 245, 0)), (0.22, QColor(255, 250, 245, 26)),
                    (0.38, QColor(254, 247, 241, 96)), (0.52, QColor(253, 244, 237, 172)),
                    (0.66, QColor(252, 242, 234, 224)), (0.80, QColor(251, 240, 232, 246)),
                    (1.00, QColor(249, 238, 229, 252))]
        else:
            ramp = [(0.00, QColor(22, 7, 15, 0)), (0.22, QColor(22, 7, 15, 30)),
                    (0.38, QColor(22, 8, 16, 104)), (0.52, QColor(23, 8, 16, 178)),
                    (0.66, QColor(24, 9, 17, 228)), (0.80, QColor(24, 9, 17, 248)),
                    (1.00, QColor(24, 9, 17, 253))]
        for at, color in ramp:
            fade.setColorAt(at, color)
        painter.fillRect(rect, QBrush(fade))

        foot = QLinearGradient(0, height * 0.58, 0, height)
        foot.setColorAt(0.0, QColor(20, 6, 13, 0))
        foot.setColorAt(1.0, QColor(20, 6, 13, 40 if self.light else 96))
        painter.fillRect(rect, QBrush(foot))

        # the light behind the lockup: wide and soft, so it has no edge of its own
        glow = QRadialGradient(QPointF(width * 0.74, height * 0.36), width * 0.40)
        if self.light:
            glow.setColorAt(0.0, QColor(255, 228, 214, 120))
            glow.setColorAt(0.5, QColor(255, 234, 224, 56))
            glow.setColorAt(1.0, QColor(255, 240, 232, 0))
        else:
            glow.setColorAt(0.0, QColor(148, 40, 72, 150))
            glow.setColorAt(0.45, QColor(112, 28, 54, 78))
            glow.setColorAt(1.0, QColor(90, 18, 38, 0))
        painter.fillRect(rect, QBrush(glow))

    # ------------------------------------------------------------ drawn grounds
    @staticmethod
    def _vignette(painter, rect, strength):
        grad = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.78)
        grad.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad.setColorAt(0.55, QColor(0, 0, 0, int(strength * 0.35)))
        grad.setColorAt(0.80, QColor(0, 0, 0, int(strength * 0.70)))
        grad.setColorAt(1.0, QColor(0, 0, 0, strength))
        painter.fillRect(rect, QBrush(grad))

    def paint_art(self, painter, rect):
        """The banner's ground, drawn rather than photographed: gradients, paths and
        low-opacity strokes, so there is no image file, no licence, and no seam at any
        window size."""
        art = HERO_ART
        drawer = getattr(self, '_art_' + art, None)
        if drawer is not None:
            drawer(painter, rect)
        else:
            self._art_lattice(painter, rect)

    def _art_lattice(self, painter, rect):
        """A warm bloom off centre, under a fine mashrabiya lattice in rose hairlines."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#2E0D1C'))
        base.setColorAt(0.45, QColor('#1E0A15'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        bloom = QRadialGradient(QPointF(width * 0.70, height * 0.34), width * 0.62)
        bloom.setColorAt(0.0, QColor(122, 26, 60, 210))
        bloom.setColorAt(0.30, QColor(104, 22, 52, 150))
        bloom.setColorAt(0.60, QColor(74, 16, 39, 80))
        bloom.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(bloom))

        step = 44.0
        hair = QColor(161, 90, 112, 11)
        near = QColor(198, 128, 148, 21)
        painter.setBrush(Qt.NoBrush)
        cols = int(width / step) + 2
        rows = int(height / step) + 2
        focus = QPointF(width * 0.70, height * 0.34)
        for row in range(rows):
            for col in range(cols):
                cx = col * step + (step / 2 if row % 2 else 0.0)
                cy = row * step * 0.92 + step / 2
                dx, dy = cx - focus.x(), cy - focus.y()
                reach = (dx * dx + dy * dy) ** 0.5
                if reach < width * 0.24:
                    continue
                lit = reach < width * 0.34
                painter.setPen(QPen(near if lit else hair, 1.0))
                half = step * 0.5
                diamond = QPainterPath()
                diamond.moveTo(cx, cy - half)
                diamond.lineTo(cx + half, cy)
                diamond.lineTo(cx, cy + half)
                diamond.lineTo(cx - half, cy)
                diamond.closeSubpath()
                painter.drawPath(diamond)
                painter.drawEllipse(QPointF(cx, cy), half * 0.62, half * 0.62)

        glow = QRadialGradient(focus, width * 0.30)
        glow.setColorAt(0.0, QColor(148, 40, 72, 120))
        glow.setColorAt(0.5, QColor(112, 28, 54, 60))
        glow.setColorAt(1.0, QColor(90, 18, 38, 0))
        painter.fillRect(rect, QBrush(glow))
        self._vignette(painter, rect, 150)

    def _art_sweep(self, painter, rect):
        """Layered soft arcs and one broad light sweep: deep wine to near black."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, height, width, 0)
        base.setColorAt(0.0, QColor('#16070F'))
        base.setColorAt(0.55, QColor('#220A17'))
        base.setColorAt(1.0, QColor('#3A0E22'))
        painter.fillRect(rect, QBrush(base))

        sweep = QLinearGradient(0, height, width, 0)
        sweep.setColorAt(0.0, QColor(138, 31, 68, 0))
        sweep.setColorAt(0.38, QColor(138, 31, 68, 26))
        sweep.setColorAt(0.52, QColor(161, 37, 77, 78))
        sweep.setColorAt(0.66, QColor(138, 31, 68, 34))
        sweep.setColorAt(1.0, QColor(138, 31, 68, 0))
        painter.fillRect(rect, QBrush(sweep))

        painter.setBrush(Qt.NoBrush)
        centre = QPointF(width * 0.02, height * 1.18)
        for i in range(7):
            r = width * (0.30 + i * 0.125)
            painter.setPen(QPen(QColor(126, 26, 60, 13 + i * 4), 58 + i * 16))
            painter.drawEllipse(centre, r, r * 0.70)

        glow = QRadialGradient(QPointF(width * 0.72, height * 0.36), width * 0.34)
        glow.setColorAt(0.0, QColor(194, 24, 85, 96))
        glow.setColorAt(0.45, QColor(138, 31, 68, 52))
        glow.setColorAt(1.0, QColor(90, 18, 38, 0))
        painter.fillRect(rect, QBrush(glow))
        self._vignette(painter, rect, 140)

    def _art_quiet(self, painter, rect):
        """A quiet field with a motif held to the corners, almost invisible."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#1C0A14'))
        base.setColorAt(0.55, QColor('#180810'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        painter.setBrush(Qt.NoBrush)
        size = min(width, height) * 0.62
        for cx, cy in ((0.0, 0.0), (width, 0.0), (0.0, height), (width, height)):
            painter.save()
            painter.setClipRect(QRectF(min(cx, cx - size), min(cy, cy - size), size, size))
            tone = QColor(161, 90, 112, 22)
            for ring in range(4):
                r = size * (0.28 + ring * 0.20)
                painter.setPen(QPen(tone, 1.0))
                painter.drawEllipse(QPointF(cx, cy), r, r)
            for spoke in range(8):
                angle = spoke * math.pi / 4
                painter.setPen(QPen(tone, 1.0))
                painter.drawLine(QPointF(cx, cy),
                                 QPointF(cx + size * 0.92 * math.cos(angle),
                                         cy + size * 0.92 * math.sin(angle)))
            painter.restore()

        glow = QRadialGradient(QPointF(width * 0.70, height * 0.38), width * 0.40)
        glow.setColorAt(0.0, QColor(122, 26, 60, 86))
        glow.setColorAt(0.5, QColor(90, 20, 42, 40))
        glow.setColorAt(1.0, QColor(74, 16, 39, 0))
        painter.fillRect(rect, QBrush(glow))
        self._vignette(painter, rect, 100)

    def _art_dust(self, painter, rect):
        """A soft radial vignette with very fine dust motes drifting over a warm bloom."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#2A0C1A'))
        base.setColorAt(0.50, QColor('#1B0912'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        low = QRadialGradient(QPointF(width * 0.16, height * 0.80), width * 0.52)
        low.setColorAt(0.0, QColor(96, 20, 46, 130))
        low.setColorAt(0.55, QColor(72, 15, 34, 62))
        low.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(low))

        bloom = QRadialGradient(QPointF(width * 0.68, height * 0.32), width * 0.60)
        bloom.setColorAt(0.0, QColor(132, 28, 64, 190))
        bloom.setColorAt(0.32, QColor(108, 23, 54, 130))
        bloom.setColorAt(0.64, QColor(74, 16, 39, 62))
        bloom.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(bloom))

        rnd = random.Random(20261223)
        painter.setPen(Qt.NoPen)
        for _ in range(300):
            x = rnd.uniform(0.0, width)
            y = rnd.uniform(0.0, height)
            r = rnd.uniform(2.4, 7.6)
            warm = rnd.random()
            if warm < 0.44:
                tone = QColor(233, 198, 190)
            elif warm < 0.80:
                tone = QColor(198, 128, 148)
            else:
                tone = QColor(201, 166, 74)
            core = rnd.randint(18, 54)
            dot = QRadialGradient(QPointF(x, y), r)
            dot.setColorAt(0.0, QColor(tone.red(), tone.green(), tone.blue(), core))
            dot.setColorAt(0.38, QColor(tone.red(), tone.green(), tone.blue(),
                                       int(core * 0.55)))
            dot.setColorAt(0.74, QColor(tone.red(), tone.green(), tone.blue(),
                                       int(core * 0.16)))
            dot.setColorAt(1.0, QColor(tone.red(), tone.green(), tone.blue(), 0))
            painter.setBrush(QBrush(dot))
            painter.drawEllipse(QPointF(x, y), r, r)

        self._vignette(painter, rect, 120)

    def _art_grain(self, painter, rect):
        """A faint paper grain laid over a warm bloom: texture, never a shape."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#280C19'))
        base.setColorAt(0.52, QColor('#1B0912'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        wash = QLinearGradient(0, height, width * 0.9, 0)
        wash.setColorAt(0.0, QColor(96, 22, 48, 90))
        wash.setColorAt(0.45, QColor(120, 26, 58, 70))
        wash.setColorAt(1.0, QColor(74, 16, 39, 0))
        painter.fillRect(rect, QBrush(wash))

        bloom = QRadialGradient(QPointF(width * 0.66, height * 0.34), width * 0.58)
        bloom.setColorAt(0.0, QColor(128, 27, 62, 170))
        bloom.setColorAt(0.38, QColor(104, 22, 52, 108))
        bloom.setColorAt(0.72, QColor(72, 15, 36, 52))
        bloom.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(bloom))

        key = ('grain', int(width), int(height))
        grain = self._layers.get(key)
        if grain is None:
            grain = QPixmap(int(width), int(height))
            grain.fill(Qt.transparent)
            gp = QPainter(grain)
            rnd = random.Random(7717)
            for _ in range(int(width * height * 0.075)):
                x = rnd.uniform(0.0, width)
                y = rnd.uniform(0.0, height)
                a = rnd.randint(8, 22)
                if rnd.random() < 0.55:
                    gp.setPen(QPen(QColor(233, 214, 206, a), 1.0))
                else:
                    gp.setPen(QPen(QColor(140, 70, 92, a), 1.0))
                gp.drawPoint(QPointF(x, y))
            gp.end()
            self._layers[key] = grain
        painter.drawPixmap(0, 0, grain)

        self._vignette(painter, rect, 110)

    def _art_halo(self, painter, rect):
        """Soft concentric halos behind the lockup and a light wash from the top corner."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#2C0D1B'))
        base.setColorAt(0.48, QColor('#1C0913'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        centre = QPointF(width * 0.72, height * 0.36)
        painter.setBrush(Qt.NoBrush)
        for i in range(10):
            r = width * (0.08 + i * 0.078)
            alpha = 26 - i * 2
            painter.setPen(QPen(QColor(178, 52, 96, max(6, alpha)), 64 + i * 26))
            painter.drawEllipse(centre, r, r * 0.94)

        wash = QLinearGradient(width, 0, width * 0.18, height)
        wash.setColorAt(0.0, QColor(226, 176, 186, 44))
        wash.setColorAt(0.42, QColor(178, 90, 116, 20))
        wash.setColorAt(1.0, QColor(120, 26, 58, 0))
        painter.fillRect(rect, QBrush(wash))

        low = QRadialGradient(QPointF(width * 0.12, height * 0.92), width * 0.46)
        low.setColorAt(0.0, QColor(104, 22, 50, 110))
        low.setColorAt(0.6, QColor(74, 16, 39, 46))
        low.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(low))

        self._vignette(painter, rect, 130)

    def _art_arabesque(self, painter, rect):
        """A faint interlaced arabesque across the whole field, held near invisible."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#2A0C1A'))
        base.setColorAt(0.50, QColor('#1B0912'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        bloom = QRadialGradient(QPointF(width * 0.66, height * 0.33), width * 0.66)
        bloom.setColorAt(0.0, QColor(124, 26, 60, 178))
        bloom.setColorAt(0.40, QColor(100, 21, 50, 112))
        bloom.setColorAt(0.76, QColor(72, 15, 36, 48))
        bloom.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(bloom))

        step = 112.0
        painter.setBrush(Qt.NoBrush)
        cols = int(width / step) + 2
        rows = int(height / (step * 0.72)) + 2
        hair = QColor(198, 128, 148, 15)
        for row in range(rows):
            for col in range(cols):
                x = col * step - step * 0.5
                y = row * step * 0.72
                path = QPainterPath()
                path.moveTo(x, y + step * 0.36)
                path.cubicTo(x + step * 0.16, y - step * 0.10,
                             x + step * 0.34, y - step * 0.10,
                             x + step * 0.50, y + step * 0.36)
                path.cubicTo(x + step * 0.66, y - step * 0.10,
                             x + step * 0.84, y - step * 0.10,
                             x + step * 1.00, y + step * 0.36)
                path.cubicTo(x + step * 0.84, y + step * 0.82,
                             x + step * 0.66, y + step * 0.82,
                             x + step * 0.50, y + step * 0.36)
                path.cubicTo(x + step * 0.34, y + step * 0.82,
                             x + step * 0.16, y + step * 0.82,
                             x, y + step * 0.36)
                painter.setPen(QPen(hair, 1.0))
                painter.drawPath(path)
                painter.drawEllipse(QPointF(x + step * 0.50, y + step * 0.36), 2.2, 2.2)

        self._vignette(painter, rect, 125)

    def _art_bokeh(self, painter, rect):
        """Soft out-of-focus discs drifting across the field over a warm bloom."""
        width, height = rect.width(), rect.height()
        base = QLinearGradient(0, 0, 0, height)
        base.setColorAt(0.0, QColor('#2B0C1A'))
        base.setColorAt(0.50, QColor('#1B0912'))
        base.setColorAt(1.0, QColor('#16070F'))
        painter.fillRect(rect, QBrush(base))

        bloom = QRadialGradient(QPointF(width * 0.64, height * 0.34), width * 0.62)
        bloom.setColorAt(0.0, QColor(132, 28, 64, 186))
        bloom.setColorAt(0.36, QColor(106, 22, 52, 122))
        bloom.setColorAt(0.74, QColor(72, 15, 36, 52))
        bloom.setColorAt(1.0, QColor(58, 12, 30, 0))
        painter.fillRect(rect, QBrush(bloom))

        rnd = random.Random(424242)
        spots = []
        for _ in range(7):
            spots.append((rnd.uniform(0.02, 0.40), rnd.uniform(0.12, 0.92),
                          rnd.uniform(46, 96), QColor(178, 96, 120)))
        for _ in range(6):
            spots.append((rnd.uniform(0.34, 0.62), rnd.uniform(0.06, 0.94),
                          rnd.uniform(26, 62), QColor(214, 160, 156)))
        for _ in range(4):
            spots.append((rnd.uniform(0.60, 0.96), rnd.uniform(0.08, 0.94),
                          rnd.uniform(30, 74), QColor(201, 166, 74)))
        painter.setBrush(Qt.NoBrush)
        for fx, fy, r, tone in spots:
            x, y = width * fx, height * fy
            disc = QRadialGradient(QPointF(x, y), r)
            disc.setColorAt(0.0, QColor(tone.red(), tone.green(), tone.blue(), 9))
            disc.setColorAt(0.55, QColor(tone.red(), tone.green(), tone.blue(), 13))
            disc.setColorAt(0.86, QColor(tone.red(), tone.green(), tone.blue(), 16))
            disc.setColorAt(0.97, QColor(tone.red(), tone.green(), tone.blue(), 8))
            disc.setColorAt(1.0, QColor(tone.red(), tone.green(), tone.blue(), 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(disc))
            painter.drawEllipse(QPointF(x, y), r, r)
        painter.setBrush(Qt.NoBrush)

        self._vignette(painter, rect, 115)

    def paint_bleed(self, painter, rect, stops):
        """The cleaner composition: the photo runs the full width and fades into the
        flat side behind the lockup, with no hard edge anywhere."""
        width = rect.width()
        self.photo_side(painter, rect, stops)
        veil = QLinearGradient(0, 0, width, 0)
        flat = self.at(stops, 1.0)
        if not self.light:
            veil.setColorAt(0.0, QColor(40, 8, 16, 40))
            veil.setColorAt(0.34, QColor(44, 9, 18, 130))
            veil.setColorAt(0.52, QColor(48, 10, 20, 215))
            veil.setColorAt(0.66, QColor(flat.red(), flat.green(), flat.blue(), 248))
        else:
            veil.setColorAt(0.0, QColor(255, 250, 245, 20))
            veil.setColorAt(0.34, QColor(252, 242, 233, 120))
            veil.setColorAt(0.52, QColor(250, 238, 228, 210))
            veil.setColorAt(0.66, QColor(flat.red(), flat.green(), flat.blue(), 248))
        veil.setColorAt(1.0, flat)
        painter.fillRect(rect, veil)

    def photo_side(self, painter, rect, stops):
        """The photograph, or the drawn shelves when no image is bundled."""
        width, height = rect.width(), rect.height()
        if not self.photo.isNull():
            scaled = self.photo.scaled(int(width), int(height), Qt.KeepAspectRatioByExpanding,
                                       Qt.SmoothTransformation)
            painter.drawPixmap(int((width - scaled.width()) / 2),
                               int((height - scaled.height()) / 2), scaled)
        else:
            ink = QColor('#C4868F') if self.light else QColor('#8A3348')
            board = QColor(255, 255, 255, 150) if self.light else QColor(0, 0, 0, 90)
            self.shelves(painter, rect, ink, board, stops)

    def shelves(self, painter, rect, ink, board, stops):
        rnd = random.Random(11)
        span = rect.width() * 0.56
        rows = 4
        row_h = rect.height() / rows
        for row in range(rows):
            floor = rect.top() + row_h * (row + 1) - 12
            x = -6.0
            while x < span:
                width = rnd.uniform(11, 27)
                height = rnd.uniform(row_h * 0.44, row_h * 0.84)
                tone = QColor(ink)
                tone.setAlphaF(rnd.uniform(0.10, 0.40))
                painter.fillRect(QRectF(x, floor - height, width - 3, height), tone)
                if rnd.random() < 0.3:
                    band = QColor(201, 166, 74, 70) if not self.light else QColor(150, 80, 100, 55)
                    painter.fillRect(QRectF(x + 2, floor - height + 8, 2.0, height - 18), band)
                x += width
            painter.fillRect(QRectF(0, floor, span, 5), board)
        fade = QLinearGradient(0, 0, rect.width(), 0)
        for t, alpha in ((0.26, 0), (0.40, 150), (0.56, 255)):
            color = self.at(stops, t)
            color.setAlpha(alpha)
            fade.setColorAt(t, color)
        fade.setColorAt(1.0, self.at(stops, 1.0))
        painter.fillRect(rect, QBrush(fade))


class Tile(QPushButton):
    """A large nav tile, painted here so it can carry a sheen, a hairline and a gold
    accent under the active one."""

    def __init__(self, text, icon_name, colors, checked=False, light=False, parent=None):
        super().__init__(parent)
        self.setObjectName('Tile')
        self.colors = colors
        self.light = light
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setAttribute(Qt.WA_Hover, True)
        self._glyph = icon_name
        self._hover = False
        self._fg = colors['text'] if light else '#DCC3A2'
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 16, 10, 20)
        box.setSpacing(10)
        box.addStretch(1)
        self.glyph = QLabel()
        self.glyph.setAlignment(Qt.AlignCenter)
        box.addWidget(self.glyph)
        self.caption = label(text, align=Qt.AlignCenter)
        box.addWidget(self.caption)
        box.addStretch(1)
        self.toggled.connect(self.recolor)
        self.recolor(checked)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def recolor(self, on):
        color = '#FFFFFF' if (on or not self.light) else '#7A1B36'
        self.glyph.setPixmap(icons.pixmap(self._glyph, 42, color, 1.6, solid=True))
        self.caption.setStyleSheet(theme.scale_qss(
            f'font-size: 15px; font-weight: bold; color: {color};'))
        self.update()

    def set_glyph(self, name):
        self._glyph = name
        self.recolor(self.isChecked())

    def paintEvent(self, event):
        c = self.colors
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 22, 22)

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if self.light:
            if on:
                grad.setColorAt(0.0, QColor('#741737'))
                grad.setColorAt(0.55, QColor('#7E1B3D'))
                grad.setColorAt(1.0, QColor('#8A1F44'))
                border = QColor(161, 90, 112, 220)
            else:
                grad.setColorAt(0.0, QColor('#FFFFFF'))
                grad.setColorAt(1.0, QColor('#F6EAE4'))
                border = QColor('#C21855') if self._hover else QColor('#E0C9D2')
        else:
            if on:
                grad.setColorAt(0.0, QColor('#8A1B44'))
                grad.setColorAt(0.55, QColor('#A81B4B'))
                grad.setColorAt(1.0, QColor('#C21855'))
                border = QColor(243, 213, 223, 200)
            else:
                grad.setColorAt(0.0, QColor('#251A22'))
                grad.setColorAt(0.55, QColor('#1F151C'))
                grad.setColorAt(1.0, QColor('#1A1015'))
                border = QColor('#A15A70') if self._hover else QColor(161, 90, 112, 150)
        painter.fillPath(path, QBrush(grad))

        # a faint highlight along the top edge, the way a lit surface catches light
        painter.save()
        painter.setClipPath(path)
        sheen = QLinearGradient(rect.left(), 0, rect.right(), 0)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 0))
        sheen.setColorAt(0.5, QColor(243, 213, 223, 70 if on else 26))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(rect.left(), rect.top() + 1.0, rect.width(), 1.4), QBrush(sheen))
        painter.restore()

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.end()


class Cover(QWidget):
    """The top of a card: the book's real cover when there is one, else the drawn mark."""

    def __init__(self, app, book):
        super().__init__()
        self.app = app
        self.pixmap = cover_pixmap(book)
        self.missing = not book.get('present', True)
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, event):
        colors = self.app.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        if self.pixmap is None:
            # The same 2:3 footprint a real cover takes, so the card does not jump
            # when the covers folder is filled in later.
            box_w = min(rect.width(), rect.height() * 2 / 3)
            box = QRectF(rect.center().x() - box_w / 2, rect.center().y() - box_w * 1.5 / 2,
                         box_w, box_w * 1.5)
            inner = QPainterPath()
            inner.addRoundedRect(box, 10, 10)
            gradient = QLinearGradient(box.topLeft(), box.bottomRight())
            gradient.setColorAt(0, QColor(colors['art_a']))
            gradient.setColorAt(1, QColor(colors['art_b']))
            painter.fillPath(inner, QBrush(gradient))
            painter.setPen(QPen(QColor(colors['edge']), 1))
            painter.drawPath(inner)
            glyph = icons.pixmap('book', 46, colors['accent'], 1.4)
            top = box.center().y() - glyph.height() / 2 - 6
            painter.drawPixmap(int(box.center().x() - glyph.width() / 2), int(top), glyph)
            font = QFont(self.font())
            font.setPointSizeF(7.5)
            painter.setFont(font)
            painter.setPen(QPen(QColor(colors['muted'])))
            painter.drawText(QRectF(box.left(), top + glyph.height() + 6, box.width(), 16),
                             Qt.AlignHCenter | Qt.AlignTop,
                             'PDF · غير منزّل' if self.missing else 'PDF')
        else:
            painter.setClipPath(path)
            target = self.pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.drawPixmap(int(rect.center().x() - target.width() / 2),
                               int(rect.center().y() - target.height() / 2), target)
            painter.setClipping(False)
            painter.setPen(QPen(QColor(colors['edge']), 1))
            painter.drawPath(path)
        painter.end()


class BookCard(QFrame):
    """One book in the grid: cover, name, shelf, sheets, price, open.

    The page hands in the size, so a row carries as many books as the window allows.
    The cover keeps its own proportion inside the card, because he finds a book by
    its cover at the counter.
    """

    def __init__(self, app, book, on_open, width=176, height=290):
        super().__init__()
        self.setObjectName('BookCard')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(width, height)
        shadow(self, 18, 5)
        colors = app.colors
        box = QVBoxLayout(self)
        box.setContentsMargins(9, 9, 9, 9)
        box.setSpacing(3)

        box.addWidget(Cover(app, book), 1)

        # two lines and a taller card, never an ellipsis: half a book name is worse
        # than a card that grew by one line
        name = label(short_title(book), 'BookName', align=Qt.AlignCenter)
        name.setWordWrap(True)
        name.setFixedHeight(QFontMetrics(name.font()).lineSpacing() * 2 + 2)
        name.setToolTip(book['title'])
        box.addWidget(name)
        box.addWidget(label(elide(book.get('section') or book['grade'], 24), 'Muted',
                             align=Qt.AlignCenter))

        sheets = QHBoxLayout()
        sheets.setSpacing(4)
        sheets.addStretch(1)
        sheets.addWidget(icon_label('pages', 13, colors['muted']))
        sheets.addWidget(label(f'{papers(book["pages"]):,} ورقة', 'Muted'))
        sheets.addStretch(1)
        box.addLayout(sheets)

        box.addWidget(label(money(app.price_for(book)), 'BookPrice', align=Qt.AlignCenter))

        ready = book.get('present', True)
        open_button = QPushButton('فتح الكتاب' if ready else 'تنزيل الكتاب')
        open_button.setObjectName('Brand')
        open_button.setIcon(icons.icon('eye' if ready else 'download', 13, '#FFFFFF'))
        open_button.setFixedHeight(34)
        open_button.setCursor(Qt.PointingHandCursor)
        open_button.clicked.connect(lambda: on_open(book))
        box.addWidget(open_button)


class TabHeader(QFrame):
    """The page band: the title and its icon on a card that runs the full width of the
    grid under it, so the two share one edge instead of the band floating free."""

    def __init__(self, title, glyph='book', width=None):
        super().__init__()
        self.setObjectName('TabHeader')
        self.setFixedHeight(56)
        if width:
            self.setFixedWidth(width)
        else:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        box = QHBoxLayout(self)
        box.setContentsMargins(24, 0, 26, 0)
        box.setSpacing(12)
        box.addWidget(label(title, 'TabTitle'), 0, Qt.AlignLeft)
        box.addWidget(icon_label(glyph, 24, '#F3D6DD'))
        box.addStretch(1)
        # a quiet figure at the far end, so the band carries the count instead of
        # running empty across the width of the grid
        self.meta = label('', 'BandMeta')
        box.addWidget(self.meta)


class PageHeader(QFrame):
    def __init__(self, title, sub=None):
        super().__init__()
        self.setObjectName('Header')
        self.setFixedHeight(56)
        box = QHBoxLayout(self)
        box.setContentsMargins(22, 0, 22, 0)
        box.setSpacing(10)
        box.addWidget(label(title, 'PageTitle'), 0, Qt.AlignLeft)
        if sub:
            box.addWidget(label('·', 'PageSub'))
            box.addWidget(label(sub, 'PageSub'), 0, Qt.AlignLeft)
        box.addStretch(1)


class NavButton(QPushButton):
    """One rail row in his own pill: the icon flush right, the label to its left,
    the empty part of the row on the left. The fill, the radius and the checked
    colour stay exactly as the QSS gives them; only the inside of the row starts
    from the right instead of packing against the left edge."""

    def __init__(self, text, glyph, colors):
        super().__init__()
        self.setObjectName('Nav')
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(46)
        self.setLayoutDirection(Qt.RightToLeft)
        self.glyph = glyph
        self.colors = colors
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 14, 0)
        row.setSpacing(10)
        self.mark = QLabel()
        self.mark.setFixedSize(20, 20)
        self.mark.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.caption = QLabel(text)
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        row.addWidget(self.mark)
        row.addWidget(self.caption)
        row.addStretch(1)
        self.toggled.connect(self.restyle)
        self.restyle(False)

    def restyle(self, on):
        ink = '#FFFFFF' if on else self.colors['muted']
        self.mark.setPixmap(icons.pixmap(self.glyph, 20, ink))
        self.caption.setStyleSheet(
            'color: %s; font-weight: %s; font-size: 14px; background: transparent;' %
            ('#FFFFFF' if on else self.colors['text'], 'bold' if on else 'normal'))


class WinButton(QPushButton):
    """A window control drawn as a thin line glyph, the way the reference shows it."""

    def __init__(self, kind, tip, slot, object_name='WinBtn'):
        super().__init__()
        self.kind = kind
        self.setObjectName(object_name)
        self.setFixedSize(40, 28)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.clicked.connect(slot)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#F4E1E7'), 1.3))
        centre = QPointF(self.rect().center().x() + 0.5, self.rect().center().y() + 0.5)
        if self.kind == 'min':
            painter.drawLine(QPointF(centre.x() - 5, centre.y()), QPointF(centre.x() + 5, centre.y()))
        elif self.kind == 'max':
            painter.drawRect(QRectF(centre.x() - 4.5, centre.y() - 4.5, 9, 9))
        else:
            painter.drawLine(QPointF(centre.x() - 4.5, centre.y() - 4.5),
                             QPointF(centre.x() + 4.5, centre.y() + 4.5))
            painter.drawLine(QPointF(centre.x() + 4.5, centre.y() - 4.5),
                             QPointF(centre.x() - 4.5, centre.y() + 4.5))
        painter.end()


class Root(QWidget):
    """The window's own frame: a crimson rim with a soft bloom just inside it, so the
    whole window reads as a lit edge instead of a flat rectangle. Overriding paintEvent
    means the sheet's background no longer draws, so the ground is filled here."""

    def __init__(self):
        super().__init__()
        self.bg = theme.DARK['bg']

    def set_bg(self, color):
        self.bg = color
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(rect, 18, 18)
        painter.fillPath(shape, QColor(self.bg))
        painter.setClipPath(shape)
        painter.setBrush(Qt.NoBrush)
        for inset, alpha, width in ((0.9, 200, 1.6), (2.8, 80, 1.2),
                                    (5.2, 38, 1.0), (7.6, 16, 1.0)):
            painter.setPen(QPen(QColor(196, 32, 85, alpha), width))
            painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                                    17 - inset, 17 - inset)
        painter.end()


class GlowRule(QWidget):
    """The hairline over the footer, glowing maroon in the middle and fading at both ends."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(7)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, y = self.width(), self.height() / 2
        for width, alpha in ((1.0, 165), (3.0, 48), (6.0, 16)):
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0.0, QColor(196, 32, 85, 0))
            grad.setColorAt(0.5, QColor(196, 32, 85, alpha))
            grad.setColorAt(1.0, QColor(196, 32, 85, 0))
            painter.setPen(QPen(QBrush(grad), width))
            painter.drawLine(QPointF(0, y), QPointF(w, y))
        painter.end()


class TitleStrip(QFrame):
    """The slim maroon strip at the top: the lockup at the left, the window controls at
    the right, the way Windows draws them whatever the reading direction. The strip
    itself is the drag handle and hands the move to the system, so snapping and
    double-click to maximise still behave natively."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName('TitleStrip')
        self.setFixedHeight(54)
        row = QHBoxLayout(self)
        row.setContentsMargins(26, 0, 8, 0)
        row.setSpacing(2)
        # the row follows the app's right-to-left direction, so the first widget lands
        # at the right: the controls go in first and the lockup last, which puts the
        # controls at the right and the lockup at the left. Close comes first, so it
        # sits at the start of the bar on the right: reading left to right, − □ ✕.
        for kind, tip, slot, object_name in (
                ('close', 'إغلاق', self.app.close, 'WinClose'),
                ('max', 'تكبير', self.toggle_max, 'WinBtn'),
                ('min', 'تصغير', self.showMinimized, 'WinBtn')):
            row.addWidget(WinButton(kind, tip, slot, object_name))
        row.addStretch(1)
        # the name sits beside the mark, quiet enough not to compete with it
        self.name = QLabel(APP_NAME)
        self.name.setObjectName('ChromeName')
        self.name.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        row.addWidget(self.name)
        # the lockup itself, whole and uncropped
        self.logo = QLabel()
        self.logo.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.logo.setFixedHeight(44)
        row.addWidget(self.logo)
        self.restyle()

    def restyle(self):
        # the strip is maroon in both themes, so it always takes the white artwork
        shot = logo_pixmap(False).scaled(
            150, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.logo.setPixmap(shot)
        self.logo.setFixedWidth(shot.width())

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # a slightly deeper pocket at the left, fading out to the right, so the lockup
        # sits into the strip; its top-left corner follows the window's own radius
        reach = self.logo.x() + self.logo.width() + 34
        radius = 17
        pocket = QPainterPath()
        pocket.moveTo(0, self.height())
        pocket.lineTo(0, radius)
        pocket.arcTo(QRectF(0, 0, radius * 2, radius * 2), 180, -90)
        pocket.lineTo(reach, 0)
        pocket.lineTo(reach, self.height())
        pocket.closeSubpath()
        wash = QLinearGradient(0, 0, reach, 0)
        wash.setColorAt(0.0, QColor(0, 0, 0, 72))
        wash.setColorAt(0.68, QColor(0, 0, 0, 58))
        wash.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillPath(pocket, QBrush(wash))
        # the hairline that separates the strip from the banner below
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.drawLine(0, self.height() - 2, self.width(), self.height() - 2)
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def toggle_max(self):
        if self.app.isMaximized():
            self.app.showNormal()
        else:
            self.app.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self.app.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_max()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class EdgeHandle(QWidget):
    """A thin invisible strip on the window edge that hands resizing to the system."""

    def __init__(self, window, edges, shape):
        super().__init__(window)
        self.edges = edges
        self.setCursor(shape)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.show()

    def place(self, width, height):
        band = 5
        if self.edges == Qt.LeftEdge:
            self.setGeometry(0, 0, band, height)
        elif self.edges == Qt.RightEdge:
            self.setGeometry(width - band, 0, band, height)
        else:
            self.setGeometry(0, height - band, width, band)
        self.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemResize(self.edges)
            event.accept()
            return
        super().mousePressEvent(event)


class UpdateWorker(QThread):
    """One look for a new build — fetch, compare, download, verify — off the UI thread.

    Everything it touches is disk and network, so the window never waits on a slow
    link; the sentences it emits are the only thing that reaches the screen.
    """

    state = Signal(str)
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, url, current, parent=None):
        super().__init__(parent)
        self.url, self.current = url, current
        self.stopped = False

    def stop(self):
        """The window is closing: give up at the next chunk, not mid-file."""
        self.stopped = True

    def run(self):
        version = ''
        try:
            self.state.emit('جاري التحقق من التحديثات…')
            release = updater.fetch(self.url)
            if not updater.is_newer(release['version'], self.current):
                self.failed.emit(f'النسخة عندك هي الأحدث ({self.current}).')
                return
            version = release['version']
            self.state.emit(f"اكو نسخة {version} — جاري التنزيل…")

            def progress(pct):
                if self.stopped:
                    raise updater.UpdateError('انوقف التحديث')
                self.state.emit(f'جاري تنزيل النسخة {version}… {pct}%')

            staged = updater.stage(release, progress=progress)
            if self.stopped:
                return
            self.ready.emit(dict(release, exe=str(staged)))
        except updater.UpdateError as error:
            if not self.stopped:
                self.failed.emit(str(error))
        except Exception as error:
            log_error('update', error)
            if not self.stopped:
                self.failed.emit('ما قدرنا نتحقق من التحديث.')


class App(QMainWindow):
    def __init__(self, catalog):
        super().__init__()
        self.catalog = catalog
        self.rate, self.theme_name, self.books = catalog.load()
        self.mode = DUPLEX
        self.page = 0
        self.filter_text = ''
        self.filter_grade = ALL
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setLayoutDirection(Qt.RightToLeft)
        self.manifest = theme.ASSETS / 'manifest.csv'
        self.importer = importer.Importer(catalog, self.manifest)
        self.sections = importer.sections(self.importer.books)
        self.prices = catalog.prices()
        self.pages = {}
        self.print_cache = {}
        # the day the open screens were last read on: past midnight they re-read
        self.sales_day = date.today()
        if CUSTOM_CHROME:
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        root = Root()
        root.setObjectName('Root')
        self.setCentralWidget(root)
        frame = QVBoxLayout(root)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        self.chrome = TitleStrip(self)
        self.chrome.setVisible(CUSTOM_CHROME)
        frame.addWidget(self.chrome)
        body = QWidget()
        body.setObjectName('Body')
        shell = QHBoxLayout(body)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.rail = self.build_rail()
        shell.addWidget(self.rail)
        self.stack = QStackedWidget()
        shell.addWidget(self.stack, 1)
        frame.addWidget(body, 1)
        self.handles = []
        if CUSTOM_CHROME:
            for edges, shape in ((Qt.LeftEdge, Qt.SizeHorCursor), (Qt.RightEdge, Qt.SizeHorCursor),
                                 (Qt.BottomEdge, Qt.SizeVerCursor)):
                handle = EdgeHandle(self, edges, shape)
                handle.raise_()
                self.handles.append(handle)
        self.colors = theme.DARK if self.theme_name != 'light' else theme.LIGHT
        self.apply_theme()
        if hasattr(self.centralWidget(), 'set_bg'):
            self.centralWidget().set_bg(self.colors['bg'])
        self.route('home')
        if not self.books and self.importer.books:
            # an empty library opens where the books are downloaded from
            self.route('books')
        self.report_apply_result()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.start(20000)
        # Updates run behind the window: the first look happens once home is painted,
        # and a new build is only ever swapped by the batch file, never in place.
        self.update_url = self.catalog.get_setting('update_url', updater.DEFAULT_MANIFEST_URL)
        self.update_auto = self.catalog.get_setting('update_auto', '1') != '0'
        self.update_status = ''
        self.update_ready = None
        self.update_worker = None
        self.updating = False
        updater.clear_leftovers()
        QTimer.singleShot(4000, self.check_updates_quietly)
        QTimer.singleShot(20000, updater.drop_rollback)

    # ---------------------------------------------------------------- shell
    def build_rail(self):
        rail = QFrame()
        rail.setObjectName('Rail')
        rail.setFixedWidth(226)
        box = QVBoxLayout(rail)
        box.setContentsMargins(10, 16, 10, 14)
        box.setSpacing(6)
        brand = QVBoxLayout()
        brand.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(self.theme_name == 'light').scaled(
            156, 110, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        brand.addWidget(logo)
        box.addLayout(brand)
        box.addSpacing(12)
        self.nav_buttons = {}
        for name, glyph, text in [('home', 'home', 'الرئيسية'), ('categories', 'grid', 'الأقسام'),
                                  ('books', 'book', 'قائمة الكتب'),
                                  ('replace', 'swap', 'استبدال كتاب'),
                                  ('print', 'printer', 'الطباعة'), ('sales', 'cart', 'المبيعات'),
                                  ('reports', 'chart', 'التقارير'),
                                  ('settings', 'gear', 'الإعدادات'), ('about', 'info', 'حول البرنامج')]:
            button = NavButton(text, glyph, theme.DARK)
            button.clicked.connect(lambda _=False, target=name: self.route(target))
            box.addWidget(button)
            self.nav_buttons[name] = button
        box.addStretch(1)
        return rail

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for handle in getattr(self, 'handles', []):
            handle.place(self.width(), self.height())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.release_field_focus)

    def closeEvent(self, event):
        """Let a print in flight stop cleanly before the window goes."""
        viewer = self.pages.get('viewer')
        if viewer is not None and getattr(viewer, 'printing', False):
            viewer.stop_print()
        # A check still running must not outlive the window that started it: Qt aborts if
        # a QThread is destroyed mid-run. It stops at the next chunk; a socket that hangs
        # past that is cut here, and a half-written .part is swept on the next start.
        worker = self.update_worker
        if worker is not None:
            worker.stop()
            if not worker.wait(700):
                worker.terminate()
                worker.wait(300)
        # An update he put off installs on the way out: the next start is the new build,
        # and nothing changed under his hands while the counter was busy.
        if self.update_ready and not self.updating and updater.running_exe() is not None:
            self.updating = updater.apply(Path(self.update_ready['exe']), relaunch=False,
                                          version=self.update_ready['version'])
        super().closeEvent(event)

    def release_field_focus(self):
        """Start with nothing focused: an empty search pill should not show a caret."""
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit):
            widget.clearFocus()
            self.centralWidget().setFocus()

    def route(self, name):
        for key, button in self.nav_buttons.items():
            button.setChecked(key == name or (key == 'books' and name == 'manage'))
        if name == 'viewer':
            for button in self.nav_buttons.values():
                button.setChecked(False)
        self.rail.setVisible(name != 'home')
        builder = {'home': HomePage, 'books': BooksPage, 'categories': CategoriesPage,
                   'viewer': ViewerPage, 'print': PrintPage, 'settings': SettingsPage,
                   'sales': SalesPage, 'reports': ReportsPage, 'about': AboutPage,
                   'replace': ReplacePage}[name]
        page = self.pages.get(name)
        if page is None:
            page = builder(self)
            self.pages[name] = page
            self.stack.addWidget(page)
        else:
            page.refresh()
        self.stack.setCurrentWidget(page)
        self.current = name

    def forget(self, *names):
        """Drop cached pages so they rebuild from the library as it is now."""
        for name in names:
            page = self.pages.pop(name, None)
            if page is not None:
                self.stack.removeWidget(page)
                page.deleteLater()

    # -------------------------------------------------------------- updates
    def report_apply_result(self):
        """What the last hand-off did, said once on home: a version, or a reason."""
        result = updater.take_apply_result()
        if not result:
            return
        version = str(result.get('version') or '')
        state = str(result.get('state') or '')
        page = self.pages.get('home')
        if state != 'failed' and version and version == VERSION:
            # the build that is starting is the one the helper put in place. A helper
            # that died before reporting leaves 'pending', and the version proves it worked.
            tell = getattr(page, 'show_updated', None)
            if tell is not None:
                tell(VERSION)
            return
        if state == 'retry':
            # he simply still had the app open; the next close tries again, quietly
            self.say_update(str(result.get('message') or ''))
            return
        detail = str(result.get('message') or '').strip()
        step = STEP_NAMES.get(str(result.get('step') or ''), '')
        if step and detail:
            message = f'ما تثبّت التحديث — {step}. {detail}'
        elif step:
            message = f'ما تثبّت التحديث — {step}.'
        else:
            message = detail or 'ما تثبّت التحديث — البرنامج بعده على نسخته القديمة.'
        self.say_update(message)
        warn = getattr(page, 'show_update_failed', None)
        if warn is not None:
            warn(message)

    def check_updates_quietly(self):
        """The startup look: no window, no message, and nothing at all without a link."""
        if self.update_auto and self.update_url.strip():
            self.start_update_check(speak=False)

    def start_update_check(self, speak=True):
        """Ask the manifest address for a newer build, off the UI thread."""
        if self.update_worker is not None and self.update_worker.isRunning():
            if speak:
                self.say_update('جاري التحقق…')
            return
        url = self.update_url.strip()
        if not url:
            if speak:
                self.say_update('ما محدد رابط التحديث — انسخه من الإعدادات أول شي.')
            return
        if speak:
            self.say_update('جاري التحقق من التحديثات…')
        worker = UpdateWorker(url, VERSION, self)
        worker.state.connect(self.say_update)
        worker.ready.connect(self.update_downloaded)
        worker.failed.connect(self.update_failed)
        worker.finished.connect(self.update_worker_done)
        self.update_worker = worker
        worker.start()

    def update_worker_done(self):
        """Let go of the finished thread before its C++ half is deleted."""
        worker, self.update_worker = self.update_worker, None
        if worker is not None:
            worker.deleteLater()

    def say_update(self, text):
        """The same sentence reaches الإعدادات and حول البرنامج, whichever is open."""
        self.update_status = text
        for name in ('settings', 'about'):
            page = self.pages.get(name)
            note = getattr(page, 'update_note', None)
            if note is not None:
                try:
                    note.setText(text)
                except RuntimeError:
                    pass        # the page was rebuilt with the new palette

    def update_failed(self, message):
        """A look that produced no new build: the old build keeps working, the log says why."""
        self.say_update(message)

    def update_downloaded(self, release):
        """A checked copy is on disk. Nobody is asked: it installs when the app closes."""
        self.update_ready = release
        self.say_update(f"نسخة {release['version']} نزلت — تتثبت لحالها لما تسكّر البرنامج.")

    def set_update_url(self, url):
        """Save the manifest address, or clear it to stop asking."""
        self.catalog.set_setting('update_url', url)
        self.update_url = url
        if not url:
            self.update_ready = None

    def set_update_auto(self, on):
        self.catalog.set_setting('update_auto', '1' if on else '0')
        self.update_auto = bool(on)

    def apply_theme(self):
        colors = theme.DARK if self.theme_name != 'light' else theme.LIGHT
        self.colors = colors
        chrome = getattr(self, 'chrome', None)
        if chrome is not None:
            chrome.restyle()
        QApplication.instance().setStyleSheet(theme.sheet(colors))
        from PySide6.QtGui import QPalette
        palette = self.palette()
        palette.setColor(QPalette.Window, QColor(colors['bg']))
        palette.setColor(QPalette.Base, QColor(colors['panel']))
        palette.setColor(QPalette.Text, QColor(colors['text']))
        palette.setColor(QPalette.WindowText, QColor(colors['text']))
        self.setPalette(palette)
        QApplication.instance().setPalette(palette)

    def tick(self):
        self.watch_day()
        page = self.pages.get('home')
        if page is None:
            return
        for name, value in (('clock', self.stamp_time()), ('date', self.stamp_date())):
            widget = getattr(page, name, None)
            if widget is not None:
                widget.setText(value)

    def watch_day(self):
        """At midnight the day's counter starts again from zero.

        The clock that refreshes the footer notices the new day and re-reads the sales
        and reports screens that are open, so yesterday's total never sits on the
        counter as today's. The earlier days stay in the log behind it.
        """
        today = date.today()
        if today == self.sales_day:
            return
        self.sales_day = today
        for name in ('sales', 'reports'):
            page = self.pages.get(name)
            if page is not None:
                page.watch_day()

    @staticmethod
    def stamp_date():
        now = datetime.now()
        return f'{day_label(now)} {now.year}'

    @staticmethod
    def stamp_time():
        now = datetime.now()
        return f'{now.hour:02d}:{now.minute:02d}'

    @staticmethod
    def stamp():
        return f'{App.stamp_date()}   ·   {App.stamp_time()}'

    # ------------------------------------------------------------- actions
    def sheets_for(self, book):
        """Sheets on duplex, the standard the shop prices by."""
        return papers(book['pages'])

    def price_for(self, book):
        """Hand-set price wins; otherwise sheets x the sheet rate."""
        key = book.get('key') or book.get('id')
        override = self.prices.get(key)
        if override:
            return override
        return self.sheets_for(book) * self.rate

    def record_sale(self, book, mode, price=None, copies=1):
        """Log a printed order: one row per order, with the copies and the total paid.

        One row keeps the day's takings and order count straight; the sheets stored are
        the paper actually used (per-copy sheets x copies).
        """
        copies = max(1, int(copies))
        sheets = papers(book['pages']) if mode == DUPLEX else book['pages']
        key = book.get('key') or book.get('id')
        # Same rule as the print centre quote: a hand-set price wins, else this mode's sheets.
        each = int(price) if price is not None else (self.prices.get(key) or sheets * self.rate)
        try:
            return self.catalog.add_sale(book['title'], sheets * copies, each * copies, mode=mode,
                                         pages=book['pages'],
                                         book_id=book.get('key') or book.get('id'),
                                         grade=book.get('grade', ''), copies=copies)
        except Exception:
            return None

    @staticmethod
    def sale_sheets(sale):
        """The paper a logged order used, worked out from the book's pages and the
        order's mode (store.sheets_of, where the reports work it out the same way)."""
        return store.sheets_of(sale)

    def set_price(self, book, price):
        key = book.get('key') or book.get('id')
        self.catalog.set_price(key, price)
        self.prices = self.catalog.prices()
        if price is None:
            self.prices.pop(key, None)

    def catalogue(self):
        """Every book the shop sells: the manifest rows, each marked with whether its PDF is here.

        The manifest is the catalogue; the library is what has been downloaded from it.
        Books added by hand (a PDF dropped in from the shop) are appended, so nothing hides.
        """
        library = {record['id']: record for record in self.books}
        rows = []
        for book in self.importer.books:
            row = dict(book)
            record = library.get(book['key'])
            row['present'] = record is not None
            if record is not None:
                # The file on disk is the truth: a replaced PDF brings its own page count.
                row['pages'] = record['pages']
            row['section'] = importer.section_label(book)
            rows.append(row)
        listed = {book['key'] for book in self.importer.books}
        for record in self.books:
            if record['id'] in listed:
                continue
            rows.append(dict(record, key=record['id'], present=True, section=record['grade'], stage='',
                             subject='', part='', variant='', track='', bytes=0, source_url='', note='',
                             edition=''))
        return rows

    def pages_for(self, book):
        """The page count to show: the library copy when there is one, else the manifest's."""
        record = self.record_for(book)
        return record['pages'] if record else book['pages']

    def record_for(self, book):
        """The library record behind a catalogue row, or None when its PDF is not downloaded."""
        key = book.get('key') or book.get('id')
        for record in self.books:
            if record['id'] == key:
                return record
        return None

    def filtered(self):
        rows = [b for b in self.catalogue() if self.filter_grade in (ALL, b['section'])]
        if self.filter_text.strip():
            rows = [b for b in rows if matches_query(b, self.filter_text)]
        return rows

    def search(self, query, limit=6):
        """The catalogue's answer to a half-typed name, for the home search pill."""
        if not search_words(query):
            return []
        return [book for book in self.catalogue() if matches_query(book, query)][:limit]

    def open_book(self, book, print_now=False):
        record = self.record_for(book)
        if record is None:
            # Not downloaded yet: bring the list up and start this one, so its progress
            # shows on the page he is already on instead of a separate download screen.
            self.route('books')
            page = self.pages.get('books')
            if page is not None:
                page.start(book)
            return
        for button in self.nav_buttons.values():
            button.setChecked(False)
        page = self.pages.get('viewer')
        if page is None:
            page = ViewerPage(self)
            self.pages['viewer'] = page
            self.stack.addWidget(page)
        page.show_book(record)
        self.stack.setCurrentWidget(page)
        self.current = 'viewer'

    def go_books(self):
        self.route('books')

    def save_settings(self, rate, theme_name):
        self.catalog.settings(rate, theme_name)
        self.rate, self.theme_name = rate, theme_name
        self.apply_theme()
        self.rebuild_pages()

    def rebuild_pages(self):
        """Drop the cached pages so every widget is built with the new palette."""
        current = getattr(self, 'current', 'home')
        for page in self.pages.values():
            self.stack.removeWidget(page)
            page.setParent(None)
            page.deleteLater()
        self.pages = {}
        self.route('books' if current == 'viewer' else current)


class BarItem(QFrame):
    """One footer segment: a rounded panel with a hairline border, the glyph on the
    leading side and its word after it, so every segment reads icon then label from
    the right the way the nav does."""

    def __init__(self, glyph, colors, on_click=None, widget=None, text=''):
        super().__init__()
        self.on_click = on_click
        self.setObjectName('FootLink' if on_click is not None else 'FootPanel')
        self.setFixedHeight(44)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(8)
        row.addWidget(icon_label(glyph, 17, colors['muted']))
        self.text = widget if widget is not None else label(text, 'Muted')
        row.addWidget(self.text)
        if on_click is not None:
            self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if self.on_click is not None and event.button() == Qt.LeftButton:
            self.on_click()
        super().mousePressEvent(event)


class SearchRow(QPushButton):
    """One live result under the home search: the book, and the shelf it sits on."""

    def __init__(self, book, on_click):
        super().__init__()
        self.setObjectName('SearchRow')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(58)
        self.setLayoutDirection(Qt.RightToLeft)
        inner = QVBoxLayout(self)
        inner.setContentsMargins(14, 7, 14, 7)
        inner.setSpacing(0)
        title = label(book['title'], 'SearchTitle', align=Qt.AlignLeft)
        meta = label(book['section'], 'SearchMeta', align=Qt.AlignLeft)
        for item in (title, meta):
            item.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        inner.addWidget(title)
        inner.addWidget(meta)
        self.clicked.connect(lambda: on_click(book))


class SearchPopup(QFrame):
    """The result list that drops under the pill while he types."""

    def __init__(self, page):
        super().__init__(page.window())
        self.page = page
        self.setObjectName('SearchPopup')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(7, 7, 7, 7)
        self.box.setSpacing(2)
        shadow(self, 34, 12)
        self.rows = []
        self.index = -1
        self.hide()

    def restyle(self):
        colors = self.page.app.colors
        self.setStyleSheet(theme.scale_qss(f"""
            QFrame#SearchPopup {{ background: {colors['panel']}; border: 1px solid {colors['edge']};
                                   border-radius: 20px; }}
            QPushButton#SearchRow {{ background: transparent; border: 1px solid transparent;
                                     border-radius: 14px; text-align: right; }}
            QPushButton#SearchRow:hover, QPushButton#SearchRow[active="true"] {{
                background: {colors['hover']}; border-color: {colors['edge']}; }}
            QLabel#SearchTitle {{ color: {colors['text']}; font-size: 14px; }}
            QLabel#SearchMeta {{ color: {colors['muted']}; font-size: 11px; }}
            QPushButton#SearchMore {{ background: transparent; border: none; color: {colors['accent']};
                                      font-size: 12px; text-align: center; }}
            QPushButton#SearchMore:hover {{ color: {colors['text']}; }}
        """))

    def show_results(self, results, corner, width, total=None):
        while self.box.count():
            item = self.box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.rows = []
        for book in results:
            row = SearchRow(book, self.page.choose)
            self.box.addWidget(row)
            self.rows.append(row)
        if total is not None and total > len(self.rows):
            more = QPushButton(f'عرض كل النتائج ({total})')
            more.setObjectName('SearchMore')
            more.setCursor(Qt.PointingHandCursor)
            more.setFixedHeight(36)
            more.clicked.connect(self.page.show_all)
            self.box.addWidget(more)
        if not self.rows:
            self.hide()
            return
        self.index = 0
        self.restyle()
        self.mark()
        self.setFixedWidth(max(320, width))
        self.adjustSize()
        self.move(corner)
        self.show()
        self.raise_()

    def mark(self):
        for position, row in enumerate(self.rows):
            row.setProperty('active', position == self.index)
            row.style().unpolish(row)
            row.style().polish(row)

    def move_by(self, delta):
        if not self.rows:
            return
        self.index = (self.index + delta) % len(self.rows)
        self.mark()

    def pick(self):
        if 0 <= self.index < len(self.rows):
            return self.rows[self.index]
        return None


class HomePage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 14, 14, 10)
        box.setSpacing(12)
        self.hero = Hero(self.search_books, light=app.theme_name == 'light', variant=HERO_STYLE,
                         on_type=self.typed)
        box.addWidget(self.hero, 1)
        # one passive line after a silent update, gone on its own: nothing to press
        self.updated_note = label('', 'Muted', align=Qt.AlignCenter)
        self.updated_note.hide()
        box.addWidget(self.updated_note)
        # the same place says it out loud when the update could not be installed
        self.update_warn = label('', 'CardTitle', align=Qt.AlignCenter, wrap=True)
        self.update_warn.hide()
        box.addWidget(self.update_warn)
        self.popup = None
        tiles = QHBoxLayout()
        tiles.setContentsMargins(0, 0, 0, 0)
        tiles.setSpacing(12)
        # right to left: الرئيسية، الأقسام، قائمة الكتب، الطباعة، المبيعات
        specs = [('الرئيسية', 'home', 'home'), ('الأقسام', 'grid', 'categories'),
                 ('قائمة الكتب', 'book', 'books'), ('الطباعة', 'printer', 'print'),
                 ('المبيعات', 'cart', 'sales')]
        for text, glyph, target in specs:
            tile = Tile(text, glyph, app.colors, checked=target == 'home',
                        light=app.theme_name == 'light')
            glow = QGraphicsDropShadowEffect(tile)
            if target == 'home':
                # the active card carries the accent glow that spills past its edge
                glow.setBlurRadius(46)
                glow.setOffset(0, 2)
                glow.setColor(QColor(214, 40, 96, 190 if app.theme_name != 'light' else 120))
            else:
                glow.setBlurRadius(54)
                glow.setOffset(0, 12)
                glow.setColor(QColor(0, 0, 0, 130 if app.theme_name != 'light' else 52))
            tile.setGraphicsEffect(glow)
            tile.clicked.connect(lambda _=False, t=target: app.route(t))
            tiles.addWidget(tile, 1)
        box.addLayout(tiles)
        box.addWidget(GlowRule())
        box.addWidget(self.build_bar())

    def show_updated(self, version):
        """Say the new version for a few seconds, then take the line away again."""
        self.updated_note.setText(f'تم التحديث إلى {version}')
        self.updated_note.show()
        QTimer.singleShot(9000, self.updated_note.hide)

    def show_update_failed(self, message):
        """The update did not install: one sentence, no dialog, gone in a while."""
        self.update_warn.setText(message)
        self.update_warn.show()
        QTimer.singleShot(15000, self.update_warn.hide)

    @staticmethod
    def divider():
        line = QFrame()
        line.setObjectName('Sep')
        line.setFixedSize(1, 22)
        return line

    def build_bar(self):
        app = self.app
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.date = label(app.stamp_date(), 'Muted')
        self.clock = label(app.stamp_time(), 'Muted')
        # right to left: the clock, then the date, then حول البرنامج، then الإعدادات
        row.addWidget(BarItem('clock', app.colors, widget=self.clock))
        row.addWidget(BarItem('calendar', app.colors, widget=self.date))
        row.addStretch(1)
        for text, glyph, target in [('حول البرنامج', 'info', 'about'), ('الإعدادات', 'gear', 'settings')]:
            row.addWidget(BarItem(glyph, app.colors, on_click=lambda t=target: app.route(t),
                                  text=text))
        return bar

    def ensure_popup(self):
        if self.popup is None:
            self.popup = SearchPopup(self)
            field = self.hero.search
            field.moved.connect(lambda step: self.popup.move_by(step))
            field.chosen.connect(self.chosen)
            field.dismissed.connect(lambda: self.popup.hide())
        return self.popup

    def typed(self, text):
        """Every keystroke searches the catalogue; the list opens under the pill."""
        popup = self.ensure_popup()
        if not text.strip():
            popup.hide()
            return
        field = self.hero.search
        corner = field.mapTo(self.window(), QPoint(0, field.height() + 8))
        # only as many rows as fit under the pill, so the list never runs off the window
        room = self.window().height() - corner.y() - 18
        shown = max(1, min(6, (room - 40) // 58))
        found = self.app.search(text, 200)
        popup.show_results(found[:shown], corner, field.width(), total=len(found))

    def choose(self, book):
        self.ensure_popup().hide()
        self.hero.search.clear()
        self.app.open_book(book)

    def chosen(self):
        popup = self.ensure_popup()
        row = popup.pick() if popup.isVisible() else None
        if row is not None:
            row.click()
            return
        self.search_books(self.hero.search.text())

    def show_all(self):
        self.search_books(self.hero.search.text())

    def search_books(self, text):
        self.app.filter_text = text
        self.app.page = 0
        if self.popup is not None:
            self.popup.hide()
        self.app.route('books')

    def hideEvent(self, event):
        if self.popup is not None:
            self.popup.hide()
        super().hideEvent(event)

    def refresh(self):
        pass


class ManageDialog(QDialog):
    """إدارة الكتب: add a new PDF, or replace one book's file in place.

    Replacing keeps the book's id, title and shelf, so its place in the list and any
    hand-set price stay put; only the file, the page count and everything derived from
    it (sheets, computed price) change.
    """

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.source = None
        self.setObjectName('DialogRoot')
        self.setWindowTitle('إدارة الكتب')
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        box.addWidget(label('إدارة الكتب', 'H2', align=Qt.AlignLeft))
        box.addWidget(label('أضف كتاباً جديداً، أو استبدل ملف كتاب موجود بالكامل.', 'Muted', align=Qt.AlignLeft))
        box.addSpacing(6)

        box.addWidget(label('الكتاب', 'CardTitle', align=Qt.AlignLeft))
        self.book_box = QComboBox()
        self.book_box.addItem('كتاب جديد', '')
        for record in app.books:
            self.book_box.addItem(f"{record['title']}  ·  {record['grade']}", record['id'])
        self.book_box.currentIndexChanged.connect(self.pick_book)
        box.addWidget(self.book_box)

        self.grade_label = label('الصف (للكتاب الجديد)', 'Muted', align=Qt.AlignLeft)
        box.addWidget(self.grade_label)
        self.grade_box = QComboBox()
        self.grade_box.addItems([entry['grade'] for entry in app.sections] or [DEFAULT_GRADE])
        box.addWidget(self.grade_box)

        box.addSpacing(4)
        choose = QPushButton('اختيار ملف PDF')
        choose.setObjectName('Ghost')
        choose.clicked.connect(self.pick_file)
        box.addWidget(choose)
        self.file_label = label('ما اخترت ملف بعد', 'Muted', align=Qt.AlignLeft, wrap=True)
        box.addWidget(self.file_label)

        box.addWidget(label('سعر يدوي لهذا الكتاب (اتركه فاضي حتى ينحسب من الأوراق)',
                            'Muted', align=Qt.AlignLeft))
        self.price_box = QLineEdit()
        self.price_box.setPlaceholderText('تلقائي')
        box.addWidget(self.price_box)

        self.summary = label('', 'CardTitle', align=Qt.AlignLeft)
        box.addWidget(self.summary)
        box.addStretch(1)

        buttons = QHBoxLayout()
        save = QPushButton('حفظ')
        save.setMinimumSize(120, 38)
        save.setObjectName('Brand')
        save.clicked.connect(self.save)
        cancel = QPushButton('إلغاء')
        cancel.setMinimumSize(110, 38)
        cancel.setObjectName('Ghost')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        box.addLayout(buttons)
        self.pick_book()

    def record(self):
        book_id = self.book_box.currentData()
        if not book_id:
            return None
        for record in self.app.books:
            if record['id'] == book_id:
                return record
        return None

    def pick_book(self):
        record = self.record()
        self.grade_box.setVisible(record is None)
        self.grade_label.setVisible(record is None)
        if record is None:
            self.price_box.clear()
            self.price_box.setEnabled(False)
            self.price_box.setPlaceholderText('السعر اليدوي للكتب الموجودة فقط')
        else:
            self.price_box.setEnabled(True)
            self.price_box.setPlaceholderText('تلقائي')
            manual = self.app.prices.get(record['id'])
            self.price_box.setText(str(manual) if manual else '')
        self.describe()

    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'اختر ملف PDF', str(Path.home()), 'PDF (*.pdf)')
        if path:
            self.set_source(Path(path))

    def set_source(self, path):
        self.source = Path(path)
        pages = importer.pdf_pages(self.source)
        self.file_label.setText(f'{self.source.name}  ·  {pages or 0} صفحة')
        self.describe()

    def describe(self):
        record = self.record()
        pages = importer.pdf_pages(self.source) if self.source else (record['pages'] if record else 0)
        if not pages:
            self.summary.setText('')
            return
        sheets = papers(pages)
        self.summary.setText(f'{pages:,} صفحة  ·  {sheets:,} ورقة  ·  '
                             f'السعر التلقائي {money(sheets * self.app.rate)}')

    def save(self):
        if self.source is None:
            QMessageBox.warning(self, 'ما اخترت ملف', 'اختر ملف PDF أولاً.')
            return
        pages = importer.pdf_pages(self.source) or 1
        record = self.record()
        text = self.price_box.text().strip().replace(',', '')
        try:
            if record is None:
                self.app.catalog.store(self.source, self.source.stem, self.grade_box.currentText(), pages)
            else:
                self.app.catalog.store(self.source, record['title'], record['grade'], pages,
                                       book_id=record['id'])
                self.app.set_price(record, int(text) if text else None)
        except ValueError:
            QMessageBox.warning(self, 'سعر غير صالح', 'اكتب السعر بأرقام فقط، أو اتركه فاضي.')
            return
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر الحفظ', str(error))
            return
        self.app.rate, self.app.theme_name, self.app.books = self.app.catalog.load()
        self.accept()


class BooksPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(12)
        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        self.tab = TabHeader('قائمة الكتب')
        self.count = self.tab.meta
        tab_row.addWidget(self.tab)
        box.addLayout(tab_row)

        tools = QHBoxLayout()
        tools.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText('ابحث في الكتب …')
        self.search.setFixedHeight(44)
        self.search.setFocusPolicy(Qt.ClickFocus)
        self.search.addAction(icons.icon('search', 17, app.colors['muted']), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.on_search)
        tools.addWidget(self.search, 1)
        self.grade = QComboBox()
        self.grade.addItems([ALL] + [entry['label'] for entry in app.sections])
        self.grade.setFixedHeight(44)
        self.grade.setFixedWidth(232)
        self.grade.currentTextChanged.connect(self.on_grade)
        tools.addWidget(self.grade)
        add = QPushButton()
        add.setIcon(icons.icon('plus', 16, app.colors['text']))
        add.setObjectName('Ghost')
        add.setFixedSize(44, 44)
        add.setToolTip('إضافة كتاب PDF')
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add_book)
        tools.addWidget(add)
        box.addLayout(tools)

        # the bulk download lives here now: one control, the same progress and resume
        download = QFrame()
        download.setObjectName('Panel')
        strip = QHBoxLayout(download)
        strip.setContentsMargins(14, 7, 14, 7)
        strip.setSpacing(10)
        self.dl_start = QPushButton('تنزيل الكتب الناقصة')
        self.dl_start.setObjectName('Brand')
        self.dl_start.setFixedHeight(34)
        self.dl_start.setCursor(Qt.PointingHandCursor)
        self.dl_start.clicked.connect(lambda: self.start())
        strip.addWidget(self.dl_start)
        self.dl_stop = QPushButton('إيقاف')
        self.dl_stop.setObjectName('Ghost')
        self.dl_stop.setFixedHeight(34)
        self.dl_stop.setCursor(Qt.PointingHandCursor)
        self.dl_stop.clicked.connect(lambda: self.app.importer.cancel.set())
        self.dl_stop.hide()
        strip.addWidget(self.dl_stop)
        self.dl_state = label('', 'Muted', align=Qt.AlignLeft)
        strip.addWidget(self.dl_state, 1)
        self.dl_bar = QProgressBar()
        self.dl_bar.setTextVisible(False)
        self.dl_bar.setFixedHeight(8)
        self.dl_bar.setFixedWidth(190)
        strip.addWidget(self.dl_bar)
        box.addWidget(download)

        self.grid_host = QWidget()
        # fixed here rather than inherited: the grid must read right to left even when
        # the page is first built before the window has shown
        self.grid_host.setLayoutDirection(Qt.RightToLeft)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setSpacing(GAP)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.grid_host)
        box.addWidget(self.scroll, 1)
        self.shape = (0, 0, 0, 0)
        self.downloaded = -1
        self.empty = label('لا توجد كتب مطابقة للبحث', 'Muted', align=Qt.AlignCenter)
        self.empty.hide()
        box.addWidget(self.empty)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.pager_row = QHBoxLayout()
        self.pager_row.setDirection(QBoxLayout.RightToLeft)
        self.pager_row.setSpacing(6)
        footer.addLayout(self.pager_row)
        box.addLayout(footer)
        self.fill()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick_download)
        self.timer.start(600)
        self.tick_download()

    def start(self, only=None):
        """Download the missing books, or one book when a card asks for it."""
        downloader = self.app.importer
        if downloader.running:
            return
        if only is not None:
            key = only.get('key') or only.get('id')
            only = next((b for b in downloader.books if b['key'] == key), None)
            if only is None:
                return
        present = downloader.present()
        queue = [only] if only else [b for b in downloader.books if b['key'] not in present]
        if not queue:
            self.tick_download()
            return
        downloader.cancel.clear()
        downloader.running = True
        downloader.progress = {}
        threading.Thread(target=self.worker, args=(queue,), daemon=True).start()
        self.tick_download()

    def worker(self, queue):
        downloader = self.app.importer
        try:
            for book in queue:
                if downloader.cancel.is_set():
                    break
                key = book['key']
                downloader.progress[key] = (downloader.partial_bytes(book), book['bytes'])
                try:
                    downloader.fetch(
                        book, lambda got, total, k=key: downloader.progress.__setitem__(k, (got, total)))
                except importer.Cancelled:
                    break
                except Exception as error:
                    downloader.fail(book, str(error))
                finally:
                    downloader.progress.pop(key, None)
        finally:
            downloader.running = False
            self.app.rate, self.app.theme_name, self.app.books = self.app.catalog.load()

    def tick_download(self):
        """The library's state, kept on this page: progress, the current book, any error."""
        downloader = self.app.importer
        try:
            present = downloader.present()
        except Exception:
            return          # the data folder is being moved or restored; the next tick recovers
        total = len(downloader.books)
        done = sum(1 for book in downloader.books if book['key'] in present)
        running = downloader.running
        self.dl_bar.setValue(int(100 * done / max(1, total)))
        self.dl_stop.setVisible(running)
        self.dl_start.setEnabled(not running)
        if running:
            active = next((b for b in downloader.books if downloader.progress.get(b['key'])), None)
            if active is not None:
                got, want = downloader.progress[active['key']]
                self.dl_state.setText(f"جاري التنزيل: {elide(active['title'], 30)}  ·  "
                                      f"{int(100 * got / max(1, want))}%")
            else:
                self.dl_state.setText(f'جاري التنزيل  ·  {done:,} من {total:,} كتاب')
        else:
            failed = [b for b in downloader.books
                      if downloader.status(b, present) == 'failed']
            if failed:
                self.dl_state.setText(f"تعذّر تنزيل «{elide(failed[0]['title'], 26)}»  ·  "
                                      f"{elide(downloader.error_for(failed[0]), 44)}")
            elif done < total:
                self.dl_state.setText(f'{done:,} من {total:,} كتاب في المكتبة  ·  '
                                      f'الباقي {total - done:,}')
            else:
                self.dl_state.setText(f'كل الكتب موجودة  ·  {done:,} من {total:,}')
        if done != self.downloaded:
            self.downloaded = done
            if not running:
                self.fill()

    def on_search(self, text):
        self.app.filter_text = text
        self.app.page = 0
        self.fill()

    def on_grade(self, text):
        self.app.filter_grade = text
        self.app.page = 0
        self.fill()

    def add_book(self):
        dialog = ManageDialog(self.app, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.app.prices = self.app.catalog.prices()
            self.fill()

    def metrics(self):
        """How many cards fit right now, and how big each one is."""
        viewport = self.scroll.viewport().size()
        width = max(320, viewport.width())
        height = max(240, viewport.height())
        # one column per 150px of room: six across at the default window, more when wider
        columns = max(4, min(8, width // 150))
        card_w = (width - GAP * (columns - 1)) // columns
        rows = max(1, min(3, (height + GAP) // 250))
        card_h = (height - GAP * (rows - 1)) // rows
        # keep the card close to its cover's proportions, so the cover is not floating
        # in a tall empty box
        card_h = min(card_h, round(card_w * 1.4) + 158)
        card_h = min(420, max(235, card_h))
        # never taller than the room a row actually has, or the bottom row is sliced
        card_h = min(card_h, (height - GAP * (rows - 1)) // rows)
        return columns, rows, card_w, card_h

    def fill(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        rows = self.app.filtered()
        columns, rows_per_page, card_w, card_h = self.metrics()
        self.shape = (columns, rows_per_page, card_w, card_h)
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, 0)
        for column in range(columns):
            self.grid.setColumnStretch(column, 1)
        per_page = columns * rows_per_page
        total_pages = max(1, math.ceil(len(rows) / per_page))
        self.app.page = min(max(0, self.app.page), total_pages - 1)
        start = self.app.page * per_page
        for index, book in enumerate(rows[start:start + per_page]):
            card = BookCard(self.app, book, self.app.open_book, card_w, card_h)
            self.grid.addWidget(card, index // columns, index % columns)
        self.empty.setVisible(not rows)
        self.count.setText(f'عدد الكتب: {len(rows):,}')
        while self.pager_row.count():
            item = self.pager_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        first = max(0, min(self.app.page - 2, total_pages - 5))
        for label_text, target, enabled, active in (
                ('›', self.app.page - 1, self.app.page > 0, False),
                *[(str(number + 1), number, True, number == self.app.page)
                  for number in reversed(range(first, min(total_pages, first + 5)))],
                ('‹', self.app.page + 1, self.app.page + 1 < total_pages, False)):
            button = QPushButton(label_text)
            button.setObjectName('Pager')
            button.setCheckable(active)
            button.setChecked(active)
            button.setEnabled(enabled)
            button.setFixedSize(36, 36)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, t=target: self.go(t))
            self.pager_row.addWidget(button)

    def go(self, page):
        self.app.page = page
        self.fill()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # a wider or taller window carries more books per page
        self.sync_shape()

    def sync_shape(self):
        # any change in the card size, not only in the count, rebuilds the page: a
        # taller window with the same number of rows used to keep the old card height
        if self.metrics() != self.shape:
            self.fill()

    def showEvent(self, event):
        super().showEvent(event)
        # the first fill happens before the page has its real size; settle it once the
        # layout has run, and once more right after
        self.sync_shape()
        QTimer.singleShot(0, self.sync_shape)

    def refresh(self):
        self.search.setText(self.app.filter_text)
        self.grade.setCurrentText(self.app.filter_grade)
        self.fill()


class StageCard(QFrame):
    """One shelf on الأقسام: its books, their pages, and what the whole shelf costs.

    The total is the sum of app.price_for() over the shelf's books, so it always agrees
    with the price he sees when he opens any book from it.
    """

    def __init__(self, app, entry, count, pages, total, on_pick, height=122):
        super().__init__()
        self.setObjectName('Card')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(height)
        shadow(self, 22, 6)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 10, 16, 10)
        outer.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        # the glyph is pink: gold is for prices only
        top.addWidget(icon_label('grid', 22, app.colors['pink']))
        column = QVBoxLayout()
        column.setSpacing(1)
        title = label(entry['label'], 'CardTitle', align=Qt.AlignLeft)
        title.setMinimumHeight(QFontMetrics(title.font()).lineSpacing() + 2)
        column.addWidget(title)
        column.addWidget(label(entry['stage'], 'Muted', align=Qt.AlignLeft))
        top.addLayout(column, 1)
        view = QPushButton('عرض الكتب')
        view.setObjectName('Ghost')
        view.setIcon(icons.icon('eye', 16, app.colors['text']))
        view.setIconSize(QSize(16, 16))
        view.setCursor(Qt.PointingHandCursor)
        view.setFixedHeight(34)
        view.clicked.connect(lambda _=False, g=entry['label']: on_pick(g))
        top.addWidget(view)
        outer.addLayout(top)
        # a hairline, not a second panel: the figures sit on the card itself, so the
        # card is one surface with one edge
        line = QFrame()
        line.setObjectName('Sep')
        line.setFixedHeight(1)
        outer.addWidget(line)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        for caption, value, gold in (('عدد الكتب', f'{count:,}', False),
                                     ('مجموع الصفحات', f'{pages:,}', False),
                                     ('السعر الكلي', money(total), True)):  # never elided
            cell = QVBoxLayout()
            cell.setSpacing(1)
            cell.addWidget(label(caption, 'FieldLabel', align=Qt.AlignLeft))
            if gold:
                cell.addWidget(money_parts(value, 'CardPrice'))
            else:
                # a digits-only label laid out left-aligned sits at the left edge of
                # its cell, so the figure is pinned right: every value starts from the right
                cell.addWidget(label(value, 'CardName', align=Qt.AlignRight))
            row.addLayout(cell, 1)
        outer.addLayout(row)
        self.mousePressEvent = lambda _event: on_pick(entry['label'])


class CategoriesPage(QWidget):
    """The shelves of the catalogue: every grade, and متميزين as its own shelf.

    Reads right to left from الأول الابتدائي, in the catalogue's own order, and drops to
    one column when the window is narrow so no name or figure is ever cut.
    """

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.columns = 0
        self.card_h = 0
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('الأقسام', 'اختر الصف حتى تشوف كتبه'))
        self.host = QWidget()
        self.host.setLayoutDirection(Qt.RightToLeft)
        self.grid = QGridLayout(self.host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.host)
        box.addWidget(self.scroll, 1)
        self.rebuild()

    def fit_height(self):
        """The card height that lets a whole number of rows fill the window.

        A fixed height left the last row cut in half at the bottom edge; sizing the
        cards to the room means the row ends where the window ends, and whatever
        does not fit is one scroll away, whole.
        """
        gap = 12
        room = self.scroll.viewport().height()
        if room < 200:
            return 122
        rows = max(1, (room + gap) // (122 + gap))
        return max(122, (room - gap * (rows - 1)) // rows)

    def rebuild(self):
        columns = 2 if self.scroll.viewport().width() >= 820 else 1
        height = self.fit_height()
        if columns == self.columns and height == self.card_h:
            return
        self.columns = columns
        self.card_h = height
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        totals = {}
        for book in self.app.catalogue():
            bucket = totals.setdefault(book['section'], [0, 0, 0])
            bucket[0] += 1
            bucket[1] += self.app.pages_for(book)
            bucket[2] += self.app.price_for(book)
        for index, entry in enumerate(self.app.sections):
            count, pages, total = totals.get(entry['label'],
                                             [entry['count'], entry['pages'], 0])
            card = StageCard(self.app, entry, count, pages, total, self.pick,
                             height=self.card_h)
            # column 0 is the rightmost in this RTL layout, so the first shelf leads
            self.grid.addWidget(card, index // columns, index % columns)
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, 0)
        for column in range(columns):
            self.grid.setColumnStretch(column, 1)
        # no stretching phantom row: it made the page taller than the window, which is
        # what put the scroll bar over the cards and sliced the last row

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.rebuild()

    def showEvent(self, event):
        super().showEvent(event)
        self.rebuild()

    def pick(self, grade):
        self.app.filter_grade = grade
        self.app.page = 0
        self.app.route('books')

    def refresh(self):
        self.columns = 0
        self.rebuild()


class ViewerPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.book = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(8)
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        details = QFrame()
        details.setObjectName('Panel')
        details.setFixedWidth(288)
        shadow(details, 24, 6)
        side = QVBoxLayout(details)
        side.setContentsMargins(16, 14, 16, 14)
        side.setSpacing(6)
        side.addWidget(label('تفاصيل الكتاب', 'H2', align=Qt.AlignLeft))
        side.addSpacing(6)
        self.rows = {}
        for key, text in [('title', 'اسم الكتاب'), ('grade', 'المرحلة'), ('sheets', 'عدد الأوراق'),
                          ('price', 'السعر')]:
            holder = QFrame()
            holder.setObjectName('Inset')
            inner = QVBoxLayout(holder)
            inner.setContentsMargins(12, 8, 12, 8)
            inner.setSpacing(2)
            inner.addWidget(label(text, 'FieldLabel', align=Qt.AlignLeft))
            value = label('', 'DetailPrice' if key == 'price' else 'CardTitle', align=Qt.AlignLeft)
            inner.addWidget(value)
            side.addWidget(holder)
            self.rows[key] = value
        edit = QPushButton('تعديل سعر هذا الكتاب')
        edit.setObjectName('Ghost')
        edit.setFixedHeight(30)
        edit.setCursor(Qt.PointingHandCursor)
        edit.clicked.connect(self.edit_price)
        side.addWidget(edit)
        side.addStretch(1)
        printer = QPushButton('طباعة الكتاب')
        printer.setObjectName('Brand')
        printer.setIcon(icons.icon('printer', 16, '#FFFFFF'))
        printer.setToolTip('يطبع الكتاب فوراً: نسخة واحدة، وطريقة الطباعة المختارة في مركز الطباعة')
        printer.clicked.connect(self.print_book)
        side.addWidget(printer)
        self.print_button = printer
        closer = QPushButton('إغلاق')
        closer.setObjectName('Ghost')
        closer.clicked.connect(lambda: app.route('books'))
        side.addWidget(closer)
        box.addWidget(details)
        centre = QFrame()
        centre.setObjectName('Panel')
        middle = QVBoxLayout(centre)
        middle.setContentsMargins(10, 10, 10, 10)
        middle.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        toolbar.addWidget(icon_label('pages', 20, app.colors['muted']))
        toolbar.addStretch(1)

        def step(glyph, slot, width=38, turn=False):
            button = QPushButton()
            button.setObjectName('Page')
            mark = icons.pixmap(glyph, 20, app.colors['text'])
            if turn:                      # the same chevron, pointing the other way
                mark = mark.transformed(QTransform().rotate(180))
            button.setIcon(QIcon(mark))
            button.setIconSize(QSize(20, 20))
            button.setFixedSize(width, 38)
            button.clicked.connect(slot)
            return button

        # page navigation group, then a rule, then the zoom group
        toolbar.addWidget(step('chevron', lambda: self.turn(-1)))
        self.page_label = label('1 / 1', 'Muted')
        self.page_label.setFixedWidth(74)
        self.page_label.setAlignment(Qt.AlignCenter)
        toolbar.addWidget(self.page_label)
        toolbar.addWidget(step('chevron', lambda: self.turn(1), turn=True))
        rule = QFrame()
        rule.setObjectName('Sep')
        rule.setFixedSize(1, 22)
        toolbar.addSpacing(6)
        toolbar.addWidget(rule)
        toolbar.addSpacing(6)
        toolbar.addWidget(step('minus', lambda: self.zoom(-10), 42))
        self.zoom_label = label('100%', 'Muted')
        self.zoom_label.setFixedWidth(56)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        toolbar.addWidget(self.zoom_label)
        toolbar.addWidget(step('plus', lambda: self.zoom(10), 42))
        middle.addLayout(toolbar)
        self.stage = QLabel()
        self.stage.setAlignment(Qt.AlignCenter)
        self.stage.setStyleSheet(f'background: {app.colors["inset"]}; border-radius: 16px;')
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.stage)
        self.scroll = scroll
        middle.addWidget(scroll, 1)
        box.addWidget(centre, 1)
        thumbs = QFrame()
        thumbs.setObjectName('Panel')
        thumbs.setFixedWidth(126)
        column = QVBoxLayout(thumbs)
        column.setContentsMargins(9, 14, 9, 9)
        column.setSpacing(8)
        column.addWidget(label('الصفحات', 'Muted', align=Qt.AlignCenter))
        # One thumbnail per page, in a scrolling rail, each page rendered when it scrolls
        # into view. The rail used to be built with a fixed three slots and only ever
        # filled those three, which is why a 76-page book showed three thumbnails; and
        # filling every slot up front would render the whole book at once on a shop PC.
        self.rail_scroll = QScrollArea()
        self.rail_scroll.setFrameShape(QFrame.NoFrame)
        self.rail_scroll.setWidgetResizable(True)
        self.rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.rail_scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget '
                                       '{ background: transparent; border: none; }')
        self.rail = QWidget()
        self.rail_box = QVBoxLayout(self.rail)
        self.rail_box.setContentsMargins(0, 0, 0, 0)
        self.rail_box.setSpacing(8)
        self.rail_box.addStretch(1)
        self.rail_scroll.setWidget(self.rail)
        self.rail_scroll.verticalScrollBar().valueChanged.connect(self.fill_thumbs)
        self.thumbs = []
        column.addWidget(self.rail_scroll, 1)
        box.addWidget(thumbs)
        outer.addWidget(row, 1)
        # the print strip runs the whole width under the three panels, so its sentence
        # never has to be cut short in a narrow window
        self.print_status = PrintStatus(app.colors['accent'])
        self.print_status.stop.clicked.connect(self.stop_print)
        outer.addWidget(self.print_status)
        self.index = 0
        self.zoom_level = 100
        self.printing = False
        self.printing_book = None
        self.worker = None
        self.sender = None
        self.printer = None
        self.print_path = ''

    def show_book(self, book):
        self.book = book
        self.index = 0
        sheets = papers(book['pages'])
        self.rows['title'].setText(book['title'])
        self.rows['grade'].setText(book['grade'])
        self.rows['sheets'].setText(f"{sheets:,} ورقة  ·  {book['pages']:,} صفحة")
        self.rows['price'].setText(money(self.app.price_for(book)))
        self.build_rail(book['pages'])
        QTimer.singleShot(0, self.fill_thumbs)
        if not self.printing:               # a job in flight keeps its own strip
            self.print_status.timer.stop()
            self.print_status.hide()
        self.draw()

    def build_rail(self, pages):
        """One thumbnail slot per page; the pages themselves are drawn on demand."""
        for item in self.thumbs:
            self.rail_box.removeWidget(item['holder'])
            item['holder'].setParent(None)
            item['holder'].deleteLater()
        self.thumbs = []
        for number in range(max(1, pages)):
            holder = QFrame()
            holder.setObjectName('Inset')
            cell = QVBoxLayout(holder)
            cell.setContentsMargins(5, 5, 5, 5)
            cell.setSpacing(3)
            shot = QLabel()
            shot.setFixedHeight(88)
            shot.setAlignment(Qt.AlignCenter)
            cell.addWidget(shot)
            cell.addWidget(label(str(number + 1), 'Muted', align=Qt.AlignCenter))
            self.rail_box.insertWidget(self.rail_box.count() - 1, holder)
            self.thumbs.append({'holder': holder, 'shot': shot, 'page': number, 'done': False})
        self.rail_scroll.verticalScrollBar().setValue(0)

    def fill_thumbs(self):
        """Render the thumbnails near the visible part of the rail, and only those."""
        if not self.book or not self.thumbs:
            return
        path = self.app.catalog.path(self.book)
        top = self.rail_scroll.verticalScrollBar().value()
        height = self.rail_scroll.viewport().height()
        for item in self.thumbs:
            if item['done']:
                continue
            holder = item['holder']
            y = holder.y()
            if y + holder.height() < top - 80 or y > top + height + 80:
                continue
            pix = page_pixmap(path, item['page'], 190)
            item['shot'].setPixmap(pix.scaled(104, 86, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                                   if not pix.isNull() else QPixmap())
            item['done'] = True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self.fill_thumbs)

    def draw(self):
        if not self.book:
            return
        path = self.app.catalog.path(self.book)
        room = max(260, self.scroll.viewport().width() - 26)
        width = int(room * self.zoom_level / 100)
        pix = page_pixmap(path, self.index, width)
        if pix.isNull():
            self.stage.setText('ما تعذّر عرض الصفحة')
        else:
            room_height = max(200, self.scroll.viewport().height() - 20)
            shown = pix.scaled(width, room_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.stage.setPixmap(shown)
        self.page_label.setText(f"{self.index + 1} / {self.book['pages']}")
        self.zoom_label.setText(f'{self.zoom_level}%')

    def zoom(self, delta):
        self.zoom_level = min(220, max(40, self.zoom_level + delta))
        self.draw()

    def turn(self, delta):
        if not self.book:
            return
        self.index = min(max(0, self.index + delta), self.book['pages'] - 1)
        self.draw()

    def edit_price(self):
        """A hand-set price for this book; the sheet rate prices the rest."""
        if not self.book:
            return
        current = self.app.price_for(self.book)
        value, ok = QInputDialog.getInt(self, 'سعر الكتاب', f"سعر «{self.book['title']}» بالدينار:",
                                        current, 1, 10_000_000, 250)
        if not ok:
            return
        computed = self.app.sheets_for(self.book) * self.app.rate
        try:
            self.app.set_price(self.book, None if value == computed else value)
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر الحفظ', str(error))
            return
        self.rows['price'].setText(money(self.app.price_for(self.book)))

    # -------------------------------------------------------- direct print
    def direct_printer(self, book):
        """The printer a direct print uses: the Windows default, one copy, print-centre mode.

        Named in one place so the rule is easy to read: A4 with the app's
        portrait/landscape choice, the same duplex setting the print centre would
        send, and a single copy.
        """
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(book['title'])
        paper_setup(printer, self.app.catalog.path(book))
        printer.setDuplex(duplex_mode(self.app.mode))
        printer.setCopyCount(1)
        return printer

    def print_book(self):
        """Print this book from here, with the print centre's defaults.

        One copy, the mode the print centre is set to, the same price rule and the
        same sales row a print-centre job writes. Nothing else opens: the job runs
        in this window with its own progress strip, and مركز الطباعة stays for
        changing copies or single/double sided printing.
        """
        book = self.book
        if book is None or self.printing:
            return
        path = self.app.catalog.path(book)
        if not Path(path).exists():
            self.print_status.fail('ما لقيت ملف هذا الكتاب على هذا الجهاز. نزّله من قائمة الكتب.')
            return
        printer = self.direct_printer(book)
        # a real print job needs a named printer; a file output (PDF) has none
        if (printer.outputFormat() == QPrinter.OutputFormat.NativeFormat
                and not printer.printerName()):
            self.print_status.fail('ما في طابعة معرّفة على هذا الجهاز. عرّفها من ويندوز وبعدين أعد المحاولة.')
            return
        self.print_path = str(path)
        self.printing_book = book          # the book this job is for, even if he browses on
        self.printer = printer
        self.printing = True
        self.print_button.setEnabled(False)
        pages = self.cached_pages(self.print_path)
        if pages:
            self.print_status.start('الكتاب محضّر من طبعة سابقة، جاري الإرسال…')
            self.start_sending(pages)
            return
        self.print_status.start('جاري تحضير الصفحات للطباعة…')
        self.worker = PrintWorker(self.print_path, parent=self)
        self.worker.progress.connect(self.on_page_rendered)
        self.worker.ready.connect(lambda pages: self.start_sending(pages, fresh=True))
        self.worker.failed.connect(self.on_print_failed)
        self.worker.start()

    def on_page_rendered(self, done, total):
        if not self.printing:               # a page landing after a stop says nothing
            return
        self.print_status.page(done, total, f'تحضير الصفحات: {done:,} من {total:,}')

    def start_sending(self, pages, fresh=False):
        if not self.printing:
            return
        if not pages:
            self.on_print_failed('الكتاب ما فيه صفحات تنطبع.')
            return
        if fresh:
            self.keep_pages(self.print_path, pages)
        total = len(pages)
        self.print_status.page(0, total, f'إرسال إلى الطابعة: 0 من {total:,}')
        self.sender = PageSender(self.printer, pages, parent=self)
        self.sender.progress.connect(self.on_page_sent)
        self.sender.finished.connect(self.on_print_finished)
        self.sender.start()

    def on_page_sent(self, done, total):
        if not self.printing:
            return
        self.print_status.page(done, total, f'إرسال إلى الطابعة: {done:,} من {total:,}')

    def on_print_finished(self, ok, message):
        self.printing = False
        self.print_button.setEnabled(True)
        self.sender = None
        if not ok:
            # an empty message is a stop he asked for, not a printer fault
            if message:
                self.print_status.fail(f'تعذّرت الطباعة: {message}')
                QMessageBox.warning(self, 'تعذّرت الطباعة',
                                    f'ما انطبع الكتاب، والسبب:\n{message}')
            else:
                self.print_status.fail('توقفت الطباعة، ويمكن طلعت بعض الصفحات.')
            return
        copies = max(1, self.printer.copyCount()) if self.printer is not None else 1
        self.app.record_sale(self.printing_book, self.app.mode, copies=copies)
        self.print_status.done('تم الإرسال وسُجّل الطلب في المبيعات.')

    def on_print_failed(self, message):
        self.printing = False
        self.print_button.setEnabled(True)
        self.worker = None
        self.print_status.fail(f'تعذّرت الطباعة: {message}')
        QMessageBox.warning(self, 'تعذّرت الطباعة', f'ما انطبع الكتاب، والسبب:\n{message}')

    def stop_print(self):
        if not self.printing:
            return
        if self.worker is not None:
            self.worker.stopped = True
            self.worker.wait(3000)          # a page render, then it is out
            self.worker = None
        if self.sender is not None:
            self.sender.abort('')                 # its finished signal answers
            return
        self.printing = False
        self.print_button.setEnabled(True)
        self.print_status.fail('توقفت الطباعة قبل الإرسال.')

    @staticmethod
    def cache_key(path):
        """The key print_book uses, so a direct print and the print centre share one cache."""
        try:
            stat = Path(path).stat()
            return f'{path}|{stat.st_size}|{int(stat.st_mtime)}'
        except OSError:
            return str(path)

    def cached_pages(self, path):
        cache = getattr(self.app, 'print_cache', None)
        if isinstance(cache, dict):
            return cache.get(self.cache_key(path))
        return None

    def keep_pages(self, path, pages):
        cache = getattr(self.app, 'print_cache', None)
        if isinstance(cache, dict):
            cache.clear()
            cache[self.cache_key(path)] = pages

    def refresh(self):
        pass


def render_page(path, index, dpi=PRINT_DPI):
    """One page as JPEG bytes, at the resolution the printer can show.

    A page is encoded once here and decoded again when it is painted, so a 200-page
    book never has to hold 200 raw bitmaps in memory.
    """
    document = pdfium.PdfDocument(str(path))
    page = document[index]
    bitmap = page.render(scale=dpi / 72)
    image = qimage_from_bitmap(bitmap)
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, 'JPEG', PRINT_QUALITY)
    buffer.close()
    return bytes(buffer.data())


def prepare_pages(path, dpi=PRINT_DPI):
    """Every page of the book, ready to print."""
    document = pdfium.PdfDocument(str(path))
    return [render_page(path, index, dpi) for index in range(len(document))]


class PrintPrep:
    """Renders a book off the UI thread so the window keeps painting while it works."""

    def __init__(self, path, dpi=PRINT_DPI):
        self.path = str(path)
        self.dpi = dpi
        self.pages = []
        self.done = 0
        self.total = 0
        self.error = ''
        self.cancelled = False
        self.finished = False
        try:
            self.total = len(pdfium.PdfDocument(self.path))
        except Exception as error:
            self.error = f'{error.__class__.__name__}: {error}'
            self.finished = True

    def run(self):
        pages = []
        try:
            document = pdfium.PdfDocument(self.path)
            for index in range(len(document)):
                if self.cancelled:
                    break
                pages.append(render_page(self.path, index, self.dpi))
                self.done = len(pages)
        except Exception as error:
            self.error = f'{error.__class__.__name__}: {error}'
        finally:
            self.pages = pages
            self.finished = True


class PrintProgress(QDialog):
    """A determinate progress window: which page, how many, and a stop control."""

    def __init__(self, title, parent=None, total=0):
        super().__init__(parent)
        self.setObjectName('DialogRoot')
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setModal(True)
        self.setFixedWidth(430)
        self.stopped = False
        self.timer = None
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(10)
        box.addWidget(label(title, 'H2', align=Qt.AlignLeft))
        self.line = label('', 'Muted', align=Qt.AlignLeft)
        box.addWidget(self.line)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        self.bar.setRange(0, 100)
        box.addWidget(self.bar)
        self.stop = QPushButton('إيقاف')
        self.stop.setObjectName('Ghost')
        self.stop.setFixedHeight(34)
        self.stop.setCursor(Qt.PointingHandCursor)
        self.stop.clicked.connect(self.cancel)
        box.addWidget(self.stop)
        self.set_page(0, total)

    def set_page(self, done, total):
        self.bar.setValue(int(100 * done / max(1, total)))
        self.line.setText(f'الصفحة {done:,} من {total:,}')

    def show_error(self, message):
        self.bar.hide()
        self.line.setText(message)
        self.stop.setText('إغلاق')

    def cancel(self):
        self.stopped = True
        self.reject()

    def watch(self, job):
        """Follow the render job: progress, the real error, and a finish that closes us."""
        timer = QTimer(self)

        def tick():
            if job.error:
                timer.stop()
                self.show_error(f'تعذّرت الطباعة: {job.error}')
                return
            self.set_page(job.done, job.total)
            if job.finished:
                timer.stop()
                if not self.stopped:
                    self.accept()

        timer.timeout.connect(tick)
        timer.start(100)
        self.timer = timer


class PrintWorker(QThread):
    """Renders a book's pages off the UI thread, one page at a time.

    The same work the print centre's PrintPrep does, as a thread so the viewer keeps
    painting while it runs: it reports every page as it lands and hands over the
    whole set at the end, or the real error if the PDF cannot be read.
    """

    progress = Signal(int, int)
    ready = Signal(list)
    failed = Signal(str)

    def __init__(self, path, dpi=PRINT_DPI, parent=None):
        super().__init__(parent)
        self.path = str(path)
        self.dpi = dpi
        self.stopped = False

    def run(self):
        try:
            document = pdfium.PdfDocument(self.path)
            total = len(document)
            pages = []
            for index in range(total):
                if self.stopped:
                    return
                pages.append(render_page(self.path, index, self.dpi))
                self.progress.emit(len(pages), total)
            if not self.stopped:
                self.ready.emit(pages)
        except Exception as error:
            self.failed.emit(f'{error.__class__.__name__}: {error}')


class PageSender(QObject):
    """Paints prepared pages onto the printer a few at a time.

    Qt wants printer painting on the UI thread, so this is not one long blocking
    loop: it paints a couple of pages per timer tick and returns to the event loop,
    which is what keeps the bar moving and the window answering while a 200-page
    book goes to the printer.
    """

    progress = Signal(int, int)
    finished = Signal(bool, str)
    PAGES_PER_TICK = 2

    def __init__(self, printer, pages, parent=None):
        super().__init__(parent)
        self.printer = printer
        self.pages = list(pages)
        self.index = 0
        self.sent = 0
        self.painter = None
        self.area = None
        self.spoken = False
        self.timer = QTimer(self)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.step)

    def start(self):
        self.painter = QPainter(self.printer)
        if not self.painter.isActive():
            self.finish(False, 'تعذّر بدء مهمة الطباعة على هذه الطابعة.')
            return
        self.area = self.printer.pageLayout().paintRectPixels(self.printer.resolution())
        self.timer.start()

    def step(self):
        try:
            for _ in range(self.PAGES_PER_TICK):
                if self.index >= len(self.pages):
                    self.close()
                    return
                if self.index:
                    self.printer.newPage()
                image = QImage.fromData(self.pages[self.index])
                if not image.isNull():
                    scale = min(self.area.width() / image.width(),
                                self.area.height() / image.height())
                    width, height = image.width() * scale, image.height() * scale
                    self.painter.drawImage(
                        QRectF(self.area.x() + (self.area.width() - width) / 2,
                               self.area.y() + (self.area.height() - height) / 2,
                               width, height), image)
                    self.sent += 1
                self.index += 1
            self.progress.emit(self.index, len(self.pages))
        except Exception as error:
            self.abort(f'{error.__class__.__name__}: {error}')

    def close(self):
        self.end_painter()
        if self.sent:
            self.finish(True, '')
        else:
            self.finish(False, 'ما انطبعت أي صفحة.')

    def abort(self, message):
        """Stop where it is, drop the pages already spooled, and say why."""
        self.timer.stop()
        self.end_painter()
        try:
            self.printer.abort()
        except Exception:
            pass
        self.finish(False, message)

    def end_painter(self):
        self.timer.stop()
        if self.painter is not None and self.painter.isActive():
            self.painter.end()
        self.painter = None

    def finish(self, ok, message):
        self.timer.stop()
        if self.spoken:                 # one answer per job, whatever ends it
            return
        self.spoken = True
        self.finished.emit(ok, message)


class PrintStatus(QFrame):
    """The strip in the viewer that shows a book going to the printer.

    Hidden while nothing is printing, so the viewer looks exactly as it did before.
    During a job it carries the page it is on and a bar that moves with it; when the
    job is away it says so and steps aside by itself after a few seconds. The line
    sits above the bar so a long sentence still fits, and the whole of it is in the
    tooltip in case the window is narrow.
    """

    def __init__(self, accent=theme.GOLD, parent=None):
        super().__init__(parent)
        self.setObjectName('Inset')
        self.setFixedHeight(56)
        self.said = ''
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 6, 12, 8)
        column.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.glyph = icon_label('printer', 18)
        top.addWidget(self.glyph)
        self.text = label('', 'CardTitle', align=Qt.AlignLeft)
        top.addWidget(self.text, 1)
        self.stop = QPushButton('إيقاف')
        self.stop.setObjectName('Ghost')
        self.stop.setFixedHeight(28)
        self.stop.setMinimumWidth(80)
        self.stop.setCursor(Qt.PointingHandCursor)
        # the muted ghost button is too faint to stop a running job; gold says "press me"
        self.stop.setStyleSheet(f'QPushButton {{ background: transparent; border: 1px solid {accent};'
                                f' border-radius: 8px; color: {accent}; padding: 0 12px;'
                                f' font-size: 13px; }}')
        top.addWidget(self.stop)
        column.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        column.addWidget(self.bar)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def say(self, text):
        """Set the line, elided to the room the strip has; the whole sentence goes in the tooltip."""
        self.said = text
        self.setToolTip(text)
        room = max(80, self.text.width() - 6)
        shown = self.text.fontMetrics().elidedText(text, Qt.ElideRight, room)
        if shown != self.text.text():       # no relayout churn on every resize
            self.text.setText(shown)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.said:
            self.say(self.said)

    def start(self, text):
        self.timer.stop()
        self.stop.setVisible(True)
        self.say(text)
        self.bar.setRange(0, 0)              # busy until the first page is ready
        self.bar.show()
        self.show()

    def page(self, done, total, text=''):
        if total:
            self.bar.setRange(0, int(total))
            self.bar.setValue(int(done))
        if text:
            self.say(text)
        self.show()

    def done(self, text):
        self.timer.stop()
        self.stop.setVisible(False)
        self.bar.hide()
        self.say(text)
        self.show()
        self.timer.start(7000)

    def fail(self, text):
        self.timer.stop()
        self.stop.setVisible(False)
        self.bar.hide()
        self.say(text)
        self.show()


def send_pages(printer, pages, progress=None):
    """Paint prepared pages onto the printer, reporting progress and honouring stop."""
    painter = QPainter(printer)
    if not painter.isActive():
        raise RuntimeError('تعذّر بدء مهمة الطباعة على هذه الطابعة.')
    area = printer.pageLayout().paintRectPixels(printer.resolution())
    sent = 0
    try:
        for index, data in enumerate(pages):
            if progress is not None and progress.stopped:
                printer.abort()
                return False
            if index:
                printer.newPage()
            image = QImage.fromData(data)
            if image.isNull():
                continue
            scale = min(area.width() / image.width(), area.height() / image.height())
            width, height = image.width() * scale, image.height() * scale
            painter.drawImage(QRectF(area.x() + (area.width() - width) / 2,
                                     area.y() + (area.height() - height) / 2,
                                     width, height), image)
            sent += 1
            if progress is not None:
                progress.set_page(index + 1, len(pages))
                QApplication.processEvents()
    finally:
        painter.end()
    return sent > 0


def paper_setup(printer, path):
    """Fix the sheet at A4, portrait unless the book's pages are actually wider than tall.

    The app is an A4 shop: the paper size is set here rather than left to whatever the
    driver defaults to, so a machine set up for Letter never quietly prints Letter.
    """
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    landscape = False
    try:
        document = pdfium.PdfDocument(str(path))
        if len(document):
            width, height = document[0].get_size()
            landscape = width > height * 1.05
    except Exception:
        landscape = False
    printer.setPageOrientation(QPageLayout.Orientation.Landscape if landscape
                              else QPageLayout.Orientation.Portrait)


def duplex_mode(mode):
    """The printer setting for the mode chosen in the print centre.

    One rule for every print path: duplex prints both sides of the sheet, single
    sided leaves the back empty.
    """
    return (QPrinter.DuplexMode.DuplexLongSide if mode == DUPLEX
            else QPrinter.DuplexMode.DuplexNone)


def print_book(app, book, mode, parent=None, printer=None, copies=1):
    """Prepare the pages with real progress, then choose the printer, then send.

    The book is rendered before the Windows print dialog appears, so the dialog is not
    followed by a frozen window: he sees «الصفحة ٤٨ من ٢٠٠» and can stop at any point.
    The same book prepared again is reused, because the pages are cached.
    """
    path = app.catalog.path(book)
    quiet = printer is not None          # a printer handed in needs no windows at all
    cache = getattr(app, 'print_cache', None)
    key = None
    pages = None
    if isinstance(cache, dict):
        try:
            stat = Path(path).stat()
            key = f'{path}|{stat.st_size}|{int(stat.st_mtime)}'
        except OSError:
            key = str(path)
        pages = cache.get(key)
    if pages is None:
        if quiet:
            try:
                pages = prepare_pages(path)
            except Exception as error:
                raise RuntimeError(str(error)) from error
        else:
            job = PrintPrep(path)
            if job.error:
                QMessageBox.warning(parent, 'تعذّرت الطباعة', job.error)
                return False
            progress = PrintProgress('تحضير الطباعة', parent, job.total)
            thread = threading.Thread(target=job.run, daemon=True)
            thread.start()
            progress.watch(job)
            if progress.exec() != QDialog.DialogCode.Accepted:
                job.cancelled = True
                return False
            if job.error:
                QMessageBox.warning(parent, 'تعذّرت الطباعة', job.error)
                return False
            pages = job.pages
        if isinstance(cache, dict) and key:
            cache.clear()
            cache[key] = pages
    if printer is None:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(book['title'])
        paper_setup(printer, path)
        printer.setDuplex(duplex_mode(mode))
        printer.setCopyCount(max(1, int(copies)))
        dialog = QPrintDialog(printer, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if not printer.isValid():
            QMessageBox.warning(parent, 'لا توجد طابعة', 'الطابعة المختارة غير متاحة.')
            return False
    else:
        paper_setup(printer, path)
        printer.setCopyCount(max(1, int(copies)))
    if quiet:
        try:
            sent = send_pages(printer, pages)
        except Exception as error:
            QMessageBox.warning(parent, 'تعذّرت الطباعة', str(error))
            return False
    else:
        progress = PrintProgress('إرسال إلى الطابعة', parent, len(pages))
        progress.show()
        try:
            sent = send_pages(printer, pages, progress)
        except Exception as error:
            progress.close()
            QMessageBox.warning(parent, 'تعذّرت الطباعة', str(error))
            return False
        progress.close()
    if not sent:
        return False
    app.record_sale(book, mode, copies=max(1, printer.copyCount()))
    return True


class PrintPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('مركز الطباعة', 'اختر كتاباً وطريقة الطباعة، وراجع السعر قبل الإرسال'))
        body = QHBoxLayout()
        body.setSpacing(12)
        picker = QFrame()
        picker.setObjectName('Panel')
        shadow(picker, 24, 6)
        picker.setFixedWidth(340)
        column = QVBoxLayout(picker)
        column.setContentsMargins(20, 16, 20, 16)
        column.setSpacing(8)
        column.addWidget(label('الكتاب', 'CardTitle', align=Qt.AlignLeft))
        self.books_box = QComboBox()
        self.books_box.currentIndexChanged.connect(self.update_quote)
        column.addWidget(self.books_box)
        self.title_label = label('', 'H2', align=Qt.AlignLeft)
        column.addWidget(self.title_label)
        self.sub_label = label('', 'Muted', align=Qt.AlignLeft)
        column.addWidget(self.sub_label)
        column.addSpacing(6)
        column.addWidget(label('طريقة الطباعة', 'CardTitle', align=Qt.AlignLeft))
        modes = QHBoxLayout()
        modes.setSpacing(6)
        self.mode_buttons = {}
        for mode in (DUPLEX, SIMPLEX):
            button = QPushButton(mode)
            button.setObjectName('Page')
            button.setFixedHeight(38)
            button.setMinimumWidth(104)
            button.setCheckable(True)
            button.setChecked(mode == app.mode)
            button.clicked.connect(lambda _=False, m=mode: self.set_mode(m))
            modes.addWidget(button)
            self.mode_buttons[mode] = button
        modes.addStretch(1)
        column.addLayout(modes)
        column.addWidget(label('الوجهين: كل صفحتين على ورقة واحدة، والصفحة الزائدة تحتاج ورقة كاملة.',
                               'Muted', wrap=True))
        column.addStretch(1)
        send = QPushButton('اختيار الطابعة وإرسال المهمة')
        send.setObjectName('Brand')
        send.setIcon(icons.icon('printer', 16, '#FFFFFF'))
        send.clicked.connect(self.print_now)
        column.addWidget(send)
        body.addWidget(picker, 1)
        preview = QFrame()
        preview.setObjectName('Panel')
        inner = QVBoxLayout(preview)
        inner.setContentsMargins(18, 16, 18, 16)
        inner.setSpacing(10)
        inner.addWidget(label('معاينة الغلاف', 'CardTitle', align=Qt.AlignLeft))
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(f'background: {app.colors["inset"]}; border-radius: 12px;')
        self.preview.setMinimumWidth(200)
        inner.addWidget(self.preview, 1)
        body.addWidget(preview, 1)
        ticket = QFrame()
        ticket.setObjectName('Inset')
        ticket.setFixedWidth(236)
        money_box = QVBoxLayout(ticket)
        money_box.setContentsMargins(20, 18, 20, 18)
        money_box.setSpacing(6)
        money_box.addWidget(label('المجموع', 'Muted', align=Qt.AlignLeft))
        self.total = label('', 'BigPrice', align=Qt.AlignLeft)
        money_box.addWidget(self.total)
        money_box.addStretch(1)
        rule = QFrame()
        rule.setObjectName('Sep')
        rule.setFixedHeight(1)
        money_box.addWidget(rule)
        money_box.addSpacing(4)
        self.specs = {}
        for key, text in [('pages', 'الصفحات'), ('sheets', 'الأوراق'),
                          ('rate', 'سعر الورقة'), ('mode', 'الطريقة')]:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(label(text, 'Meta'))
            row.addStretch(1)
            value = label('', 'CardTitle')
            row.addWidget(value)
            money_box.addLayout(row)
            self.specs[key] = value
        money_box.addStretch(1)
        body.addWidget(ticket)
        box.addLayout(body, 1)
        calc = QFrame()
        calc.setObjectName('Panel')
        inner = QVBoxLayout(calc)
        inner.setContentsMargins(18, 12, 18, 12)
        inner.setSpacing(3)
        inner.addWidget(label('كيف ينحسب السعر', 'CardTitle', align=Qt.AlignLeft))
        for line in ['وجه واحد: كل صفحة على ورقة، فالمجموع = عدد الصفحات × سعر الورقة.',
                     'وجهين: كل صفحتين على ورقة، فالمجموع = نصف الصفحات (مع تدوير للأعلى) × سعر الورقة.',
                     f'سعر الورقة الحالي {money(app.rate)}، ويتغيّر من الإعدادات.']:
            bullet = label('•  ' + line, 'Muted', align=Qt.AlignLeft, wrap=True)
            bullet.setMinimumWidth(320)
            inner.addWidget(bullet)
        box.addWidget(calc)
        self.fill()

    def fill(self):
        self.books_box.clear()
        for book in self.app.books:
            self.books_box.addItem(f"{book['title']}  ·  {book['grade']}", book['id'])
        self.update_quote()

    def current(self):
        if not self.app.books:
            return None
        index = max(0, self.books_box.currentIndex())
        return self.app.books[min(index, len(self.app.books) - 1)]

    def set_mode(self, mode):
        self.app.mode = mode
        for key, button in self.mode_buttons.items():
            button.setChecked(key == mode)
        self.update_quote()

    def sheets(self, book):
        return papers(book['pages']) if self.app.mode == DUPLEX else book['pages']

    def quote(self, book):
        """A hand-set book price wins; otherwise this mode's sheets x the rate."""
        key = book.get('key') or book.get('id')
        override = self.app.prices.get(key)
        return override if override else self.sheets(book) * self.app.rate

    def update_quote(self, *_):
        book = self.current()
        if book is None:
            return
        sheets = self.sheets(book)
        self.total.setText(money(self.quote(book)))
        self.specs['pages'].setText(f"{book['pages']:,} صفحة")
        self.specs['sheets'].setText(f'{sheets:,} ورقة')
        self.specs['rate'].setText(money(self.app.rate))
        self.specs['mode'].setText(self.app.mode)
        self.title_label.setText(book['title'])
        self.sub_label.setText(f"{book['grade']}  ·  {book['pages']:,} صفحة")
        path = self.app.catalog.path(book)
        pix = page_pixmap(path, 0, 400)
        self.preview.setPixmap(pix.scaled(260, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                               if not pix.isNull() else QPixmap())

    def print_now(self):
        book = self.current()
        if book is None:
            return
        review = PrintDialog(self.app, book, self)
        if review.exec() != QDialog.DialogCode.Accepted:
            return
        print_book(self.app, book, self.app.mode, self, copies=review.copies.value())

    def refresh(self):
        self.fill()


class PrintDialog(QDialog):
    def __init__(self, app, book, parent=None):
        super().__init__(parent)
        self.app = app
        self.book = book
        self.setObjectName('DialogRoot')
        self.setWindowTitle('مراجعة الطباعة')
        self.setLayoutDirection(Qt.RightToLeft)
        self.setFixedSize(430, 380)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(8)
        box.addWidget(label('مراجعة الطباعة', 'H2', align=Qt.AlignLeft))
        box.addWidget(label(book['title'], 'CardTitle', align=Qt.AlignLeft))
        box.addWidget(label(f"{book['grade']}  ·  {book['pages']:,} صفحة", 'Muted', align=Qt.AlignLeft))
        box.addWidget(label(f'{app.mode}  ·  ورق A4', 'Muted', align=Qt.AlignLeft))
        copies_row = QHBoxLayout()
        copies_row.addWidget(label('عدد النسخ', 'Muted'))
        self.copies = QSpinBox()
        self.copies.setRange(1, 99)
        self.copies.setValue(1)
        self.copies.setFixedHeight(34)
        self.copies.setFixedWidth(64)
        self.copies.setAlignment(Qt.AlignCenter)
        self.copies.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.copies.valueChanged.connect(self.update_total)
        self.minus = QPushButton('−')
        self.minus.setObjectName('Step')
        self.minus.setFixedSize(34, 34)
        self.minus.clicked.connect(lambda: self.copies.setValue(self.copies.value() - 1))
        self.plus = QPushButton('+')
        self.plus.setObjectName('Step')
        self.plus.setFixedSize(34, 34)
        self.plus.clicked.connect(lambda: self.copies.setValue(self.copies.value() + 1))
        copies_row.setSpacing(6)
        copies_row.addWidget(self.plus)
        copies_row.addWidget(self.copies)
        copies_row.addWidget(self.minus)
        copies_row.addStretch(1)
        box.addLayout(copies_row)
        box.addStretch(1)
        self.total_label = label('', 'BigPrice', align=Qt.AlignLeft)
        box.addWidget(self.total_label)
        self.sub_label = label('', 'Muted', align=Qt.AlignLeft)
        box.addWidget(self.sub_label)
        box.addStretch(1)
        send = QPushButton('اختيار الطابعة وإرسال المهمة')
        send.setObjectName('Brand')
        send.clicked.connect(self.accept)
        box.addWidget(send)
        close = QPushButton('إلغاء')
        close.setObjectName('Ghost')
        close.clicked.connect(self.reject)
        box.addWidget(close)
        self.update_total()


    def update_total(self):
        book = self.book
        sheets = papers(book['pages']) if self.app.mode == DUPLEX else book['pages']
        key = book.get('key') or book.get('id')
        each = self.app.prices.get(key) or sheets * self.app.rate
        copies = self.copies.value()
        self.total_label.setText(money(each * copies))
        if copies > 1:
            self.sub_label.setText(f"{money(each)} × {copies}  ·  {sheets:,} ورقة لكل نسخة")
        else:
            self.sub_label.setText(f'{sheets:,} ورقة × {money(self.app.rate)}')


class SettingsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        self.theme_choice = app.theme_name
        box.addWidget(PageHeader('الإعدادات', 'المظهر، بيانات المكتبة، النسخ الاحتياطي'))
        body = QHBoxLayout()
        body.setSpacing(12)
        content = QFrame()
        content.setObjectName('Panel')
        shadow(content, 24, 6)
        self.content = QVBoxLayout(content)
        self.content.setContentsMargins(20, 16, 20, 16)
        self.content.setSpacing(10)
        body.addWidget(content, 1)
        tabs = QFrame()
        tabs.setObjectName('Panel')
        tabs.setFixedWidth(212)
        self.tabs = QVBoxLayout(tabs)
        self.tabs.setContentsMargins(10, 12, 10, 12)
        self.tabs.setSpacing(6)
        self.tab_buttons = {}
        for key, text, glyph in [('look', 'مظهر البرنامج', 'moon'), ('data', 'بيانات المكتبة', 'folder'),
                                 ('backup', 'النسخ الاحتياطي', 'backup'), ('update', 'التحديثات', 'download'),
                                 ('system', 'معلومات النظام', 'system')]:
            button = QPushButton(text)
            button.setObjectName('Nav')
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setIcon(icons.icon(glyph, 17, theme.GOLD, '#FFFFFF'))
            button.setIconSize(QSize(17, 17))
            button.setMinimumHeight(38)
            button.clicked.connect(lambda _=False, k=key: self.section(k))
            self.tabs.addWidget(button)
            self.tab_buttons[key] = button
        self.tabs.addStretch(1)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(self.app.theme_name == 'light').scaled(
            132, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        self.tabs.addWidget(logo, 0, Qt.AlignHCenter)
        body.insertWidget(0, tabs)
        box.addLayout(body, 1)
        self.section('look')

    def clear(self):
        while self.content.count():
            item = self.content.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self.clear_layout(item.layout())

    def clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self.clear_layout(item.layout())

    def section(self, key):
        for name, button in self.tab_buttons.items():
            button.setChecked(name == key)
        self.clear()
        self.update_note = None
        {'look': self.build_look, 'data': self.build_data, 'backup': self.build_backup,
         'update': self.build_update, 'system': self.build_system}[key]()

    def build_look(self):
        self.content.addWidget(label('مظهر البرنامج', 'H2', align=Qt.AlignLeft))
        self.content.addWidget(label('اختر النمط المناسب لك', 'Muted', align=Qt.AlignLeft))
        self.content.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.theme_cards = {}
        self.theme_badges = {}
        for key, name, glyph in [('dark', 'الوضع الداكن', 'moon'),
                                 ('light', 'الوضع الفاتح', 'sun'),
                                 ('auto', 'الوضع التلقائي', 'auto')]:
            card = QFrame()
            card.setObjectName('Card')
            card.setCursor(Qt.PointingHandCursor)
            card.setMinimumHeight(150)
            card.setProperty('active', key == self.app.theme_name)
            inner = QVBoxLayout(card)
            inner.setContentsMargins(12, 16, 12, 16)
            inner.setSpacing(6)
            glyph_label = icon_label(glyph, 30, theme.GOLD)
            glyph_label.setAlignment(Qt.AlignCenter)
            inner.addWidget(glyph_label, 0, Qt.AlignHCenter)
            inner.addWidget(label(name, 'CardTitle', align=Qt.AlignCenter))
            badge = label('مختار', 'ChipText', align=Qt.AlignCenter)
            inner.addWidget(badge, 0, Qt.AlignHCenter)
            card.mousePressEvent = lambda _e, k=key: self.pick_theme(k)
            row.addWidget(card, 1)
            self.theme_cards[key] = card
            self.theme_badges[key] = badge
        self.content.addLayout(row)
        self.content.addSpacing(12)
        self.content.addWidget(label('ألوان المكتبة', 'CardTitle', align=Qt.AlignLeft))
        swatches = QHBoxLayout()
        swatches.setSpacing(10)
        for name, value in [('العنابي', theme.BRAND), ('العنابي الغامق', theme.BRAND_DEEP),
                            ('الذهبي', theme.GOLD), ('الخلفية', self.app.colors['bg']),
                            ('البطاقات', self.app.colors['panel'])]:
            chip = QFrame()
            chip.setObjectName('Inset')
            # the card has to be tall enough for the dot, the name and the hex code:
            # the code is the last line, so a short card cuts it in half
            chip.setMinimumHeight(96)
            cell = QVBoxLayout(chip)
            cell.setContentsMargins(10, 6, 10, 8)
            cell.setSpacing(4)
            dot = QFrame()
            dot.setFixedHeight(34)
            dot.setStyleSheet(f'background: {value}; border-radius: 8px; border: 1px solid {self.app.colors["edge"]};')
            cell.addWidget(dot)
            cell.addWidget(label(name, 'Meta', align=Qt.AlignCenter))
            cell.addWidget(label(value.upper(), 'FieldLabel', align=Qt.AlignCenter))
            swatches.addWidget(chip, 1)
        self.content.addLayout(swatches)
        self.content.addStretch(1)
        rule = QFrame()
        rule.setObjectName('Sep')
        rule.setFixedHeight(1)
        self.content.addWidget(rule)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 8, 0, 0)
        save = QPushButton('حفظ الإعدادات')
        save.setObjectName('Brand')
        save.setFixedWidth(160)
        save.clicked.connect(self.save)
        footer.addWidget(save, 0, Qt.AlignLeft)
        footer.addStretch(1)
        self.content.addLayout(footer)
        self.pick_theme(self.app.theme_name, store=False)

    def pick_theme(self, key, store=True):
        self.theme_choice = key
        colors = theme.LIGHT if self.app.theme_name == 'light' else theme.DARK
        for name, card in self.theme_cards.items():
            active = name == key
            card.setStyleSheet(
                f"QFrame#Card {{ background: {colors['inset'] if active else colors['panel']};"
                f" border: 2px solid {theme.BRAND if active else colors['edge']}; border-radius: 16px; }}")
            badge = self.theme_badges[name]
            badge.setVisible(active)
            badge.setStyleSheet(theme.scale_qss(
                f'color: {colors["accent"]}; font-size: 12px; font-weight: bold;'))

    def save(self):
        try:
            self.app.save_settings(self.app.rate, self.theme_choice)
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر الحفظ', str(error))

    def build_data(self):
        self.content.addWidget(label('بيانات المكتبة', 'H2', align=Qt.AlignLeft))
        self.content.addWidget(label('المكان اللي تنحفظ فيه الكتب وقاعدة البيانات', 'Muted',
                                     align=Qt.AlignLeft))
        self.content.addSpacing(10)
        self.content.addWidget(label('مجلد البيانات', 'CardTitle', align=Qt.AlignLeft))
        folder = QLineEdit(str(self.app.catalog.folder))
        folder.setReadOnly(True)
        self.content.addWidget(folder)
        self.content.addSpacing(10)
        self.content.addWidget(label('سعر الورقة (دينار)', 'CardTitle', align=Qt.AlignLeft))
        self.rate_box = QLineEdit(str(self.app.rate))
        self.rate_box.setFixedWidth(150)
        self.content.addWidget(self.rate_box, 0, Qt.AlignLeft)
        self.content.addStretch(1)
        save = QPushButton('حفظ الإعدادات')
        save.setObjectName('Brand')
        save.setFixedWidth(150)
        save.clicked.connect(self.save_rate)
        self.content.addWidget(save, 0, Qt.AlignLeft)

    def save_rate(self):
        try:
            rate = int(self.rate_box.text().strip())
            if rate < 1:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, 'قيمة غير صحيحة', 'أدخل سعراً صحيحاً أكبر من صفر.')
            return
        self.app.save_settings(rate, self.app.theme_name)

    def build_backup(self):
        self.content.addWidget(label('النسخ الاحتياطي', 'H2', align=Qt.AlignLeft))
        self.content.addWidget(label('يحفظ قاعدة البيانات والإعدادات وملفات PDF في ملف ZIP', 'Muted',
                                     align=Qt.AlignLeft))
        self.content.addStretch(1)
        backup = QPushButton('إنشاء نسخة احتياطية')
        backup.setObjectName('Brand')
        backup.clicked.connect(self.do_backup)
        self.content.addWidget(backup)
        restore = QPushButton('استعادة من نسخة')
        restore.setObjectName('Ghost')
        restore.clicked.connect(self.do_restore)
        self.content.addWidget(restore)
        self.content.addStretch(1)

    def do_backup(self):
        target, _ = QFileDialog.getSaveFileName(self, 'حفظ النسخة', str(Path.home() / 'multaqa-backup.zip'),
                                                'ZIP (*.zip)')
        if not target:
            return
        try:
            self.app.catalog.backup(Path(target))
            QMessageBox.information(self, 'تم', 'انحفظت النسخة الاحتياطية.')
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر النسخ', str(error))

    def do_restore(self):
        source, _ = QFileDialog.getOpenFileName(self, 'اختر نسخة', str(Path.home()), 'ZIP (*.zip)')
        if not source:
            return
        try:
            self.app.catalog.restore(Path(source))
            self.app.rate, self.app.theme_name, self.app.books = self.app.catalog.load()
            self.app.apply_theme()
            self.app.route('books')
        except Exception as error:
            QMessageBox.warning(self, 'تعذّرت الاستعادة', str(error))

    def build_update(self):
        """Where he points the app at its own update, and where he asks for one now."""
        app = self.app
        self.content.addWidget(label('تحديثات البرنامج', 'H2', align=Qt.AlignLeft))
        self.content.addWidget(label('البرنامج يسأل رابطاً ثابتاً إذا اكو نسخة أحدث، وينزّلها '
                                     'ويستبدل نفسه. بلا إنترنت يفتح عادي مثل كل يوم.',
                                     'Muted', align=Qt.AlignLeft, wrap=True))
        self.content.addSpacing(8)
        row = QFrame()
        row.setObjectName('Inset')
        inner = QHBoxLayout(row)
        inner.setContentsMargins(12, 8, 12, 8)
        inner.addWidget(label('النسخة الحالية', 'Muted'))
        inner.addStretch(1)
        inner.addWidget(label(VERSION, 'CardTitle'))
        self.content.addWidget(row)
        self.content.addSpacing(8)
        self.content.addWidget(label('رابط التحديث', 'CardTitle', align=Qt.AlignLeft))
        self.url_box = QLineEdit(app.update_url)
        self.url_box.setPlaceholderText('https://…/update.json')
        self.url_box.setLayoutDirection(Qt.LeftToRight)
        self.content.addWidget(self.url_box)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        save = QPushButton('حفظ الرابط')
        save.setObjectName('Brand')
        save.setFixedWidth(150)
        save.setCursor(Qt.PointingHandCursor)
        save.clicked.connect(self.save_update_url)
        buttons.addWidget(save)
        check = QPushButton('تحقق من التحديثات')
        check.setObjectName('Ghost')
        check.setFixedWidth(170)
        check.setCursor(Qt.PointingHandCursor)
        check.clicked.connect(lambda: app.start_update_check(speak=True))
        buttons.addWidget(check)
        buttons.addStretch(1)
        self.content.addLayout(buttons)
        self.content.addSpacing(6)
        row = QFrame()
        row.setObjectName('Inset')
        inner = QHBoxLayout(row)
        inner.setContentsMargins(12, 8, 12, 8)
        inner.addWidget(label('التحقق التلقائي عند فتح البرنامج', 'Muted'))
        inner.addStretch(1)
        self.auto_button = QPushButton()
        self.auto_button.setObjectName('Ghost')
        self.auto_button.setCheckable(True)
        self.auto_button.setChecked(app.update_auto)
        self.auto_button.setCursor(Qt.PointingHandCursor)
        self.auto_button.setFixedWidth(104)
        self.auto_button.clicked.connect(self.toggle_auto)
        inner.addWidget(self.auto_button)
        self.content.addWidget(row)
        self.sync_auto()
        self.content.addSpacing(6)
        self.update_note = label(app.update_status or '', 'Muted', align=Qt.AlignLeft, wrap=True)
        self.content.addWidget(self.update_note)
        self.content.addStretch(1)
        self.fix_button = QPushButton('إصلاح صلاحيات مجلد البرنامج')
        self.fix_button.setObjectName('Ghost')
        self.fix_button.setCursor(Qt.PointingHandCursor)
        self.fix_button.setFixedHeight(34)
        self.fix_button.clicked.connect(self.fix_folder)
        self.content.addWidget(self.fix_button, 0, Qt.AlignLeft)
        self.content.addWidget(label('إذا تكرر خطأ بالتحديث، مجلد البيانات فيه ملف update.log يبيّن '
                                     'شنو صار.', 'FieldLabel', align=Qt.AlignLeft, wrap=True))

    def sync_auto(self):
        self.auto_button.setText('مفعّل' if self.auto_button.isChecked() else 'مسكّر')

    def toggle_auto(self):
        self.app.set_update_auto(self.auto_button.isChecked())
        self.sync_auto()

    def fix_folder(self):
        """One UAC prompt, once: let this user write beside the exe for good."""
        ok, message = updater.grant_folder_rights()
        self.update_note.setText(message)
        self.app.say_update(message)

    def save_update_url(self):
        url = self.url_box.text().strip()
        if url and not url.lower().startswith('https://'):
            QMessageBox.warning(self, 'رابط غير صحيح', 'الرابط لازم يبدأ بـ https://')
            return
        try:
            self.app.set_update_url(url)
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر الحفظ', str(error))
            return
        self.update_note.setText('انحفظ الرابط — يصير التحقق منه عند كل فتحة.' if url
                                 else 'انمسح الرابط، فما راح يسأل عن تحديثات.')

    def build_system(self):
        self.content.addWidget(label('معلومات النظام', 'H2', align=Qt.AlignLeft))
        self.content.addSpacing(6)
        for key, value in [('البرنامج', f'{APP_NAME} {VERSION}'), ('النظام', sys.platform),
                           ('بايثون', sys.version.split()[0]), ('قاعدة البيانات', 'SQLite'),
                           ('عارض PDF', 'pypdfium2 (Apache-2.0 / BSD-3-Clause)'),
                           ('الخط', 'Tajawal Medium')]:
            row = QFrame()
            row.setObjectName('Inset')
            inner = QHBoxLayout(row)
            inner.setContentsMargins(12, 8, 12, 8)
            inner.addWidget(label(key, 'Muted'))
            inner.addStretch(1)
            inner.addWidget(label(str(value), 'CardTitle'))
            self.content.addWidget(row)
        self.content.addStretch(1)

    def refresh(self):
        self.section('look')


class ReplaceRow(QPushButton):
    """One book in the استبدال list: its name, shelf, pages and price."""

    def __init__(self, app, book, on_pick):
        super().__init__()
        self.setObjectName('PickRow')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(64)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setProperty('active', False)
        inner = QVBoxLayout(self)
        inner.setContentsMargins(14, 7, 14, 7)
        inner.setSpacing(2)
        title = label(book['title'], 'CardName', align=Qt.AlignLeft)
        missing = '' if book.get('present') else '  ·  غير منزّل'
        meta = label(f"{book['section']}  ·  {app.pages_for(book):,} صفحة  ·  "
                     f"{money(app.price_for(book))}{missing}", 'Muted', align=Qt.AlignLeft)
        for item in (title, meta):
            item.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        inner.addWidget(title)
        inner.addWidget(meta)
        self.clicked.connect(lambda: on_pick(book))


class ReplacePage(QWidget):
    """استبدال كتاب: pick the book, add the new PDF, see what changes, then swap.

    The book keeps its shelf and its place in the list; the previous file is kept, so a
    wrong replacement can be undone from this same panel.
    """

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.selected = None
        self.source = None
        self.pages = 0
        self.undo = None
        self.done = None
        self.rows = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('استبدال كتاب', 'اختر الكتاب، وبعدها أضف الملف الجديد مكانه'))

        tools = QHBoxLayout()
        tools.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText('ابحث عن الكتاب …')
        self.search.setFixedHeight(44)
        self.search.setFocusPolicy(Qt.ClickFocus)
        self.search.addAction(icons.icon('search', 17, app.colors['muted']), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.fill)
        tools.addWidget(self.search, 1)
        self.grade = QComboBox()
        self.grade.addItems([ALL] + [entry['label'] for entry in app.sections])
        self.grade.setFixedHeight(44)
        self.grade.setFixedWidth(232)
        self.grade.currentTextChanged.connect(self.fill)
        tools.addWidget(self.grade)
        box.addLayout(tools)

        body = QHBoxLayout()
        body.setSpacing(12)
        panel = QFrame()
        panel.setObjectName('Panel')
        shadow(panel, 24, 6)
        column = QVBoxLayout(panel)
        column.setContentsMargins(10, 10, 10, 10)
        column.setSpacing(4)
        self.list_host = QWidget()
        self.list = QVBoxLayout(self.list_host)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.list_host)
        column.addWidget(scroll, 1)
        body.addWidget(panel, 1)

        self.side = QFrame()
        self.side.setObjectName('Panel')
        self.side.setFixedWidth(400)
        shadow(self.side, 24, 6)
        side_column = QVBoxLayout(self.side)
        side_column.setContentsMargins(0, 0, 0, 0)
        self.side_host = QWidget()
        self.side_box = QVBoxLayout(self.side_host)
        self.side_box.setContentsMargins(18, 16, 18, 16)
        self.side_box.setSpacing(8)
        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side_scroll.setWidget(self.side_host)
        side_column.addWidget(side_scroll)
        body.addWidget(self.side)
        box.addLayout(body, 1)

        self.fill()
        self.render_side()

    # ---- the list ----------------------------------------------------
    def fill(self):
        while self.list.count():
            item = self.list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.rows = {}
        query = self.search.text()
        grade = self.grade.currentText() if self.grade.count() else ALL
        shown = 0
        for book in self.app.catalogue():
            if grade not in (ALL, book['section']):
                continue
            if query.strip() and not matches_query(book, query):
                continue
            row = ReplaceRow(self.app, book, self.pick)
            key = book.get('key') or book.get('id')
            row.setProperty('active', self.selected is not None
                            and key == (self.selected.get('key') or self.selected.get('id')))
            self.rows[key] = row
            self.list.addWidget(row)
            shown += 1
        if not shown:
            self.list.addWidget(label('ماكو كتب مطابقة. جرّب صفاً ثانياً أو ابحث باسم ثاني.',
                                      'Muted', align=Qt.AlignCenter))
        self.list.addStretch(1)

    def pick(self, book):
        self.selected = book
        self.source = None
        self.pages = 0
        self.done = None
        chosen = book.get('key') or book.get('id')
        for key, row in self.rows.items():
            row.setProperty('active', key == chosen)
            row.style().unpolish(row)
            row.style().polish(row)
        self.render_side()

    # ---- the panel ---------------------------------------------------
    def clear_side(self):
        while self.side_box.count():
            item = self.side_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def render_side(self):
        self.clear_side()
        app = self.app
        if self.done:
            self.side_box.addWidget(label('تم الاستبدال', 'H2', align=Qt.AlignLeft))
            self.side_box.addWidget(label(self.done, 'Muted', align=Qt.AlignLeft, wrap=True))
            self.side_box.addSpacing(6)
            back = QPushButton('تراجع عن الاستبدال')
            back.setObjectName('Ghost')
            back.setFixedHeight(40)
            back.setCursor(Qt.PointingHandCursor)
            back.clicked.connect(self.undo_last)
            self.side_box.addWidget(back)
            again = QPushButton('استبدال كتاب آخر')
            again.setObjectName('Brand')
            again.setFixedHeight(40)
            again.setCursor(Qt.PointingHandCursor)
            again.clicked.connect(self.reset)
            self.side_box.addWidget(again)
            self.side_box.addStretch(1)
            return
        book = self.selected
        if book is None:
            self.side_box.addWidget(label('الكتاب', 'H2', align=Qt.AlignLeft))
            self.side_box.addWidget(label('اختر كتاباً من القائمة، وبعدها تضيف الملف الجديد مكانه.',
                                          'Muted', align=Qt.AlignLeft, wrap=True))
            self.side_box.addStretch(1)
            return
        shot = QLabel()
        pix = cover_pixmap(book)
        if pix is not None and not pix.isNull():
            shot.setPixmap(pix.scaled(120, 168, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        shot.setAlignment(Qt.AlignCenter)
        self.side_box.addWidget(shot)
        self.side_box.addWidget(label(book['title'], 'CardTitle', align=Qt.AlignCenter))
        self.side_box.addWidget(label(book['section'], 'Muted', align=Qt.AlignCenter))
        self.side_box.addSpacing(6)
        old_pages = app.pages_for(book)
        old_price = app.price_for(book)
        if self.source is None:
            self.side_box.addWidget(label(f'الصفحات الحالية: {old_pages:,}', 'Muted', align=Qt.AlignLeft))
            self.side_box.addWidget(label(f'السعر الحالي: {money(old_price)}', 'Muted', align=Qt.AlignLeft))
            self.side_box.addStretch(1)
            plus = QPushButton('  إضافة الملف الجديد')
            plus.setObjectName('Brand')
            plus.setIcon(icons.icon('plus', 18, '#FFFFFF'))
            plus.setFixedHeight(48)
            plus.setCursor(Qt.PointingHandCursor)
            plus.clicked.connect(self.pick_file)
            self.side_box.addWidget(plus)
            drop = QPushButton('إلغاء الاختيار')
            drop.setObjectName('Ghost')
            drop.setFixedHeight(36)
            drop.clicked.connect(self.reset)
            self.side_box.addWidget(drop)
            return
        new_price = papers(self.pages) * app.rate
        self.side_box.addWidget(label(self.source.name, 'Muted', align=Qt.AlignLeft))
        self.side_box.addSpacing(4)
        for title, before, after in (('الصفحات', f'{old_pages:,}', f'{self.pages:,}'),
                                     ('السعر', money(old_price), money(new_price))):
            row = QFrame()
            row.setObjectName('Inset')
            inner = QHBoxLayout(row)
            inner.setContentsMargins(12, 6, 12, 6)
            inner.addWidget(label(title, 'FieldLabel'))
            inner.addStretch(1)
            inner.addWidget(label(before, 'Muted'))
            inner.addWidget(label('←', 'Muted'))
            inner.addWidget(label(after, 'CardPrice'))
            self.side_box.addWidget(row)
        self.side_box.addSpacing(4)
        self.side_box.addWidget(label('اسم الكتاب', 'FieldLabel', align=Qt.AlignLeft))
        self.title_box = QLineEdit(book['title'])
        self.title_box.setFixedHeight(38)
        self.side_box.addWidget(self.title_box)
        self.side_box.addWidget(label('الملف القديم يبقى محفوظاً، وتقدر ترجع عنه بعد الاستبدال.',
                                      'Muted', align=Qt.AlignLeft, wrap=True))
        self.side_box.addStretch(1)
        apply_button = QPushButton('استبدال الكتاب')
        apply_button.setObjectName('Brand')
        apply_button.setFixedHeight(44)
        apply_button.setCursor(Qt.PointingHandCursor)
        apply_button.clicked.connect(self.apply)
        self.side_box.addWidget(apply_button)
        again = QPushButton('اختيار ملف آخر')
        again.setObjectName('Ghost')
        again.setFixedHeight(36)
        again.clicked.connect(self.pick_file)
        self.side_box.addWidget(again)

    # ---- the actions -------------------------------------------------
    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'اختر ملف PDF الجديد', str(Path.home()), 'PDF (*.pdf)')
        if not path:
            return
        source = Path(path)
        pages = 0
        if source.suffix.lower() == '.pdf':
            try:
                pages = importer.pdf_pages(source)
            except Exception:
                pages = 0
        if not pages:
            QMessageBox.warning(self, 'ملف غير صالح',
                                'هذا الملف ما ينفتح كـ PDF، أو تالف. الكتاب ما تغيّر.')
            return
        self.source = source
        self.pages = pages
        self.render_side()

    def apply(self):
        book = self.selected
        if book is None or self.source is None:
            return
        title = self.title_box.text().strip() or book['title']
        old_pages = self.app.pages_for(book)
        old_price = self.app.price_for(book)
        key = book.get('key') or book.get('id')
        old_manual = self.app.prices.get(key)
        try:
            record = self.app.catalog.replace(key, self.source, self.pages, title)
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر الاستبدال', str(error))
            return
        # the price follows the new page count through the same pricing as everywhere else
        self.app.set_price(book, None)
        self.app.books = self.app.catalog.load()[2]
        self.app.print_cache.clear()
        self.app.forget('books', 'categories', 'print')
        self.undo = dict(book_id=key, backup=record.get('backup', ''), pages=old_pages,
                         title=book['title'], price=old_manual)
        self.done = (f"{title}\nالصفحات: {old_pages:,} ← {self.pages:,}  ·  "
                     f"السعر: {money(old_price)} ← {money(papers(self.pages) * self.app.rate)}")
        self.selected = None
        self.source = None
        self.pages = 0
        self.fill()
        self.render_side()

    def undo_last(self):
        undo = self.undo
        if not undo:
            return
        try:
            self.app.catalog.restore_replaced(undo['book_id'], undo['backup'], undo['pages'], undo['title'])
        except Exception as error:
            QMessageBox.warning(self, 'تعذّر التراجع', str(error))
            return
        if undo['price']:
            self.app.set_price({'id': undo['book_id']}, undo['price'])
        self.app.books = self.app.catalog.load()[2]
        self.app.print_cache.clear()
        self.app.forget('books', 'categories', 'print')
        self.undo = None
        self.done = None
        self.fill()
        self.render_side()

    def reset(self):
        self.selected = None
        self.source = None
        self.pages = 0
        self.done = None
        self.fill()
        self.render_side()


def stat_card(row, title):
    """One figure in the row above a log: the number first, what it counts under it."""
    card = QFrame()
    card.setObjectName('Panel')
    shadow(card, 22, 6)
    inner = QVBoxLayout(card)
    inner.setContentsMargins(18, 14, 18, 14)
    inner.setSpacing(3)
    inner.addStretch(1)
    inner.addWidget(label(title, 'Muted', align=Qt.AlignLeft))
    value = label('0 د.ع', 'H2', align=Qt.AlignLeft)
    inner.addWidget(value)
    sub = label('', 'Muted', align=Qt.AlignLeft)
    inner.addWidget(sub)
    inner.addStretch(1)
    row.addWidget(card, 1)
    return value, sub


class SalesPage(QWidget):
    """مبيعات اليوم وسجلها: كل عملية طباعة أو نسخ تنزل هنا بسعرها.

    The log is a record, not a scratch pad: a sale is written once and stays. No line
    can be removed from this screen, and nothing else in the app erases one either, so
    a cancelled order is the owner's call and never a quiet edit at the counter."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.scope = 'today'
        self.day = self.today()
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('المبيعات', 'سجل اليوم وإجمالي المبيعات'))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        # one meaning per card, in the order he reads them: the money, then how many
        # operations made it, then the sheets behind those operations, then all time
        self.today_total, self.today_sub = stat_card(stats, 'مبيعات اليوم')
        self.count_total, self.count_sub = stat_card(stats, 'عمليات اليوم')
        self.sheets_total, self.sheets_sub = stat_card(stats, 'أوراق اليوم')
        self.all_total, self.all_sub = stat_card(stats, 'إجمالي كل الأيام')
        box.addLayout(stats)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.toggle = QPushButton('عرض كل الأيام')
        self.toggle.setObjectName('Ghost')
        self.toggle.clicked.connect(self.flip_scope)
        controls.addWidget(self.toggle)
        controls.addStretch(1)
        self.hint = label('', 'Muted')
        controls.addWidget(self.hint)
        reports = QPushButton('التقارير')
        reports.setObjectName('Ghost')
        reports.setCursor(Qt.PointingHandCursor)
        reports.setToolTip('تقرير يومي أو أسبوعي أو شهري بالمبيعات')
        reports.clicked.connect(lambda: self.app.route('reports'))
        controls.addWidget(reports)
        box.addLayout(controls)

        self.list_host = QWidget()
        self.list = QVBoxLayout(self.list_host)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.list_host)
        box.addWidget(scroll, 1)
        self.empty = label('ماكو مبيعات مسجّلة بعد', 'Muted', align=Qt.AlignCenter)
        box.addWidget(self.empty)
        self.refresh()

    @staticmethod
    def today():
        return date.today()

    def watch_day(self):
        """The counter belongs to one day: after midnight it starts again from zero."""
        today = self.today()
        if today != self.day:
            self.day = today
            self.refresh()

    def flip_scope(self):
        self.scope = 'all' if self.scope == 'today' else 'today'
        self.toggle.setText('عرض مبيعات اليوم' if self.scope == 'all' else 'عرض كل الأيام')
        self.refresh()

    def refresh(self):
        self.day = self.today()
        today = self.day.isoformat()
        try:
            everything = self.app.catalog.sales()
        except Exception:
            return
        todays = [sale for sale in everything if sale['at'].startswith(today)]
        shown = todays if self.scope == 'today' else everything
        self.today_total.setText(money(sum(sale['price'] for sale in todays)))
        self.today_sub.setText('سعر الأوراق المطبوعة')
        self.count_total.setText(f"{len(todays):,} عملية")
        self.count_sub.setText('طباعة ونسخ اليوم')
        self.sheets_total.setText(
            f"{sum(self.app.sale_sheets(sale) for sale in todays):,} ورقة")
        self.sheets_sub.setText('عدد الأوراق المطبوعة')
        self.all_total.setText(money(sum(sale['price'] for sale in everything)))
        self.all_sub.setText('من أول عملية مسجّلة')
        self.hint.setText(f"معروض {len(shown):,} عملية" + (' اليوم' if self.scope == 'today' else ''))

        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for sale in shown:
            row = QFrame()
            row.setObjectName('Panel')
            inner = QHBoxLayout(row)
            inner.setContentsMargins(14, 6, 14, 6)
            inner.setSpacing(10)
            stamp = sale['at'][11:16] if self.scope == 'today' else f"{sale['at'][8:10]}/{sale['at'][5:7]}  {sale['at'][11:16]}"
            inner.addWidget(label(stamp, 'Muted'))
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(label(sale['title'], 'CardTitle', align=Qt.AlignLeft))
            sheets = self.app.sale_sheets(sale)
            bits = [copies_text(sale.get('copies') or 1), sheets and f"{sheets:,} ورقة",
                    sale['mode'], sale['grade']]
            text.addWidget(label('  ·  '.join(b for b in bits if b), 'Muted', align=Qt.AlignLeft))
            inner.addLayout(text, 1)
            inner.addWidget(label(money(sale['price']), 'Price'))
            self.list.addWidget(row)
        self.list.addStretch(1)
        self.empty.setVisible(not shown)


class ReportsPage(QWidget):
    """التقارير: مبيعات يوم أو أسبوع أو شهر أو فترة يختارها، بالفلوس والأوراق.

    The same rows the sales screen writes, read as one period: what it took, how much
    paper it used, and what actually sold, biggest earner first."""

    PERIODS = [('today', 'اليوم'), ('week', 'هذا الأسبوع'), ('month', 'هذا الشهر'),
               ('custom', 'فترة مخصصة')]

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.period = 'today'
        self.day = self.today()
        self.first = self.day - timedelta(days=6)
        self.last = self.day
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('التقارير', 'مبيعات يوم أو أسبوع أو شهر'))

        # the period he reads by, in the same chip the app already uses for a chosen page
        picks = QHBoxLayout()
        picks.setSpacing(8)
        self.picks = {}
        for key, text in self.PERIODS:
            button = QPushButton(text)
            button.setObjectName('Page')
            button.setCheckable(True)
            button.setMinimumHeight(34)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, target=key: self.set_period(target))
            picks.addWidget(button)
            self.picks[key] = button
        picks.addStretch(1)
        self.range_note = label('', 'Muted')
        picks.addWidget(self.range_note)
        box.addLayout(picks)

        self.range_row = QFrame()
        self.range_row.setObjectName('Inset')
        inside = QHBoxLayout(self.range_row)
        inside.setContentsMargins(14, 8, 14, 8)
        inside.setSpacing(8)
        inside.addWidget(label('من', 'Muted'))
        self.from_box = self.day_box(self.first)
        inside.addWidget(self.from_box)
        inside.addWidget(label('إلى', 'Muted'))
        self.to_box = self.day_box(self.last)
        inside.addWidget(self.to_box)
        inside.addStretch(1)
        box.addWidget(self.range_row)
        self.range_row.setVisible(False)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.total, self.total_sub = stat_card(stats, 'إجمالي المبيعات')
        self.jobs, self.jobs_sub = stat_card(stats, 'عدد العمليات')
        self.sheets, self.sheets_sub = stat_card(stats, 'عدد الأوراق')
        self.copies, self.copies_sub = stat_card(stats, 'عدد النسخ')
        box.addLayout(stats)

        self.list_host = QWidget()
        self.list = QVBoxLayout(self.list_host)
        self.list.setContentsMargins(0, 2, 0, 0)
        self.list.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.list_host)
        box.addWidget(scroll, 1)
        self.empty = label('ماكو مبيعات بهذه الفترة', 'Muted', align=Qt.AlignCenter)
        box.addWidget(self.empty)
        self.refresh()

    @staticmethod
    def today():
        return date.today()

    def day_box(self, value):
        """A day field that reads 18/12/2026 on screen.

        Qt draws a date field's sections from the right on a right-to-left page, so the
        format is written in that order: it is stored year first and shown day first,
        which is how he says a date. The section he steps through still sits where he
        sees it."""
        box = QDateEdit(QDate(value.year, value.month, value.day))
        box.setCalendarPopup(True)
        box.setDisplayFormat('yyyy/MM/dd')
        box.setAlignment(Qt.AlignCenter)
        box.setMaximumDate(QDate(2999, 12, 31))
        # the popup reads Arabic: كانون الأول, and السبت on the right where the week starts
        calendar = box.calendarWidget()
        calendar.setLocale(QLocale(QLocale.Arabic, QLocale.Iraq))
        calendar.setLayoutDirection(Qt.RightToLeft)
        box.dateChanged.connect(lambda _=None: self.range_changed())
        return box

    def watch_day(self):
        """A new day moves اليوم, هذا الأسبوع and هذا الشهر on; a chosen range stays put."""
        today = self.today()
        if today != self.day:
            self.day = today
            self.refresh()

    def range_changed(self):
        """A day picked in either field is the report he wants, so it reads at once."""
        if self.period == 'custom':
            self.refresh()

    def set_period(self, key):
        self.period = key
        for name, button in self.picks.items():
            button.setChecked(name == key)
        self.range_row.setVisible(key == 'custom')
        self.refresh()

    def chosen(self):
        return self.from_box.date().toPython(), self.to_box.date().toPython()

    def range_text(self, first, last):
        """The days the report covers, written the way the footer writes today."""
        if first == last:
            return f'{day_label(first)} {first.year}'
        if first.year == last.year:
            return f'من {day_label(first)} إلى {day_label(last)} {last.year}'
        return f'من {day_label(first)} {first.year} إلى {day_label(last)} {last.year}'

    def refresh(self):
        self.day = self.today()
        if self.period == 'custom':
            first, last = store.period_days('custom', self.day, *self.chosen())
        else:
            first, last = store.period_days(self.period, self.day)
        self.first, self.last = first, last
        try:
            rows = self.app.catalog.sales_between(first, last)
        except Exception:
            return
        summary = store.report(rows)
        self.total.setText(money(summary['total']))
        self.total_sub.setText('مجموع الفترة')
        self.jobs.setText(f"{summary['jobs']:,} عملية")
        self.jobs_sub.setText('طباعة ونسخ')
        self.sheets.setText(f"{summary['sheets']:,} ورقة")
        self.sheets_sub.setText('عدد الأوراق المطبوعة')
        self.copies.setText(f"{summary['copies']:,} نسخة")
        self.copies_sub.setText('نسخ طبعتها المكتبة')
        self.range_note.setText(self.range_text(first, last))

        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if rows:
            self.list.addWidget(label('حسب الكتاب', 'H2', align=Qt.AlignLeft))
            for line in summary['lines']:
                self.list.addWidget(self.book_row(line))
            days = store.report_days(rows)
            if len(days) > 1:
                self.list.addSpacing(4)
                self.list.addWidget(label('حسب اليوم', 'H2', align=Qt.AlignLeft))
                for line in days:
                    self.list.addWidget(self.day_row(line))
        self.list.addStretch(1)
        self.empty.setVisible(not rows)

    def book_row(self, line):
        """One book in the period: what sold, how much of it, and what it brought."""
        row = QFrame()
        row.setObjectName('Panel')
        inner = QHBoxLayout(row)
        inner.setContentsMargins(14, 6, 14, 6)
        inner.setSpacing(10)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(label(line['title'], 'CardTitle', align=Qt.AlignLeft))
        bits = [copies_text(line['copies']), f"{line['jobs']:,} عملية",
                f"{line['sheets']:,} ورقة", line['grade']]
        text.addWidget(label('  ·  '.join(b for b in bits if b), 'Muted', align=Qt.AlignLeft))
        inner.addLayout(text, 1)
        inner.addWidget(label(money(line['total']), 'Price'))
        return row

    def day_row(self, line):
        """One day of the period: its takings and the paper behind them."""
        row = QFrame()
        row.setObjectName('Panel')
        inner = QHBoxLayout(row)
        inner.setContentsMargins(14, 6, 14, 6)
        inner.setSpacing(10)
        inner.addWidget(label(day_label(line['day']), 'CardTitle'))
        inner.addStretch(1)
        inner.addWidget(label(f"{line['jobs']:,} عملية  ·  {line['sheets']:,} ورقة", 'Muted'))
        inner.addWidget(label(money(line['total']), 'Price'))
        return row


class AboutPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(12)
        box.addWidget(PageHeader('حول البرنامج'))
        panel = QFrame()
        panel.setObjectName('Panel')
        shadow(panel, 26, 8)
        inner = QVBoxLayout(panel)
        inner.setContentsMargins(24, 24, 24, 24)
        inner.setSpacing(8)
        inner.addStretch(3)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(self.app.theme_name == 'light').scaled(
            300, 190, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        inner.addWidget(logo)
        # no typed name under the mark: the mark's calligraphy already spells it
        inner.addWidget(label(f'الإصدار {VERSION}', 'Muted', align=Qt.AlignCenter))
        check = QPushButton('تحقق من التحديثات')
        check.setObjectName('Ghost')
        check.setFixedWidth(190)
        check.setCursor(Qt.PointingHandCursor)
        check.clicked.connect(lambda: self.app.start_update_check(speak=True))
        inner.addWidget(check, 0, Qt.AlignHCenter)
        self.update_note = label(self.app.update_status or '', 'Muted', align=Qt.AlignCenter,
                                 wrap=True)
        inner.addWidget(self.update_note)
        inner.addSpacing(10)
        for line in ['برنامج مكتبة الملتقى للقرطاسية والتصوير: عرض كتب PDF وطباعتها وحساب سعر الورق.',
                     'يشتغل بلا إنترنت، والكتب تنحفظ جوّا البرنامج.',
                     'الأسعار: سعر الورقة من الإعدادات، والوجهين يحسب نصف عدد الصفحات مع تدوير للأعلى.']:
            inner.addWidget(label(line, 'Muted', align=Qt.AlignCenter))
        inner.addStretch(4)
        box.addWidget(panel, 1)

    def refresh(self):
        pass


def load_fonts():
    """Load every ttf in assets/fonts and hand each role a face.

    The family names are read from the files themselves, so a dropped-in face takes
    over with no code change: PNU leads the headings, Tajawal the words, Cairo the
    figures. Each role falls back, so a missing file never breaks the app.
    """
    folder = theme.ASSETS / 'fonts'
    families = []
    if folder.is_dir():
        for path in sorted(folder.glob('*.ttf')):
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id >= 0:
                families.extend(QFontDatabase.applicationFontFamilies(font_id))

    def pick(*wanted):
        for name in wanted:
            if name in families:
                return name
        return None

    theme.FONT_DISPLAY = pick('PNU', 'Cairo', 'Tajawal Medium', 'Tajawal') or 'Segoe UI'
    theme.FONT = pick('Tajawal', 'Tajawal Medium', 'PNU', 'Cairo') or 'Segoe UI'
    theme.FONT_NUM = pick('Cairo', 'PNU', 'Tajawal Medium', 'Tajawal') or theme.FONT
    return families


def main():
    # Qt 6 scales high-DPI screens by itself; setting the Qt 5 attribute there only warns.
    if int(qVersion().split('.')[0]) < 6 and hasattr(Qt, 'AA_EnableHighDpiScaling'):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    # An exception inside a Qt slot used to vanish: log it and print it to the console.
    sys.excepthook = lambda kind, value, tb: log_error('uncaught', value.with_traceback(tb))
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())          # taskbar, Alt-Tab and every window
    load_fonts()
    font = QFont(theme.FONT)
    font.setPointSizeF(11.5)
    app.setFont(font)
    app.setLayoutDirection(Qt.RightToLeft)
    folder = store.current_folder()
    catalog = store.Catalog(folder)
    window = App(catalog)
    # open inside whatever screen he is on: a 1180 window on a 1100 screen hides its
    # left edge, which is what cut the الأقسام names on his laptop
    screen = QApplication.primaryScreen()
    area = screen.availableGeometry() if screen is not None else None
    if area is not None:
        width = max(940, min(1180, area.width() - 40))
        height = max(620, min(770, area.height() - 60))
        window.setMinimumSize(min(940, width), min(600, height))
        window.resize(width, height)
        window.move(area.x() + (area.width() - width) // 2,
                    area.y() + (area.height() - height) // 2)
    else:
        window.resize(1180, 770)
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
