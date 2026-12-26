"""Transport keyboard activation follows the highlighted action."""
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage, QKeyEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLineEdit, QPushButton, QSlider, QStyle,
    QStyleOptionFocusRect, QVBoxLayout,
)

from rover.core.tianmen_delivery import DELIVERY_ROUTES
from rover.desktop.mountain_delivery_launch import _STYLE
from rover.desktop.tianmen_drive_menu import DriveMenu
from rover.desktop.tianmen_focus import install_menu_focus
from rover.desktop.tianmen_menu import TransportMenu


class TransportFocusTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def menu(self, edition):
        menu = TransportMenu(DELIVERY_ROUTES, edition)
        self.addCleanup(menu.deleteLater)
        self.addCleanup(menu.close)
        if menu.backdrop:
            self.enterContext(patch.object(menu.backdrop, "start"))
        menu.show()
        if menu.backdrop:
            menu._scene_failed("测试使用静态背景")
        self.app.processEvents()
        return menu

    def assert_lit(self, menu, selected):
        self.app.processEvents()
        self.assertIs(menu.focusWidget(), selected)
        # Sample the fill away from text and corners.
        def golden(button):
            image = button.grab().toImage()
            color = image.pixelColor(round(9 * image.devicePixelRatio()), round(5 * image.devicePixelRatio()))
            return color.red() > 225 and color.green() > 160 and color.blue() < 140
        lit = [b for b in menu.findChildren(QPushButton) if b.isVisible() and golden(b)]
        self.assertEqual([b.text() for b in lit], [selected.text()])

    @staticmethod
    def hover(button, pos):
        # Drive hit testing through QWindow, without moving the user's Windows
        # cursor or relying on when the OS next dispatches a mouse message.
        window = button.window()
        QTest.mouseMove(window.windowHandle(), button.mapTo(window, pos))

    def test_first_pointer_entry_is_enough_but_a_stationary_reentry_is_not(self):
        menu = self.menu("ue5")
        target = menu.dual_button
        local = QPoint(42, 16)

        def enter():
            self.app.sendEvent(target, QEnterEvent(local, target.mapTo(menu, local), target.mapToGlobal(local)))

        enter()
        self.assertIs(menu.focusWidget(), target)
        menu.local_button.setFocus()
        enter()
        self.assertIs(menu.focusWidget(), menu.local_button)

    def test_hover_transfers_keyboard_activation_in_both_launchers(self):
        for edition in ("pyside6", "ue5"):
            with self.subTest(edition=edition):
                menu = self.menu(edition)
                self.hover(menu.dual_button, QPoint(8, 9))
                self.assertIs(menu.focusWidget(), menu.dual_button)
                QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Return)
                self.assertIs(menu._pages.currentWidget(), menu._setup)
                self.assertTrue(menu.current_choice().two_windows)
                menu.close()

    def test_exit_has_one_highlight_and_enter_uses_it(self):
        for edition in ("pyside6", "ue5"):
            with self.subTest(edition=edition):
                menu = self.menu(edition)
                menu.exit_button.click()
                leave = next(button for button in menu._exit.findChildren(QPushButton)
                             if button is not menu.stay_button)
                self.assert_lit(menu, menu.stay_button)
                self.hover(leave, QPoint(41, 13))
                self.assert_lit(menu, leave)
                QTest.keyClick(leave, Qt.Key.Key_Up)
                self.assert_lit(menu, menu.stay_button)
                QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Return)
                self.assertTrue(menu.isVisible())
                self.assertIs(menu._pages.currentWidget(), menu._home)
                menu.exit_button.click()
                QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Down)
                self.assert_lit(menu, leave)
                QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Enter)
                self.assertFalse(menu.isVisible())

    def test_enter_on_highlighted_display_tab_goes_into_its_presets(self):
        for edition in ("ue5", "pyside6"):
            with self.subTest(edition=edition):
                menu = self.menu(edition)
                menu.settings_button.click()
                panel = menu._settings
                tabs = panel.tabs.tabBar()
                QTest.keyClick(tabs, Qt.Key.Key_Right)
                self.assertEqual(tabs.currentIndex(), 1)
                self.assertIs(menu.focusWidget(), tabs)
                QTest.keyClick(tabs, Qt.Key.Key_Return)
                self.assertIn(menu.focusWidget(), panel.presets.values())
                self.assert_lit(menu, menu.focusWidget())
                menu.close()

    def test_tabs_and_buttons_suppress_native_focus_rectangle(self):
        menu = self.menu("pyside6")
        menu.settings_button.click()
        tabs = menu._settings.tabs.tabBar()
        tabs.setFocus()
        QTest.keyClick(tabs, Qt.Key.Key_Right)
        self.assertEqual(tabs.currentIndex(), 1)
        QTest.keyClick(tabs, Qt.Key.Key_Return)
        self.assertTrue(menu._settings.isVisible())
        for control in (tabs, menu._settings.apply_button, menu.stay_button):
            with self.subTest(control=control.objectName()):
                image = QImage(100, 42, QImage.Format.Format_ARGB32)
                image.fill(QColor("#16292e"))
                before = image.copy()
                option = QStyleOptionFocusRect()
                option.initFrom(control)
                option.rect = image.rect().adjusted(2, 2, -2, -2)
                option.state |= QStyle.StateFlag.State_KeyboardFocusChange
                with QPainter(image) as painter:
                    control.style().drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect,
                                                  option, painter, control)
                self.assertEqual(image, before)

    def test_arrows_across_choice_rows_then_confirm_only_the_focused_item(self):
        menu = self.menu("pyside6")
        menu.local_button.click()
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Right)
        self.assert_lit(menu, menu._buttons["seat"]["B"])
        self.assertEqual(menu.current_choice().host_truck, "A")
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Return)
        self.assertEqual(menu.current_choice().host_truck, "B")
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Down)
        self.assert_lit(menu, menu._buttons["route"]["short"])
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Down)
        self.assert_lit(menu, menu._buttons["difficulty"]["normal"])
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Tab)
        self.assert_lit(menu, menu.continue_button)

    def test_embedded_text_entry_and_return_are_not_redirected_to_default(self):
        menu = self.menu("pyside6")
        page = QDialog(menu)
        layout = QVBoxLayout(page)
        text = QLineEdit()
        primary = QPushButton("加入房间", objectName="primary")
        alternate = QPushButton("切换账号", autoDefault=False)
        for control in (text, primary, alternate):
            layout.addWidget(control)
        primary.setDefault(True)
        clicked = []
        alternate.clicked.connect(lambda: clicked.append("other"))
        primary.clicked.connect(lambda: clicked.append("primary"))
        menu.show_lan_page(page)
        self.app.processEvents()
        text.setFocus()
        self.hover(alternate, QPoint(52, 8))
        QTest.keyClicks(menu.focusWidget(), "h 2")
        self.assertEqual(text.text(), "h 2")
        alternate.setFocus()
        QTest.keyClick(alternate, Qt.Key.Key_Return)
        self.assertEqual(clicked, ["other"])
        QTest.keyClick(alternate, Qt.Key.Key_Space)
        self.assertEqual(clicked, ["other", "other"])

    def test_pause_confirmation_does_not_repeat_or_pin_primary(self):
        parent = self.menu("pyside6")
        pause = DriveMenu(parent, seat="A", route="短途", difficulty="normal")
        pause.show()
        self.app.processEvents()
        pause.action_button.click()
        self.assert_lit(pause, pause.back_button)
        QTest.keyClick(pause.back_button, Qt.Key.Key_Right)
        self.assert_lit(pause, pause.confirm_button)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                           Qt.KeyboardModifier.NoModifier, "", True)
        self.app.sendEvent(pause.confirm_button, repeat)
        self.assertTrue(pause.isVisible())
        QTest.keyClick(pause.confirm_button, Qt.Key.Key_Return)
        self.assertEqual(pause.action, "retry")

    def test_popup_non_button_enter_never_bubbles_to_hidden_default_action(self):
        popup = QDialog(self.menu("pyside6"))
        popup.setStyleSheet(_STYLE)
        self.addCleanup(popup.close)
        layout = QVBoxLayout(popup)
        field, combo, slider = QLineEdit(), QComboBox(), QSlider(Qt.Orientation.Horizontal)
        combo.addItems(["服务器 A", "服务器 B"])
        alternate = QPushButton("返回", autoDefault=False)
        default = QPushButton("确认", objectName="primary")
        for control in (field, combo, slider, alternate, default):
            layout.addWidget(control)
        default.setDefault(True)
        calls = []
        field.returnPressed.connect(lambda: calls.append("field"))
        default.clicked.connect(lambda: calls.append("default"))
        alternate.clicked.connect(lambda: calls.append("back"))
        install_menu_focus(popup)
        popup.show()
        self.app.processEvents()
        for control in (field, combo, slider):
            control.setFocus()
            QTest.keyClick(control, Qt.Key.Key_Return)
            QTest.keyClick(popup, Qt.Key.Key_Enter)
        self.assertEqual(calls, ["field"])
        QTest.keyClick(slider, Qt.Key.Key_Tab)
        self.assert_lit(popup, alternate)
        QTest.keyClick(popup, Qt.Key.Key_Return)
        self.assertEqual(calls, ["field", "back"])
        field.returnPressed.connect(alternate.setFocus)
        field.setFocus()
        QTest.keyClick(field, Qt.Key.Key_Return)
        self.assert_lit(popup, alternate)
        self.assertEqual(calls, ["field", "back", "field"])

    def test_opening_a_new_confirmation_cannot_carry_an_enter_into_it(self):
        menu = self.menu("pyside6")
        popup = QDialog(menu)
        popup.setStyleSheet(_STYLE)
        self.addCleanup(popup.close)
        layout = QVBoxLayout(popup)
        back = QPushButton("返回")
        destructive = QPushButton("退出", objectName="primary")
        layout.addWidget(back)
        layout.addWidget(destructive)
        destructive.setDefault(True)
        clicked = []
        destructive.clicked.connect(lambda: clicked.append("quit"))
        back.clicked.connect(popup.reject)
        install_menu_focus(popup)
        menu.account_button.clicked.connect(popup.open)
        menu.account_button.setFocus()
        QTest.keyClick(menu.account_button, Qt.Key.Key_Return)
        self.app.processEvents()
        back.setFocus()
        self.assert_lit(popup, back)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                           Qt.KeyboardModifier.NoModifier, "", True)
        self.app.sendEvent(popup, repeat)
        self.assertTrue(popup.isVisible())
        self.assertEqual(clicked, [])
        QTest.keyClick(back, Qt.Key.Key_Return)
        self.assertFalse(popup.isVisible())
        self.assertEqual(clicked, [])

    def test_tab_out_of_custom_action_and_back_keeps_one_target(self):
        menu = self.menu("pyside6")
        menu.local_button.setFocus()
        QTest.keyClick(menu.local_button, Qt.Key.Key_Tab)
        self.assertTrue(menu.dual_button.active)
        self.assertFalse(menu.local_button.active)
        menu.account_button.setFocus()
        self.assertFalse(any(item.active for item in menu._actions))
        self.assert_lit(menu, menu.account_button)
        self.hover(menu.settings_button, QPoint(17, 11))
        self.assertTrue(menu.settings_button.hasFocus())
        QTest.keyClick(menu.settings_button, Qt.Key.Key_Up)
        self.assertTrue(menu.history_button.active)
        self.assertFalse(menu.settings_button.active)
