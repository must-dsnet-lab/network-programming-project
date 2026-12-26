"""Opt-in accelerated drives through the same offline bridge as the Android app."""
from copy import copy
from json import loads
from pathlib import Path
from runpy import run_path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

_ANDROID = Path(__file__).resolve().parents[1] / "examples/android_tianmen_preflight/app/src/main/python"


class LocalRoutes(unittest.TestCase):
    def replay(self, route, difficulty, seats):
        with patch.object(sys, "path", [str(_ANDROID), *sys.path]):
            local = run_path(str(_ANDROID / "local_delivery.py"))["LocalDelivery"]
        now = 0
        with TemporaryDirectory() as root:
            game = local(root, clock_ns=lambda: now)
            self.assertTrue(loads(game.start(route, difficulty, seats[0], len(seats) == 2))["ok"])
            sim = game._simulation
            for _ in range(42000):
                for seat in seats:
                    vehicle = sim.vehicle(seat)
                    if vehicle.finished or sim.delivery_result:
                        continue
                    # Read the reference driver's suggestion from a copy. Only the public
                    # bridge may change the real truck, its cargo, or its parking brake.
                    pilot = copy(sim)
                    pilot._vehicles = sim._vehicles.copy()
                    controls = pilot.delivery_controls(seat)
                    after = pilot.vehicle(seat)
                    if vehicle.parking_brake != after.parking_brake:
                        self.assertTrue(loads(game.action(seat, "park"))["ok"])
                    if after.cargo_serviced:
                        self.assertTrue(loads(game.action(seat, "cargo"))["ok"])
                    else:
                        reply = game.input(seat, controls.throttle, controls.brake, controls.steering, False, 40)
                        self.assertTrue(loads(reply)["ok"])
                now += 64_000_000
                result = loads(game.state())["view"]["state"]["result"]
                if result is None:
                    continue
                self.assertTrue(result["succeeded"], result)
                for _ in range(3):
                    game.state()
                self.assertEqual(len(loads(game.history())["records"]), 1)
                self.assertEqual(len(loads(local(root).history())["records"]), 1)
                print(route, difficulty, seats, round(result["elapsed_s"], 1), "seconds, saved once", flush=True)
                return
            self.fail(f"Unfinished {route} {difficulty} {seats}")

    def test_routes(self):
        for scenario in (("short", "normal", "A"), ("short", "normal", "B"), ("short", "normal", "AB"),
                         ("medium", "easy", "B"), ("long", "hard", "AB")):
            with self.subTest(scenario=scenario):
                self.replay(*scenario)


if __name__ == "__main__":
    unittest.main(verbosity=2)
