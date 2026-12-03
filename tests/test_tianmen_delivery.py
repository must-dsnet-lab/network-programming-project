import unittest
from dataclasses import replace

from rover.core.driving import DriveInput
from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.core.mountain_traffic import BayPassingPhase, TransportAction


class TestTianmenDelivery(unittest.TestCase):
    @staticmethod
    def _place(sim, truck_id, station_m, *, parked=False, lateral_m=0.0, speed_mps=0.0):
        state = sim.vehicle(truck_id)
        truck = _at_road_point(sim.road.at(station_m), lateral_m, LARGE_TRUCK, reverse=truck_id == "B")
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
            truck = _at_road_point(point, 0.0, LARGE_TRUCK, reverse=vehicle_id == "B")
            sim._vehicles[vehicle_id] = replace(sim.vehicle(vehicle_id), truck=truck)
        before_a, before_b = sim.vehicle("A"), sim.vehicle("B")
        idle = DriveInput(0.0, 0.0, 0.0)
        sim.step(idle, idle, 0.02)
        self.assertEqual(sim.vehicle("A"), before_a)
        self.assertEqual(sim.vehicle("B"), before_b)
        self.assertIsNone(sim.closest_clearance_m)
