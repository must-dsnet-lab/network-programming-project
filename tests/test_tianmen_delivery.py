import unittest
from dataclasses import FrozenInstanceError, replace
from math import cos, sin

from rover.core.driving import DriveInput
from rover.core.mountain_impacts import Difficulty, ImpactState, resolve_impacts
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.core.mountain_traffic import BayPassingPhase, MountainTrafficSimulation, TransportAction
from rover.core.tianmen_delivery import DeliveryRoute


class TestTianmenDelivery(unittest.TestCase):
    @staticmethod
    def _place(sim, truck_id, station_m, *, parked=False, lateral_m=0.0, speed_mps=0.0):
        state = sim.vehicle(truck_id)
        truck = _at_road_point(sim.road.at(station_m), lateral_m, state.truck.dimensions, reverse=truck_id == "B")
        sim._vehicles[truck_id] = replace(state, truck=replace(truck, speed_mps=speed_mps), parking_brake=parked)

    def test_route_lengths_and_starting_roles(self):
        from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery

        self.assertEqual([route.key for route in DELIVERY_ROUTES], ["short", "medium", "long"])
        self.assertEqual(sorted(route.length_m for route in DELIVERY_ROUTES),
                         [route.length_m for route in DELIVERY_ROUTES])
        for route in DELIVERY_ROUTES:
            with self.subTest(route=route.key):
                scene, sim = build_delivery(route.key, "normal", None)
                self.assertIs(sim.road, scene.road)
                self.assertEqual(len(scene.stream_crossings_m), 3)
                self.assertAlmostEqual(sim.vehicle("A").truck.s_m, route.start_m)
                self.assertAlmostEqual(sim.vehicle("B").truck.s_m, route.end_m)
                self.assertLess(route.start_m + 30, sim.road.bay_start_m)
                self.assertLess(sim.road.bay_end_m, route.end_m - 30)
                self.assertGreater(sim.road.at(route.start_m).width_m, 12)
                self.assertTrue(sim.vehicle("A").loaded)
                self.assertFalse(sim.vehicle("B").loaded)
                self.assertEqual(sim.vehicle("A").health, 100.0)
                self.assertEqual(sim.handoff("A"), TransportAction.INACTIVE)
                self.assertEqual(sim.prepare_return("A"), TransportAction.INACTIVE)
                self.assertFalse(sim.transport_complete)

    def test_formal_delivery_settles_only_after_cargo_and_records_bay_wait(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("short", ai_truck=None)
        initial = (sim.vehicle("A"), sim.vehicle("B"))
        self._place(sim, "A", sim.road.bay_start_m - 40.0, parked=True)
        self._place(sim, "B", sim.road.bay_end_m + 40.0, parked=True)
        hold = DriveInput(0.0, 1.0, 0.0)
        sim.step(hold, hold, 0.5)
        phases = [sim.passing_phase]
        transition_times = {}
        for _ in range(900):
            sim.step(sim.delivery_controls("A"), sim.delivery_controls("B"), 0.1)
            if sim.passing_phase != phases[-1]:
                phases.append(sim.passing_phase)
                transition_times[sim.passing_phase] = sim.elapsed_s
            if sim.passing_phase is BayPassingPhase.COMPLETE:
                break

        self.assertEqual(phases, [
            BayPassingPhase.WAITING, BayPassingPhase.READY_TO_PASS,
            BayPassingPhase.PASSING, BayPassingPhase.READY_TO_MERGE, BayPassingPhase.COMPLETE,
        ])
        self.assertIsNone(sim.delivery_result)
        self._place(sim, "A", sim.delivery.end_m, parked=True)
        self.assertEqual(sim.service_cargo("A"), TransportAction.UNLOADED)
        self.assertIsNone(sim.delivery_result)
        self._place(sim, "B", sim.delivery.start_m, parked=True)
        self.assertEqual(sim.service_cargo("B"), TransportAction.LOADED)
        result = sim.delivery_result
        self.assertIsNotNone(result)
        self.assertTrue(result.succeeded)
        self.assertEqual(result.route_label, sim.delivery.label)
        self.assertEqual(result.elapsed_s, sim.elapsed_s)
        self.assertGreater(result.bay_wait_s, 0.0)
        self.assertLess(result.bay_wait_s, result.elapsed_s)
        observed_wait_s = transition_times[BayPassingPhase.READY_TO_MERGE] - transition_times[BayPassingPhase.READY_TO_PASS]
        self.assertAlmostEqual(result.bay_wait_s, observed_wait_s, delta=0.1)
        self.assertEqual([(vehicle.truck_id, vehicle.cargo_serviced, vehicle.collision_count, vehicle.health)
                          for vehicle in result.vehicles], [("A", True, 0, 100.0), ("B", True, 0, 100.0)])
        sim.step(hold, hold, 1.0)
        self.assertIs(sim.delivery_result, result)
        sim.reset()
        self.assertEqual((sim.vehicle("A"), sim.vehicle("B")), initial)
        self.assertEqual(sim.elapsed_s, 0.0)
        self.assertIsNone(sim.yielding_truck)
        self.assertIsNone(sim.delivery_result)
        self.assertIs(sim.passing_phase, BayPassingPhase.WAITING)

    def test_delivery_result_includes_the_tick_in_which_ai_services_final_cargo(self):
        from rover.core.tianmen_delivery import build_delivery

        hold = DriveInput(0.0, 1.0, 0.0)
        _, sim = build_delivery("short", ai_truck="A")
        self._place(sim, "B", sim.delivery.start_m, parked=True)
        self.assertEqual(sim.service_cargo("B"), TransportAction.LOADED)
        sim.step(hold, hold, 0.02)
        self.assertIsNone(sim.delivery_result)
        self._place(sim, "A", sim.delivery.end_m, parked=True)
        sim.step(hold, hold, 0.02)
        result = sim.delivery_result
        self.assertIsNotNone(result)
        self.assertTrue(result.succeeded)
        self.assertAlmostEqual(result.elapsed_s, 0.04)
        self.assertEqual(result.bay_wait_s, 0.0)
        self.assertTrue(all(vehicle.cargo_serviced for vehicle in result.vehicles))
        with self.assertRaises(FrozenInstanceError):
            result.vehicles[0].health = 0.0
        with self.assertRaises(FrozenInstanceError):
            result.elapsed_s = 10.0
        sim.step(hold, hold, 1.0)
        self.assertIs(sim.delivery_result, result)

    def test_delivery_failure_preserves_actual_damage_and_collision_count(self):
        road = MountainRoad((RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(160, 160, 0, 0, 0, 10)), 60, 100)
        route = DeliveryRoute("test", "测试", "测试站", 20.0, 80.0, 140.0)
        sim = MountainTrafficSimulation(road, transport_demo=True, delivery=route)
        # Start with a 2 cm gap from the front corner to the guardrail.
        body = sim.vehicle("A").truck.dimensions
        lateral = -5.0 + (body.length_m * sin(0.3) + body.width_m * cos(0.3)) / 2 + 0.02
        self._place(sim, "A", 25.0, lateral_m=lateral, speed_mps=9.0)
        self._place(sim, "B", route.start_m, parked=True)
        self.assertTrue(sim.in_destination("B"))
        vehicle = sim.vehicle("A")
        sim._vehicles["A"] = replace(vehicle, truck=replace(vehicle.truck, heading_rad=-0.3),
                                     impact=ImpactState(health=0.1))
        idle = DriveInput(0.0, 0.0, 0.0)
        sim.step(idle, idle, 0.02)
        result = sim.delivery_result
        self.assertIsNotNone(result)
        self.assertFalse(result.succeeded)
        self.assertAlmostEqual(result.elapsed_s, 0.02)
        self.assertEqual([(vehicle.collision_count, vehicle.health) for vehicle in result.vehicles],
                         [(1, 0.0), (0, 100.0)])
        for action in (sim.service_cargo, sim.toggle_parking_brake):
            with self.subTest(action=action.__name__):
                self.assertEqual(action("B"), TransportAction.INACTIVE)
        self.assertFalse(sim.vehicle("B").cargo_serviced)
        self.assertTrue(sim.vehicle("B").parking_brake)
        sim.step(idle, idle, 0.1)
        self.assertIs(sim.delivery_result, result)
        sim.reset()
        self.assertIsNone(sim.delivery_result)
        self.assertEqual(sim.vehicle("A").health, 100.0)
        self.assertEqual(sim.vehicle("A").impact.collision_count, 0)

    def test_repeated_contact_without_additional_damage_counts_once(self):
        road = MountainRoad((RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(100, 100, 0, 0, 0, 10)),
                            0, 0, _bay_extra_width_m=0)
        a = replace(_at_road_point(road.at(25), -2.34, LARGE_TRUCK), heading_rad=-0.3, speed_mps=9.0)
        b = _at_road_point(road.at(80), 0.0, LARGE_TRUCK)
        proposal = (replace(a, x_m=a.x_m + 0.18 * cos(a.heading_rad),
                             y_m=a.y_m + 0.18 * sin(a.heading_rad)), b)
        _, impacts = resolve_impacts(road, (a, b), proposal, (ImpactState(), ImpactState()), 0.02,
                                     difficulty=Difficulty.NORMAL, masses_kg=(15000, 15000))
        held = (replace(impacts[0], rebound_x_mps=0.0, rebound_y_mps=0.0), impacts[1])
        _, repeated = resolve_impacts(road, (a, b), proposal, held, 0.02,
                                       difficulty=Difficulty.NORMAL, masses_kg=(15000, 15000))
        self.assertLess(impacts[0].health, 100.0)
        self.assertEqual(repeated[0].health, impacts[0].health)
        self.assertEqual(repeated[0].collision_count, 1)
        self.assertEqual(repeated[1].collision_count, 0)

    def test_each_truck_can_service_after_safe_arrival_without_waiting_for_peer(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("short", "hard", None)
        self.assertEqual(sim.service_cargo("A"), TransportAction.OUTSIDE_STATION)
        self._place(sim, "B", sim.delivery.start_m)
        self.assertEqual(sim.service_cargo("B"), TransportAction.PARKING_BRAKE_REQUIRED)
        self.assertEqual(sim.toggle_parking_brake("B"), TransportAction.PARKED)
        self.assertEqual(sim.service_cargo("B"), TransportAction.LOADED)
        self.assertTrue(sim.vehicle("B").finished)
        self.assertFalse(sim.transport_complete)
        self._place(sim, "A", sim.delivery.end_m, parked=True)
        self.assertEqual(sim.service_cargo("A"), TransportAction.UNLOADED)
        self.assertTrue(sim.transport_complete)
        self.assertEqual(sim.driver("A"), "A")
        self.assertEqual(sim.driver("B"), "B")
        sim.reset()
        self.assertFalse(sim.transport_complete)
        self.assertEqual(sim.passing_phase, BayPassingPhase.WAITING)
        self.assertEqual(sim.vehicle("B").health, 100.0)

    def test_b_reaches_the_bay_first_despite_starting_farther_away_in_the_same_step(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("short", "normal", None)
        self._place(sim, "A", sim.road.bay_start_m - 20.04, speed_mps=2.4)
        self._place(sim, "B", sim.road.bay_end_m + 20.08, speed_mps=10.0)
        neutral = DriveInput(0.0, 0.0, 0.0)
        sim.step(neutral, neutral, 0.02)
        self.assertGreaterEqual(sim.vehicle("A").truck.s_m, sim.road.bay_start_m - 20)
        self.assertLessEqual(sim.vehicle("B").truck.s_m, sim.road.bay_end_m + 20)
        self.assertEqual(sim.yielding_truck, "B")

    def test_ai_b_enters_the_bay_when_first_and_waits_for_a(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("short", "normal", "B")
        self._place(sim, "B", sim.road.bay_end_m + 20.1, speed_mps=1.0)
        hold = DriveInput(0.0, 1.0, 0.0)
        for _ in range(420):
            sim.step(hold, hold, 0.1)
            if sim.passing_phase is BayPassingPhase.READY_TO_PASS:
                break
        self.assertEqual(sim.yielding_truck, "B")
        self.assertEqual(sim.passing_phase, BayPassingPhase.READY_TO_PASS)
        self.assertLess(sim.vehicle("B").truck.lateral_m, -3.0)
        self.assertTrue(sim.vehicle("B").parking_brake)

    def test_permitted_pass_keeps_the_yielding_ai_at_rest_until_the_tail_clears(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("medium", ai_truck="A")
        # The hill can bring A to rest a fraction of a millimetre before its
        # planned stop. Once B is allowed through, A must not creep forward.
        station = sim.delivery.bay_center_m - 1.00022
        self._place(sim, "A", station, lateral_m=-4.8)
        sim.yielding_truck = "A"
        sim.passing_phase = BayPassingPhase.READY_TO_PASS
        hold = DriveInput(0.0, 1.0, 0.0)
        for _ in range(3):
            sim.step(hold, hold, 0.02)
            self.assertEqual(sim.passing_phase, BayPassingPhase.READY_TO_PASS)
            self.assertTrue(sim.vehicle("A").parking_brake)
            self.assertEqual(sim.vehicle("A").truck.s_m, station)
        self._place(sim, "B", sim.road.bay_start_m - 8, parked=True)
        sim.step(hold, hold, 0.02)
        self.assertIs(sim.passing_phase, BayPassingPhase.READY_TO_MERGE)
        sim.step(hold, hold, 0.02)
        self.assertFalse(sim.vehicle("A").parking_brake)

    def test_station_requires_the_entire_twin_body_and_no_old_overhang(self):
        road = MountainRoad((RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(160, 160, 0, 0, 0, 10)), 60, 100)
        route = DeliveryRoute("test", "测试", "测试站", 20.0, 80.0, 140.0)
        sim = MountainTrafficSimulation(road, transport_demo=True, delivery=route)
        for seat in ("A", "B"):
            start, end = sim.destination_zone(seat)
            for back_edge, accepted in ((4.27, False), (4.29, True)):
                station = start + back_edge if seat == "A" else end - back_edge
                self._place(sim, seat, station, parked=True)
                self.assertEqual(sim.in_destination(seat), accepted)

    def test_passed_trucks_stay_completed_after_clearing_each_other_outside_the_bay(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("short", "normal", None)
        hold = DriveInput(0.0, 1.0, 0.0)
        self._place(sim, "A", sim.road.bay_end_m + 12, parked=True)
        self._place(sim, "B", sim.road.bay_start_m - 12, parked=True)
        sim.step(hold, hold, 0.02)
        self.assertEqual(sim.passing_phase, BayPassingPhase.COMPLETE)
        self._place(sim, "A", sim.road.bay_start_m, parked=True)
        sim.step(hold, hold, 0.02)
        self.assertEqual(sim.passing_phase, BayPassingPhase.COMPLETE)

    def test_ai_services_cargo_when_station_is_reached_while_peer_is_still_driving(self):
        from rover.core.tianmen_delivery import build_delivery

        for vehicle_id in ("A", "B"):
            with self.subTest(vehicle_id=vehicle_id):
                _, sim = build_delivery("short", "normal", vehicle_id)
                station = sim.delivery.end_m if vehicle_id == "A" else sim.delivery.start_m
                self._place(sim, vehicle_id, station)
                hold = DriveInput(0.0, 1.0, 0.0)
                sim.step(hold, hold, 0.02)
                self.assertTrue(sim.vehicle(vehicle_id).parking_brake)
                self.assertTrue(sim.vehicle(vehicle_id).cargo_serviced)
                self.assertIsNone(sim.passing_phase)
                self.assertFalse(sim.transport_complete)

    def test_dual_delivery_keeps_the_two_decks_of_the_overpass_separate(self):
        from rover.core.tianmen_delivery import build_delivery

        _, sim = build_delivery("medium", "normal", None)
        for vehicle_id, station_m in (("A", 4395.57), ("B", 4560.02)):
            point = sim.road.at(station_m)
            truck = _at_road_point(point, 0.0, sim.vehicle(vehicle_id).truck.dimensions, reverse=vehicle_id == "B")
            sim._vehicles[vehicle_id] = replace(sim.vehicle(vehicle_id), truck=truck)
        before_a, before_b = sim.vehicle("A"), sim.vehicle("B")
        idle = DriveInput(0.0, 0.0, 0.0)
        sim.step(idle, idle, 0.02)
        self.assertEqual(sim.vehicle("A"), before_a)
        self.assertEqual(sim.vehicle("B"), before_b)
        self.assertIsNone(sim.closest_clearance_m)
