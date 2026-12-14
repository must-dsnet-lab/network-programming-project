import csv
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.desktop.mountain_delivery_launch import DeliveryChoice
from rover.desktop.mountain_delivery_session import DeliverySession


_RESULT = DeliveryResult(
    "短途", True, 240.5, 31.2,
    (DeliveryVehicleResult("A", True, 0, 100.0), DeliveryVehicleResult("B", True, 0, 100.0)),
)


class TestTianmenUELobby(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.history = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite3"

    def _session(self, runner):
        session = DeliverySession(self.app, animate=False, history_path=self.history, ue_runner=runner)
        self.addCleanup(session.dispose)
        session.launcher.show()
        return session

    def _wait(self, condition):
        deadline = monotonic() + 3
        while not condition() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(condition())

    def test_existing_lobby_entry_offers_the_trip_without_starting_or_replacing_other_modes(self):
        session = DeliverySession(self.app, animate=False, history_path=self.history)
        self.addCleanup(session.dispose)
        session.launcher.show()
        buttons = {
            button.text() for button in session.launcher.findChildren(QPushButton) if button.isVisible()
        }
        self.assertEqual(buttons, {"本机驾驶", "UE5 短途试驾", "局域网联机", "本机记录"})
        self.assertTrue(session.launcher.local_button.isDefault())
        self.assertIsNone(session.launcher.choice)

    def test_short_trip_is_separate_from_local_setup_and_retries_once_per_match(self):
        attempts = []

        def runner(stop):
            attempts.append((get_ident(), stop))
            return _RESULT

        session = self._session(runner)
        lobby = session.launcher
        self.assertTrue(lobby.ue_button.isVisible())
        self.assertEqual(lobby.ue_button.text(), "UE5 短途试驾")
        lobby.local_button.click()
        lobby.route_input.setCurrentIndex(lobby.route_input.findData("long"))
        lobby.role_input.setCurrentIndex(lobby.role_input.findData("AB"))
        lobby.mode_back_button.click()
        lobby.ue_button.click()
        self.assertEqual(lobby.choice, DeliveryChoice("short", "normal", "B", "A"))
        self.assertIsNone(session.drive)
        self.assertFalse(lobby.lan_button.isVisible())
        self.assertFalse(lobby.local_button.isVisible())
        hints = " ".join(label.text() for label in lobby.findChildren(QLabel) if label.isVisible())
        for key in ("P", "E", "Shift", "Esc"):
            self.assertIn(key, hints)
        for count in (1, 2):
            self._wait(lambda: session.result_dialog is not None and "已保存" in session.history_status)
            self.assertEqual(len(attempts), count)
            self.assertNotEqual(get_ident(), attempts[-1][0])
            self.assertTrue(session.result_dialog.isVisible())
            if count == 1:
                session.result_dialog.retry_button.click()
                self.assertIsNone(session.result_dialog)
        self.assertIsNot(attempts[0][1], attempts[1][1])
        self.assertTrue(self.history.with_suffix(".csv").is_file())
        with self.history.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(len(list(csv.reader(stream))), 3)
        with closing(sqlite3.connect(self.history)) as db:
            self.assertEqual(db.execute(
                "SELECT route_key, difficulty, COUNT(DISTINCT match_id) FROM local_matches GROUP BY 1, 2",
            ).fetchall(), [("short", "normal", 2)])
            self.assertEqual(db.execute(
                "SELECT seat, driver_kind, SUM(cargo_serviced) FROM local_match_vehicles GROUP BY 1, 2 ORDER BY 1",
            ).fetchall(), [("A", "human", 2), ("B", "ai", 2)])
        session.result_dialog.lobby_button.click()
        self.assertIsNone(lobby.choice)
        self.assertTrue(lobby.ue_button.isVisible())
        self.assertTrue(lobby.local_button.isVisible())
        lobby.local_button.click()
        self.assertEqual(lobby.route_input.currentData(), "long")
        self.assertEqual(lobby.role_input.currentData(), "AB")

    def test_cancel_and_game_exit_discard_unfinished_trip_and_allow_a_clean_restart(self):
        attempts = []

        def runner(stop):
            attempts.append(stop)
            if len(attempts) == 1:
                stop.wait(2)

        session = self._session(runner)
        lobby = session.launcher
        lobby.ue_button.click()
        self._wait(lambda: len(attempts) == 1)
        lobby.ue_button.click()  # ignore repeated start while the process is active
        lobby.ue_stop_button.click()
        self.assertFalse(lobby.ue_stop_button.isEnabled())
        self._wait(lobby.ue_button.isVisible)
        self.assertTrue(attempts[0].is_set())
        self.assertIsNone(lobby.choice)
        lobby.ue_button.click()
        self._wait(lobby.ue_button.isVisible)
        self.assertEqual(len(attempts), 2)
        self.assertFalse(attempts[1].is_set())
        self.assertIsNone(session.result_dialog)
        self.assertFalse(self.history.exists())

    def test_disconnect_returns_to_lobby_without_record_and_displays_the_reason(self):
        def runner(stop):
            raise RuntimeError("UE5 连接中断，请重新试驾。")

        session = self._session(runner)
        lobby = session.launcher
        lobby.ue_button.click()
        self._wait(lobby.ue_button.isVisible)
        self.assertIn("连接中断", lobby.ue_error.text())
        self.assertTrue(lobby.ue_error.isVisible())
        self.assertIsNone(session.result_dialog)
        self.assertFalse(self.history.exists())
        self.assertTrue(lobby.lan_button.isVisible())

    def test_unexpected_worker_failure_restores_the_minimized_lobby_and_allows_retry(self):
        def runner(stop):
            raise ValueError("unexpected payload")

        session = self._session(runner)
        lobby = session.launcher
        with self.assertLogs("rover.desktop.mountain_delivery_session", level="ERROR"):
            lobby.ue_button.click()
            lobby.showMinimized()
            self._wait(lobby.ue_button.isVisible)
        self.assertFalse(lobby.isMinimized())
        self.assertTrue(lobby.ue_button.isEnabled())
        self.assertIn("重试", lobby.ue_error.text())
        self.assertNotIn("payload", lobby.ue_error.text())
        self.assertFalse(self.history.exists())

    def test_disposing_the_lobby_requests_shutdown_and_ignores_a_late_result(self):
        ready, stopped = Event(), Event()

        def runner(stop):
            ready.set()
            if stop.wait(2):
                stopped.set()
            return _RESULT

        session = DeliverySession(self.app, animate=False, history_path=self.history, ue_runner=runner)
        session.launcher.show()
        try:
            session.launcher.ue_button.click()
            self._wait(ready.is_set)
        finally:
            session.dispose()
        self._wait(stopped.is_set)
        QTest.qWait(30)
        self.assertIsNone(session.result_dialog)
        self.assertFalse(self.history.exists())

    def test_realtime_check_requires_a_rendered_pass_and_rejects_shadow_overflow(self):
        from examples import check_tianmen_ue_delivery as check

        log = self.history.with_suffix(".log")
        args = ["ue.exe", f"-ABSLOG={log}"]
        passing = ("Creating D3D12 RHI with Max Feature Level SM6\n"
                   "TIANMEN_DELIVERY phase=passing elapsed=104.52\n")
        shadow = "LogConfig: Set CVar [[r.Shadow.Virtual.Enable:1]]\n"
        complete = "TIANMEN_DELIVERY phase=complete elapsed=240.43 done=1 success=1\n"
        log.write_text(complete, encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "pass"):
            check._verify_realtime(args, 245.0, 240.43)
        log.write_text(passing + complete, encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "shadow"):
            check._verify_realtime(args, 245.0, 240.43)
        log.write_text(shadow + passing + complete, encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "accelerated"):
            check._verify_realtime(args, 35.0, 240.43)
        self.assertEqual(check._verify_realtime(args, 245.0, 240.43), log.name)
        with log.open("a", encoding="utf-8") as stream:
            stream.write("LogRenderer: Warning: [VSM] Non-Nanite Marking Job Queue overflow.\n")
        with self.assertRaisesRegex(RuntimeError, "overflow"):
            check._verify_realtime(args, 245.0, 240.43)

    def test_offscreen_check_runs_two_rounds_in_temporary_history_and_rejects_a_live_process(self):
        from examples import check_tianmen_ue_delivery as check

        output = self.history.parent
        game = output / "trial.exe"

        def replay(stop, **kwargs):
            self.assertFalse(stop.is_set())
            self.assertEqual(kwargs, dict(game=game, check="route", log_dir=output))
            subprocess.Popen([str(game)])
            return _RESULT

        children = [Mock(pid=i) for i in (21, 22, 23)]
        for child in children[:2]:
            child.poll.return_value = 0
        children[-1].poll.return_value = None
        with patch.object(check, "run_ue_delivery", replay), patch.object(check, "Popen", side_effect=children):
            rounds = check.run_check(self.app, game, output)
            self.assertEqual([row["pid"] for row in rounds], [21, 22])
            with self.assertRaisesRegex(RuntimeError, "process"):
                check.run_check(self.app, game, output)
        self.assertEqual(list(output.iterdir()), [])
