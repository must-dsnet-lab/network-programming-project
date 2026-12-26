"""Pause is local to a seat online, and shared by both desks in a local match."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryChoice
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_view import MountainWindow, show_two_truck_windows
from rover.desktop.tianmen_local_history import LocalDeliveryHistory, LocalHistoryDialog
from tests.qt_fixture import dispose_widget


class TestTianmenDriveMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_solo_esc_pauses_both_trucks_clears_keys_and_discards_elapsed_time(self):
        scene, sim = build_delivery("short")
        window = MountainWindow(sim, animate=False, tianmen=scene)
        self.addCleanup(dispose_widget, window)
        window.show()
        QTest.keyPress(window, Qt.Key.Key_W)
        window.advance_frame()
        elapsed = sim.elapsed_s
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertTrue(window.pause_menu_open)
        self.assertFalse(window._pressed)
        menu = window._pause_dialog
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Down)
        self.assertIs(menu.focusWidget(), menu.action_button)
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Return)
        self.assertTrue(menu.confirm_button.isVisible())
        QTest.keyClick(menu.focusWidget(), Qt.Key.Key_Return)
        self.assertTrue(menu.resume_button.isVisible())
        self.assertFalse(menu.confirm_button.isVisible())
        self.assertAlmostEqual(sim.elapsed_s, elapsed)
        window.advance_frame()
        self.assertEqual(sim.elapsed_s, elapsed)
        window._timer._pending_ns = 12_000_000
        QTest.keyClick(window._pause_dialog, Qt.Key.Key_Escape)
        self.assertFalse(window.pause_menu_open)
        self.assertEqual(window._timer._pending_ns, 0)
        window.advance_frame()
        self.assertAlmostEqual(sim.elapsed_s, elapsed + 0.016)
        QTest.keyClick(window, Qt.Key.Key_R)
        self.assertTrue(window.pause_menu_open)
        self.assertTrue(window._pause_dialog.confirm_button.isVisible())
        self.assertGreater(sim.elapsed_s, 0.0)
        window._pause_dialog.confirm_button.click()
        self.assertEqual(sim.elapsed_s, 0.0)

    def test_dual_window_esc_applies_to_both_and_requires_confirmation(self):
        scene, sim = build_delivery("short", ai_truck=None)
        drive = show_two_truck_windows(sim, tianmen=scene, animate=False)
        self.addCleanup(drive.deleteLater)
        self.addCleanup(drive.close)
        a, b = drive.windows
        drive.advance_frame()
        elapsed = sim.elapsed_s
        QTest.keyClick(b, Qt.Key.Key_Escape)
        self.assertTrue(a.pause_menu_open and b.pause_menu_open)
        self.assertIs(a._pause_dialog, b._pause_dialog)
        dialog = b._pause_dialog
        dialog.action_button.click()
        QTest.keyClick(a, Qt.Key.Key_R)
        QTest.keyPress(b, Qt.Key.Key_W)
        self.assertFalse(b._pressed)
        drive.advance_frame()
        self.assertEqual(sim.elapsed_s, elapsed)
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        self.assertTrue(a.pause_menu_open)
        dialog.action_button.click()
        dialog.confirm_button.click()
        self.assertFalse(a.pause_menu_open or b.pause_menu_open)
        self.assertEqual(sim.elapsed_s, 0.0)
        QTest.keyClick(a, Qt.Key.Key_Escape)
        dialog = a._pause_dialog
        dialog.leave_button.click()
        self.assertTrue(a.isVisible() and b.isVisible())
        dialog.confirm_button.click()
        self.assertFalse(a.isVisible() or b.isVisible())

    def test_online_menu_never_resets_room_and_dismissal_cancels_pending_leave(self):
        class Player(MountainWindow):
            _online_drive = True
            peer_status = "队友驾驶中"
            room_title = "A 车驾驶"
            connected = True

            def _can_open_pause_menu(self):
                return self.connected

        scene, sim = build_delivery("short", ai_truck=None)
        window = Player(sim, local_truck="A", tianmen=scene)
        self.addCleanup(dispose_widget, window)
        window.show()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        menu = window._pause_dialog
        self.assertEqual(menu.action_button.text(), "房间信息")
        menu.action_button.click()
        self.assertIn("队友驾驶中", menu.message.text())
        window.peer_status = "队友连接已中断"
        window.setWindowTitle("A 车驾驶 · 队友连接已中断")
        self.assertIn("队友连接已中断", menu.message.text())
        QTest.keyClick(menu, Qt.Key.Key_Escape)
        menu.leave_button.click()
        window.connected = False
        window.dismiss_pause_menu()
        self.assertTrue(window.isVisible())
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertFalse(window.pause_menu_open)
        window.connected = True
        QTest.keyClick(window, Qt.Key.Key_Escape)
        window._pause_dialog.leave_button.click()
        window._pause_dialog.confirm_button.click()
        self.assertFalse(window.isVisible())

    def test_history_detail_keeps_full_stats_and_only_returns_to_records(self):
        parent = QWidget()
        self.addCleanup(dispose_widget, parent)
        directory = Path(self.enterContext(TemporaryDirectory()))
        history = LocalDeliveryHistory(directory / "matches.sqlite3")
        vehicles = (DeliveryVehicleResult("A", True, 3, 91.5), DeliveryVehicleResult("B", False, 1, 75.0))
        history.record("one", DeliveryChoice("short", "hard", "A", "B"),
                       DeliveryResult("短途", False, 92.1, 12.2, vehicles, "B"))
        records = LocalHistoryDialog(history, parent)
        records.show()
        records.table.selectRow(0)
        records.detail_button.click()
        detail = records.findChild(DeliveryResultDialog)
        self.assertTrue(detail.isVisible())
        self.assertTrue(detail.retry_button.isHidden())
        self.assertEqual(detail.lobby_button.text(), "返回记录")
        text = " ".join(label.text() for label in detail.findChildren(QLabel))
        for expected in ("B 车坠落", "AI 驾驶 A 车", "困难难度", "91.5%", "75.0%", "12.2 秒"):
            self.assertIn(expected, text)
        detail.lobby_button.click()
        self.assertTrue(records.isVisible())
        switch = []
        records.online_requested.connect(lambda: switch.append(records.isVisible()))
        records.online_button.click()
        self.assertEqual(switch, [False])
