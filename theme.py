# -*- coding: utf-8 -*-
"""Palette, typography and the QSS sheet for مكتبة الملتقى (PySide6)."""
import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
# Three faces, one role each. main.load_fonts() fills these in at startup from
# whatever it finds in assets/fonts, so a dropped-in ttf changes the faces with
# no code change.
FONT = 'Tajawal'          # words: book names, captions, labels, body
FONT_DISPLAY = 'PNU'      # headings: page titles, card titles, brand
FONT_NUM = 'Cairo'        # figures: every number and price
BRAND = '#8F0B34'          # the deep maroon of the logo artwork
ACCENT = '#F3C15E'         # the amber: prices, and nothing else
WARM = '#CD8B56'           # the warm mid that every neutral leans towards
CREAM = '#F1E1C8'          # the light the logo sits on
GOLD = ACCENT


def mix(color, other, amount):
    """One colour on its way to another: the only way the palette makes a tint."""
    first = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    second = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(a + (b - a) * amount) for a, b in zip(first, second)]
    return '#%02X%02X%02X' % tuple(mixed)


# Everything else comes from those four colours, so the app reads as one family:
# the maroon is the identity, the amber is only ever money, and the neutrals are
# the maroon mixed towards the warm mid instead of towards a grey.
BRAND_DEEP = mix(BRAND, '#000000', 0.66)      # the wash behind the logo
BRAND_LIFT = mix(BRAND, '#FFFFFF', 0.14)      # the lit stop in the maroon gradients
BRAND_BRIGHT = mix(BRAND, '#FFFFFF', 0.26)    # the warm end of a gradient
BRAND_HOT = mix(BRAND, '#FFFFFF', 0.10)       # the accent on the light theme

# Design tokens (used by every screen, so nothing invents its own size):
#   type   11 field label · 12 meta · 13 body · 15 card title · 17 section title
#          20 page title · 22 price on a card · 26 price in a detail · 34 total
#   space  4 · 8 · 12 · 16 · 24 · 32   radius 16 panel/card · 12 inset · 10 control
#   height 36 control/button · 44 input · 54 page tab
DARK = dict(
    bg=mix('#170C10', BRAND_DEEP, 0.35), rail=mix('#221619', BRAND_DEEP, 0.30),
    panel=mix('#281B1E', BRAND_DEEP, 0.28), inset=mix('#332427', BRAND_DEEP, 0.22),
    edge=mix(WARM, '#FFFFFF', 0.30),
    text=CREAM, muted=mix(CREAM, '#2A1D20', 0.55),
    accent=ACCENT, brand=BRAND, brand_deep=BRAND_DEEP,
    hover=mix('#3A2A2D', BRAND_DEEP, 0.20), soft=mix('#221619', BRAND_DEEP, 0.30),
    shadow=150, art_a=mix('#221619', BRAND_DEEP, 0.30), art_b=BRAND_DEEP,
    hot=BRAND, pink=mix(CREAM, BRAND_LIFT, 0.35), brand_lift=BRAND_LIFT,
    brand_bright=BRAND_BRIGHT, brand_hot=BRAND_HOT,
    frame=mix(WARM, '#FFFFFF', 0.30), chrome_a=BRAND_DEEP, chrome_b=BRAND_DEEP,
    chrome_edge='rgba(205, 139, 86, 120)',
    foot_a=mix('#281B1E', BRAND_DEEP, 0.28), foot_b=mix('#221619', BRAND_DEEP, 0.30),
    foot_edge='rgba(205, 139, 86, 170)',
    band_a=BRAND_DEEP, band_b=mix('#281B1E', BRAND_DEEP, 0.28),
    band_c=mix('#170C10', BRAND_DEEP, 0.35),
    band_text=CREAM, band_meta=mix(CREAM, '#2A1D20', 0.35),
    card_b=mix(mix('#221619', BRAND_DEEP, 0.30), WARM, 0.10),
)
LIGHT = dict(
    bg='#F8F1E8', rail='#FFFFFF', panel='#FFFFFF',
    inset=mix(CREAM, '#FFFFFF', 0.55), edge=mix(WARM, '#FFFFFF', 0.45),
    text='#2A1015', muted=mix(BRAND_DEEP, CREAM, 0.42),
    accent=mix(ACCENT, '#7A3A12', 0.42), brand=BRAND, brand_deep=BRAND_DEEP,
    hover=mix(CREAM, '#FFFFFF', 0.35), soft=mix(CREAM, '#FFFFFF', 0.55),
    shadow=60, art_a='#FDF7F0', art_b=mix(CREAM, WARM, 0.30),
    hot=BRAND_HOT, pink=mix(CREAM, BRAND_LIFT, 0.30), brand_lift=BRAND_LIFT,
    brand_bright=BRAND_BRIGHT, brand_hot=BRAND_HOT,
    frame=BRAND, chrome_a=BRAND, chrome_b=BRAND_DEEP, chrome_edge=BRAND_DEEP,
    foot_a='#FFFFFF', foot_b=mix(CREAM, '#FFFFFF', 0.60),
    foot_edge='rgba(205, 139, 86, 90)',
    band_a=mix(CREAM, BRAND_LIFT, 0.18), band_b='#F8F1E8', band_c='#FFFFFF',
    band_text=BRAND_DEEP, band_meta=mix(BRAND_DEEP, CREAM, 0.42),
    card_b='#FBF3EA',
)


