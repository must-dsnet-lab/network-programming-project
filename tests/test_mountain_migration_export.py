import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rover.core.tianmen_delivery import build_delivery


class TestMountainMigrationExport(unittest.TestCase):
    def test_short_delivery_reference_preserves_geometry_and_behaviour(self):
        from examples.export_mountain_migration import main

        with TemporaryDirectory() as folder:
            target = Path(folder) / "baseline"
            self.assertEqual(main([str(target)]), 0)
            scene, delivery, guardrail = (
                json.loads((target / file).read_text(encoding="utf-8"))
                for file in ("scene.json", "delivery.json", "guardrail.json")
            )

        original, sim = build_delivery("short")
        self.assertEqual(scene["schema_version"], 1)
        self.assertEqual(scene["terrain"]["heights_m"][0], list(original.terrain.heights_m[0]))
        self.assertEqual(scene["stream_crossings_m"], list(original.stream_crossings_m))
        self.assertEqual(scene["destination_zones_m"], {
            "A": list(sim.destination_zone("A")), "B": list(sim.destination_zone("B")),
        })
        road = scene["road"]
        self.assertEqual(road[-1]["s_m"], original.road.length_m)
        self.assertTrue(all(a["s_m"] < b["s_m"] for a, b in zip(road, road[1:])))
        bay_m = sim.delivery.bay_center_m
        bay = next(row for row in road if row["s_m"] == bay_m)
        left, right = bay["left_m"], bay["right_m"]
        self.assertEqual(left[:2], list(original.road.at(bay_m).offset_xy(original.road.bounds(bay_m)[1])))
        self.assertEqual(right[:2], list(original.road.at(bay_m).offset_xy(original.road.bounds(bay_m)[0])))

        self.assertEqual(delivery["step_s"], 0.016)
        self.assertEqual(list(dict.fromkeys(frame["passing_phase"] for frame in delivery["frames"])),
                         ["waiting", "ready_to_pass", "passing", "ready_to_merge", "complete"])
        end = delivery["frames"][-1]
        self.assertTrue(end["transport_complete"])
        for truck in end["vehicles"].values():
            self.assertEqual(truck["health"], 100)
            self.assertTrue(truck["parking_brake"] and truck["cargo_serviced"])
        self.assertFalse(end["vehicles"]["A"]["loaded"])
        self.assertTrue(end["vehicles"]["B"]["loaded"])

        initial, departure = guardrail["frames"][:2]
        self.assertTrue(initial["vehicles"]["A"]["parking_brake"])
        self.assertEqual(departure["tick"], 1)
        self.assertFalse(departure["vehicles"]["A"]["parking_brake"])
        hit = next(frame for frame in guardrail["frames"] if frame["vehicles"]["A"]["contact"] == "guardrail")
        self.assertLess(hit["vehicles"]["A"]["health"], 100)
        self.assertNotEqual(hit["vehicles"]["A"]["rebound_mps"], [0, 0])
        self.assertEqual(guardrail["frames"][-1]["vehicles"]["B"]["health"], 100)
