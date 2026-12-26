"""Artwork and scalable, keyboard-focusable rows shared by the two transport menus."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from rover.desktop.appearance import desktop_font


class _StationLine(QWidget):
    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = min(self.width() / 5, self.height() * .16)
            y = self.height() / 2
            left = QPointF(radius * 1.6, y)
            right = QPointF(self.width() - radius * 1.6, y)
            p.setPen(QPen(QColor("#80bdb9"), max(1., radius * .22), Qt.PenStyle.DashLine))
            p.drawLine(left, right)
            p.setPen(QPen(QColor("#8edbd2"), radius * .45))
            p.setBrush(QColor("#10262e"))
            p.drawEllipse(left, radius, radius)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffc45c"))
            p.drawEllipse(right, radius, radius)


class RouteSummary(QFrame):
    """UE itinerary with an elastic route line between the two stations."""

    def __init__(self):
        super().__init__(objectName="itinerary")
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.origin = QLabel()
        self.destination = QLabel()
        row.addWidget(self.origin)
        row.addWidget(_StationLine(), 1)
        row.addWidget(self.destination)
        self.details = QLabel(objectName="subtitle", wordWrap=True)
        layout.addWidget(self.details)

    def describe(self, start, end, details):
        self.origin.setText(start)
        self.destination.setText(end)
        self.details.setText(details)
        self.setAccessibleName(f"{start} 至 {end}，{details}")

    def arrange(self, scale):
        pad = scale.px(28, 8)
        self.layout().setContentsMargins(pad, pad, pad, pad)
        self.layout().setSpacing(scale.px(16, 4))
        self.setFont(scale.font("body"))
        for station in (self.origin, self.destination):
            station.setFont(scale.font("body", True))


def _symbol(p, index):
    if index == 0:
        p.drawEllipse(2, 2, 20, 20)
        p.drawEllipse(10, 10, 4, 4)
        p.drawLine(2, 9, 10, 12)
        p.drawLine(22, 9, 14, 12)
        p.drawLine(12, 14, 12, 22)
    elif index == 1:
        p.drawRoundedRect(1, 4, 22, 15, 1, 1)
        p.drawLine(12, 4, 12, 19)
        p.drawLine(6, 22, 18, 22)
        for x, dx in ((5, 3), (19, -3)):
            p.drawLine(x, 9, x + dx, 12)
            p.drawLine(x + dx, 12, x, 15)
    elif index == 2:
        for x, y in ((9, 2), (2, 16), (16, 16)):
            p.drawRoundedRect(x, y, 6, 6, 1, 1)
        p.drawLine(12, 8, 12, 12)
        p.drawLine(5, 12, 19, 12)
        for x in (5, 19):
            p.drawLine(x, 12, x, 16)
    elif index == 3:
        p.drawArc(3, 3, 18, 18, -176 * 16, 333 * 16)
        p.drawLine(3, 6, 3, 10)
        p.drawLine(3, 10, 7, 10)
        p.drawLine(12, 7, 12, 12)
        p.drawLine(12, 12, 16, 14)
    elif index == 4:
        p.drawEllipse(4, 4, 16, 16)
        p.drawEllipse(9, 9, 6, 6)
        p.translate(12, 12)
        for _ in range(8):
            p.drawLine(0, 8, 0, 11)
            p.rotate(45)
    else:
        p.drawArc(3, 3, 18, 18, 122 * 16, 296 * 16)
        p.drawLine(12, 1, 12, 11)


class MenuAction(QPushButton):
    pointed = Signal(int)

    def __init__(self, index, text, hint, immersive):
        super().__init__(text)
        self.index, self.hint, self.immersive = index, hint, immersive
        self.setAccessibleDescription(hint)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(130)

    @property
    def active(self):
        return self.hasFocus()

    def focusInEvent(self, event):
        self.pointed.emit(self.index)
        super().focusInEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        primary = self.index < 3
        lit = self.active or self.isDown()
        if self.immersive:
            bg = "#ffc45c" if lit else ("#df152d37" if primary else "transparent")
            ink = "#0a1c25" if lit else "#f1f7f7"
        else:
            bg = "#224044" if lit else "#1b3035"
            ink = "#ffc35b" if lit else "#e7efef"
        p.setBrush(QColor(bg))
        p.setPen(Qt.PenStyle.NoPen if self.immersive else QPen(QColor("#385257")))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 4, 4)
        if lit or (primary and self.immersive):
            p.fillRect(0, 1, 3, self.height() - 2, QColor("#ffdf9d" if lit else "#51676b"))
        scale = (self.font().pixelSize() / (21 if primary else 17) if self.immersive
                 else min(1.38, self.height() / (54 if primary else 46)))
        cy = self.height() / 2
        p.setPen(QPen(QColor(ink), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.save()
        p.translate(17 * scale, cy - 11 * scale)
        p.scale(.92 * scale, .92 * scale)
        p.setBrush(Qt.BrushStyle.NoBrush)
        _symbol(p, self.index)
        p.restore()
        p.setFont(self.font() if self.immersive else desktop_font(round((18 if primary else 16) * scale), bold=primary))
        x = round(54 * scale)
        label = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - x - 5)
        p.drawText(self.rect().adjusted(x, 0, -2, 0), Qt.AlignmentFlag.AlignVCenter, label)
        if primary:
            p.save()
            p.translate(self.width() - 25 * scale, cy)
            p.scale(scale, scale)
            p.drawLine(-9, 0, 6, 0)
            p.drawPolyline(QPolygonF([QPointF(0, -6), QPointF(6, 0), QPointF(0, 6)]))
            p.restore()
            if not self.immersive and self.width() > 445:
                p.setFont(desktop_font(round(14 * scale)))
                p.setPen(QColor("#cee0e1"))
                p.drawText(self.rect().adjusted(round(177 * scale), 0, -55, 0),
                           Qt.AlignmentFlag.AlignVCenter, self.hint)
        p.end()
