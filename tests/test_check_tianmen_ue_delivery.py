"""The external UE process alone is replaced; all Qt and history operations are real."""

from contextlib import closing
from itertools import product
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from examples import check_tianmen_ue_delivery as check
from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.desktop.mountain_delivery_launch import DeliveryChoice
from rover.desktop.tianmen_local_history import LocalDeliveryHistory


def _result(route):
    return DeliveryResult(
        {"short": "短途", "medium": "中途", "long": "长途"}[route], True, .01, .005,
        (DeliveryVehicleResult("A", True, 0, 100.0), DeliveryVehicleResult("B", True, 0, 100.0)),
    )


class TestDeliveryMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.output = Path(self.enterContext(TemporaryDirectory()))
        self.game = self.output / "trial.exe"
        self.calls = []
        self.rewrite = lambda text: text
        self.enterContext(patch.object(check, "run_ue_delivery", self._run_trip))
        self.enterContext(patch.object(check, "Popen", side_effect=self._child))

    def _child(self, args):
        child = Mock(pid=len(self.calls), args=args)
        child.poll.return_value = 0
        return child

    def _run_trip(self, stop, *, player="A", route="short", difficulty="normal", **kwargs):
        self.calls.append((route, difficulty, player, kwargs["check"]))
        log = self.output / f"trip-{len(self.calls)}.log"
        end = {"short": 5176, "medium": 4076, "long": 51}[route]
        bay = {"short": 5645, "medium": 4800, "long": 3050}[route]
        text = (
            f"TIANMEN_DELIVERY_SEAT player={player} route={route} difficulty={difficulty}\n"
            "Creating D3D12 RHI\nr.Shadow.Virtual.Enable:1\n"
            f"TIANMEN_DELIVERY phase=passing elapsed=0.00 A={bay - 21} B={bay} loaded=1/0 done=0 success=0\n"
            f"TIANMEN_DELIVERY phase=complete elapsed=0.01 A=5949 B={end} loaded=0/1 done=1 success=1\n"
        )
        log.write_text(self.rewrite(text), encoding="utf-8")
        subprocess.Popen([str(self.game), f"-ABSLOG={log}"])
        return _result(route)

    def test_matrix_reaches_all_18_distinct_trips_in_the_same_lobby(self):
        rounds = check.run_check(self.app, self.game, self.output, matrix=True)
        expected = list(product(("short", "medium", "long"), ("easy", "normal", "hard"), "AB"))
        self.assertEqual(self.calls, [(*trip, "route") for trip in expected])
        self.assertEqual([(row["route"], row["difficulty"], row["player"]) for row in rounds], expected)
        self.assertEqual([row["history_rows"] for row in rounds], list(range(1, 19)))
        self.assertTrue(all(row["lobby_ready"] for row in rounds))

    def test_non_default_pair_and_realtime_reject_wrong_or_missing_evidence(self):
        def run_pair():
            return check.run_check(self.app, self.game, self.output, players="BA", route="long",
                                   difficulty="hard", realtime=True)

        rounds = run_pair()
        self.assertEqual(self.calls, [("long", "hard", "B", "realtime"), ("long", "hard", "A", "realtime")])
        self.assertEqual([row["service"] for row in rounds], ["load", "unload"])
        for token, wrong, message in (
            (" route=long difficulty=hard", "", "route"),
            ("route=long", "route=short", "route"),
            ("difficulty=hard", "difficulty=easy", "difficulty"),
            ("phase=passing", "phase=waiting", "pass"),
            ("B=3050", "B=5645", "bay"),
            ("loaded=1/0", "loaded=0/1", "cargo"),
            ("loaded=0/1", "loaded=1/0", "cargo"),
            ("B=51", "B=5176", "station"),
            ("Creating", "LogRenderer: Warning: [VSM] Non-Nanite Marking Job Queue overflow.\nCreating", "overflow"),
        ):
            with self.subTest(token=token):
                self.rewrite = lambda text: text.replace(token, wrong)
                with self.assertRaisesRegex(RuntimeError, message):
                    run_pair()

    def test_logging_an_overflow_setting_is_not_a_rendering_warning(self):
        self.rewrite = lambda text: "LogConfig: [VSM] overflow messages enabled\n" + text
        rounds = check.run_check(self.app, self.game, self.output, players="AB", realtime=True)
        self.assertEqual(len(rounds), 2)

    def test_csv_and_sqlite_cannot_disagree_on_the_selected_route_or_difficulty(self):
        history = self.output / "history.sqlite3"
        choice = DeliveryChoice("short", "normal", "B", "A")
        LocalDeliveryHistory(history).record_with_retry("one", choice, _result("short"))
        csv = history.with_suffix(".csv")
        original = csv.read_text(encoding="utf-8-sig")
        for key, other in (("短途", "长途"), ("普通", "困难"), (",完成,", ",失败,")):
            with self.subTest(key=key):
                csv.write_text(original.replace(key, other), encoding="utf-8-sig")
                with self.assertRaisesRegex(RuntimeError, "CSV"):
                    check._check_history(history, 1)
        csv.write_text(original, encoding="utf-8-sig")
        with closing(sqlite3.connect(history)) as db, db:
            db.execute("UPDATE local_matches SET route_label='长途'")
        with self.assertRaisesRegex(RuntimeError, "SQLite"):
            check._check_history(history, 1)
