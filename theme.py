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
BRAND = '#741737'
GOLD = '#C9A64A'


def mix(color, other, amount):
    """One colour on its way to another: the only way the palette makes a tint."""
    first = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    second = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(a + (b - a) * amount) for a, b in zip(first, second)]
    return '#%02X%02X%02X' % tuple(mixed)


# The shades every screen derives from the one identity colour, so changing BRAND
# changes the whole app and nothing else has to be touched. Every shade is mixed
# towards white or black, never towards another hue, so a navy stays navy.
BRAND_LIFT = mix(BRAND, '#FFFFFF', 0.19)      # the lighter stop in the gradients
BRAND_BRIGHT = mix(BRAND, '#FFFFFF', 0.32)    # the lit end of a gradient
BRAND_HOT = mix(BRAND, '#FFFFFF', 0.24)       # the accent on the light theme
BRAND_DEEP = mix(BRAND, '#000000', 0.62)      # the wash behind the logo

# Design tokens (used by every screen, so nothing invents its own size):
#   type   11 field label · 12 meta · 13 body · 15 card title · 17 section title
#          20 page title · 22 price on a card · 26 price in a detail · 34 total
#   space  4 · 8 · 12 · 16 · 24 · 32   radius 16 panel/card · 12 inset · 10 control
#   height 36 control/button · 44 input · 54 page tab
DARK = dict(
    bg='#16070F', rail='#1A1015', panel='#211820', inset='#2A1D26', edge='#A15A70',
    text='#CEBBBB', muted='#927372', accent=GOLD, brand=BRAND, brand_deep=BRAND_DEEP,
    hover='#2A1D26', soft='#1A1015', shadow=150, art_a='#1A1015', art_b=BRAND_DEEP,
    hot=BRAND, pink='#BDA4A4', brand_lift=BRAND_LIFT,
    brand_bright=BRAND_BRIGHT, brand_hot=BRAND_HOT,
    frame='#A15A70', chrome_a=BRAND_DEEP, chrome_b=BRAND_DEEP,
    chrome_edge='rgba(161, 90, 112, 120)',
    foot_a='#211820', foot_b='#1A1015', foot_edge='rgba(161, 90, 112, 170)',
    band_a=BRAND_DEEP, band_b='#211820', band_c='#16070F',
    band_text='#CEBBBB', band_meta='#BDA4A4', card_b='#1A1015',
)
LIGHT = dict(
    bg='#F6EFEA', rail='#FFFFFF', panel='#FFFFFF', inset='#F4EAE6', edge='#E0C9D2',
    text='#2A1620', muted='#7C6570', accent='#A8812A', brand=BRAND, brand_deep=BRAND_DEEP,
    hover='#F7E9EC', soft='#FBEFEA', shadow=60, art_a='#FDF6F3', art_b='#F0DBD4',
    hot=BRAND_HOT, pink='#F3D5DF', brand_lift=BRAND_LIFT,
    brand_bright=BRAND_BRIGHT, brand_hot=BRAND_HOT,
    frame='#9A1B3F', chrome_a=BRAND, chrome_b=BRAND_DEEP, chrome_edge='#73122E',
    foot_a='#FFFFFF', foot_b='#F7ECE6', foot_edge='rgba(180, 150, 160, 90)',
    band_a='#F6E2E7', band_b='#FBEFEA', band_c='#FFFFFF',
    band_text='#7A1030', band_meta='#8A6B78', card_b='#FBF4EF',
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
    background: {c['rail']}; border-left: 1px solid {c['edge']};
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
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c['brand']}, stop:1 {c['brand_deep']});
    border: none; color: #FFFFFF; font-weight: bold;
}}
QPushButton#Brand:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c['brand_deep']}, stop:1 {c['brand']});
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
                                stop:0 {c['brand']}, stop:0.55 {c['brand_lift']}, stop:1 {c['hot']});
    border: 1px solid #A15A70; color: #FFFFFF; font-weight: bold;
}}
QPushButton#Tile {{
    background: {c['panel']}; border: 1px solid {c['edge']}; border-radius: 16px; padding: 0;
}}
QPushButton#Tile:hover {{ background: {c['hover']}; border: 1px solid {c['brand']}; }}
QPushButton#Tile:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c['brand']}, stop:1 {c['brand_deep']});
    border: 2px solid {GOLD};
}}
QFrame#Sep {{ background: {c['edge']}; border: none; }}
QPushButton#Page {{
    background: {c['inset']}; border: 1px solid {c['edge']}; border-radius: 12px;
    padding: 4px 10px; min-width: 14px;
}}
QPushButton#Page:hover {{ background: {c['hover']}; border: 1px solid {c['hot']}; }}
QPushButton#Page:checked {{
    background: qlineargradient(x1:1, y1:0, x2:0, y2:1,
                                stop:0 {c['brand']}, stop:1 {c['hot']});
    color: #FFFFFF; border: 1px solid #A15A70;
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
