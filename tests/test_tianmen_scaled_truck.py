import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from math import atan, atan2, cos, hypot, sin
from unittest.mock import patch

from examples.demo_mountain_prototype import main
from rover.core.mountain_simulation import LARGE_TRUCK, MountainDriveInput
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.core.tianmen_scene import tianmen_scene


class TestTianmenScaledTruck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = tianmen_scene(coach=True)
        cls.scaled = tianmen_scene(scaled_truck=True)
        cls.scale = 5.275 / 3.935  # Frozen survey transform used for the full UE road.

    def test_scaled_truck_starts_from_the_tianmen_preview_entry(self):
        arguments = ["demo_mountain_prototype", "--tianmen", "--scaled-truck", "--check"]
        output = StringIO()
        errors = StringIO()
        with patch("sys.argv", arguments), redirect_stdout(output), redirect_stderr(errors):
            try:
                result = main()
            except SystemExit as error:
                result = error.code
        self.assertEqual(result, 0, errors.getvalue() + output.getvalue())
        self.assertIn("Scaled truck:", output.getvalue())
        self.assertIn("Water crossings: 3", output.getvalue())

    def test_twin_body_and_bogie_do_not_replace_the_generic_prototype(self):
        self.assertEqual((LARGE_TRUCK.length_m, LARGE_TRUCK.width_m), (9.243, 2.60))
        sim = self.scaled.driving_simulation()
        self.assertAlmostEqual(sim.truck.dimensions.length_m, 8.557013511657715)
        self.assertAlmostEqual(sim.truck.dimensions.width_m, 2.53940486907959)
        self.assertAlmostEqual(sim.wheelbase_m, 4.83115)
        self.assertAlmostEqual(sim.rear_axle_to_center_m, 2.0115208488464356)
        self.assertAlmostEqual(sim.turn_radius_m, 7.4)
        for route in DELIVERY_ROUTES:
            _, delivery = build_delivery(route.key)
            for seat in ("A", "B"):
                self.assertEqual(delivery.vehicle(seat).truck.dimensions, sim.truck.dimensions)

    def test_alignment_and_terrain_use_the_original_survey_scale(self):
        reference, scaled, scale = self.reference, self.scaled, self.scale
        self.assertAlmostEqual(scaled.road.length_m, 5980.408720280737)
        self.assertAlmostEqual(scaled.road.length_m, reference.road.length_m * scale)
        for station in (0.0, 1552.0, 3275.0, reference.road.length_m):
            point, fitted = reference.road.at(station), scaled.road.at(station * scale)
            for old, new in zip((point.x_m, point.y_m, point.z_m), (fitted.x_m, fitted.y_m, fitted.z_m)):
                self.assertAlmostEqual(new, old * scale)
            self.assertAlmostEqual(fitted.heading_rad, point.heading_rad)
            self.assertAlmostEqual(fitted.width_m, point.width_m * (2.60 / 2.05))

        self.assertEqual(len(scaled.stream_crossings_m), 3)
        for before, after in zip(reference.stream_crossings_m, scaled.stream_crossings_m):
            self.assertAlmostEqual(after, before * scale)
        for before, after in zip(reference.watercourse[0], scaled.watercourse[0]):
            self.assertAlmostEqual(after, before * scale)
        self.assertAlmostEqual(scaled.terrain.spacing_m, reference.terrain.spacing_m * scale)
        self.assertAlmostEqual(scaled.terrain.heights_m[0][0], reference.terrain.heights_m[0][0] * scale)

    def test_loaded_truck_drives_both_scaled_hairpins_at_practice_speed(self):
        speed_mps = 11 / 3.6
        road = self.scaled.road
        for start, end in ((1532, 1600), (3248, 3300)):
            with self.subTest(start_m=start * self.scale):
                destination = end * self.scale
                sim = self.scaled.driving_simulation(
                    start_station_m=start * self.scale, recoverable_road_contacts=False,
                )
                sim.truck = replace(sim.truck, speed_mps=speed_mps)
                maximum_angle = atan(sim.wheelbase_m / sim.turn_radius_m)
                minimum_speed = speed_mps
                for _ in range(500):
                    truck = sim.truck
                    if truck.s_m >= destination or sim.collision:
                        break
                    axle_x = truck.x_m - sim.rear_axle_to_center_m * cos(truck.heading_rad)
                    axle_y = truck.y_m - sim.rear_axle_to_center_m * sin(truck.heading_rad)
                    axle = road.project(axle_x, axle_y, near_station_m=truck.s_m).point
                    target = road.at(axle.s_m + 6.0 * self.scale)
                    dx, dy = target.x_m - axle_x, target.y_m - axle_y
                    curvature = 2 * sin(atan2(dy, dx) - truck.heading_rad) / hypot(dx, dy)
                    steering = atan(curvature * sim.wheelbase_m) / maximum_angle
                    controls = MountainDriveInput(
                        1, 0, max(-1, min(1, steering)), forward_speed_limit_mps=speed_mps,
                    )
                    sim.step(controls, 0.10)
                    minimum_speed = min(minimum_speed, sim.truck.speed_mps)
                self.assertIsNone(sim.collision, f"s={sim.truck.s_m:.1f} m")
                self.assertGreaterEqual(sim.truck.s_m, destination)
                self.assertGreaterEqual(minimum_speed * 3.6, 10.5)
