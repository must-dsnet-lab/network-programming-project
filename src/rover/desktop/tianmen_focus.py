"""One focused action for hover, keyboard navigation and activation in Tianmen."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QDialog, QLineEdit, QProxyStyle, QPushButton,
    QStyle, QTabBar, QWidget,
)


# Button-local state rules also work inside an embedded form with its own sheet.
# Preserve the layout, checked markers and disabled palette of each edition.
_LIGHTWEIGHT_IDLE = """
QPushButton#go:enabled:!focus, QPushButton#applySettings:enabled:!focus,
QPushButton#primary:enabled:!focus {
    background: #203235; color: #edf1e7; border-color: #526660;
}
QPushButton:enabled:hover:!focus:!checked { border-color: #496269; }
"""
_BUTTON_FOCUS = """
QPushButton:focus:enabled { color: #071a21; background: #ffc45c; border-color: #ffc45c; }
"""
_ACTIVATE = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
_ACROSS = (Qt.Key.Key_Left, Qt.Key.Key_Right)
_VERTICAL = (Qt.Key.Key_Up, Qt.Key.Key_Down)


class _MenuStyle(QProxyStyle):
    """Suppress only the redundant system frame on our own menu controls."""

    def __init__(self, root):
        # Pass the key, not the application style instance. A proxy owns its base.
        super().__init__(QApplication.style().objectName())
        self.setParent(root)
        self._pointer = QCursor.pos()
        self._dialog_target = None

    def drawPrimitive(self, element, option, painter, widget=None):
        if element != QStyle.PrimitiveElement.PE_FrameFocusRect:
            super().drawPrimitive(element, option, painter, widget)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.MouseButtonRelease) and isinstance(obj, QPushButton):
            # A page switch can synthesize Enter under a stationary pointer.
            self._pointer = QCursor.pos()
        elif kind in (QEvent.Type.Enter, QEvent.Type.MouseMove) and isinstance(obj, QPushButton):
            # Windows can deliver the boundary crossing before any in-button move.
            position = event.globalPosition().toPoint()
            pressed = event.buttons() if kind == QEvent.Type.MouseMove else QApplication.mouseButtons()
            if position != self._pointer and not pressed:
                self._pointer = position
                current = obj.window().focusWidget()
                if not isinstance(current, (QLineEdit, QAbstractSpinBox, QComboBox)):
                    obj.setFocus(Qt.FocusReason.MouseFocusReason)
        elif (kind == QEvent.Type.ShortcutOverride and isinstance(obj, QDialog)
              and event.key() in _ACTIVATE):
            # A Return handler may move focus to another button before the
            # very same keystroke bubbles to the dialog.
            self._dialog_target = obj.window().focusWidget()
        elif kind == QEvent.Type.KeyPress:
            self._pointer = QCursor.pos()
            key = event.key()
            if event.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                    Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.AltModifier):
                return False
            if key in _ACTIVATE:
                # A text field handles Return before it bubbles up to QDialog.
                # Don't also trigger the dialog's implicit default in that case.
                target = obj.window().focusWidget()
                if isinstance(obj, QDialog) and target is not self._dialog_target:
                    return True
                if isinstance(target, QTabBar) and not event.isAutoRepeat():
                    # Arrows already changed the page. Confirm into its controls,
                    # without applying any settings or activating the footer.
                    target.focusNextPrevChild(True)
                    return True
                if (not event.isAutoRepeat() and isinstance(target, QPushButton)
                        and target.isVisible() and target.isEnabled()):
                    target.click()
                return True
            if key in _VERTICAL and isinstance(obj, QTabBar):
                obj.focusNextPrevChild(key == Qt.Key.Key_Down)
                return True
            if isinstance(obj, QPushButton) and obj.group():
                if key in _ACROSS:
                    buttons = [b for b in obj.group().buttons() if b.isVisible() and b.isEnabled()]
                    if obj not in buttons:
                        return True
                    step = 1 if key == Qt.Key.Key_Right else -1
                    buttons[(buttons.index(obj) + step) % len(buttons)].setFocus()
                    return True
                if key in _VERTICAL:
                    # QButtonGroup's native arrows activate siblings immediately and
                    # trap up/down in a single horizontal row. Cross that row via Tab.
                    self._change_row(obj, key == Qt.Key.Key_Down)
                    return True
        return False

    @staticmethod
    def _change_row(button, forward):
        target = button
        while True:
            target = target.nextInFocusChain() if forward else target.previousInFocusChain()
            if target is button:
                return
            if (not target.isVisible() or not target.isEnabled()
                    or not target.focusPolicy() & Qt.FocusPolicy.TabFocus):
                continue
            if isinstance(target, QPushButton) and target.group():
                if target.group() == button.group():
                    continue
                checked = target.group().checkedButton()
                if checked and checked.isVisible() and checked.isEnabled():
                    target = checked
            target.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
            return


def install_menu_focus(root: QWidget) -> None:
    """Attach only to this menu's controls. Leave text, tables and sliders native."""
    style = root.findChild(_MenuStyle, options=Qt.FindChildOption.FindDirectChildrenOnly)
    if style is None:
        style = _MenuStyle(root)
        if isinstance(root, QDialog):
            root.installEventFilter(style)
    immersive = getattr(root.window(), "immersive", False)
    for kind in (QPushButton, QTabBar):
        for control in root.findChildren(kind):
            if control.window() is not root.window() or control.property("tianmenFocus"):
                continue
            control.setProperty("tianmenFocus", True)
            control.setStyle(style)
            if isinstance(control, QPushButton):
                control.setMouseTracking(True)
                idle = "" if immersive else _LIGHTWEIGHT_IDLE
                control.setStyleSheet(control.styleSheet() + idle + _BUTTON_FOCUS)
            control.installEventFilter(style)
