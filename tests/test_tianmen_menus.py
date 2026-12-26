"""Shared A menu acceptance, with no dependency on an installed game."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QDialog, QLineEdit

from rover.desktop.mountain_delivery_session import DeliverySession


class TestTransportMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def menu(self, edition, *, cold=False, **kwargs):
        folder = self.enterContext(TemporaryDirectory())
        session = DeliverySession(self.app, edition=edition, animate=False,
                                  history_path=Path(folder) / "records.db", **kwargs)
        self.addCleanup(session.dispose)
        if edition == "ue5":
            self.enterContext(patch.object(session.launcher.backdrop, "start"))
        session.launcher.resize(1024, 640)
        if cold:
            return session
        session.launcher.show()
        if edition == "ue5":
            menu = session.launcher
            image = QImage(64, 40, QImage.Format.Format_RGB32)
            image.fill(QColor("#21363d"))
            menu.backdrop.start.side_effect = lambda *_: menu.backdrop.frame_ready.emit(image)
            menu.backdrop.frame_ready.emit(image)
            menu._intro_started -= 3
            menu._advance_intro()
        self.app.processEvents()
        return session

    def test_cold_ue_entry_waits_for_both_first_picture_and_intro(self):
        for scene_first in (True, False):
            session = self.menu("ue5", cold=True)
            m = session.launcher
            session._show_lobby()
            self.app.processEvents()
            self.assertTrue(m.isFullScreen())
            self.assertTrue(m.windowFlags() & Qt.WindowType.FramelessWindowHint)
            self.assertEqual(m.geometry(), m.screen().geometry())
            self.assertFalse(m.chrome.isVisible())
            picture = QImage(128, 80, QImage.Format.Format_RGB32)
            picture.fill(QColor("#f0af38"))
            if scene_first:
                m.backdrop.frame_ready.emit(picture)
            else:
                m._intro_started -= 3
            m._advance_intro()
            QTest.keyClick(m, Qt.Key.Key_H)
            self.assertFalse(m._pure)
            self.assertFalse(m.chrome.isVisible())
            if scene_first:
                m._intro_started -= 3
            else:
                m.backdrop.frame_ready.emit(picture)
            m._advance_intro()
            self.assertTrue(m.local_button.isVisible())
            self.assertFalse(m._intro.isActive())
            self.assertEqual(m._frame, picture)

    def test_failed_and_timed_out_scene_leave_the_menu_usable(self):
        for timeout in (True, False):
            session = self.menu("ue5", cold=True)
            m = session.launcher
            session._show_lobby()
            if timeout:
                m._intro_started -= 65
                m._advance_intro()
            else:
                m.backdrop.failed.emit("车辆场景未能载入")
            self.assertFalse(m._intro.isActive())
            self.assertTrue(m.ue_error.isVisible())
            self.assertTrue(m.local_button.isVisible())
            m.local_button.click()
            self.assertTrue(m.continue_button.isVisible())

    def test_ue_returns_fullscreen_and_lightweight_stays_windowed(self):
        for edition in ("ue5", "pyside6"):
            session = self.menu(edition)
            m = session.launcher
            m.showMinimized()
            session._show_lobby()
            self.app.processEvents()
            self.assertEqual(m.isFullScreen(), edition == "ue5")
            if edition == "ue5":
                self.assertEqual(m.geometry(), m.screen().geometry())
            self.assertFalse(m.isMinimized())

    def test_ue_setup_fonts_scale_and_controls_fit_the_viewport(self):
        m = self.menu("ue5").launcher
        for mode in (m.local_button, m.dual_button):
            mode.click()
            for w, h in ((2560, 1600), (1707, 1067), (1280, 720), (1024, 640), (740, 550)):
                m.resize(w, h)
                self.app.processEvents()
                self.assertEqual(m.grab().size(), m.size()*m.devicePixelRatioF())
                for widget in (m._seat_title, m._buttons["seat"]["A"], m._summary,
                               m._buttons["route"]["short"], m._buttons["difficulty"]["hard"],
                               m.continue_button):
                    self.assertGreaterEqual(widget.font().pixelSize(), m._heading.font().pixelSize() * .55)
                    self.assertGreaterEqual(widget.height(), widget.minimumSizeHint().height())
                    self.assertTrue(m._setup.rect().contains(widget.mapTo(m._setup, widget.rect().bottomRight())))
                self.assertLess(m.continue_button.mapTo(m, m.continue_button.rect().bottomLeft()).y(),
                                m._foot.mapTo(m, m._foot.rect().topLeft()).y())
            m.back_button.click()

    def test_ue_settings_and_footer_keep_legible_text_without_horizontal_scroll(self):
        m = self.menu("ue5").launcher
        m.settings_button.click()
        for w, h in ((1707, 1067), (2560, 1600), (1024, 640)):
            m.resize(w, h)
            self.app.processEvents()
            self.assertEqual(m._settings.guide.horizontalScrollBar().maximum(), 0)
            self.assertGreaterEqual(m._settings.apply_button.font().pixelSize(), h / 55)
            self.assertGreaterEqual(m._help.font().pixelSize(), h / 61)
            self.assertLessEqual(m._settings.minimumSizeHint().width(), m._settings.width())

    def test_both_entries_expose_modes_directly_and_keep_selection(self):
        for edition in ("ue5", "pyside6"):
            m = self.menu(edition).launcher
            for text in ("单人运输", "同机双人", "局域网联机", "游戏设置", "运输记录", "联机账号"):
                self.assertTrue(any(text in b.text() and b.isVisible() for b in m.findChildren(QPushButton)), text)
            m.dual_button.click()
            m.select("seat", "B")
            m.select("route", "long")
            m.select("difficulty", "hard")
            self.assertTrue(m.current_choice().two_windows)
            self.assertEqual(m.current_choice().host_truck, "B")
            m.back_button.click()
            m.local_button.click()
            choice = m.current_choice()
            self.assertEqual((choice.route, choice.difficulty, choice.host_truck, choice.ai_truck),
                             ("long", "hard", "B", "A"))
            QTest.keyClick(m, Qt.Key.Key_Escape)
            self.assertTrue(m.lan_button.isVisible())

    def test_ue_menu_matches_the_reviewed_type_hierarchy_and_running_position(self):
        menu = self.menu("ue5").launcher
        for w, h in ((2560, 1600), (1707, 1067), (1024, 640), (740, 550)):
            menu.resize(w, h)
            menu.dual_button.click()
            self.app.processEvents()
            self.assertEqual(menu._seat_title.font().pixelSize(), menu.back_button.font().pixelSize())
            self.assertLess(menu._seat_title.font().pixelSize(), menu._buttons["seat"]["A"].font().pixelSize())
            if w == 2560:
                self.assertEqual(menu._title.font().pixelSize(), 88)
                self.assertEqual(menu._heading.font().pixelSize(), 52)
                self.assertEqual(menu._buttons["route"]["short"].font().pixelSize(), 34)
                self.assertEqual(menu.continue_button.font().pixelSize(), 40)
            menu.choice = menu.current_choice()
            menu.show_ue_drive()
            self.app.processEvents()
            self.assertLess(menu._driving_title.mapTo(menu, menu._driving_title.rect().topLeft()).y(), h * .2)
            self.assertEqual(menu._driving_title.font().pixelSize(), menu._heading.font().pixelSize())
            self.assertEqual(menu._mission.font().pixelSize(), menu._summary.font().pixelSize())
            menu.prepare_setup()

    def test_ue_and_lightweight_history_have_separate_presentation(self):
        for edition in ("ue5", "pyside6"):
            session = self.menu(edition)
            menu = session.launcher
            menu.history_button.click()
            self.app.processEvents()
            history = session.history_dialog
            self.assertTrue(history.isVisible())
            if edition == "ue5":
                self.assertEqual(history.size(), menu.size())
                self.assertTrue(history.windowFlags() & Qt.WindowType.FramelessWindowHint)
            else:
                self.assertFalse(history.windowFlags() & Qt.WindowType.FramelessWindowHint)
            history.reject()
            self.app.processEvents()

    def test_ue_settlement_keeps_scene_and_return_respects_lobby_focus(self):
        from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
        from rover.desktop.mountain_delivery_result import DeliveryResultDialog

        menu = self.menu("ue5").launcher
        scene = menu._frame
        menu.stop_backdrop()
        vehicles = (DeliveryVehicleResult("A", True, 1, 97), DeliveryVehicleResult("B", True, 0, 100))
        dialog = DeliveryResultDialog(DeliveryResult("短途", True, 300, 34, vehicles), menu)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog._frame, scene)
        self.assertEqual(dialog.size(), menu.size())
        dialog.lobby_button.setFocus()
        QTest.keyClick(dialog.focusWidget(), Qt.Key_Return)
        self.assertEqual(dialog.action, "lobby")
        self.assertFalse(dialog.isVisible())

    def test_lightweight_entry_starts_real_offline_seat(self):
        session = self.menu("pyside6")
        m = session.launcher
        m.local_button.click()
        m.select("seat", "B")
        m.continue_button.click()
        self.assertIsNotNone(session.drive)
        self.assertEqual(session.drive.simulation.ai_truck, "A")
        self.assertFalse(m.isVisible())

    def test_h_only_hides_chrome_and_restores_exact_layout_and_camera(self):
        m = self.menu("ue5").launcher
        m.resize(1707, 1067)  # The user's 2560 × 1600 panel at 150% desktop scale.
        self.app.processEvents()
        m.local_button.click()
        m.select("seat", "B")
        m.backdrop.orbit(31, 7)
        # UE supplies physical pixels. Qt sizes widgets in device-independent units.
        image = QImage(m.grab().size(), QImage.Format.Format_RGB32)
        image.fill(QColor("#ff0033"))
        for x, y in ((13, 14), (801, 610), (945, 152)):
            image.setPixelColor(x, y, QColor("blue"))
        m.backdrop.frame_ready.emit(image)
        self.app.processEvents()
        before = m.grab().toImage()
        camera = m.backdrop.angle
        QTest.keyClick(m, Qt.Key.Key_H)
        self.assertFalse(m.continue_button.isVisible())
        self.assertEqual(m.grab().toImage().convertToFormat(image.format()), image)
        QTest.keyClick(m, Qt.Key.Key_H)
        self.assertEqual(m.grab().toImage(), before)
        self.assertEqual(m.backdrop.angle, camera)
        self.assertEqual(m.current_choice().host_truck, "B")

    def test_embedded_form_owns_escape_and_h_does_not_hide_password_input(self):
        m = self.menu("ue5").launcher
        dialog = QDialog(m)
        field = QLineEdit(dialog)
        m.show_lan_page(dialog)
        field.setFocus()
        QTest.keyClicks(field, "h")
        self.assertEqual(field.text(), "h")
        self.assertTrue(dialog.isVisible())
        QTest.keyClick(field, Qt.Key.Key_Escape)
        self.assertFalse(dialog.isVisible())

    def test_help_matches_each_input_scheme(self):
        from rover.desktop.tianmen_settings import key_sections
        for edition, specific in (("pyside6", ("↑", "X", "L", "Tab")), ("ue5", ("A / D", "N", "H", "E"))):
            keys = {key for _, items in key_sections(edition) for key, _ in items}
            for key in ("Shift", "Esc", "P", "V", "F", "C", *specific):
                self.assertIn(key, keys)

    def test_ue_departure_closes_scene_and_forwards_actual_selection(self):
        from threading import Event
        entered = Event()
        received = []

        def run(stop, **options):
            received.append(options)
            entered.set()
            stop.wait(3)

        session = self.menu("ue5", ue_runner=run)
        menu = session.launcher
        menu.local_button.click()
        menu.select("seat", "B")
        menu.select("route", "medium")
        menu.select("difficulty", "hard")
        menu.continue_button.click()
        self.assertTrue(entered.wait(2))
        self.assertEqual(received, [dict(player="B", route="medium", difficulty="hard")])
        self.assertTrue(menu.ue_stop_button.isVisible())
        menu.ue_stop_button.click()
        for _ in range(100):
            QTest.qWait(10)
            if menu.local_button.isVisible():
                break
        self.assertTrue(menu.local_button.isVisible())

    def test_invitation_form_does_not_trap_the_user_in_pure_mode(self):
        m = self.menu("ue5").launcher
        dialog = QDialog(m)
        m.show_lan_page(dialog)
        pure = next(b for b in m.findChildren(QPushButton) if "纯享" in b.text())
        if pure.isVisible():
            pure.click()
            self.assertFalse(dialog.isVisible())
            QTest.keyClick(m, Qt.Key.Key_H)
        self.assertTrue(dialog.isVisible())

    def test_async_login_completion_restores_controls_even_after_form_was_destroyed(self):
        m = self.menu("ue5").launcher
        login = QDialog(m)
        m.show_lan_page(login)
        m._toggle_ui()
        login.deleteLater()
        QTest.qWait(20)
        room = QDialog(m)
        m.show_lan_page(room)
        self.assertTrue(room.isVisible())
        self.assertFalse(m._pure)

    def test_fullscreen_scene_uses_screen_size_even_before_first_window_resize(self):
        m = self.menu("ue5").launcher
        with patch.object(m, "isFullScreen", return_value=True):
            m._start_backdrop()
        size = m.screen().size()
        ratio = m.devicePixelRatioF()
        m.backdrop.start.assert_called_with(round(size.width() * ratio), round(size.height() * ratio))

    def test_session_restores_inherited_ue_settings_on_dispose(self):
        with patch.dict(os.environ, ROVER_TIANMEN_PRESET="initial"):
            os.environ.pop("ROVER_TIANMEN_VOLUME", None)
            session = DeliverySession(self.app, edition="ue5")
            session.dispose()
            self.assertEqual(os.environ.get("ROVER_TIANMEN_PRESET"), "initial")
            self.assertNotIn("ROVER_TIANMEN_VOLUME", os.environ)
