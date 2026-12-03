"""Windshield frame and virtual steering wheel for the mountain-road cab."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF


STEERING_WHEEL_LOCK_DEG = 540.0


def wheel_bounds(width: int, height: int) -> QRectF:
    radius = min(70.0, height * 0.105)
    return QRectF(width * 0.43 - radius, height - 91 - radius * 2, radius * 2, radius * 2)


def draw_cab(
    painter: QPainter, width: int, height: int, steering: float, *, draggable: bool,
    throttle: float = 0.0, throttle_limit: float = 1.0, gear: str = "D", speed_limit_label: str | None = None,
    steering_wheel_lock_deg: float = STEERING_WHEEL_LOCK_DEG, show_wheel: bool = True,
    centerline_x: float | None = None,
) -> None:
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    for color, outline in (
        ("#172527", ((0, 0), (width, 0), (width, 17), (0, 13))),
        ("#202e30", ((0, 0), (23, 0), (56, height - 99), (18, height - 74))),
        ("#202e30", ((width - 10, 0), (width, 0), (width - 9, height - 74), (width - 25, height - 99))),
        ("#465557", ((23, 0), (27, 10), (60, height - 98), (56, height - 99))),
    ):
        painter.setBrush(QColor(color))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in outline]))

    dash_top = height - 106
    dash = QPainterPath(QPointF(0, dash_top - 4))
    dash.cubicTo(width * 0.30, dash_top + 14, width * 0.76, dash_top + 5, width, dash_top - 5)
    dash.lineTo(width, height)
    dash.lineTo(0, height)
    dash.closeSubpath()
    trim = QLinearGradient(0, dash_top, 0, height)
    trim.setColorAt(0, QColor("#394749"))
    trim.setColorAt(0.14, QColor("#253337"))
    trim.setColorAt(0.52, QColor("#172527"))
    trim.setColorAt(1, QColor("#111d1f"))
    painter.fillPath(dash, trim)

    if centerline_x is not None:
        # The center of the vehicle falls on the passenger side of the driver's sight line.
        reference = QRectF(centerline_x - 33, dash_top - 65, 66, 19)
        painter.setBrush(QColor("#d9172527"))
        painter.drawRoundedRect(reference, 4, 4)
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#dce6df"))
        painter.drawText(reference, Qt.AlignmentFlag.AlignCenter, "车头中线")
        painter.drawLine(QPointF(centerline_x, reference.bottom() + 1), QPointF(centerline_x, reference.bottom() + 9))

    if draggable:
        _draw_drive_display(painter, width, height, throttle, throttle_limit, gear, speed_limit_label)
    if show_wheel:
        bounds = wheel_bounds(width, height)
        steering_deg = steering * steering_wheel_lock_deg if draggable else 0.0
        if draggable:
            _draw_steering_readout(painter, bounds, steering_deg)
        _draw_wheel(painter, bounds, steering_deg, draggable)
    painter.restore()


def _draw_drive_display(
    painter: QPainter, width: int, height: int, throttle: float, limit: float, gear: str, speed_limit_label: str | None,
) -> None:
    throttle = max(0.0, min(1.0, throttle))
    limit = max(0.0, min(1.0, limit))
    panel = QRectF(width * 0.54, height - 139, min(254.0, width * 0.35), 53)
    painter.setPen(QPen(QColor("#566462"), 1))
    painter.setBrush(QColor("#172224"))
    painter.drawRoundedRect(panel, 7, 7)

    selector = QRectF(panel.left() + 9, panel.top() + 9, 35, 35)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#304143"))
    painter.drawRoundedRect(selector, 5, 5)
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(21)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#f2cd8d"))
    painter.drawText(selector, Qt.AlignmentFlag.AlignCenter, gear)

    left = selector.right() + 14
    font.setPixelSize(12)
    painter.setFont(font)
    painter.setPen(QColor("#e9f0ed"))
    painter.drawText(QPointF(left, panel.top() + 23), f"油门 {throttle:.0%}")
    painter.setPen(QColor("#b6c0bb"))
    painter.drawText(QRectF(left, panel.top() + 9, panel.right() - left - 14, 17),
                     Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                     speed_limit_label if speed_limit_label is not None else f"上限 {limit:.0%}")

    track = QRectF(left, panel.top() + 36, panel.right() - left - 14, 8)
    painter.fillRect(track, QColor("#38494a"))
    painter.fillRect(QRectF(track.left(), track.top(), track.width() * throttle, track.height()), QColor("#71b9a6"))
    limit_x = track.left() + (track.width() - 1) * limit
    painter.fillRect(QRectF(limit_x - 0.5, track.top() - 2, 1.5, track.height() + 4), QColor("#e4b46e"))


def _steering_label(steering_deg: float) -> str:
    degrees = abs(steering_deg)
    if degrees < 0.5:
        return "方向盘居中"
    side = "左" if steering_deg > 0 else "右"
    return f"{side} {degrees / 360:.2f} 圈 · {degrees:.0f}°"


def _draw_steering_readout(painter: QPainter, bounds: QRectF, steering_deg: float) -> None:
    pill = QRectF(bounds.left() - 147, bounds.bottom() - 31, 132, 26)
    painter.setPen(QPen(QColor("#566462"), 1))
    painter.setBrush(QColor("#172224"))
    painter.drawRoundedRect(pill, 6, 6)
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(13)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#b6c0bb" if abs(steering_deg) < 0.5 else "#f2cd8d"))
    painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, _steering_label(steering_deg))


def _draw_wheel(painter: QPainter, bounds: QRectF, steering_deg: float, draggable: bool) -> None:
    hub = bounds.center()
    radius = bounds.width() / 2
    painter.translate(hub)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#273637"))
    painter.drawPolygon(QPolygonF([QPointF(-9, 5), QPointF(9, 5), QPointF(16, radius + 8),
                                    QPointF(-16, radius + 8)]))
    # Positive steering turns left in the road model and counterclockwise on screen.
    painter.rotate(-steering_deg)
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
