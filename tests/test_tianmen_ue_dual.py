from dataclasses import replace
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from rover.core import tianmen_ue_session as ue
from rover.core.tianmen_delivery import build_delivery
from rover.desktop import tianmen_ue_dual as dual


def _drive(action="", *, steer=0.0, focused=True):
    return dict(limit=14, throttle=1, steer=steer, brake=False, focused=focused, action=action)


class SharedDrivingTests(unittest.TestCase):
    def test_two_drivers_have_independent_ramps_and_reset_does_not_steal_other_controls(self):
        _, sim = build_delivery("short", ai_truck=None)
        sim.toggle_parking_brake("A")
        sim.toggle_parking_brake("B")
        a, b = ue.UEPedals(), ue.UEPedals()
        for _ in range(5):
            a.controls(sim.vehicle("A"), .02, throttle=1, steer=.2, brake=False, limit=36)
            b.controls(sim.vehicle("B"), .02, throttle=-1, steer=-.3, brake=False, limit=36)
        a.reset()
        left = a.controls(sim.vehicle("A"), .02, throttle=1, steer=.2, brake=False, limit=36)
        right = b.controls(sim.vehicle("B"), .02, throttle=-1, steer=-.3, brake=False, limit=36)
        self.assertAlmostEqual(left.throttle, .028)
        self.assertAlmostEqual(right.throttle, .168)
        self.assertEqual((left.steering, right.steering), (-.2, .3))
        self.assertEqual((left.reverse, right.reverse), (False, True))

    def test_remote_view_uses_received_simulation_and_per_seat_ue_steering(self):
        _, sim = build_delivery("medium", difficulty="hard", ai_truck=None)
        sim.toggle_parking_brake("B")
        frame = ue.ue_snapshot(sim, {"A": .25, "B": -.75})
        self.assertEqual((frame["route"], frame["difficulty"]), ("medium", "hard"))
        self.assertEqual((frame["a"]["s_m"], frame["b"]["s_m"]), (4075, 5950))
        self.assertEqual((frame["a"]["steer"], frame["b"]["steer"]), (.25, -.75))
        self.assertEqual((frame["a"]["parked"], frame["b"]["parked"]), (True, False))
        self.assertEqual(frame["elapsed_s"], 0)

    def test_a_remote_truck_reversing_right_must_still_show_its_wheels_pointing_right(self):
        _, sim = build_delivery("short", ai_truck=None)
        start = replace(sim.vehicle("B").truck, speed_mps=1.5)
        forward = replace(start, heading_rad=start.heading_rad - .005)
        reverse = replace(start, heading_rad=start.heading_rad + .005, reversing=True)
        right = ue.estimate_steer(start, forward, .1)
        self.assertGreater(right, 0)
        self.assertAlmostEqual(ue.estimate_steer(replace(start, reversing=True), reverse, .1), right)


class DualDriveTests(unittest.TestCase):
    def test_menu_stops_both_clocks_and_suppresses_stale_controls(self):
        drive = dual._DualDrive("short", "normal")
        drive.manual(0, {"A": _drive("park"), "B": _drive("park")})
        drive.manual(.1, {"A": _drive()})
        frozen = drive.frame()
        drive.manual(.15, {"A": _drive() | {"menu": True}})
        drive.manual(2, {"B": _drive("park")})
        self.assertEqual(drive.frame(), frozen)
        drive.manual(2.2, {"A": _drive()})
        self.assertEqual(drive.frame(), frozen)
        drive.manual(2.3, {"A": _drive()})
        self.assertGreater(drive.frame()["elapsed_s"], frozen["elapsed_s"])
        drive.manual(2.4, {"B": _drive("restart") | {"menu": True}})
        self.assertEqual(drive.frame()["elapsed_s"], 0)
        self.assertTrue(drive.frame()["a"]["parked"] and drive.frame()["b"]["parked"])

    def test_both_seats_share_one_clock_and_focus_changes_park_only_one(self):
        drive = dual._DualDrive("short", "normal")
        self.assertIsNone(drive.sim.ai_truck)
        drive.manual(1.0, {"A": _drive("park"), "B": _drive("park")})
        for tick in range(1, 61):
            now = 1.0 + tick / 60
            drive.manual(now, {"A": _drive(steer=.1)})
            drive.manual(now, {"B": _drive(steer=-.2)})
        frame = drive.frame()
        self.assertAlmostEqual(frame["elapsed_s"], 1.0, delta=.017)
        self.assertEqual((frame["a"]["steer"], frame["b"]["steer"]), (.1, -.2))
        self.assertGreater(frame["a"]["s_m"], 5175)
        self.assertLess(frame["b"]["s_m"], 5950)
        drive.manual(2.1, {"A": _drive("park", focused=False), "B": _drive()})
        stopped = drive.frame()
        self.assertTrue(stopped["a"]["parked"])
        self.assertEqual((stopped["a"]["steer"], stopped["a"]["speed_mps"]), (0, 0))
        self.assertFalse(stopped["b"]["parked"])
        self.assertLess(stopped["b"]["s_m"], frame["b"]["s_m"])
        drive.manual(2.2, {"A": _drive(), "B": _drive(focused=False)})
        self.assertTrue(drive.frame()["a"]["parked"])  # Must explicitly release P on return.
        drive.manual(2.3, {"A": _drive("park")})
        drive.manual(2.4, {})
        drive.manual(2.5, {})  # Let the rising pedal overcome the uphill grade.
        self.assertGreater(drive.frame()["a"]["speed_mps"], 0)
        self.assertTrue(drive.frame()["b"]["parked"])

    def test_stale_and_background_seats_pause_even_if_their_last_inputs_were_full_throttle(self):
        drive = dual._DualDrive("medium", "hard")
        drive.manual(0, {"A": _drive("park"), "B": _drive(focused=False)})
        drive.manual(.1, {})
        drive.manual(.2, {})
        drive.manual(.3, {})
        self.assertGreater(drive.frame()["a"]["speed_mps"], 0)
        drive.manual(.4, {}, stale={"A"})
        paused = drive.frame()
        self.assertTrue(paused["a"]["parked"])
        drive.manual(10, {})
        self.assertEqual(drive.frame(), paused)
        drive.manual(11, {"B": _drive("park")})
        self.assertEqual(drive.frame()["elapsed_s"], paused["elapsed_s"])


