import csv
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton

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
        selectors = [box for box in session.launcher.findChildren(QComboBox) if box.isVisible()]
        self.assertEqual(len(selectors), 1)
        self.assertEqual(selectors[0].currentData(), "A")
        self.assertIn("上山卸货", selectors[0].currentText())
        self.assertIsNone(session.launcher.choice)

    def test_ue_downhill_role_is_retained_for_retry_and_recorded_as_the_human_driver(self):
        players = []

        def runner(stop, *, player="A"):
            players.append(player)
            return _RESULT

        session = self._session(runner)
        lobby = session.launcher
        select = lobby.ue_role_input
        select.setCurrentIndex(select.findData("B"))
        self.assertIn("下山装货", select.currentText())
        self.assertFalse(players)
        lobby.ue_button.click()
        self.assertFalse(select.isVisible())
        hints = " ".join(label.text() for label in lobby.findChildren(QLabel) if label.isVisible())
        for hint in ("B 车下山", "山顶工点 → 上段补给站", "空载", "装货", "AI 驾驶 A 车"):
            self.assertIn(hint, hints)
        for attempt in (1, 2):
            self._wait(lambda: session.result_dialog is not None and "已保存" in session.history_status)
            self.assertEqual(players, ["B"] * attempt)
            self.assertEqual(lobby.choice, DeliveryChoice("short", "normal", "A", "B"))
            summary = " ".join(label.text() for label in session.result_dialog.findChildren(QLabel))
            self.assertIn("你驾驶 B 车", summary)
            self.assertIn("AI 驾驶 A 车", summary)
            if attempt == 1:
                session.result_dialog.retry_button.click()
        with closing(sqlite3.connect(self.history)) as db:
            self.assertEqual(db.execute(
                "SELECT seat, driver_kind, COUNT(*) FROM local_match_vehicles GROUP BY 1, 2 ORDER BY 1",
            ).fetchall(), [("A", "ai", 2), ("B", "human", 2)])
        with self.history.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
            drivers = [(row["A 车驾驶方式"], row["B 车驾驶方式"]) for row in csv.DictReader(stream)]
            self.assertEqual(drivers, [("AI", "玩家")] * 2)
        session.result_dialog.lobby_button.click()
        self.assertEqual(select.currentData(), "B")
        lobby.local_button.click()
        self.assertEqual(lobby.role_input.currentData(), "A")

    def test_unsupported_b_build_shows_error_without_launching_a_or_saving_a_match(self):
        session = self._session(None)
        lobby = session.launcher
        lobby.ue_role_input.setCurrentIndex(lobby.ue_role_input.findData("B"))
        with patch("rover.desktop.tianmen_ue_process.run_ue_delivery",
                   side_effect=RuntimeError("此试驾包仅支持 A 车。")) as run:
            lobby.ue_button.click()
            self._wait(lobby.ue_button.isVisible)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs["player"], "B")
        self.assertIn("仅支持 A 车", lobby.ue_error.text())
        self.assertFalse(self.history.exists())
        self.assertIsNone(session.result_dialog)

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
        for key in ("P", "E", "Shift", "Esc", "上段补给站 → 山顶工点", "满载", "卸货", "AI 驾驶 B 车"):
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

    def test_two_round_check_uses_the_selected_seats_in_order_and_detects_the_wrong_ue_seat(self):
        from examples import check_tianmen_ue_delivery as check

        output = self.history.parent
        game = output / "trial.exe"
        calls = []

        def replay(stop, *, player="A", **kwargs):
            calls.append((player, kwargs["check"]))
            log = output / f"trip-{len(calls)}.log"
            seat = "A" if swapped else player
            log.write_text(
                f"TIANMEN_DELIVERY_SEAT player={seat}\nCreating D3D12 RHI\nr.Shadow.Virtual.Enable:1\n"
                "TIANMEN_DELIVERY phase=passing elapsed=0.01\ndone=1 success=1\n", encoding="utf-8",
            )
            subprocess.Popen([str(game), f"-ABSLOG={log}"])
            return replace(_RESULT, elapsed_s=.01)

        def fake_child(args):
            child = Mock(pid=len(calls), args=args)
            child.poll.return_value = 0
            return child

        with patch.object(check, "run_ue_delivery", replay), patch.object(check, "Popen", fake_child):
            swapped = False
            for players, realtime in (("AB", False), ("BA", True), ("BB", False)):
                with self.subTest(players=players):
                    calls.clear()
                    rounds = check.run_check(self.app, game, output, players=players, realtime=realtime)
                    self.assertEqual(calls, [(p, "realtime" if realtime else "route") for p in players])
                    self.assertEqual([r["player"] for r in rounds], list(players))
                    self.assertEqual([r["service"] for r in rounds],
                                     ["unload" if p == "A" else "load" for p in players])
            swapped = True
            with self.assertRaisesRegex(RuntimeError, "seat"):
                check.run_check(self.app, game, output, players="AB")
            with self.assertRaises(ValueError):
                check.run_check(self.app, game, output, players="BC")

    def test_check_history_rejects_role_or_service_mismatch_even_with_the_right_match_ids(self):
        from examples import check_tianmen_ue_delivery as check
        from rover.desktop.tianmen_local_history import LocalDeliveryHistory

        history = LocalDeliveryHistory(self.history)
        history.record_with_retry("one", DeliveryChoice("short", "normal", "A", "B"), _RESULT)
        with self.assertRaisesRegex(RuntimeError, "driver"):
            check._check_history(self.history, 1, players="AA")
        csv_path = self.history.with_suffix(".csv")
        original = csv_path.read_text(encoding="utf-8-sig")
        csv_path.write_text(original.replace("玩家", "AI"), encoding="utf-8-sig")
        with self.assertRaisesRegex(RuntimeError, "CSV"):
            check._check_history(self.history, 1, players="BA")
        csv_path.write_text(original, encoding="utf-8-sig")
        with closing(sqlite3.connect(self.history)) as db, db:
            db.execute("UPDATE local_match_vehicles SET cargo_serviced = 0 WHERE seat = 'B'")
        with self.assertRaisesRegex(RuntimeError, "service"):
            check._check_history(self.history, 1, players="BA")
