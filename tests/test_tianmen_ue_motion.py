"""Reproduce UE follow-camera movement with a synthetic, constant-speed LAN drive."""

from dataclasses import replace
from math import hypot, radians, remainder
from pathlib import Path
import unittest
from unittest.mock import patch

from rover.core.mountain_impacts import FallState
from rover.core.tianmen_delivery import build_delivery
from rover.core.tianmen_ue_session import TianmenUESession
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection
from rover.desktop.tianmen_ue_dual import _DualDrive
from rover.desktop.tianmen_ue_lan import DeliveryLanUE


def set_fall(sim, seat, *, roll, drop, landed=False):
    vehicle = sim.vehicle(seat)
    start_z = vehicle.fall.start_z_m if vehicle.fall else vehicle.truck.z_m
    truck = replace(vehicle.truck, z_m=start_z - drop, roll_rad=radians(roll), speed_mps=0)
    fall = FallState(start_z, (0, 0), 10.0, landed=landed)
    sim._vehicles[seat] = replace(vehicle, truck=truck, parking_brake=False, impact=replace(vehicle.impact, fall=fall))


class LanMotionTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("rover.desktop.tianmen_ue_lan.monotonic"))
        _, self.sim = build_delivery("short", ai_truck=None)
        self.link = DeliveryLanConnection(DeliveryLanConfig("127.0.0.1", 19477, "A", Path("test.pem"), "test"))
        for seat in ("A", "B"):
            self.sim.toggle_parking_brake(seat)
        self.start = {seat: self.sim.vehicle(seat) for seat in ("A", "B")}
        self.ue = DeliveryLanUE("A", route="short", difficulty="normal")

    def packet(self, at, stamp, *, correction=0, stop=False):
        self.clock.return_value = at
        self.sim.elapsed_s = stamp
        for seat, initial in self.start.items():
            truck = replace(initial.truck, speed_mps=0 if stop and seat == "A" else 5,
                            x_m=initial.truck.x_m + 5 * stamp + (correction if seat == "A" else 0),
                            heading_rad=-radians(174 + 2 * stamp), pitch_rad=radians(stamp))
            self.sim._vehicles[seat] = replace(initial, truck=truck, loaded=stamp >= .15)
        self.ue.update(self.sim, self.link)

    def sample_drive(self, hz, jitter):
        # The host advances every 20 ms while the desktop receives at 10 or 20 Hz.
        # A fresh packet can arrive between two UE polls, even on a perfect connection.
        packet = 0
        speeds = []
        angles = []
        for tick in range(361):
            now = tick / 60
            while (arrival := packet / hz + jitter[packet % len(jitter)]) <= now + 1e-9:
                self.packet(arrival, (packet * 50 // hz) / 50)
                packet += 1
            frame = self.ue._display(now)
            self.assertEqual(frame["elapsed_s"], self.sim.elapsed_s)
            pose = frame["a"]
            gap = self.ue._frame["a"]["x_cm"] - pose["x_cm"]
            self.assertGreaterEqual(gap, -1e-6)
            self.assertLess(gap, 100)  # At most 200 ms behind the latest received pose.
            if tick > 120:
                speeds.append((pose["x_cm"] - last["x_cm"]) * .6)
                angles.append(remainder(pose["yaw_deg"] - last["yaw_deg"], 360) * 60)
                angles.append((pose["pitch_deg"] - last["pitch_deg"]) * 120)
            last = pose
        return min(speeds), max(speeds), min(angles), max(angles)

    def test_host_step_quantization_does_not_pulse_the_chase_camera(self):
        for hz, jitter in ((20, (0,)), (20, (0, .012, -.007, .009, -.012)), (10, (0, .012, -.009))):
            with self.subTest(hz=hz, jitter=jitter):
                self.ue = DeliveryLanUE("A", route="short", difficulty="normal")
                low, high, slow, fast = self.sample_drive(hz, jitter)
                self.assertTrue(4.9 < low <= high < 5.1, (low, high))
                self.assertTrue(1.96 < slow <= fast < 2.04, (slow, fast))

    def test_duplicate_does_not_fast_forward_and_corrections_apply_per_seat(self):
        self.packet(0, 0)
        self.packet(.1, .1)
        self.packet(.12, .1)
        pose = self.ue._display(.15)["a"]
        self.assertAlmostEqual(pose["pitch_deg"], .05)
        self.packet(.16, .16, correction=50)
        frame = self.ue._display(.16)
        self.assertEqual(frame["a"], self.ue._frame["a"])
        self.assertTrue(frame["b"]["loaded"])
        self.assertAlmostEqual(frame["b"]["pitch_deg"], .06)
        self.packet(.21, .21, correction=50)
        self.assertGreaterEqual(self.ue._display(.22)["a"]["pitch_deg"], .16)

    def test_stop_and_session_changes_immediately_drop_buffered_motion(self):
        for n in range(5):
            self.packet(.05 * n, .05 * n)
        self.packet(.25, .25, stop=True)
        self.assertEqual(self.ue._display(.25)["a"], self.ue._frame["a"])
        self.ue.pause()
        self.assertEqual(self.ue._display(.27)["b"], self.ue._frame["b"])
        self.packet(.28, .28)
        self.assertEqual(self.ue._display(.29)["b"], self.ue._frame["b"])
        self.packet(.33, .33)
        self.assertEqual(self.ue._display(.9)["b"], self.ue._frame["b"])

    def test_fall_uses_vertical_velocity_when_wheels_stop_and_clamps_at_contact(self):
        self.packet(0, 0)
        for tick, drop in enumerate((1, 2), 1):
            self.clock.return_value = self.sim.elapsed_s = .1 * tick
            set_fall(self.sim, "B", roll=-10 * tick, drop=drop)
            self.ue.update(self.sim, self.link)
        middle = self.ue._display(.25)["b"]
        self.assertTrue(middle["off_road"])
        self.assertAlmostEqual(middle["roll_deg"], -15)
        self.assertAlmostEqual(middle["z_cm"], self.ue._frame["b"]["z_cm"] + 50)
        self.assertEqual(middle["speed_mps"], 0)
        self.clock.return_value = self.sim.elapsed_s = .3
        set_fall(self.sim, "B", roll=-24, drop=2.3, landed=True)
        self.ue.update(self.sim, self.link)
        self.assertEqual(self.ue._display(.3)["b"], self.ue._frame["b"])
        self.assertTrue(self.ue._frame["b"]["off_road"])


class DualMotionTests(unittest.TestCase):
    def test_single_and_dual_preserve_roll_direction_and_per_seat_off_road_state(self):
        solo = TianmenUESession()
        dual = _DualDrive("short", "normal")
        for sim, snapshot in ((solo.simulation, solo.snapshot), (dual.sim, dual.frame)):
            set_fall(sim, "A", roll=35, drop=1)
            state = snapshot()
            self.assertAlmostEqual(state["a"]["roll_deg"], 35)
            self.assertTrue(state["a"]["off_road"])
            self.assertNotIn("off_road", state["b"])
            self.assertEqual(state["b"]["roll_deg"], 0)
            self.assertEqual(state["falling_truck"], "")

    def test_asynchronous_windows_share_one_clock_and_interpolate_each_seats_frames(self):
        drive = _DualDrive("short", "normal")
        inputs = dict(focused=True, steer=0, limit=6, throttle=1, brake=False)
        events = sorted((i / hz, seat) for seat, hz in (("A", 77), ("B", 43)) for i in range(4 * hz))
        last = {}
        for now, seat in events:
            drive.manual(now, {seat: dict(inputs, action="park" if now == 0 else "")})
            pose = drive.frame()[seat.lower()]
            if now > 2.5:
                at, prev = last[seat]
                distance = hypot(pose["x_cm"] - prev["x_cm"], pose["y_cm"] - prev["y_cm"])
                self.assertAlmostEqual(distance, (now - at) * 100 * 6 / 3.6)
            last[seat] = now, pose
