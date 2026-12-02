"""Windshield frame and virtual steering wheel for the mountain-road cab."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF


def wheel_bounds(width: int, height: int) -> QRectF:
    radius = min(67.0, height * 0.096)
    return QRectF(width * 0.24 - radius, height - 92 - radius * 2, radius * 2, radius * 2)


def draw_cab(painter: QPainter, width: int, height: int, steering: float, *, draggable: bool) -> None:
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    for color, outline in (
        ("#172527", ((0, 0), (width, 0), (width, 26), (0, 17))),
        ("#202e30", ((0, 0), (19, 0), (64, height - 96), (0, height - 63))),
        ("#202e30", ((width - 17, 0), (width, 0), (width, height - 64), (width - 58, height - 96))),
        ("#334549", ((19, 0), (25, 11), (71, height - 97), (64, height - 96))),
    ):
        painter.setBrush(QColor(color))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in outline]))

    dash_top = height - 113
    dash = QPainterPath(QPointF(0, dash_top - 3))
    dash.cubicTo(width * 0.20, dash_top + 17, width * 0.72, dash_top + 11, width, dash_top - 6)
    dash.lineTo(width, height)
    dash.lineTo(0, height)
    dash.closeSubpath()
    trim = QLinearGradient(0, dash_top, 0, height)
    trim.setColorAt(0, QColor("#465658"))
    trim.setColorAt(0.14, QColor("#2c3b3e"))
    trim.setColorAt(0.52, QColor("#172527"))
    trim.setColorAt(1, QColor("#111d1f"))
    painter.fillPath(dash, trim)

    bounds = wheel_bounds(width, height)
    hub = bounds.center()
    radius = bounds.width() / 2
    painter.translate(hub)
    painter.setBrush(QColor("#273637"))
    painter.drawPolygon(QPolygonF([QPointF(-9, 5), QPointF(9, 5), QPointF(16, radius + 8),
                                    QPointF(-16, radius + 8)]))
    # Positive steering turns left in the road model and counterclockwise on screen.
    painter.rotate(-135.0 * steering)
    ring = QRectF(-radius, -radius, radius * 2, radius * 2)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#10191b"), 13))
    painter.drawEllipse(ring)
    painter.setPen(QPen(QColor("#738783" if draggable else "#4e615f"), 3.5))
    painter.drawEllipse(ring.adjusted(-3, -3, 3, 3))

    spokes = QPen(QColor("#1f2b2c"), 12)
    spokes.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(spokes)
    painter.drawLine(QPointF(-radius + 4, 0), QPointF(radius - 4, 0))
    painter.drawLine(QPointF(0, 0), QPointF(0, radius - 4))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#344749"))
    painter.drawRoundedRect(QRectF(-17, -12, 34, 24), 7, 7)
    painter.setBrush(QColor("#d7b379" if draggable else "#7c8d89"))
    painter.drawRoundedRect(QRectF(-8, -radius - 4, 16, 7), 3, 3)
    painter.restore()
