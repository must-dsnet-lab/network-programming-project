import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from rover.core.tianmen_delivery import DELIVERY_ROUTES
from rover.desktop.mountain_delivery_launch import DeliveryChoice, DeliveryLaunchDialog
from tests.qt_fixture import dispose_widget


class TestMountainRoomSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(dispose_widget, self.dialog)
        self._open_local()
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))

    def _open_local(self):
        self.dialog.prepare_setup()
        self.dialog.show()
        QTest.mouseClick(self.dialog.local_button, Qt.MouseButton.LeftButton)

    def test_select_an_earlier_room_after_creating_another(self):
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("easy"))
        self.dialog.continue_button.click()
        first_room = self.dialog.room_input.currentData()
        self._open_local()

        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("long"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
        self.dialog.host_input.setCurrentIndex(self.dialog.host_input.findData("B"))
        self.dialog.continue_button.click()
        second_room = self.dialog.room_input.currentData()
        self._open_local()
        QTest.mouseClick(self.dialog.room_list_button, Qt.MouseButton.LeftButton)

        self.assertEqual(self.dialog.room_input.count(), 2)
        self.assertNotEqual(first_room, second_room)
        self.assertIn("长途", self.dialog.room_details.text())
        self.assertIn("优先聚焦 B 车", self.dialog.room_details.text())
        self.assertIsNone(self.dialog.choice)

        self.dialog.room_input.setCurrentIndex(self.dialog.room_input.findData(first_room))
        self.assertIn("短途", self.dialog.room_details.text())
        self.assertIn("简单", self.dialog.room_details.text())
        self.assertIn("优先聚焦 A 车", self.dialog.room_details.text())
        self.dialog.join_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.choice, DeliveryChoice("short", "easy", None, "A"))

    def test_join_interface_rejects_unknown_room_and_resolves_existing_choice(self):
        self.assertIsNone(self.dialog.join_room("missing"))
        self.dialog.continue_button.click()
        room_id = self.dialog.room_input.currentData()
        self.assertEqual(self.dialog.join_room(room_id), DeliveryChoice("short", "normal", None, "A"))
        self.assertEqual(self.dialog.choice, self.dialog.join_room(room_id))

    def test_reopen_room_list_without_creating_a_new_room(self):
        self.dialog.continue_button.click()
        room_id = self.dialog.room_input.currentData()
        self._open_local()
        self.dialog.room_list_button.click()
        self.assertEqual(self.dialog.room_input.currentData(), room_id)
        self.assertEqual(self.dialog.room_input.count(), 1)
        self.assertTrue(self.dialog.join_button.isEnabled())

    def test_observer_entry_is_reserved_and_cannot_take_a_driving_seat(self):
        self.assertIsNone(self.dialog.request_observer_join("missing"))
        self.dialog.continue_button.click()
        room_id = self.dialog.room_input.currentData()
        self.dialog.prepare_setup()
        observer = self.dialog.request_observer_join(room_id)
        self.assertEqual(observer.room_id, room_id)
        self.assertEqual(observer.status, "reserved")
        self.assertIsNone(self.dialog.choice)


if __name__ == "__main__":
    unittest.main()