class _Seat:
    """A speaks more often. B connects late, then reads at half the rate."""

    def __init__(self, player):
        self.player = player
        self.started = self.acknowledged = self.closed = False
        self.exit_code = self.quit_at = None
        self.confirm = True
        self.ticks = 0
        self.frames = []
        self.log = Path(f"{player}.log")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    @property
    def stale(self):
        return not self.started

    def poll(self):
        self.ticks += 1
        if self.exit_code is not None:
            return None
        if self.ticks > 5000:
            raise AssertionError("dual run stalled")
        if self.ticks == self.quit_at or self.frames and self.frames[-1][0]["done"]:
            self.exit_code = 0
            self.acknowledged = self.confirm and self.quit_at is None
            return None
        if self.player == "B" and (self.ticks < 4 or self.ticks % 2):
            return None
        self.started = True
        return _drive("park" if self.ticks == 1 else "")

    def reply(self, state, *, status=""):
        self.frames.append((state, status))


class DualRunnerTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = _Seat("A"), _Seat("B")
        self.launch = self.enterContext(patch.object(
            dual, "UEPeer", side_effect=lambda seat, **options: self.a if seat == "A" else self.b,
        ))
        self.stop = Event()

    def test_short_replay_is_lockstep_and_yields_one_confirmed_result(self):
        result = dual.run_ue_dual(self.stop, check="route")
        self.assertTrue(result.succeeded)
        self.assertTrue(self.a.closed and self.b.closed)
        self.assertEqual([status for _, status in self.a.frames[:3]], ["waiting"] * 3)
        self.assertEqual(self.a.frames[3:], self.b.frames)
        self.assertAlmostEqual(self.b.frames[0][0]["elapsed_s"], .2)
        self.assertTrue(self.a.frames[-1][0]["done"])
        self.assertEqual(sum(frame["done"] for frame, _ in self.b.frames), 1)

    def test_manual_wait_drops_early_unpark_and_one_window_exit_closes_both(self):
        self.b.quit_at = 8
        self.assertIsNone(dual.run_ue_dual(self.stop, route="medium", difficulty="hard"))
        self.assertTrue(self.a.closed and self.b.closed)
        self.assertTrue(all(frame["elapsed_s"] == 0 for frame, _ in self.a.frames[:3]))
        self.assertTrue(self.b.frames[-1][0]["a"]["parked"])
        for call in self.launch.call_args_list:
            self.assertTrue(call.kwargs["dual"])
            self.assertEqual((call.kwargs["route"], call.kwargs["difficulty"]), ("medium", "hard"))
        self.assertEqual([call.args[0] for call in self.launch.call_args_list], ["B", "A"])

    def test_selected_window_launches_last_without_exchanging_seats(self):
        self.b.quit_at = 8
        with self.assertRaises(ValueError):
            dual.run_ue_dual(self.stop, focus_truck="AB")
        self.assertIsNone(dual.run_ue_dual(self.stop, focus_truck="B"))
        self.assertEqual([call.args[0] for call in self.launch.call_args_list], ["A", "B"])
        self.assertEqual([status for _, status in self.a.frames[:3]], ["waiting"] * 3)

    def test_confirmation_required_from_both_renderers_even_if_both_exit_normally(self):
        self.b.confirm = False
        with self.assertRaisesRegex(RuntimeError, "确认"):
            dual.run_ue_dual(self.stop, check="render")
        self.assertTrue(self.a.closed and self.b.closed)
        self.assertTrue(all(call.kwargs["check"] == "render" for call in self.launch.call_args_list))

    def test_cancellation_before_launch_and_failure_during_second_launch(self):
        self.stop.set()
        self.assertIsNone(dual.run_ue_dual(self.stop))
        self.launch.assert_not_called()
        self.stop.clear()
        self.launch.side_effect = [self.a, OSError("B missing")]
        with self.assertRaisesRegex(OSError, "B missing"):
            dual.run_ue_dual(self.stop)
        self.assertTrue(self.a.closed)
