"""Offline Android seats use the production desktop route, physics and settlement."""
from dataclasses import replace
from csv import DictReader
from io import StringIO
from json import loads
from pathlib import Path
from runpy import run_path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rover.core.mountain_simulation import _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot


_ANDROID = Path(__file__).resolve().parents[1] / "examples/android_tianmen_preflight/app/src/main/python"


class AndroidLocalDeliveryTest(TestCase):
    def setUp(self):
        self.data = self.enterContext(TemporaryDirectory())
        self.now = 0
        script = _ANDROID / "local_delivery.py"
        with patch.object(sys, "path", [str(_ANDROID), *sys.path]):
            self.session = run_path(str(script))["LocalDelivery"]
        self.game = self.session(self.data, clock_ns=lambda: self.now)

    def start(self, seat="A", dual=True, route="short", difficulty="normal"):
        self.assertTrue(loads(self.game.start(route, difficulty, seat, dual))["ok"])

    def advance(self, ms=0):
        self.now += ms * 1_000_000
        return loads(self.game.state())["view"]["state"]

    def place_at_destination(self, seat):
        sim = self.game._simulation
        current = sim.vehicle(seat)
        target = sim.delivery.end_m if seat == "A" else sim.delivery.start_m
        truck = _at_road_point(sim.road.at(target), 0, current.truck.dimensions, reverse=seat == "B")
        sim._vehicles[seat] = replace(current, truck=truck, parking_brake=True)

    def test_solo_seat_uses_opposite_ai_and_desktop_route_data(self):
        for route, difficulty, seat, other, station in [
            ("short", "normal", "A", "B", 5175),
            ("medium", "easy", "B", "A", 4075),
            ("long", "hard", "A", "B", 50),
        ]:
            with self.subTest(route=route):
                self.start(seat, False, route, difficulty)
                state = loads(self.game.state())
                self.assertFalse(state["dual"])
                self.assertEqual(state["seat"], seat)
                self.assertTrue(state["view"]["controls"][other]["ai"])
                self.assertFalse(loads(self.game.input(other, 1, 0, 0, False))["ok"])
                self.assertFalse(loads(self.game.action(other, "park"))["ok"])
                road = loads(self.game.map_data())
                self.assertEqual((road["start_m"], road["end_m"]), (station, 5950))
                self.assertGreater(len(road["points"]), 20)
                _, sim = build_delivery(route, difficulty, ai_truck=other)
                frame = self.advance(80)
                apply_delivery_snapshot(sim, frame)
                self.assertEqual(sim.difficulty.value, difficulty)
                self.assertFalse(sim.vehicle(other).parking_brake)
                self.assertTrue(sim.vehicle(seat).parking_brake)
                self.game.leave()

    def test_dual_inputs_drive_two_seats_on_one_fixed_step_clock(self):
        self.start("B")
        for seat in ("A", "B"):
            self.assertTrue(loads(self.game.action(seat, "park"))["ok"])
        self.assertTrue(loads(self.game.input("A", 1, 0, .4, False, 100, "1"))["ok"])
        self.assertTrue(loads(self.game.input("B", 0, 1, 0, False))["ok"])
        self.assertEqual(self.advance(15)["elapsed_s"], 0)
        self.assertEqual(self.advance(1)["elapsed_s"], .016)
        for _ in range(14):
            frame = self.advance(64)
        self.assertAlmostEqual(frame["elapsed_s"], .912)
        self.assertEqual(self.advance(), frame)
        a, b = (frame["vehicles"][seat]["truck"] for seat in "AB")
        self.assertGreater(a["s_m"], 5175)
        self.assertLessEqual(a["speed_mps"], 2.0)
        self.assertEqual(b["speed_mps"], 0)
        self.assertFalse(loads(self.game.action("A", "park"))["ok"])
        self.game.input("B", 1, 0, 0, False, 100, "D")
        for _ in range(14):
            frame = self.advance(64)
        self.assertLess(frame["vehicles"]["B"]["truck"]["s_m"], 5950)

    def test_pause_drops_elapsed_time_and_pending_controls_for_both_seats(self):
        self.start()
        for seat in "AB":
            self.game.action(seat, "park")
            self.game.input(seat, 1, 0, .7, False, 100, "D")
        self.game.pause(True)
        self.assertTrue(loads(self.game.state())["paused"])
        self.assertFalse(loads(self.game.action("A", "park"))["ok"])
        self.assertFalse(loads(self.game.input("B", 1, 0, 0, False))["ok"])
        self.assertEqual(self.advance(5000)["elapsed_s"], 0)
        self.game.pause(False)
        frame = self.advance(16)
        self.assertEqual(frame["elapsed_s"], .016)
        for seat in "AB":
            self.assertEqual(frame["vehicles"][seat]["truck"]["speed_mps"], 0)
        self.assertAlmostEqual(self.advance(2000)["elapsed_s"], .096)

    def test_abandonment_and_restart_never_record_an_unfinished_run(self):
        self.start("B", False, "medium", "hard")
        self.assertFalse(loads(self.game.start("short", "easy", "A", True))["ok"])
        self.advance(80)
        self.assertTrue(loads(self.game.restart())["ok"])
        state = loads(self.game.state())
        self.assertEqual(state["seat"], "B")
        frame = state["view"]["state"]
        self.assertEqual((frame["route"], frame["difficulty"], frame["elapsed_s"]), ("medium", "hard", 0))
        self.game.leave()
        self.assertEqual(loads(self.game.state())["status"], "closed")
        self.assertFalse(loads(self.game.input("B", 1, 0, 0, False))["ok"])
        self.assertFalse(loads(self.game.restart())["ok"])
        self.assertEqual(loads(self.game.history())["records"], [])

    def test_second_cargo_settles_once_and_history_survives_relaunch(self):
        self.start()
        self.assertFalse(loads(self.game.action("A", "cargo"))["ok"])
        self.advance(80)
        for seat in "AB":
            self.place_at_destination(seat)
            self.assertTrue(loads(self.game.action(seat, "cargo"))["ok"])
            if seat == "A":
                self.assertIsNone(self.advance()["result"])
                self.assertEqual(loads(self.game.history())["records"], [])
        result = self.advance()["result"]
        self.assertTrue(result["succeeded"])
        self.assertEqual(self.advance(100)["result"], result)
        self.assertTrue(loads(self.game.state())["history_saved"])
        self.assertFalse(loads(self.game.action("B", "cargo"))["ok"])
        self.assertTrue(loads(self.game.restart())["ok"])
        for seat in "AB":
            self.place_at_destination(seat)
            self.game.action(seat, "cargo")
        self.game.leave()
        records = loads(self.session(self.data).history())["records"]
        self.assertEqual(len(records), 2)
        self.assertNotEqual(records[0]["match_id"], records[1]["match_id"])
        self.assertEqual(records[1]["elapsed_s"], .08)
        self.assertEqual((records[1]["a_driver"], records[1]["b_driver"]), ("human", "human"))
        self.assertTrue(records[1]["a_cargo"] and records[1]["b_cargo"])

    def test_invalid_selection_and_bad_controls_leave_no_phantom_match(self):
        for params in [("oops", "easy", "A", True), ("short", "nightmare", "B", True),
                       ("long", "normal", "C", True), ("short", "hard", "A", "false")]:
            self.assertFalse(loads(self.game.start(*params))["ok"])
        self.start()
        for value in [("C", 0, 0, 0, False), ("A", 1, 0, 2, False), ("B", 1, 0, 0, False, 50),
                      ("A", 1, 0, 0, False, 80, "7"), ("B", float("inf"), 0, 0, False)]:
            self.assertFalse(loads(self.game.input(*value))["ok"])
        self.assertFalse(loads(self.game.action("A", "teleport"))["ok"])
        self.assertEqual(loads(self.game.history())["records"], [])

    def test_android_csv_roundtrips_as_the_desktop_utf8_export(self):
        from rover.desktop.tianmen_local_history import LocalDeliveryHistory
        self.assertFalse(loads(self.game.csv_export())["ok"])
        self.start("B", False, "medium", "hard")
        for seat in "AB":
            self.place_at_destination(seat)
        self.game.action("B", "cargo")
        state = loads(self.game.state())
        self.assertTrue(state["destinations"]["B"]["ready"])
        self.assertEqual(state["destinations"]["B"]["remaining_m"], 0)
        self.assertTrue(self.advance(32)["result"]["succeeded"])
        report = loads(self.game.csv_export())
        self.assertTrue(report["ok"])
        self.assertTrue(report["csv"].startswith("\ufeff"))
        row, = DictReader(StringIO(report["csv"].lstrip("\ufeff")))
        self.assertEqual((row["A 车驾驶方式"], row["B 车驾驶方式"]), ("AI", "玩家"))
        self.assertEqual((row["路线"], row["难度"], row["结果"]), ("中途", "困难", "完成"))
        desktop = LocalDeliveryHistory(Path(self.data) / "local-history.sqlite3")
        self.assertEqual(report["csv"].encode(), desktop.export_csv().read_bytes())
        self.assertNotIn(self.data, report["csv"])

    def test_blocked_storage_reports_failure_and_retries_the_same_final_frame(self):
        self.start()
        blocker = Path(self.data) / "local-history.sqlite3"
        blocker.mkdir()
        for seat in "AB":
            self.place_at_destination(seat)
            self.game.action(seat, "cargo")
        failed = loads(self.game.state())
        self.assertFalse(failed["history_saved"])
        self.assertTrue(failed["view"]["state"]["result"]["succeeded"])
        self.assertFalse(loads(self.game.csv_export())["ok"])
        blocker.rmdir()
        self.now += 1_000_000_000
        self.assertTrue(loads(self.game.state())["history_saved"])
        self.assertEqual(len(loads(self.game.history())["records"]), 1)
