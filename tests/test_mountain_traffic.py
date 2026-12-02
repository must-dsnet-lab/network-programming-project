import math
import unittest
from dataclasses import FrozenInstanceError, replace

from rover.core.driving import DriveInput
from rover.core.mountain_road import MountainRoad, RoadPoint, prototype_road
from rover.core.mountain_simulation import MountainDriveInput, _at_road_point, _reverse_footprint_within_ends
from rover.core.mountain_traffic import BayPassingPhase, MountainTrafficSimulation, TransportAction


IDLE = DriveInput(0.0, 0.0, 0.0)
DRIVE = DriveInput(1.0, 0.0, 0.0)
BRAKE = DriveInput(0.0, 1.0, 0.0)


def straight_road(length_m=40):
    points = tuple(
        RoadPoint(float(station), float(station), 0.0, 0.0, 0.0, 4.90)
        for station in range(length_m + 1)
    )
    return MountainRoad(points, bay_start_m=100.0, bay_end_m=118.0)


class TestMountainTraffic(unittest.TestCase):
    def place_on_road(
        self, simulation, vehicle_id, station_m, lateral_m, *,
        speed_mps=0.0, heading_offset_rad=0.0, reverse=None,
    ):
        vehicle = simulation.vehicle(vehicle_id)
        truck = _at_road_point(
            simulation.road.at(station_m), lateral_m, vehicle.truck.dimensions,
            reverse=(vehicle_id == "B" if reverse is None else reverse),
        )
        truck = replace(truck, speed_mps=speed_mps, heading_rad=truck.heading_rad + heading_offset_rad)
        simulation._vehicles[vehicle_id] = replace(vehicle, truck=truck)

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

    def test_downhill_ai_passes_parked_a_only_at_the_designated_bay(self):
        simulation = MountainTrafficSimulation(ai_truck="B")
        self.place_on_road(simulation, "A", 85.0, -2.7, heading_offset_rad=math.radians(2.0))
        self.place_on_road(simulation, "B", 97.0, 0.95)
        parked_a = simulation.vehicle("A")
        speed_after_passing = 0.0
        passing_speeds = []
        for _ in range(250):
            simulation.step(IDLE, IDLE, 0.1)
            b = simulation.vehicle("B")
            if 76.0 <= b.truck.s_m <= 94.0:
                passing_speeds.append(b.truck.speed_mps)
            if b.truck.s_m < 75.0:
                speed_after_passing = b.truck.speed_mps
                if speed_after_passing > 1.6:
                    break
        self.assertEqual(simulation.vehicle("A"), parked_a)
        self.assertIsNone(b.collision)
        self.assertLess(b.truck.s_m, 75.0)
        self.assertGreater(speed_after_passing, 1.6)
        self.assertLess(max(passing_speeds), 1.45)
        self.assertGreaterEqual(simulation.closest_clearance_m, 0.50)

    def test_downhill_ai_holds_for_a_blocking_or_moving_at_the_bay(self):
        for station_m, lateral_m, speed_mps, heading_offset_deg in (
            (85.0, -1.8, 0.0, 0.0), (85.0, -2.65, 0.0, 5.0),
            (85.0, -3.0, 0.5, 0.0), (79.0, -2.2, 0.0, 0.0),
        ):
            with self.subTest(station=station_m, lateral=lateral_m, speed=speed_mps, angle=heading_offset_deg):
                simulation = MountainTrafficSimulation(ai_truck="B")
                self.place_on_road(
                    simulation, "A", station_m, lateral_m,
                    speed_mps=speed_mps, heading_offset_rad=math.radians(heading_offset_deg),
                )
                self.place_on_road(simulation, "B", station_m + 11.0, 0.95)
                b = simulation.vehicle("B")
                simulation.step(IDLE, IDLE, 0.2)
                self.assertEqual(simulation.vehicle("B"), b)

    def test_downhill_ai_brakes_if_a_moves_before_its_tail_clears(self):
        simulation = MountainTrafficSimulation(ai_truck="B")
        self.place_on_road(simulation, "A", 85.0, -3.0)
        self.place_on_road(simulation, "B", 82.0, 0.95, speed_mps=1.15)
        simulation.step(DRIVE, IDLE, 0.4)
        self.assertGreater(simulation.vehicle("A").truck.speed_mps, 0.0)
        self.assertEqual(simulation.vehicle("B").truck.speed_mps, 0.0)
        self.assertIsNone(simulation.vehicle("A").collision)
        self.assertIsNone(simulation.vehicle("B").collision)

    def test_bay_practice_reset_preserves_short_approach(self):
        simulation = MountainTrafficSimulation(ai_truck="B", bay_practice=True)
        a, b = simulation.vehicle("A"), simulation.vehicle("B")
        self.assertEqual(a.truck.s_m, simulation.road.bay_start_m - 7)
        self.assertEqual(b.truck.s_m, simulation.road.bay_end_m + 20)
        simulation.step(IDLE, IDLE, 12.0)
        held_b = simulation.vehicle("B")
        self.assertEqual(simulation.vehicle("A"), a)
        self.assertLess(held_b.truck.s_m, b.truck.s_m)
        self.assertGreater(held_b.truck.s_m - b.truck.dimensions.length_m / 2, simulation.road.bay_end_m)
        self.assertEqual(held_b.truck.speed_mps, 0.0)
        simulation.reset()
        self.assertEqual(simulation.vehicle("A"), a)
        self.assertEqual(simulation.vehicle("B"), b)

    def test_passing_phases_follow_the_bay_footprints_and_finish_after_uphill_merge(self):
        simulation = MountainTrafficSimulation(bay_practice=True)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)
        self.place_on_road(simulation, "B", 100.0, 0.95)
        # A has its centre in the bay but the rear still projects outside it.
        self.place_on_road(simulation, "A", 79.0, -2.7)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)

        self.place_on_road(simulation, "A", 85.0, -2.8)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_PASS)

        self.place_on_road(simulation, "B", 98.7, 0.95, speed_mps=1.0)
        simulation.step(BRAKE, DRIVE, 0.2)
        self.assertGreater(simulation.vehicle("B").truck.s_m, simulation.road.bay_end_m)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.PASSING)

        self.place_on_road(simulation, "B", 74.0, 0.95)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.PASSING)
        self.place_on_road(simulation, "B", 71.0, 0.95)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_MERGE)

        # The centre is on the main road while the outer corner is still in the bay.
        self.place_on_road(simulation, "A", 87.0, -1.3, speed_mps=0.5)
        simulation.step(DRIVE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_MERGE)
        self.place_on_road(simulation, "A", 87.0, -0.95)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_MERGE)
        simulation.step(DRIVE, BRAKE, 0.4)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.COMPLETE)
        self.assertGreater(simulation.vehicle("A").truck.s_m, 87.0)

    def test_passing_permission_is_revoked_if_a_moves_before_b_clears(self):
        simulation = MountainTrafficSimulation(bay_practice=True)
        self.place_on_road(simulation, "A", 85.0, -2.8)
        self.place_on_road(simulation, "B", 98.5, 0.95)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.PASSING)
        simulation.step(DRIVE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)
        self.assertIsNone(simulation.vehicle("A").collision)
        self.assertIsNone(simulation.vehicle("B").collision)

    def test_parking_after_unpermitted_pass_does_not_allow_merge_or_complete(self):
        simulation = MountainTrafficSimulation(bay_practice=True)
        self.place_on_road(simulation, "A", 90.5, -2.8)
        self.place_on_road(simulation, "B", 71.0, 0.95)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)

        self.place_on_road(simulation, "A", 88.0, -2.8)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)

        self.place_on_road(simulation, "A", 88.0, -0.95)
        simulation.step(DRIVE, BRAKE, 0.4)
        self.assertGreater(simulation.vehicle("A").truck.s_m, 88.0)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)

    def test_passing_collision_aborts_and_reset_restores_waiting(self):
        self.assertIsNone(MountainTrafficSimulation().passing_phase)
        simulation = MountainTrafficSimulation(bay_practice=True)
        self.place_on_road(simulation, "A", 85.0, -2.8)
        self.place_on_road(simulation, "B", 85.0, -2.8)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.vehicle("A").collision, "oncoming")
        self.assertEqual(simulation.vehicle("B").collision, "oncoming")
        self.assertEqual(simulation.passing_phase, BayPassingPhase.ABORTED)
        simulation.reset()
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)


    def test_transport_starts_at_opposite_ends_and_parking_brakes_hold_each_truck(self):
        simulation = MountainTrafficSimulation(transport_demo=True)
        a, b = simulation.vehicle("A"), simulation.vehicle("B")
        self.assertEqual((a.truck.s_m, b.truck.s_m), (7.0, 127.0))
        self.assertTrue(a.loaded)
        self.assertFalse(b.loaded)
        self.assertTrue(a.parking_brake and b.parking_brake)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)
        simulation.step(DRIVE, DRIVE, 1.0)
        self.assertEqual((simulation.vehicle("A"), simulation.vehicle("B")), (a, b))

        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        simulation.step(DRIVE, DRIVE, 1.0)
        self.assertGreater(simulation.vehicle("A").truck.s_m, a.truck.s_m)
        self.assertEqual(simulation.vehicle("B"), b)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.MOVING)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.MOVING)
        self.assertFalse(simulation.vehicle("A").parking_brake)

    def test_destination_checks_whole_truck_against_station_edges(self):
        simulation = MountainTrafficSimulation(transport_demo=True)
        self.assertEqual(simulation.destination_zone("B"), (0.0, 16.0))
        self.assertEqual(simulation.destination_zone("A"), (118.0, 134.0))
        for vehicle_id, partial_station_m in (("A", 119.0), ("B", 15.0), ("B", 1.0)):
            with self.subTest(vehicle_id=vehicle_id, station_m=partial_station_m):
                self.place_on_road(simulation, vehicle_id, partial_station_m, 0.0)
                self.assertFalse(simulation.in_destination(vehicle_id))
                self.assertEqual(simulation.service_cargo(vehicle_id), TransportAction.OUTSIDE_STATION)

    def test_destination_status_measures_remaining_entry_distance_from_the_rear(self):
        simulation = MountainTrafficSimulation(transport_demo=True)
        for vehicle_id, station_m, lateral_m, remaining_m in (
            ("A", 119.7, -0.95, 2.9215),
            ("B", 12.1, 0.95, 0.7215),
        ):
            with self.subTest(vehicle_id=vehicle_id):
                self.place_on_road(simulation, vehicle_id, station_m, lateral_m)
                status = simulation.destination_status(vehicle_id)
                self.assertFalse(status.ready)
                self.assertAlmostEqual(status.remaining_m, remaining_m)
                self.assertFalse(simulation.in_destination(vehicle_id))
                self.assertEqual(simulation.service_cargo(vehicle_id), TransportAction.OUTSIDE_STATION)

    def test_zero_remaining_entry_distance_still_requires_station_alignment(self):
        simulation = MountainTrafficSimulation(transport_demo=True)
        for vehicle_id, station_m, ready in (("A", 124.0, True), ("B", 10.0, True), ("B", 1.0, False)):
            with self.subTest(vehicle_id=vehicle_id, station_m=station_m):
                self.place_on_road(simulation, vehicle_id, station_m, 0.0)
                status = simulation.destination_status(vehicle_id)
                self.assertEqual(status.remaining_m, 0.0)
                self.assertIs(status.ready, ready)
                self.assertIs(simulation.in_destination(vehicle_id), ready)
                with self.assertRaises(FrozenInstanceError):
                    status.ready = True

    def test_transport_finished_trucks_can_service_cargo_only_once_and_reset(self):
        simulation = MountainTrafficSimulation(transport_demo=True)
        for vehicle_id, station_m in (("A", 128.0), ("B", 6.0)):
            self.place_on_road(simulation, vehicle_id, station_m, 0.0)
            simulation._vehicles[vehicle_id] = replace(simulation.vehicle(vehicle_id), finished=True)
            self.assertTrue(simulation.in_destination(vehicle_id))

        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.PARKING_BRAKE_REQUIRED)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.UNLOADED)
        self.assertFalse(simulation.vehicle("A").loaded)
        self.assertTrue(simulation.vehicle("A").cargo_serviced)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.ALREADY_SERVICED)
        self.assertFalse(simulation.transport_complete)

        self.assertEqual(simulation.service_cargo("B"), TransportAction.LOADED)
        self.assertTrue(simulation.vehicle("B").loaded)
        self.assertTrue(simulation.vehicle("B").cargo_serviced)
        self.assertTrue(simulation.transport_complete)
        simulation.reset()
        self.assertFalse(simulation.transport_complete)
        self.assertTrue(simulation.vehicle("A").loaded)
        self.assertFalse(simulation.vehicle("B").loaded)
        for vehicle_id in ("A", "B"):
            self.assertTrue(simulation.vehicle(vehicle_id).parking_brake)
            self.assertFalse(simulation.vehicle(vehicle_id).cargo_serviced)

    def test_transport_actions_are_unavailable_after_collision_or_outside_the_mode(self):
        legacy = MountainTrafficSimulation()
        self.assertFalse(legacy.transport_complete)
        self.assertFalse(legacy.vehicle("A").parking_brake)
        self.assertEqual(legacy.toggle_parking_brake("A"), TransportAction.INACTIVE)
        self.assertEqual(legacy.service_cargo("A"), TransportAction.INACTIVE)

        simulation = MountainTrafficSimulation(transport_demo=True)
        self.place_on_road(simulation, "A", 127.0, 0.0)
        simulation._vehicles["A"] = replace(simulation.vehicle("A"), collision="rock_wall")
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.COLLISION)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.COLLISION)
        self.assertFalse(simulation.transport_complete)

    def test_local_handoff_requires_unloading_and_a_safe_parked_station(self):
        simulation = MountainTrafficSimulation(prototype_road(), transport_demo=True, round_trip=True)
        self.assertEqual(simulation.handoff("B"), TransportAction.INACTIVE)
        self.assertEqual(simulation.handoff("A"), TransportAction.CARGO_REQUIRED)
        self.place_on_road(simulation, "A", 125.0, -0.95)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.UNLOADED)
        self.assertEqual(simulation.prepare_return("A"), TransportAction.HANDOFF_REQUIRED)

        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        self.place_on_road(simulation, "A", 125.0, -0.95, speed_mps=0.2)
        self.assertEqual(simulation.handoff("A"), TransportAction.MOVING)
        self.place_on_road(simulation, "A", 125.0, -0.95)
        self.assertEqual(simulation.handoff("A"), TransportAction.PARKING_BRAKE_REQUIRED)
        self.place_on_road(simulation, "A", 119.0, -0.95)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertEqual(simulation.handoff("A"), TransportAction.OUTSIDE_STATION)

        self.place_on_road(simulation, "A", 125.0, -0.95)
        parked_a = simulation.vehicle("A")
        parked_b = simulation.vehicle("B")
        self.assertEqual(simulation.handoff("A"), TransportAction.HANDED_OFF)
        self.assertEqual(simulation.handoff("A"), TransportAction.ALREADY_HANDED_OFF)
        self.assertEqual((simulation.driver("A"), simulation.driver("B")), ("C", "B"))
        self.assertEqual((simulation.vehicle("A"), simulation.vehicle("B")), (parked_a, parked_b))

    def prepare_round_trip(self, *, b_faces_outbound=False):
        simulation = MountainTrafficSimulation(prototype_road(), transport_demo=True, round_trip=True)
        self.place_on_road(simulation, "A", 125.0, -0.95)
        self.place_on_road(simulation, "B", 9.0, 0.95, reverse=not b_faces_outbound)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.UNLOADED)
        self.assertEqual(simulation.service_cargo("B"), TransportAction.LOADED)
        self.assertEqual(simulation.handoff("A"), TransportAction.HANDED_OFF)
        return simulation

    def test_prepared_trucks_hold_parking_and_start_a_fresh_leg_after_both_turn(self):
        simulation = self.prepare_round_trip(b_faces_outbound=True)
        simulation.passing_phase = BayPassingPhase.COMPLETE
        simulation.closest_clearance_m = 0.80
        first_a = simulation.vehicle("A")
        self.assertEqual(simulation.prepare_return("A"), TransportAction.TURNED_AROUND)
        turned_a = simulation.vehicle("A")
        self.assertTrue(turned_a.turned_for_return)
        self.assertEqual(turned_a.truck.s_m, first_a.truck.s_m)
        self.assertAlmostEqual(turned_a.truck.lateral_m, 0.95)
        self.assertAlmostEqual(math.cos(turned_a.truck.heading_rad - first_a.truck.heading_rad), -1.0)
        self.assertFalse(simulation.returning)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.WAITING_FOR_RETURN)
        simulation.step(DRIVE, DRIVE, 1.0)
        self.assertEqual(simulation.vehicle("A"), turned_a)

        before_b = simulation.vehicle("B").truck
        self.assertEqual(simulation.prepare_return("B"), TransportAction.TURNED_AROUND)
        self.assertEqual(simulation.vehicle("B").truck.heading_rad, before_b.heading_rad)
        self.assertAlmostEqual(simulation.vehicle("B").truck.lateral_m, -0.95)
        self.assertEqual(simulation.vehicle("B").truck.s_m, before_b.s_m)
        self.assertTrue(simulation.returning and simulation.transport_complete)
        self.assertFalse(simulation.round_trip_complete)
        self.assertFalse(simulation.is_uphill("A"))
        self.assertTrue(simulation.is_uphill("B"))
        self.assertEqual(simulation.destination_zone("A"), (0.0, 16.0))
        self.assertEqual(simulation.destination_zone("B"), (118.0, 134.0))
        self.assertEqual(simulation.passing_phase, BayPassingPhase.WAITING)
        self.assertIsNone(simulation.closest_clearance_m)
        self.assertEqual(simulation.prepare_return("A"), TransportAction.ALREADY_TURNED_AROUND)
        self.assertEqual(simulation.service_cargo("B"), TransportAction.ALREADY_SERVICED)
        self.assertTrue(simulation.vehicle("A").parking_brake and simulation.vehicle("B").parking_brake)

        self.assertEqual(simulation.toggle_parking_brake("B"), TransportAction.RELEASED)
        simulation.step(IDLE, DRIVE, 0.4)
        self.assertGreater(simulation.vehicle("B").truck.s_m, before_b.s_m)
        self.assertEqual(simulation.vehicle("A"), turned_a)
        simulation.reset()
        self.assertFalse(simulation.returning or simulation.round_trip_complete or simulation.transport_complete)
        self.assertTrue(simulation.is_uphill("A"))
        self.assertEqual(simulation.driver("A"), "A")
        self.assertFalse(simulation.vehicle("A").turned_for_return or simulation.vehicle("B").turned_for_return)

    def test_return_encounter_swaps_roles_and_complete_is_latched_when_c_parks(self):
        simulation = self.prepare_round_trip()
        for vehicle_id in ("A", "B"):
            self.assertEqual(simulation.prepare_return(vehicle_id), TransportAction.TURNED_AROUND)
        self.place_on_road(simulation, "A", 102.0, 0.95, reverse=True)
        self.place_on_road(simulation, "B", 85.0, -2.8, reverse=False)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_PASS)
        self.place_on_road(simulation, "A", 98.0, 0.95, reverse=True)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.PASSING)
        self.place_on_road(simulation, "A", 72.0, 0.95, reverse=True)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.PASSING)
        self.place_on_road(simulation, "A", 70.0, 0.95, reverse=True)
        simulation.step(BRAKE, BRAKE, 0.02)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.READY_TO_MERGE)

        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        self.place_on_road(simulation, "A", 9.0, 0.95, reverse=True)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertFalse(simulation.round_trip_complete)
        self.place_on_road(simulation, "B", 92.0, -0.95, reverse=False)
        self.assertEqual(simulation.toggle_parking_brake("B"), TransportAction.RELEASED)
        simulation.step(BRAKE, DRIVE, 0.4)
        self.assertEqual(simulation.passing_phase, BayPassingPhase.COMPLETE)
        self.assertTrue(simulation.round_trip_complete)
        self.assertFalse(simulation.vehicle("A").loaded)
        self.assertTrue(simulation.vehicle("B").loaded)
        departure = simulation.vehicle("B").truck.s_m
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        simulation.step(IDLE, DRIVE, 0.4)
        self.assertTrue(simulation.round_trip_complete)
        self.assertGreater(simulation.vehicle("B").truck.s_m, departure)

    def test_collision_after_return_bay_blocks_round_trip_completion(self):
        simulation = self.prepare_round_trip()
        for vehicle_id in ("A", "B"):
            self.assertEqual(simulation.prepare_return(vehicle_id), TransportAction.TURNED_AROUND)
        simulation.passing_phase = BayPassingPhase.COMPLETE
        self.place_on_road(simulation, "B", 100.0, -0.95)
        simulation._vehicles["B"] = replace(simulation.vehicle("B"), collision="guardrail")

        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)
        self.place_on_road(simulation, "A", 9.0, 0.95, reverse=True)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertFalse(simulation.round_trip_complete)

    def test_wide_platform_parking_confirms_an_outbound_truck_without_moving_it(self):
        simulation = MountainTrafficSimulation(transport_demo=True, round_trip=True)
        s_m = simulation.road.length_m - 27.0
        self.place_on_road(simulation, "A", s_m, -0.95)
        self.assertEqual(simulation.service_cargo("A"), TransportAction.UNLOADED)
        self.assertEqual(simulation.handoff("A"), TransportAction.HANDED_OFF)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)

        self.place_on_road(simulation, "A", s_m, 3.0, reverse=True)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertFalse(simulation.vehicle("A").turned_for_return)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.RELEASED)

        self.place_on_road(simulation, "A", s_m, 1.4, heading_offset_rad=0.08, reverse=True)
        pose = simulation.vehicle("A").truck
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.PARKED)
        self.assertTrue(simulation.vehicle("A").turned_for_return)
        self.assertEqual(simulation.vehicle("A").truck, pose)
        self.assertEqual(simulation.toggle_parking_brake("A"), TransportAction.WAITING_FOR_RETURN)

    def test_end_of_wide_platform_stops_forward_motion_without_locking_out_reverse(self):
        for vehicle_id, reverse_heading in (("A", False), ("B", True)):
            with self.subTest(vehicle_id=vehicle_id):
                simulation = MountainTrafficSimulation(transport_demo=True, round_trip=True)
                direction = 1 if vehicle_id == "A" else -1
                end_station = simulation.road.length_m if vehicle_id == "A" else 0.0
                start = end_station - 4.85 * direction
                self.place_on_road(simulation, vehicle_id, start, 0.0, reverse=reverse_heading)
                self.assertEqual(simulation.toggle_parking_brake(vehicle_id), TransportAction.RELEASED)
                approach = (DRIVE, BRAKE) if vehicle_id == "A" else (BRAKE, DRIVE)
                simulation.step(*approach, 1.4)
                vehicle = simulation.vehicle(vehicle_id)
                self.assertTrue(_reverse_footprint_within_ends(simulation.road, vehicle.truck))
                self.assertFalse(vehicle.stopped_by_scene)
                self.assertEqual(vehicle.truck.speed_mps, 0.0)
                retreat = MountainDriveInput(1.0, 0.0, 0.0, reverse=True)
                controls = (retreat, BRAKE) if vehicle_id == "A" else (BRAKE, retreat)
                simulation.step(*controls, 1.0)
                self.assertGreater(direction * (vehicle.truck.s_m - simulation.vehicle(vehicle_id).truck.s_m), 0.0)

    def test_unconfirmed_outbound_truck_can_prepare_at_the_apron_exit(self):
        simulation = MountainTrafficSimulation(transport_demo=True, round_trip=True)
        self.place_on_road(simulation, "B", 28.0, 0.95)
        self.assertEqual(simulation.service_cargo("B"), TransportAction.LOADED)
        self.assertEqual(simulation.toggle_parking_brake("B"), TransportAction.RELEASED)
        exit_m = simulation.road.apron_extension_m
        self.place_on_road(simulation, "B", exit_m - 4.85, -0.95, reverse=False)
        simulation.step(BRAKE, DRIVE, 1.4)
        truck = simulation.vehicle("B").truck
        self.assertEqual(truck.speed_mps, 0.0)
        self.assertLess(truck.s_m + truck.dimensions.length_m / 2, exit_m + 1e-6)
        self.assertEqual(simulation.toggle_parking_brake("B"), TransportAction.PARKED)
        self.assertTrue(simulation.vehicle("B").turned_for_return)
        self.assertEqual(simulation.vehicle("B").truck, truck)
