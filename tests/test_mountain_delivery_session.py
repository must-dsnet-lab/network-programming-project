import unittest
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import _at_road_point
from rover.desktop.mountain_delivery_session import DeliverySession


class TestDeliverySession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_one_shared_result_retries_and_returns_to_the_existing_lobby(self):
        session = DeliverySession(self.app, animate=False)
        self.addCleanup(session.dispose)
        lobby = session.launcher
        lobby.show()
        QTest.mouseClick(lobby.local_button, Qt.MouseButton.LeftButton)
        lobby.role_input.setCurrentIndex(lobby.role_input.findData("AB"))
        lobby.host_input.setCurrentIndex(lobby.host_input.findData("B"))
        lobby.continue_button.click()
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
        self.assertTrue(lobby.lan_button.isVisible())
        self.assertFalse(lobby.route_input.isVisible())
        self.assertIsNone(lobby.choice)

        QTest.mouseClick(lobby.local_button, Qt.MouseButton.LeftButton)
        self.assertEqual(lobby.role_input.currentData(), "AB")
        self.assertEqual(lobby.host_input.currentData(), "B")
        lobby.route_input.setCurrentIndex(lobby.route_input.findData("medium"))
        lobby.continue_button.click()
        self.assertIsNot(session.drive, drive)
        self.assertEqual(len(session.drive.windows), 2)
        self.assertEqual(session.drive.simulation.delivery.key, "medium")

    def test_closing_last_local_window_returns_to_mode_selection(self):
        session = DeliverySession(self.app, animate=False)
        self.addCleanup(session.dispose)
        lobby = session.launcher
        lobby.show()
        QTest.mouseClick(lobby.local_button, Qt.MouseButton.LeftButton)
        lobby.role_input.setCurrentIndex(lobby.role_input.findData("AB"))
        QTest.mouseClick(lobby.continue_button, Qt.MouseButton.LeftButton)
        first, second = session.drive.windows
        self.assertIn("本机双窗", first.windowTitle())
        first.close()
        self.app.processEvents()
        self.assertFalse(lobby.isVisible())
        self.assertTrue(second.isVisible())

        second.close()
        self.app.processEvents()
        self.assertIsNone(session.drive)
        self.assertTrue(lobby.local_button.isVisible())
        self.assertTrue(lobby.lan_button.isVisible())

    def test_visible_fatal_impact_finishes_before_result_opens(self):
        session = DeliverySession(self.app, animate=False)
        self.addCleanup(session.dispose)
        session.launcher.show()
        QTest.mouseClick(session.launcher.local_button, Qt.MouseButton.LeftButton)
        session.launcher.continue_button.click()
        window = session.drive
        sim = window.simulation
        vehicle = sim.vehicle("A")
        impact = replace(vehicle.impact, health=0.0, collision_count=1, last_collision_speed_mps=7.0)
        sim._vehicles["A"] = replace(vehicle, collision="guardrail", impact=impact)
        sim._settle_delivery()
        settled = sim.delivery_result

        with patch("rover.desktop.mountain_view.monotonic_ns", return_value=1_000_000_000) as now:
            window.advance_frame()
            self.assertTrue(window.collision_feedback_active)
            session.show_result_if_ready()
            self.assertIsNone(session.result_dialog)
            now.return_value += 350_000_000
            window.advance_frame()
            self.assertFalse(window.collision_feedback_active)
            session.show_result_if_ready()
        self.assertIsNotNone(session.result_dialog)
        self.assertIs(sim.delivery_result, settled)
        self.assertEqual(sim.elapsed_s, settled.elapsed_s)
