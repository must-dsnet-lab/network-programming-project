"""Shared type scale and surfaces for the Windows UE5 transport launcher."""

from math import ceil

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QDialog, QFrame, QLabel, QPushButton, QWidget

from rover.desktop.appearance import desktop_font
from rover.desktop.tianmen_focus import install_menu_focus


class MenuScale:
    """Map a 2560x1600 design to Qt logical pixels. Qt applies Windows DPI once."""

    def __init__(self, width: int, height: int):
        self.factor = min(width / 2560, height / 1600)
        self.title = self.px(88, 30)
        self.heading = self.px(52, 21)
        self.action = self.px(40, 18)
        self.option = self.px(34, 16)
        self.body = max(self.px(28, 14), ceil(self.heading * .55))
        self.hint = self.px(23, 12)

    def px(self, value, minimum=1):
        return max(minimum, round(value * self.factor))

    def font(self, tier, bold=False):
        return desktop_font(getattr(self, tier), bold=bold)


def draw_scene(painter: QPainter, surface: QWidget, frame: QImage):
    """Keep the same native image coordinates for the menu, sheets and pure view."""
    painter.fillRect(surface.rect(), QColor("#102125"))
    if frame.isNull():
        return
    dpr = surface.devicePixelRatioF()
    w, h = frame.width(), frame.height()
    if abs(surface.width() * dpr - w) <= .5 and abs(surface.height() * dpr - h) <= .5:
        painter.drawImage(QRectF(0, 0, w / dpr, h / dpr), frame)
    else:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(surface.rect(), frame)


def menu_style(s: MenuScale):
    return f"""
    QLabel {{ color:#f4f8fa; background: transparent; }}
    QLabel#subtitle, QLabel#modeDescription {{ color:#bdd2d5; }}
    QLabel#warning, QLabel#failure {{ color:#ffcc82; }}
    QLabel#completed {{ color:#8cddd0; }}
    QLabel#pageTag {{ color:#87d9cf; }}
    QFrame#itinerary, QFrame#scoreCard {{ background:#ee142d36; border-radius:{s.px(11,4)}px; }}
    QPushButton {{ background:#ef162f39; color:#eef6f6; border:1px solid #476169;
        border-radius:{s.px(10,4)}px; padding:{s.px(12,4)}px {s.px(22,7)}px; }}
    QPushButton#camera, QPushButton#back {{ border-color: transparent; background:transparent; }}
    QPushButton#back {{ padding-left: 0px; }}
    QPushButton#segment:checked, QPushButton:checked {{ color:#ffcc74; background:#493e2e; border-color:#daaa54; }}
    QPushButton#camera:checked {{ color:#ffc45c; background:transparent; border-color:transparent; }}
    QPushButton#go, QPushButton#primary, QPushButton#applySettings {{
        color:#ffcb6c; background:#162c33; border-color:#b48a4e; }}
    QPushButton#primary:disabled, QPushButton:disabled {{ color:#839ba2; border-color:#364c52; }}
    QPushButton#go:focus, QPushButton#primary:focus, QPushButton#applySettings:focus,
    QPushButton#segment:focus, QPushButton#back:focus, QPushButton#camera:focus,
    QPushButton:focus {{ background:#ffc45c; color:#071a21; border-color:#ffc45c; }}
    QScrollArea#lanScroll, QWidget#lanViewport {{ background:transparent; border:none; }}
    QWidget#foot {{ border-top:1px solid #566e74; }}
    """


class TransportSheet(QDialog):
    """Keep the launcher scene behind a record or result, including nested details."""

    def __init__(self, parent):
        super().__init__(parent)
        menu = parent.window() if parent is not None else None
        self.immersive = getattr(menu, "immersive", False)
        if self.immersive:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self._frame = menu._frame if not menu._frame.isNull() else getattr(menu, "_still", QImage())

    def finish_sheet(self, title: QLabel, table=None):
        if self.immersive:
            # Constructors set a compact initial size for the lightweight edition.
            self.setGeometry(self.parentWidget().window().geometry())
            s = MenuScale(self.width(), self.height())
            self.setFont(s.font("body"))
            self.setStyleSheet(menu_style(s) + f"""
                QPushButton#current:disabled {{ background:#234047; color:#9be3da; border-color:#41958e; }}
                QLabel#seat {{ color:#ffc45c; }}
                QLabel#localHistoryStatus {{ color:#a1d8d3; }}
                QTableWidget {{ color:#edf6f7; background:#ee10242d; alternate-background-color:#ed19343d;
                    selection-background-color:#4d4230; selection-color:#ffce7a;
                    border:1px solid #3e555f; outline:none; }}
                QTableWidget::item {{ padding:0 {s.px(12,3)}px; }}
                QHeaderView::section {{ background:#223d46; color:#b0d6d5; padding:{s.px(18,6)}px;
                    border:none; border-bottom:1px solid #4c676d; }}
            """)
            layout = self.layout()
            gap = s.px(28, 8)
            layout.setSpacing(gap)
            margin = round(self.width() * .046)
            inset = round(self.height() * .084)
            layout.setContentsMargins(margin, inset, margin if table is not None else round(self.width() * .32), inset)
            title.setFont(s.font("heading", True))
            title.setWordWrap(True)
            for button in self.findChildren(QPushButton):
                button.setFont(s.font("body", True))
                button.setMinimumHeight(s.px(80, 36))
            if table is not None:
                table.setFont(s.font("hint"))
                table.horizontalHeader().setFont(s.font("hint", True))
                table.horizontalHeader().setMinimumSectionSize(s.px(182, 70))
                table.verticalHeader().setDefaultSectionSize(s.px(78, 36))
            else:
                layout.setAlignment(Qt.AlignmentFlag.AlignTop)
                for card in self.findChildren(QFrame, "scoreCard"):
                    card.layout().setContentsMargins(gap, gap, gap, gap)
                    card.layout().setSpacing(s.px(18, 6))
                for label in self.findChildren(QLabel):
                    if label is not title:
                        label.setFont(s.font("option" if label.objectName() == "seat" else "body",
                                             label.font().bold()))
        install_menu_focus(self)

    def paintEvent(self, event):
        if not self.immersive:
            return super().paintEvent(event)
        with QPainter(self) as painter:
            draw_scene(painter, self, self._frame)
            shade = QLinearGradient(0, 0, self.width(), 0)
            shade.setColorAt(0, QColor(5, 20, 27, 250))
            shade.setColorAt(.62, QColor(5, 20, 27, 221))
            shade.setColorAt(1, QColor(5, 20, 27, 98))
            painter.fillRect(self.rect(), shade)
