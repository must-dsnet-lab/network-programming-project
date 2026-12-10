import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic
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

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.history_path = Path(folder) / "local-history.sqlite3"

    def _session(self):
        session = DeliverySession(self.app, animate=False, history_path=self.history_path)
        self.addCleanup(session.dispose)
        return session

    def _wait_for_history(self, session, outcome="已保存到本机记录"):
        deadline = monotonic() + 3
        while outcome not in session.history_status and monotonic() < deadline:
            QTest.qWait(10)
        self.assertIn(outcome, session.history_status)

    def test_one_shared_result_retries_and_returns_to_the_existing_lobby(self):
        session = self._session()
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
        self._wait_for_history(session)
        self.assertTrue(self.history_path.with_suffix(".csv").is_file())
        with closing(sqlite3.connect(self.history_path)) as database:
            first_result = database.execute(
                "SELECT match_id, route_key, difficulty, succeeded FROM local_matches",
            ).fetchall()
            self.assertEqual(len(first_result), 1)
            self.assertEqual(first_result[0][1:], ("short", "normal", 1))
            self.assertEqual(database.execute(
                "SELECT seat, driver_kind, cargo_serviced FROM local_match_vehicles ORDER BY seat",
            ).fetchall(), [("A", "human", 1), ("B", "human", 1)])
        result_dialog.retry_button.click()
        self.assertIsNone(session.result_dialog)
        self.assertIs(session.drive, drive)
        self.assertIsNone(simulation.delivery_result)

        finish_loading()
        session.show_result_if_ready()
        self._wait_for_history(session)
        session.result_dialog.lobby_button.click()
        self.assertIsNone(session.drive)
        self.assertTrue(lobby.isVisible())
        self.assertTrue(lobby.lan_button.isVisible())
        self.assertFalse(lobby.route_input.isVisible())
        self.assertIsNone(lobby.choice)
        with closing(sqlite3.connect(self.history_path)) as database:
            self.assertEqual(database.execute("SELECT COUNT(DISTINCT match_id) FROM local_matches").fetchone(), (2,))
        lobby.history_button.click()
        self.assertEqual(session.history_dialog.table.rowCount(), 2)
        session.history_dialog.close()

        QTest.mouseClick(lobby.local_button, Qt.MouseButton.LeftButton)
        self.assertEqual(lobby.role_input.currentData(), "AB")
        self.assertEqual(lobby.host_input.currentData(), "B")
        lobby.route_input.setCurrentIndex(lobby.route_input.findData("medium"))
        lobby.continue_button.click()
        self.assertIsNot(session.drive, drive)
        self.assertEqual(len(session.drive.windows), 2)
        self.assertEqual(session.drive.simulation.delivery.key, "medium")

    def test_closing_last_local_window_returns_to_mode_selection(self):
        session = self._session()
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
        self.assertFalse(self.history_path.exists())
        lobby.history_button.click()
        self.assertEqual(session.history_dialog.table.rowCount(), 0)
        self.assertFalse(self.history_path.exists())

    def test_visible_fatal_impact_finishes_before_result_opens(self):
        session = self._session()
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
        self._wait_for_history(session)
        with closing(sqlite3.connect(self.history_path)) as database:
            self.assertEqual(database.execute("SELECT succeeded FROM local_matches").fetchall(), [(0,)])
            self.assertEqual(database.execute(
                "SELECT seat, driver_kind, collision_count FROM local_match_vehicles ORDER BY seat",
            ).fetchall(), [("A", "human", 1), ("B", "ai", 0)])

    def test_history_write_failure_keeps_the_result_available(self):
        self.history_path.mkdir()
        session = self._session()
        session.launcher.show()
        session.launcher.local_button.click()
        session.launcher.continue_button.click()
        sim = session.drive.simulation
        vehicle = sim.vehicle("A")
        sim._vehicles["A"] = replace(vehicle, impact=replace(vehicle.impact, health=0.0))
        sim._settle_delivery()

        session.show_result_if_ready()

        self.assertIsNotNone(session.result_dialog)
        self._wait_for_history(session, "保存失败")

    def test_transient_sqlite_lock_retries_without_closing_the_result(self):
        session = self._session()
        session.launcher.show()
        session.launcher.local_button.click()
        session.launcher.continue_button.click()
        sim = session.drive.simulation
        vehicle = sim.vehicle("A")
        sim._vehicles["A"] = replace(vehicle, impact=replace(vehicle.impact, health=0.0))
        sim._settle_delivery()

        with closing(sqlite3.connect(self.history_path)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            session.show_result_if_ready()
            self.assertIsNotNone(session.result_dialog)
            QTest.qWait(175)
            self.assertIn("保存中", session.history_status)
            lock.rollback()

        self._wait_for_history(session)
        with closing(sqlite3.connect(self.history_path)) as database:
            self.assertEqual(database.execute("SELECT COUNT(*) FROM local_matches").fetchone(), (1,))
