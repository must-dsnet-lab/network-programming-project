import math
import unittest
from dataclasses import replace

from examples.demo_mountain_prototype import run_reference_drive
from rover.core.driving import DriveInput
from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import MountainSimulation, _footprint


class TestMountainSimulation(unittest.TestCase):
    def move(self, simulation, seconds, controls):
        for _ in range(round(seconds / 0.02)):
            simulation.step(controls, 0.02)

    def place(self, simulation, truck, s_m, lateral_m, heading_offset=0.0):
        point = simulation.road.at(s_m)
        x_m, y_m = point.offset_xy(lateral_m)
        return replace(
            truck,
            x_m=x_m,
            y_m=y_m,
            z_m=point.z_m,
            heading_rad=point.heading_rad + heading_offset,
            s_m=s_m,
            lateral_m=lateral_m,
        )

    def test_stationary_without_pedal_input(self):
        simulation = MountainSimulation(small_truck=True)
        before = simulation.truck
        oncoming = simulation.oncoming
        self.move(simulation, 1.0, DriveInput(0, 0, 0))
        self.assertEqual(simulation.truck, before)
        self.assertEqual(simulation.oncoming, oncoming)

    def test_loaded_truck_is_slower_and_brake_stops_it(self):
        empty = MountainSimulation(loaded=False, small_truck=False)
        loaded = MountainSimulation(loaded=True, small_truck=False)
        for simulation in (empty, loaded):
            self.move(simulation, 1.0, DriveInput(1, 0, 0))
            self.assertGreater(simulation.truck.s_m, 7.0)
            self.assertIsNone(simulation.collision)
        self.assertLess(loaded.truck.speed_mps, empty.truck.speed_mps)
        self.move(loaded, 2.0, DriveInput(1, 1, 0))
        self.assertEqual(loaded.truck.speed_mps, 0.0)

    def test_rock_and_guardrail_collisions_latch_until_reset(self):
        for sign, expected in ((1, "rock_wall"), (-1, "guardrail")):
            with self.subTest(expected=expected):
                simulation = MountainSimulation(small_truck=False)
                simulation.truck = self.place(simulation, simulation.truck, 10, sign * 0.55, sign * 0.09)
                self.move(simulation, 3.0, DriveInput(1, 0, sign))
                self.assertEqual(simulation.collision, expected)
                stopped = simulation.truck
                self.move(simulation, 1.0, DriveInput(1, 0, -sign))
                self.assertEqual(simulation.truck, stopped)
                simulation.reset()
                self.assertIsNone(simulation.collision)

    def test_oncoming_collision_checks_vehicle_footprints(self):
        simulation = MountainSimulation()
        simulation.truck = self.place(simulation, simulation.truck, 7.0, -1.0)
        simulation.oncoming = self.place(simulation, simulation.oncoming, 16.0, -1.0, math.pi)
        self.move(simulation, 2.0, DriveInput(1, 0, 0))
        self.assertEqual(simulation.collision, "oncoming")
        self.assertEqual(simulation.closest_clearance_m, 0.0)
        self.assertEqual(simulation.truck.speed_mps, 0.0)

    def test_scripted_truck_stays_inside_the_road_through_the_widening_tapers(self):
        simulation = MountainSimulation()
        simulation.step(DriveInput(1, 0, 0), 0.02)
        for _ in range(500):
            simulation.step(DriveInput(0, 1, 0), 0.1)
            oncoming = simulation.oncoming
            self.assertIsNone(simulation._road_contact(_footprint(oncoming)), f"s={oncoming.s_m:.2f} m")
        self.assertAlmostEqual(simulation.oncoming.s_m, 3.0)

    def test_rejects_invalid_time_step(self):
        simulation = MountainSimulation()
        for dt_s in (-0.1, math.nan, math.inf):
            with self.subTest(dt_s=dt_s), self.assertRaises(ValueError):
                simulation.step(DriveInput(0, 0, 0), dt_s)

    def test_reference_run_climbs_and_clears_an_oncoming_truck_in_the_bend(self):
        simulation = MountainSimulation()
        peak_z_m = run_reference_drive(simulation)
        self.assertTrue(simulation.finished, simulation.collision)
        self.assertGreater(peak_z_m, 2.0)
        self.assertGreater(peak_z_m, simulation.truck.z_m)
        self.assertGreater(simulation.closest_clearance_m, 0.50)
        self.assertLess(simulation.closest_clearance_m, 1.0)
        self.assertLess(simulation.closest_clearance_station_m, simulation.road.bay_start_m)

    def test_narrow_reference_run_retains_the_original_clearance(self):
        simulation = MountainSimulation(prototype_road(narrow=True))
        run_reference_drive(simulation)
        self.assertTrue(simulation.finished, simulation.collision)
        self.assertAlmostEqual(simulation.closest_clearance_m, 0.127, places=3)