def fit(size):
    """The type scale, in one place. Everything steps up together so the hierarchy
    survives, and the small print takes the biggest relative lift: he reads this at
    arm's length on a counter, and the fine print is what he cannot make out."""
    if size <= 11:
        return size + 3
    if size <= 14:
        return size + 2
    return int(round(size * 1.13))


def scale_qss(text):
    """Apply the type scale to every px size in a stylesheet."""
    return re.sub(r'font-size:\s*(\d+)px',
                  lambda m: 'font-size: %dpx' % fit(int(m.group(1))), text)


def sheet(c):
    """QSS for one palette. Object names carry the roles."""
    raw = f"""
* {{
    font-family: '{FONT}', 'Tajawal', 'Segoe UI';
    font-size: 13px;
    color: {c['text']};
}}
QWidget#Root {{
    background: {c['bg']}; border: 1px solid rgba(196, 32, 85, 150); border-radius: 18px;
}}
QWidget#Body {{ background: transparent; }}
QFrame#TitleStrip {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['chrome_a']}, stop:1 {c['chrome_b']});
    border-bottom: 1px solid {c['chrome_edge']};
    border-top-left-radius: 17px; border-top-right-radius: 17px;
}}
QLabel#ChromeName {{ color: #FFFFFF; font-size: 15px; font-weight: bold; }}
QPushButton#WinBtn, QPushButton#WinClose {{
    background: transparent; border: none; border-radius: 6px; padding: 0;
}}
QPushButton#WinBtn:hover {{ background: rgba(255, 255, 255, 26); }}
QPushButton#WinClose:hover {{ background: #B3123A; }}
QFrame#FootPanel, QFrame#FootLink {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['foot_a']}, stop:1 {c['foot_b']});
    border: 1px solid {c['foot_edge']}; border-radius: 11px;
}}
QFrame#FootPanel QLabel, QFrame#FootLink QLabel {{ font-size: 14px; }}
QFrame#FootLink:hover {{ border: 1px solid {c['accent']}; }}
QWidget#DialogRoot {{ background: {c['panel']}; }}
QFrame#Rail {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['panel']}, stop:0.45 {c['rail']}, stop:1 {c['card_b']});
    border-left: 1px solid {c['edge']};
    border-bottom-right-radius: 17px;
}}
QLabel#BrandName {{ font-size: 17px; font-weight: bold; }}
QLabel#PageTitle {{ font-size: 17px; font-weight: bold; color: {c['band_text']}; }}
QLabel#PageSub {{ font-size: 11px; color: {c['band_meta']}; }}
QLabel#Muted {{ color: {c['muted']}; }}
QLabel#Gold {{ color: {c['accent']}; }}
QLabel#H1 {{ font-size: 30px; font-weight: bold; }}
QLabel#H2 {{ font-size: 17px; font-weight: bold; }}
QLabel#CardTitle {{ font-size: 15px; font-weight: bold; }}
QLabel#Meta {{ font-size: 12px; color: {c['muted']}; }}
QLabel#FieldLabel {{ font-size: 11px; color: {c['muted']}; }}
QLabel#Price {{ font-size: 22px; font-weight: bold; color: {c['accent']}; }}
QLabel#DetailPrice {{ font-size: 26px; font-weight: bold; color: {c['accent']}; }}
QLabel#CardName {{ font-size: 15px; font-weight: bold; }}
QLabel#CardTitle {{ font-family: '{FONT}', 'Segoe UI'; font-size: 15px; font-weight: bold; }}
QLabel#CardPrice {{ font-size: 15px; font-weight: bold; color: {c['accent']}; }}
QLabel#TabTitle {{ font-size: 20px; font-weight: bold; color: {c['band_text']}; }}
QLabel#BandMeta {{ font-size: 12px; color: {c['band_meta']}; }}
QFrame#TabHeader, QFrame#Header {{
    background: qlineargradient(x1:1, y1:0, x2:0, y2:0,
                                stop:0 {c['band_a']}, stop:0.55 {c['band_b']}, stop:1 {c['band_c']});
    border: 1px solid {c['edge']};
    border-radius: 22px;
}}
QLabel#BigPrice {{ font-size: 34px; font-weight: bold; color: {c['accent']}; }}
/* one face per role: PNU for headings, Tajawal for words, Cairo for figures */
QLabel#PageTitle, QLabel#TabTitle, QLabel#H1, QLabel#H2,
QLabel#BrandName, QLabel#ChromeName {{
    font-family: '{FONT_DISPLAY}', '{FONT}', 'Segoe UI';
}}
QLabel#Price, QLabel#CardPrice, QLabel#BookPrice, QLabel#DetailPrice,
QLabel#BigPrice, QLabel#FigurePrice, QLabel#FigureValue {{
    font-family: '{FONT_NUM}', '{FONT}', 'Segoe UI';
}}
QLabel#FigureCurrency {{ font-family: '{FONT}', 'Segoe UI'; font-size: 12px; color: {c['accent']}; }}

QFrame#Panel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['panel']}, stop:1 {c['card_b']});
    border: 1px solid {c['edge']}; border-radius: 22px;
}}
QPushButton#PickRow {{ background: transparent; border: 1px solid transparent;
                       border-radius: 16px; text-align: right; }}
QPushButton#PickRow:hover {{ background: {c['hover']}; }}
QPushButton#PickRow[active="true"] {{ background: {c['hover']}; border-color: {c['hot']}; }}
QFrame#Inset {{ background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 16px; }}
QFrame#Card {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['panel']}, stop:1 {c['card_b']});
    border: 1px solid {c['edge']}; border-radius: 22px;
}}
QFrame#Card:hover {{ border: 1px solid {c['hot']}; }}
QFrame#BookCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {c['panel']}, stop:1 {c['card_b']});
    border: 1px solid {c['edge']}; border-radius: 22px;
}}
QFrame#BookCard:hover {{ border: 1px solid {c['hot']}; }}
QFrame#Chip {{
    background: {c['soft']}; border: 1px solid {c['edge']}; border-radius: 8px;
}}
QLabel#ChipText {{ font-size: 12px; font-weight: bold; color: {c['accent']}; }}
QLabel#ChipTextMuted {{ font-size: 12px; color: {c['muted']}; }}
QLabel#BookName {{ font-size: 13px; font-weight: bold; }}
QLabel#BookPrice {{ font-size: 15px; font-weight: bold; color: {c['accent']}; }}

QPushButton {{
    background: {c['soft']}; border: 1px solid {c['edge']}; border-radius: 10px;
    padding: 9px 16px;
}}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:focus {{ border: 1px solid {c['accent']}; }}
QPushButton:disabled {{ color: {c['muted']}; background: {c['panel']}; border-color: {c['edge']}; }}
QPushButton#Brand {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 {c['brand_lift']}, stop:0.38 {c['brand']}, stop:1 {c['brand_deep']});
    border: 1px solid {c['brand_lift']}; color: #FFFFFF; font-weight: bold;
}}
QPushButton#Brand:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 {c['brand']}, stop:0.55 {c['brand_lift']}, stop:1 {c['brand']});
    border: 1px solid {c['accent']};
}}
QPushButton#Brand:focus {{ border: 1px solid {c['accent']}; }}
QPushButton#Brand:disabled {{ background: {c['soft']}; color: {c['muted']}; border: 1px solid {c['edge']}; }}
QPushButton#Ghost {{ background: transparent; border: 1px solid {c['edge']}; }}
QPushButton#Ghost:hover {{ background: {c['hover']}; }}
QPushButton#Flat {{ background: transparent; border: none; padding: 6px 8px; }}
QPushButton#Flat:hover {{ background: {c['hover']}; border-radius: 8px; }}
QPushButton#Nav {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {c['panel']}, stop:1 {c['inset']});
    border: 1px solid {c['edge']}; border-radius: 14px; padding: 11px 14px;
    text-align: right; font-size: 14px;
}}
QPushButton#Nav:hover {{ background: {c['hover']}; border: 1px solid {c['hot']}; }}
QPushButton#Nav:checked {{
    background: qlineargradient(x1:1, y1:0, x2:0, y2:1,
                                stop:0 {c['brand_lift']}, stop:0.42 {c['brand']},
                                stop:1 {c['brand_deep']});
    border: 1px solid {c['accent']}; color: #FFFFFF; font-weight: bold;
}}
QPushButton#Tile {{
    background: {c['panel']}; border: 1px solid {c['edge']}; border-radius: 16px; padding: 0;
}}
QPushButton#Tile:hover {{ background: {c['hover']}; border: 1px solid {c['brand']}; }}
QPushButton#Tile:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 {c['brand_lift']}, stop:0.5 {c['brand']}, stop:1 {c['brand_deep']});
    border: 2px solid {c['accent']};
}}
QFrame#Sep {{ background: {c['edge']}; border: none; }}
QPushButton#Page {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 12px;
    padding: 4px 10px; min-width: 14px;
}}
QPushButton#Page:hover {{ background: {c['hover']}; border: 1px solid {c['hot']}; }}
QPushButton#Page:checked {{
    background: qlineargradient(x1:1, y1:0, x2:0, y2:1,
                                stop:0 {c['brand_lift']}, stop:0.5 {c['brand']}, stop:1 {c['brand_deep']});
    color: #FFFFFF; border: 1px solid {c['accent']};
}}
QPushButton#Pager {{
    background: {c['soft']}; border: 1px solid {c['edge']}; border-radius: 9px;
    padding: 0; min-width: 36px; min-height: 36px;
}}
QPushButton#Pager:hover {{ background: {c['hover']}; }}
QPushButton#Pager:checked {{ background: {c['brand']}; border: none; color: #FFFFFF; font-weight: bold; }}
QPushButton#Pager:disabled {{ color: {c['muted']}; }}

QLineEdit {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 10px;
    padding: 9px 12px; selection-background-color: {c['brand']};
}}
QLineEdit:focus {{ border: 1px solid {c['brand']}; }}
QLineEdit#HeroSearch {{
    background: rgba(42, 29, 38, 235); border: 1px solid rgba(161, 90, 112, 150);
    border-radius: 18px; padding: 10px 16px; font-size: 14px; color: #CEBBBB;
}}
QComboBox {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 10px;
    padding: 8px 12px; min-width: 140px;
}}
QComboBox:focus {{ border: 1px solid {c['brand']}; }}
QComboBox:disabled {{ color: {c['muted']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QSpinBox {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 10px;
    padding: 4px 6px; selection-background-color: {c['brand']};
}}
QSpinBox:focus {{ border: 1px solid {c['brand']}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; border: none; }}
/* the day pickers on the reports screen: same inset field as a combo box */
QDateEdit {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 10px;
    padding: 7px 10px; min-width: 132px; selection-background-color: {c['brand']};
}}
QDateEdit:focus {{ border: 1px solid {c['brand']}; }}
QDateEdit::drop-down {{ border: none; width: 22px; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {c['inset']}; }}
QCalendarWidget QToolButton {{ color: {c['text']}; background: transparent; padding: 4px 8px; }}
QCalendarWidget QAbstractItemView {{
    background: {c['panel']}; color: {c['text']}; outline: none;
    selection-background-color: {c['brand']}; selection-color: #FFFFFF;
}}
QPushButton#Step {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 10px;
    font-size: 17px; font-weight: bold; padding: 0px;
}}
QPushButton#Step:hover {{ border: 1px solid {c['brand']}; color: {c['accent']}; }}
QComboBox QAbstractItemView {{
    background: {c['panel']}; border: 1px solid {c['edge']};
    selection-background-color: {c['brand']}; outline: none;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['edge']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QProgressBar {{
    background: {c['inset']}; border: none; border-radius: 5px; height: 8px; text-align: center;
}}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
QToolTip {{ background: {c['panel']}; color: {c['text']}; border: 1px solid {c['edge']}; }}
"""
    return scale_qss(raw)
