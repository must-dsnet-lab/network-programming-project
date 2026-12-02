import math
import unittest
from dataclasses import FrozenInstanceError, replace

from rover.core.driving import DriveInput
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_traffic import MountainTrafficSimulation


IDLE = DriveInput(0.0, 0.0, 0.0)
DRIVE = DriveInput(1.0, 0.0, 0.0)


def straight_road(length_m=40):
    points = tuple(
        RoadPoint(float(station), float(station), 0.0, 0.0, 0.0, 4.90)
        for station in range(length_m + 1)
    )
    return MountainRoad(points, bay_start_m=100.0, bay_end_m=118.0)


class TestMountainTraffic(unittest.TestCase):
    def place_on_straight(self, simulation, vehicle_id, station_m, lateral_m, *, speed_mps=0.0, heading_rad=0.0):
        vehicle = simulation.vehicle(vehicle_id)
        truck = replace(
            vehicle.truck, x_m=station_m, y_m=lateral_m, s_m=station_m,
            lateral_m=lateral_m, speed_mps=speed_mps, heading_rad=heading_rad,
        )
        simulation._vehicles[vehicle_id] = replace(vehicle, truck=truck)
        return truck

    def test_independent_controls_move_loaded_a_uphill_and_empty_b_downhill(self):
        simulation = MountainTrafficSimulation()
        a = simulation.vehicle("A")
        b = simulation.vehicle("B")
        self.assertTrue(a.loaded)
        self.assertFalse(b.loaded)
        self.assertEqual(a.truck.dimensions, b.truck.dimensions)
        self.assertEqual((a.truck.speed_mps, b.truck.speed_mps), (0.0, 0.0))
        with self.assertRaises(FrozenInstanceError):
            a.loaded = False

        simulation.step(DRIVE, IDLE, 1.0)
        self.assertGreater(simulation.vehicle("A").truck.s_m, a.truck.s_m)
        self.assertEqual(simulation.vehicle("B"), b)
        a_before = simulation.vehicle("A")
        simulation.step(DRIVE, DRIVE, 1.0)
        self.assertGreater(simulation.vehicle("A").truck.s_m, a_before.truck.s_m)
        self.assertLess(simulation.vehicle("B").truck.s_m, b.truck.s_m)
        self.assertEqual(a.truck.speed_mps, 0.0)

    def test_both_vehicles_share_repeatable_substeps(self):
        grouped = MountainTrafficSimulation()
        individual = MountainTrafficSimulation()
        grouped.step(DRIVE, DRIVE, 0.4)
        for _ in range(20):
            individual.step(DRIVE, DRIVE, 0.02)
        for vehicle_id in ("A", "B"):
            self.assertEqual(grouped.vehicle(vehicle_id), individual.vehicle(vehicle_id))
        self.assertAlmostEqual(grouped.elapsed_s, individual.elapsed_s)

    def test_wall_hit_holds_only_the_truck_that_hit_it_until_reset(self):
        simulation = MountainTrafficSimulation()
        simulation.step(DriveInput(1.0, 0.0, -1.0), IDLE, 5.0)
        a = simulation.vehicle("A")
        b = simulation.vehicle("B")
        self.assertEqual(a.collision, "guardrail")
        self.assertEqual(a.truck.speed_mps, 0.0)
        simulation.step(DRIVE, DRIVE, 1.0)
        self.assertEqual(simulation.vehicle("A"), a)
        self.assertLess(simulation.vehicle("B").truck.s_m, b.truck.s_m)
        self.assertIsNone(simulation.vehicle("B").collision)
        simulation.reset()
        self.assertIsNone(simulation.vehicle("A").collision)
        self.assertIsNone(simulation.closest_clearance_m)
        self.assertEqual(simulation.elapsed_s, 0.0)

    def test_moving_and_stationary_trucks_both_stop_on_contact(self):
        simulation = MountainTrafficSimulation(straight_road())
        before = simulation.vehicle("B")
        simulation.step(DRIVE, IDLE, 10.0)
        self.assertEqual(simulation.closest_clearance_m, 0.0)
        for vehicle_id in ("A", "B"):
            vehicle = simulation.vehicle(vehicle_id)
            self.assertEqual(vehicle.collision, "oncoming")
            self.assertEqual(vehicle.truck.speed_mps, 0.0)
        self.assertEqual(simulation.vehicle("B").truck, before.truck)

    def test_road_contact_fallback_pose_can_stop_the_other_truck_in_same_step(self):
        simulation = MountainTrafficSimulation(straight_road())
        a = self.place_on_straight(simulation, "A", 20.0, 1.13, speed_mps=5.0)
        b = self.place_on_straight(
            simulation, "B", 20.0 - a.dimensions.length_m - 0.05, 1.13, speed_mps=5.0,
        )
        simulation.step(DriveInput(1.0, 0.0, 1.0), DRIVE, 0.02)
        self.assertEqual(simulation.vehicle("A").collision, "rock_wall")
        self.assertEqual(simulation.vehicle("B").collision, "oncoming")
        self.assertEqual(simulation.vehicle("A").truck, replace(a, speed_mps=0.0))
        self.assertEqual(simulation.vehicle("B").truck, replace(b, speed_mps=0.0))

    def test_finish_uses_each_vehicles_destination_and_does_not_freeze_peer(self):
        simulation = MountainTrafficSimulation(straight_road())
        self.place_on_straight(simulation, "A", 34.8, -0.95)
        self.place_on_straight(simulation, "B", 10.0, 0.95, heading_rad=math.pi)
        simulation.step(DRIVE, DRIVE, 1.0)
        a = simulation.vehicle("A")
        self.assertTrue(a.finished)
        self.assertEqual(a.truck.speed_mps, 0.0)
        self.assertFalse(simulation.vehicle("B").finished)
        simulation.step(DRIVE, DRIVE, 3.0)
        self.assertEqual(simulation.vehicle("A"), a)
        self.assertTrue(simulation.vehicle("B").finished)
        self.assertEqual(simulation.vehicle("B").truck.speed_mps, 0.0)

    def test_ai_assignment_ignores_its_external_control_and_stops_for_obstacle(self):
        for vehicle_id, other in (("A", "B"), ("B", "A")):
            with self.subTest(vehicle_id=vehicle_id):
                sim = MountainTrafficSimulation(straight_road(), ai_truck=vehicle_id)
                repeat = MountainTrafficSimulation(straight_road(), ai_truck=vehicle_id)
                original = sim.vehicle(vehicle_id)
                stationary = sim.vehicle(other)
                conflicting = DriveInput(0.0, 1.0, 1.0)
                sim.step(conflicting if vehicle_id == "A" else IDLE,
                         conflicting if vehicle_id == "B" else IDLE, 15.0)
                repeat.step(IDLE, IDLE, 15.0)
                result = sim.vehicle(vehicle_id)
                self.assertEqual(result, repeat.vehicle(vehicle_id))
                self.assertGreater(abs(result.truck.s_m - original.truck.s_m), 5.0)
                self.assertEqual(result.truck.speed_mps, 0.0)
                self.assertEqual(sim.vehicle(other), stationary)
                self.assertIsNone(result.collision)
                self.assertGreater(sim.closest_clearance_m, 1.0)

    def test_invalid_step_rejected_and_zero_step_is_noop(self):
        simulation = MountainTrafficSimulation(ai_truck="A")
        for dt_s in (-0.1, math.nan, math.inf):
            with self.subTest(dt_s=dt_s), self.assertRaises(ValueError):
                simulation.step(IDLE, IDLE, dt_s)
        simulation.step(DRIVE, DRIVE, 0.0)
        self.assertEqual(simulation.elapsed_s, 0.0)
        self.assertIsNone(simulation.closest_clearance_m)
