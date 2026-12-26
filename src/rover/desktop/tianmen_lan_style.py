"""Immersive launcher presentation for the existing Tianmen network forms."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from rover.desktop.tianmen_ue_style import MenuScale


_STYLE = """
QDialog#lanPage { background: transparent; }
QLabel { color: #f6faf9; background: transparent; }
QLabel#lanTag { color: #87d9cf; letter-spacing: 2px; }
QLabel#modeDescription { color: #b6d0d2; }
QLabel#manualDetails, QWidget#lanWell { background: #ef142d36; border-radius: 8px; }
QLabel#manualDetails { padding: 8px; }
QLabel#roomCode { color: #ffc45c; letter-spacing: 4px; }
QPushButton, QLineEdit, QSpinBox, QComboBox {
    background: #ef18313b; color: #f6faf9; border-radius: 6px;
    border: 1px solid #45616a; padding: 3px 10px;
}
QLineEdit, QSpinBox, QComboBox { background: #0c2029; selection-background-color: #346773; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #ffc45c; }
QComboBox QLineEdit { border: none; padding: 0; background: transparent; }
QComboBox:drop-down { width: 24px; }
QComboBox QAbstractItemView {
    background: #18313b; color: #f6faf9; selection-background-color: #ffc45c;
    selection-color: #071a21;
}
QPushButton#lanLink { background: transparent; border-color: transparent; }
QPushButton:checked { color: #ffc45c; border-color: #dca34a; background: #493e2e; }
QPushButton#primary { background: #192d31; border-color: #ad8446; color: #ffc45c; }
QPushButton:focus, QPushButton#primary:focus, QPushButton#lanLink:focus {
    color: #071a21; background: #ffc45c; border-color: #ffc45c;
}
QPushButton:disabled, QPushButton#primary:disabled, QLineEdit:disabled, QComboBox:disabled {
    color: #8ca5a9; background: #182b31; border-color: #30494e;
}
"""


def add_lan_header(dialog: QDialog, layout: QVBoxLayout, back: QPushButton, heading: QLabel, tag: str) -> None:
    dialog.setProperty("ueLan", True)
    dialog.setStyleSheet(_STYLE)
    layout.setContentsMargins(0, 0, 0, 0)
    back.setObjectName("lanLink")
    header = QHBoxLayout()
    header.addWidget(back)
    header.addStretch()
    header.addWidget(QLabel(tag, objectName="lanTag"))
    layout.addLayout(header)
    layout.addWidget(heading)


def add_lan_panel(layout: QVBoxLayout) -> QVBoxLayout:
    panel = QWidget(objectName="lanWell")
    layout.addWidget(panel)
    return QVBoxLayout(panel)


def style_invite_field(field: QLineEdit) -> None:
    """Enlarge the digits without enlarging the hint or pasted invitation message."""
    window = field.window()
    scale = MenuScale(window.width(), window.height())
    if field.text().isdigit() and len(field.text()) <= 6:
        font = scale.font("heading", bold=True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, scale.px(14))
        field.setFont(font)
    else:
        field.setFont(scale.font("body"))


def style_lan_label(label: QLabel, scale: MenuScale | None = None) -> None:
    if scale is None:
        scale = MenuScale(label.window().width(), label.window().height())
    name = label.objectName()
    if name in ("lanHeading", "roomCode"):
        label.setFont(scale.font("heading", bold=True))
    elif name == "subheading":
        label.setFont(scale.font("option", bold=True))
    elif name in ("modeDescription", "lanTag"):
        label.setFont(scale.font("hint", bold=name == "lanTag"))
    else:
        label.setFont(scale.font("body"))


def style_lan_page(dialog: QDialog, width: int, height: int) -> None:
    """Recompute embedded form metrics on first display and on launcher resize."""
    if not dialog.property("ueLan"):
        return
    scale = MenuScale(width, height)
    dialog.layout().setSpacing(scale.px(30, minimum=7))
    for panel in dialog.findChildren(QWidget, "lanWell"):
        pad = scale.px(32, minimum=9)
        panel.layout().setContentsMargins(pad, pad, pad, pad)
        panel.layout().setSpacing(scale.px(20, minimum=6))
    for form in dialog.findChildren(QFormLayout):
        form.setVerticalSpacing(scale.px(14, minimum=4))
        form.setHorizontalSpacing(scale.px(20, minimum=8))
    for row in dialog.findChildren(QHBoxLayout):
        row.setSpacing(scale.px(16, minimum=5))

    # A stylesheet on a previously embedded dialog can mask the launcher's inherited font.
    for label in dialog.findChildren(QLabel):
        style_lan_label(label, scale)
    for field in dialog.findChildren(QWidget):
        if not isinstance(field, (QComboBox, QLineEdit, QSpinBox)):
            continue
        if isinstance(field.parentWidget(), (QComboBox, QSpinBox)):
            continue
        if field.objectName() == "inviteCode":
            style_invite_field(field)
            field.setMinimumHeight(scale.px(100, minimum=40))
        else:
            field.setFont(scale.font("body"))
            field.setMinimumHeight(scale.px(76, minimum=32))
    for button in dialog.findChildren(QPushButton):
        name = button.objectName()
        if name == "primary":
            button.setFont(scale.font("action", bold=True))
            button.setMinimumHeight(scale.px(108, minimum=40))
        elif name == "lanOption":
            button.setFont(scale.font("option", bold=True))
            button.setMinimumHeight(scale.px(98, minimum=35))
        else:
            button.setFont(scale.font("body"))
            button.setMinimumHeight(scale.px(72, minimum=30))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
    for combo in dialog.findChildren(QComboBox):
        combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
