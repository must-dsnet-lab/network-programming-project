import unittest
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from tests.qt_fixture import dispose_widget


class TestMountainDeliveryResultView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_dialog(self, *, practice=False, succeeded=True):
        result = SimpleNamespace(
            route_label="短途",
            practice=practice,
            succeeded=succeeded,
            elapsed_s=82.4,
            bay_wait_s=12.7,
            vehicles=(
                SimpleNamespace(truck_id="A", cargo_serviced=True, collision_count=1, health=92.5),
                SimpleNamespace(
                    truck_id="B", cargo_serviced=succeeded, collision_count=3,
                    health=77.0 if succeeded else 0.0,
                ),
            ),
        )
        dialog = DeliveryResultDialog(result)
        self.addCleanup(dispose_widget, dialog)
        return dialog

    def label_text(self, dialog):
        return "\n".join(label.text() for label in dialog.findChildren(QLabel))

    def test_transport_success_shows_route_times_and_both_cargo_results(self):
        dialog = self.make_dialog()
        text = self.label_text(dialog)
        for expected in (
            "运输完成", "短途", "本轮用时", "82.4 秒", "会车停等", "12.7 秒",
            "A 车", "B 车", "卸货已完成", "装货已完成", "碰撞", "1 次", "3 次",
            "剩余耐久", "92.5%", "77.0%",
        ):
            self.assertIn(expected, text)
        self.assertEqual(dialog.retry_button.text(), "重开")

    def test_transport_failure_keeps_completed_and_pending_cargo_visible(self):
        dialog = self.make_dialog(succeeded=False)
        text = self.label_text(dialog)
        self.assertIn("运输失败", text)
        self.assertIn("卸货已完成", text)
        self.assertIn("装货待完成", text)
        self.assertIn("0.0%", text)

    def test_practice_shows_outcome_and_vehicle_metrics_without_cargo(self):
        for succeeded, outcome in ((True, "练习完成"), (False, "练习失败")):
            with self.subTest(succeeded=succeeded):
                dialog = self.make_dialog(practice=True, succeeded=succeeded)
                text = self.label_text(dialog)
                self.assertIn(outcome, text)
                self.assertIn("会车停等", text)
                self.assertIn("剩余耐久", text)
                self.assertNotIn("卸货", text)
                self.assertNotIn("装货", text)
                self.assertEqual(dialog.retry_button.text(), "重新练习")

    def test_result_buttons_finish_the_open_dialog_with_the_selected_action(self):
        for button_name, action in (("retry_button", "retry"), ("lobby_button", "lobby")):
            with self.subTest(action=action):
                dialog = self.make_dialog(practice=True, succeeded=False)
                finished_actions = []
                dialog.finished.connect(lambda _code: finished_actions.append(dialog.action))
                dialog.open()
                self.app.processEvents()
                self.assertEqual(dialog.action, "lobby")

                button = getattr(dialog, button_name)
                self.assertTrue(button.isVisible())
                self.assertEqual(dialog.lobby_button.text(), "返回大厅")
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)

                self.assertEqual(dialog.action, action)
                self.assertEqual(finished_actions, [action])
                self.assertFalse(dialog.isVisible())

    def test_escape_and_window_close_return_to_lobby(self):
        for close_method in ("escape", "close"):
            with self.subTest(close_method=close_method):
                dialog = self.make_dialog()
                finished_actions = []
                dialog.finished.connect(lambda _code: finished_actions.append(dialog.action))
                dialog.open()
                self.app.processEvents()

                if close_method == "escape":
                    QTest.keyClick(dialog, Qt.Key.Key_Escape)
                else:
                    dialog.close()

                self.assertEqual(dialog.action, "lobby")
                self.assertEqual(finished_actions, ["lobby"])
                self.assertFalse(dialog.isVisible())


if __name__ == "__main__":
    unittest.main()
