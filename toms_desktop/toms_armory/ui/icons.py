"""Colourful toolbar icons drawn at runtime.

The application ships no icon font and no extra image assets. Each icon is a
rounded colour tile with a white line glyph, so it stays crisp on high-DPI
Windows displays and remains recognisable at toolbar size.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

ICON_COLOURS = {
    "dashboard": "#35617F",
    "firearms": "#5D8AA8",
    "ammunition": "#6B8291",
    "assignments": "#4B7D9B",
    "issue": "#2F5C78",
    "return": "#547F98",
    "transactions": "#5C7080",
    "reports": "#3E6A86",
    "sync": "#4C849C",
    "users": "#667C8B",
    "settings": "#566B7A",
}

_WHITE = QColor("#ffffff")


def _line(painter: QPainter, size: float) -> None:
    painter.setPen(
        QPen(
            _WHITE,
            size * 0.072,
            Qt.SolidLine,
            Qt.RoundCap,
            Qt.RoundJoin,
        )
    )
    painter.setBrush(Qt.NoBrush)


def _polyline(painter: QPainter, size: float, points: list[tuple[float, float]]) -> None:
    painter.drawPolyline(QPolygonF([QPointF(x * size, y * size) for x, y in points]))


def _arrow_head(painter: QPainter, size: float, tip: tuple[float, float], left: tuple[float, float], right: tuple[float, float]) -> None:
    path = QPainterPath(QPointF(tip[0] * size, tip[1] * size))
    path.lineTo(left[0] * size, left[1] * size)
    path.moveTo(tip[0] * size, tip[1] * size)
    path.lineTo(right[0] * size, right[1] * size)
    painter.drawPath(path)


def _draw_dashboard(painter: QPainter, size: float) -> None:
    _polyline(painter, size, [(0.21, 0.67), (0.39, 0.44), (0.55, 0.55), (0.79, 0.29)])
    painter.setBrush(_WHITE)
    painter.setPen(Qt.NoPen)
    for x, y in ((0.21, 0.67), (0.39, 0.44), (0.55, 0.55), (0.79, 0.29)):
        painter.drawEllipse(QPointF(x * size, y * size), size * 0.034, size * 0.034)


def _draw_firearms(painter: QPainter, size: float) -> None:
    centre = QPointF(size * 0.5, size * 0.5)
    painter.drawEllipse(centre, size * 0.215, size * 0.215)
    for start, end in (
        ((0.5, 0.17), (0.5, 0.31)),
        ((0.5, 0.69), (0.5, 0.83)),
        ((0.17, 0.5), (0.31, 0.5)),
        ((0.69, 0.5), (0.83, 0.5)),
    ):
        painter.drawLine(
            QPointF(start[0] * size, start[1] * size),
            QPointF(end[0] * size, end[1] * size),
        )
    painter.setBrush(_WHITE)
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(centre, size * 0.045, size * 0.045)


def _draw_ammunition(painter: QPainter, size: float) -> None:
    painter.setPen(Qt.NoPen)
    painter.setBrush(_WHITE)
    for offset in (-0.15, 0.0, 0.15):
        x = size * (0.5 + offset)
        painter.drawRoundedRect(
            QRectF(x - size * 0.052, size * 0.39, size * 0.104, size * 0.25),
            size * 0.026,
            size * 0.026,
        )
        tip = QPainterPath()
        tip.moveTo(x - size * 0.052, size * 0.41)
        tip.quadTo(x, size * 0.22, x + size * 0.052, size * 0.41)
        tip.closeSubpath()
        painter.drawPath(tip)


def _draw_assignments(painter: QPainter, size: float) -> None:
    painter.drawLine(QPointF(size * 0.22, size * 0.4), QPointF(size * 0.7, size * 0.4))
    _arrow_head(painter, size, (0.7, 0.4), (0.59, 0.31), (0.59, 0.49))
    painter.drawLine(QPointF(size * 0.78, size * 0.62), QPointF(size * 0.3, size * 0.62))
    _arrow_head(painter, size, (0.3, 0.62), (0.41, 0.53), (0.41, 0.71))


def _draw_issue(painter: QPainter, size: float) -> None:
    _polyline(painter, size, [(0.25, 0.6), (0.25, 0.78), (0.75, 0.78), (0.75, 0.6)])
    painter.drawLine(QPointF(size * 0.5, size * 0.58), QPointF(size * 0.5, size * 0.24))
    _arrow_head(painter, size, (0.5, 0.24), (0.4, 0.35), (0.6, 0.35))


def _draw_return(painter: QPainter, size: float) -> None:
    _polyline(painter, size, [(0.25, 0.6), (0.25, 0.78), (0.75, 0.78), (0.75, 0.6)])
    painter.drawLine(QPointF(size * 0.5, size * 0.22), QPointF(size * 0.5, size * 0.54))
    _arrow_head(painter, size, (0.5, 0.54), (0.4, 0.43), (0.6, 0.43))


def _draw_transactions(painter: QPainter, size: float) -> None:
    painter.setPen(Qt.NoPen)
    painter.setBrush(_WHITE)
    for y in (0.3, 0.5, 0.7):
        painter.drawEllipse(QPointF(size * 0.26, size * y), size * 0.03, size * 0.03)
    _line(painter, size)
    for y in (0.3, 0.5, 0.7):
        painter.drawLine(QPointF(size * 0.37, size * y), QPointF(size * 0.77, size * y))


def _draw_reports(painter: QPainter, size: float) -> None:
    path = QPainterPath()
    path.moveTo(size * 0.3, size * 0.19)
    path.lineTo(size * 0.58, size * 0.19)
    path.lineTo(size * 0.71, size * 0.32)
    path.lineTo(size * 0.71, size * 0.81)
    path.lineTo(size * 0.3, size * 0.81)
    path.closeSubpath()
    painter.drawPath(path)
    _polyline(painter, size, [(0.58, 0.19), (0.58, 0.32), (0.71, 0.32)])
    for y in (0.48, 0.6, 0.72):
        painter.drawLine(QPointF(size * 0.38, size * y), QPointF(size * 0.63, size * y))


def _draw_sync(painter: QPainter, size: float) -> None:
    rect = QRectF(size * 0.22, size * 0.22, size * 0.56, size * 0.56)
    painter.drawArc(rect, 35 * 16, 125 * 16)
    painter.drawArc(rect, 215 * 16, 125 * 16)
    centre = QPointF(size * 0.5, size * 0.5)
    radius = size * 0.28
    for angle in (35, 215):
        radians = math.radians(angle)
        point = QPointF(
            centre.x() + radius * math.cos(radians),
            centre.y() - radius * math.sin(radians),
        )
        painter.drawLine(point, point + QPointF(-size * 0.07, -size * 0.02))
        painter.drawLine(point, point + QPointF(size * 0.02, -size * 0.08))


def _draw_users(painter: QPainter, size: float) -> None:
    painter.drawEllipse(QPointF(size * 0.41, size * 0.34), size * 0.1, size * 0.1)
    painter.drawArc(QRectF(size * 0.25, size * 0.46, size * 0.32, size * 0.24), 0, 180 * 16)
    painter.drawEllipse(QPointF(size * 0.64, size * 0.39), size * 0.075, size * 0.075)
    painter.drawArc(QRectF(size * 0.52, size * 0.49, size * 0.24, size * 0.18), 0, 180 * 16)


def _draw_settings(painter: QPainter, size: float) -> None:
    centre = QPointF(size * 0.5, size * 0.5)
    painter.setPen(Qt.NoPen)
    painter.setBrush(_WHITE)
    for index in range(8):
        painter.save()
        painter.translate(centre)
        painter.rotate(index * 45)
        painter.drawRoundedRect(
            QRectF(-size * 0.045, -size * 0.29, size * 0.09, size * 0.11),
            size * 0.02,
            size * 0.02,
        )
        painter.restore()
    painter.setBrush(Qt.NoBrush)
    _line(painter, size)
    painter.drawEllipse(centre, size * 0.17, size * 0.17)
    painter.drawEllipse(centre, size * 0.055, size * 0.055)


_DRAWERS = {
    "dashboard": _draw_dashboard,
    "firearms": _draw_firearms,
    "ammunition": _draw_ammunition,
    "assignments": _draw_assignments,
    "issue": _draw_issue,
    "return": _draw_return,
    "transactions": _draw_transactions,
    "reports": _draw_reports,
    "sync": _draw_sync,
    "users": _draw_users,
    "settings": _draw_settings,
}


@lru_cache(maxsize=None)
def toolbar_icon(key: str, size: int = 96) -> QIcon:
    """Return a rounded, colour-coded toolbar icon for one navigation key."""
    colour = QColor(ICON_COLOURS.get(key, "#5f6b63"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    tile = QRectF(size * 0.05, size * 0.05, size * 0.9, size * 0.9)
    gradient = QLinearGradient(tile.topLeft(), tile.bottomLeft())
    gradient.setColorAt(0.0, colour.lighter(122))
    gradient.setColorAt(1.0, colour.darker(108))
    painter.setPen(QPen(QColor(255, 255, 255, 52), max(1.0, size * 0.018)))
    painter.setBrush(gradient)
    painter.drawRoundedRect(tile, size * 0.24, size * 0.24)

    _line(painter, size)
    drawer = _DRAWERS.get(key)
    if drawer is not None:
        drawer(painter, size)
    painter.end()
    return QIcon(pixmap)
