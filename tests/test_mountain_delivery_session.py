import unittest
from dataclasses import replace
from importlib.util import find_spec

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import _at_road_point


class TestDeliverySession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_one_shared_result_retries_and_returns_to_the_existing_lobby(self):
        self.assertIsNotNone(find_spec("rover.desktop.mountain_delivery_session"),
                             "Delivery needs a session owner to handle the shared result and lobby")
        from rover.desktop.mountain_delivery_session import DeliverySession

        session = DeliverySession(self.app, animate=False)
        self.addCleanup(session.dispose)
        lobby = session.launcher
        lobby.show()
        lobby.role_input.setCurrentIndex(lobby.role_input.findData("AB"))
        lobby.continue_button.click()
        room_id = lobby.room_input.currentData()
        lobby.join_button.click()
        drive = session.drive
        self.assertEqual(len(drive.windows), 2)
        simulation = drive.simulation

        def finish_loading():
            for seat, at_worksite in (("A", True), ("B", False)):
                vehicle = simulation.vehicle(seat)
                end = simulation.delivery.end_m if at_worksite else simulation.delivery.start_m
                truck = _at_road_point(
                    simulation.road.at(end), 0.0, vehicle.truck.dimensions, reverse=not at_worksite,
                )
                simulation._vehicles[seat] = replace(vehicle, truck=truck, parking_brake=True)
                simulation.service_cargo(seat)

        finish_loading()
        settled = simulation.delivery_result
        QTest.keyClick(drive.windows[0], Qt.Key.Key_R)
        self.assertIsNotNone(settled)
        self.assertIs(simulation.delivery_result, settled)
        session.show_result_if_ready()
        result_dialog = session.result_dialog
        self.assertIsNotNone(result_dialog)
        session.show_result_if_ready()
        self.assertIs(session.result_dialog, result_dialog)
        result_dialog.retry_button.click()
        self.assertIsNone(session.result_dialog)
        self.assertIs(session.drive, drive)
        self.assertIsNone(simulation.delivery_result)

        finish_loading()
        session.show_result_if_ready()
        session.result_dialog.lobby_button.click()
        self.assertIsNone(session.drive)
        self.assertTrue(lobby.isVisible())
        self.assertIsNotNone(lobby.join_room(room_id))
