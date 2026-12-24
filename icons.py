# -*- coding: utf-8 -*-
"""Vector icons drawn with QPainter, so the app ships no image files for them."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _pen(color, width=1.8):
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _home(p, r):
    p.drawPolyline([QPointF(r.x() + 1, r.y() + 9), QPointF(r.center().x(), r.y() + 2),
                    QPointF(r.right() - 1, r.y() + 9)])
    p.drawRect(QRectF(r.x() + 3.5, r.y() + 9, r.width() - 7, r.height() - 11))
    p.drawRect(QRectF(r.center().x() - 1.6, r.bottom() - 8, 3.2, 6))


def _grid(p, r):
    w = (r.width() - 5) / 2
    h = (r.height() - 5) / 2
    for i in range(2):
        for j in range(2):
            p.drawRoundedRect(QRectF(r.x() + 1 + i * (w + 3), r.y() + 1 + j * (h + 3), w, h), 1.6, 1.6)


def _book(p, r):
    p.drawRoundedRect(QRectF(r.x() + 3, r.y() + 1.5, r.width() - 6, r.height() - 3), 2, 2)
    p.drawLine(QPointF(r.x() + 6.5, r.y() + 1.5), QPointF(r.x() + 6.5, r.bottom() - 1.5))


def _openbook(p, r):
    mid = r.center().x()
    top, bottom = r.y() + 3.0, r.bottom() - 2.0
    p.drawPolyline([QPointF(r.x() + 1, top + 1.5), QPointF(mid, top - 1.0),
                    QPointF(r.right() - 1, top + 1.5)])
    p.drawPolyline([QPointF(r.x() + 1, top + 1.5), QPointF(r.x() + 1, bottom),
                    QPointF(mid, bottom + 1.5), QPointF(r.right() - 1, bottom),
                    QPointF(r.right() - 1, top + 1.5)])
    p.drawLine(QPointF(mid, top - 1.0), QPointF(mid, bottom + 1.5))
    for step in (1, 2):
        y = top + 3.6 * step
        p.drawLine(QPointF(r.x() + 3, y + 1.2), QPointF(mid - 2, y - 0.6))
        p.drawLine(QPointF(mid + 2, y - 0.6), QPointF(r.right() - 3, y + 1.2))


def _cart(p, r):
    p.drawPolyline([QPointF(r.x() + 1, r.y() + 2), QPointF(r.x() + 4, r.y() + 2),
                    QPointF(r.x() + 6.5, r.y() + 13), QPointF(r.right() - 2, r.y() + 13)])
    p.drawLine(QPointF(r.x() + 4.5, r.y() + 5.5), QPointF(r.right() - 2, r.y() + 5.5))
    p.drawEllipse(QPointF(r.x() + 7.5, r.bottom() - 2), 1.6, 1.6)
    p.drawEllipse(QPointF(r.right() - 3.5, r.bottom() - 2), 1.6, 1.6)


def _printer(p, r):
    p.drawRect(QRectF(r.x() + 3, r.y() + 1.5, r.width() - 6, 4))
    p.drawRoundedRect(QRectF(r.x() + 1, r.y() + 6, r.width() - 2, r.height() - 11), 2, 2)
    p.drawRect(QRectF(r.x() + 4, r.y() + 13, r.width() - 8, r.height() - 14.5))


def _gear(p, r):
    c = r.center()
    p.drawEllipse(c, r.width() * 0.24, r.width() * 0.24)
    for i in range(8):
        p.save()
        p.translate(c)
        p.rotate(i * 45)
        p.drawLine(QPointF(0, -r.width() * 0.32), QPointF(0, -r.width() * 0.46))
        p.restore()


def _info(p, r):
    p.drawEllipse(r.adjusted(1.5, 1.5, -1.5, -1.5))
    p.drawLine(QPointF(r.center().x(), r.y() + 7), QPointF(r.center().x(), r.bottom() - 4))
    p.drawPoint(QPointF(r.center().x(), r.y() + 4.6))


def _search(p, r):
    p.drawEllipse(QRectF(r.x() + 2, r.y() + 2, r.width() - 9, r.height() - 9))
    p.drawLine(QPointF(r.right() - 6.5, r.bottom() - 6.5), QPointF(r.right() - 1.5, r.bottom() - 1.5))


def _download(p, r):
    p.drawLine(QPointF(r.center().x(), r.y() + 2), QPointF(r.center().x(), r.bottom() - 7))
    p.drawPolyline([QPointF(r.center().x() - 4, r.bottom() - 11), QPointF(r.center().x(), r.bottom() - 7),
                    QPointF(r.center().x() + 4, r.bottom() - 11)])
    p.drawPolyline([QPointF(r.x() + 2.5, r.bottom() - 3.5), QPointF(r.right() - 2.5, r.bottom() - 3.5)])


def _folder(p, r):
    path = QPainterPath(QPointF(r.x() + 1.5, r.y() + 4.5))
    path.lineTo(r.x() + 8, r.y() + 4.5)
    path.lineTo(r.x() + 9.5, r.y() + 6.5)
    path.lineTo(r.right() - 1.5, r.y() + 6.5)
    path.lineTo(r.right() - 1.5, r.bottom() - 2.5)
    path.lineTo(r.x() + 1.5, r.bottom() - 2.5)
    path.closeSubpath()
    p.drawPath(path)


def _backup(p, r):
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 3, r.width() - 3, 5), 1.6, 1.6)
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 10, r.width() - 3, 5), 1.6, 1.6)
    p.drawLine(QPointF(r.x() + 6, r.y() + 5.5), QPointF(r.right() - 5, r.y() + 5.5))
    p.drawLine(QPointF(r.x() + 6, r.y() + 12.5), QPointF(r.right() - 5, r.y() + 12.5))
    p.drawLine(QPointF(r.center().x(), r.y() + 17), QPointF(r.center().x(), r.bottom() - 1))


def _system(p, r):
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 2.5, r.width() - 3, r.height() - 8), 2, 2)
    p.drawLine(QPointF(r.center().x(), r.bottom() - 5), QPointF(r.center().x(), r.bottom() - 2))
    p.drawLine(QPointF(r.center().x() - 4, r.bottom() - 2), QPointF(r.center().x() + 4, r.bottom() - 2))


def _moon(p, r):
    path = QPainterPath()
    path.moveTo(r.right() - 3, r.y() + 5)
    path.arcTo(QRectF(r.x() + 2, r.y() + 2, r.width() - 4, r.height() - 4), 70, 250)
    path.arcTo(QRectF(r.x() + 7, r.y() + 1, r.width() - 6, r.height() - 6), 320, -250)
    p.drawPath(path)


def _sun(p, r):
    c = r.center()
    p.drawEllipse(c, r.width() * 0.2, r.width() * 0.2)
    for i in range(8):
        p.save(); p.translate(c); p.rotate(i * 45)
        p.drawLine(QPointF(0, -r.width() * 0.3), QPointF(0, -r.width() * 0.44)); p.restore()


def _auto(p, r):
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 3, r.width() - 3, r.height() - 8), 2, 2)
    p.drawLine(QPointF(r.center().x(), r.bottom() - 5), QPointF(r.center().x(), r.bottom() - 2))
    p.drawLine(QPointF(r.center().x() - 4, r.bottom() - 2), QPointF(r.center().x() + 4, r.bottom() - 2))


def _eye(p, r):
    path = QPainterPath(QPointF(r.x() + 1.5, r.center().y()))
    path.quadTo(QPointF(r.center().x(), r.y() - 1.5), QPointF(r.right() - 1.5, r.center().y()))
    path.quadTo(QPointF(r.center().x(), r.bottom() + 1.5), QPointF(r.x() + 1.5, r.center().y()))
    p.drawPath(path)
    p.drawEllipse(r.center(), r.width() * 0.13, r.width() * 0.13)


def _close(p, r):
    p.drawLine(QPointF(r.x() + 5, r.y() + 5), QPointF(r.right() - 5, r.bottom() - 5))
    p.drawLine(QPointF(r.right() - 5, r.y() + 5), QPointF(r.x() + 5, r.bottom() - 5))


def _chevron(p, r):
    p.drawPolyline([QPointF(r.x() + 6, r.y() + 5), QPointF(r.center().x() + 2, r.center().y()),
                    QPointF(r.x() + 6, r.bottom() - 5)])


def _plus(p, r):
    p.drawLine(QPointF(r.center().x(), r.y() + 5), QPointF(r.center().x(), r.bottom() - 5))
    p.drawLine(QPointF(r.x() + 5, r.center().y()), QPointF(r.right() - 5, r.center().y()))


def _minus(p, r):
    p.drawLine(QPointF(r.x() + 5, r.center().y()), QPointF(r.right() - 5, r.center().y()))


def _calendar(p, r):
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 3, r.width() - 3, r.height() - 4.5), 2, 2)
    p.drawLine(QPointF(r.x() + 1.5, r.y() + 7.5), QPointF(r.right() - 1.5, r.y() + 7.5))
    p.drawLine(QPointF(r.x() + 5.5, r.y() + 1), QPointF(r.x() + 5.5, r.y() + 5))
    p.drawLine(QPointF(r.right() - 5.5, r.y() + 1), QPointF(r.right() - 5.5, r.y() + 5))


def _clock(p, r):
    p.drawEllipse(QRectF(r.x() + 1.5, r.y() + 1.5, r.width() - 3, r.height() - 3))
    p.drawLine(QPointF(r.center().x(), r.center().y()), QPointF(r.center().x(), r.y() + 5))
    p.drawLine(QPointF(r.center().x(), r.center().y()), QPointF(r.right() - 5.5, r.center().y()))


def _swap(p, r):
    top = r.top() + 5.2
    bottom = r.bottom() - 5.2
    p.drawLine(QPointF(r.left() + 3.4, top), QPointF(r.right() - 3.4, top))
    p.drawPolyline([QPointF(r.right() - 7.2, top - 3.2), QPointF(r.right() - 3.6, top),
                    QPointF(r.right() - 7.2, top + 3.2)])
    p.drawLine(QPointF(r.left() + 3.4, bottom), QPointF(r.right() - 3.4, bottom))
    p.drawPolyline([QPointF(r.left() + 7.2, bottom - 3.2), QPointF(r.left() + 3.6, bottom),
                    QPointF(r.left() + 7.2, bottom + 3.2)])


def _pages(p, r):
    p.drawRoundedRect(QRectF(r.x() + 4, r.y() + 1.5, r.width() - 7, r.height() - 4), 1.6, 1.6)
    p.drawRoundedRect(QRectF(r.x() + 1.5, r.y() + 4.5, r.width() - 7, r.height() - 4), 1.6, 1.6)


def _trash(p, r):
    p.drawLine(QPointF(r.left() + 3.4, r.top() + 5.0), QPointF(r.right() - 3.4, r.top() + 5.0))
    p.drawLine(QPointF(r.center().x() - 3.2, r.top() + 2.6),
               QPointF(r.center().x() + 3.2, r.top() + 2.6))
    p.drawPolyline([QPointF(r.left() + 4.8, r.top() + 5.0), QPointF(r.left() + 5.8, r.bottom() - 1.6),
                    QPointF(r.right() - 5.8, r.bottom() - 1.6), QPointF(r.right() - 4.8, r.top() + 5.0)])
    p.drawLine(QPointF(r.center().x() - 1.6, r.top() + 7.6), QPointF(r.center().x() - 1.2, r.bottom() - 3.8))
    p.drawLine(QPointF(r.center().x() + 1.6, r.top() + 7.6), QPointF(r.center().x() + 1.2, r.bottom() - 3.8))


def _chart(p, r):
    """Three bars on a baseline: the reports screen."""
    base = r.bottom() - 1.2
    p.drawLine(QPointF(r.left() + 1.0, base), QPointF(r.right() - 1.0, base))
    for offset, height in ((4.3, 6.2), (8.5, 11.4), (12.7, 8.2)):
        x = r.left() + offset
        p.drawLine(QPointF(x, base - 1.8), QPointF(x, base - 1.8 - height))


DRAW = dict(chart=_chart, trash=_trash, openbook=_openbook, home=_home, grid=_grid, book=_book, cart=_cart, printer=_printer, gear=_gear, info=_info,
            search=_search, download=_download, folder=_folder, backup=_backup, system=_system,
            moon=_moon, sun=_sun, auto=_auto, eye=_eye, close=_close, chevron=_chevron,
            plus=_plus, minus=_minus, pages=_pages, swap=_swap,
            calendar=_calendar, clock=_clock)



# Filled versions for the big nav tiles: at 44px a line icon reads thin, and the
# mockup's tile set was solid. Each shape is one silhouette with details knocked out.
def _s_home(p, r):
    path = QPainterPath()
    path.moveTo(r.left(), r.top() + 8.4)
    path.lineTo(r.center().x(), r.top())
    path.lineTo(r.right(), r.top() + 8.4)
    path.lineTo(r.right() - 1.4, r.top() + 8.4)
    path.lineTo(r.right() - 1.4, r.bottom())
    path.lineTo(r.left() + 1.4, r.bottom())
    path.lineTo(r.left() + 1.4, r.top() + 8.4)
    path.closeSubpath()
    door = QPainterPath()
    door.addRoundedRect(QRectF(r.center().x() - 2.4, r.bottom() - 6.4, 4.8, 6.4), 1.0, 1.0)
    p.fillPath(path.subtracted(door), p.brush())


def _s_grid(p, r):
    gap = 2.2
    w = (r.width() - gap) / 2
    for i in range(2):
        for j in range(2):
            box = QRectF(r.left() + i * (w + gap), r.top() + j * (w + gap), w, w)
            path = QPainterPath()
            path.addRoundedRect(box, 2.0, 2.0)
            p.fillPath(path, p.brush())


def _s_book(p, r):
    path = QPainterPath()
    path.addRoundedRect(QRectF(r.left() + 2.0, r.top(), r.width() - 4.0, r.height()), 2.0, 2.0)
    spine = QPainterPath()
    spine.addRect(QRectF(r.left() + 4.2, r.top(), 1.3, r.height()))
    p.fillPath(path.subtracted(spine), p.brush())


def _s_printer(p, r):
    p.fillRect(QRectF(r.left() + 4.4, r.top(), r.width() - 8.8, 3.0), p.brush())
    body = QPainterPath()
    body.addRoundedRect(QRectF(r.left(), r.top() + 3.8, r.width(), 7.8), 1.8, 1.8)
    slot = QPainterPath()
    slot.addRoundedRect(QRectF(r.left() + 2.6, r.top() + 5.6, r.width() - 5.2, 1.2), 0.6, 0.6)
    p.fillPath(body.subtracted(slot), p.brush())
    p.fillRect(QRectF(r.left() + 4.4, r.top() + 12.2, r.width() - 8.8, 5.3), p.brush())


def _s_cart(p, r):
    basket = QPainterPath()
    basket.moveTo(r.left() + 4.6, r.top() + 4.4)
    basket.lineTo(r.right() - 0.4, r.top() + 4.4)
    basket.lineTo(r.right() - 3.0, r.top() + 11.8)
    basket.lineTo(r.left() + 7.0, r.top() + 11.8)
    basket.closeSubpath()
    p.fillPath(basket, p.brush())
    pen = _pen(p.pen().color(), 2.0)
    p.setPen(pen)
    p.drawPolyline([QPointF(r.left() + 0.8, r.top() + 1.6), QPointF(r.left() + 3.0, r.top() + 1.6),
                    QPointF(r.left() + 4.6, r.top() + 4.4)])
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(r.left() + 8.4, r.bottom() - 1.8), 1.7, 1.7)
    p.drawEllipse(QPointF(r.right() - 4.6, r.bottom() - 1.8), 1.7, 1.7)


SOLID = dict(home=_s_home, grid=_s_grid, book=_s_book, printer=_s_printer, cart=_s_cart)


def pixmap(name, size=20, color='#F6EFEA', width=1.8, solid=False):
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 20.0, size / 20.0)
    p.setPen(_pen(color, width))
    p.setBrush(Qt.NoBrush)
    box = QRectF(1.5, 1.5, 17, 17)
    if solid and name in SOLID:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        SOLID[name](p, box)
    else:
        DRAW.get(name, _info)(p, box)
    p.end()
    return pm


def icon(name, size=20, color='#F6EFEA', active=None):
    """Icon that also carries an active-state pixmap for checked buttons."""
    ic = QIcon()
    ic.addPixmap(pixmap(name, size, color), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, size, active or '#FFFFFF'), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(name, size, active or '#FFFFFF'), QIcon.Active, QIcon.On)
    return ic
