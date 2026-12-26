import unittest
from dataclasses import replace
from bisect import bisect_right
from math import cos, pi, sin

from rover.core.mountain_impacts import Difficulty, _road_boundary
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import LARGE_TRUCK, MountainDriveInput, _at_road_point, _footprint, _road_contact
from rover.core.mountain_traffic import MountainTrafficSimulation, TransportAction
from rover.core.tianmen_delivery import DeliveryRoute, build_delivery


_IDLE = MountainDriveInput(0, 0, 0)


class TestMountainEdgeHazards(unittest.TestCase):
    @staticmethod
    def _simulation(ground=None):
        road = MountainRoad(
            (RoadPoint(0, 0, 0, 40, 0, 10), RoadPoint(160, 160, 0, 40, 0, 10)),
            75, 102, _bay_extra_width_m=0, guardrail_gaps_m=((32.0, 58.0),),
        )
        return MountainTrafficSimulation(
            road, transport_demo=True, delivery=DeliveryRoute("test", "测试", "测试站", 12, 90, 126),
            fall_floor_at=ground,
        )

    @staticmethod
    def _place(sim, station, lateral, *, heading=0.0, speed=0.0):
        vehicle = sim.vehicle("A")
        truck = replace(_at_road_point(sim.road.at(station), lateral, LARGE_TRUCK),
                        heading_rad=heading, speed_mps=speed)
        sim._vehicles["A"] = replace(vehicle, truck=truck, parking_brake=False)

    def test_guardrail_deflection_comes_from_one_local_hit_and_is_reset(self):
        sim = self._simulation()
        lateral = -5.001 + LARGE_TRUCK.length_m / 2
        self._place(sim, 21, lateral, heading=-pi / 2, speed=1.0)
        sim.step(_IDLE, _IDLE, 0.02)
        self.assertEqual(sim.vehicle("A").impact.contact, "guardrail")
        self.assertFalse(sim.has_guardrail_deformation)

        sim.reset()
        self._place(sim, 21, lateral, heading=-pi / 2, speed=6.0)
        sim.step(_IDLE, _IDLE, 0.02)
        hit = sim.vehicle("A")
        self.assertIsNone(hit.fall)
        self.assertEqual(hit.impact.contact, "guardrail")
        self.assertGreater(sim.guardrail_deflection_m(21), 0.10)
        self.assertEqual(sim.guardrail_deflection_m(40), 0.0)
        revision = sim.guardrail_revision
        for _ in range(10):
            sim.step(_IDLE, _IDLE, 0.02)
        self.assertEqual(sim.guardrail_revision, revision)
        sim.reset()
        self.assertEqual(sim.guardrail_revision, 0)
        self.assertFalse(sim.has_guardrail_deformation)

    def test_unprotected_outer_edge_falls_as_its_own_damage_and_failure_event(self):
        sim = self._simulation(lambda x, y: 23.0)
        self._place(sim, 44, -4.6, speed=1.0)
        sim.step(_IDLE, _IDLE, 0.02)
        vehicle = sim.vehicle("A")
        self.assertIsNone(vehicle.fall, "a small overhang still has vehicle centre on the roadway")
        self.assertIsNone(vehicle.impact.contact)

        self._place(sim, 44, -4.99, heading=-pi / 2, speed=2.0)
        sim.step(_IDLE, _IDLE, 0.02)
        departure = sim.vehicle("A")
        self.assertIsNotNone(departure.fall)
        self.assertIsNone(departure.collision)
        self.assertIsNone(sim.delivery_result)
        self.assertEqual(departure.health, 100.0)
        self.assertEqual(sim.toggle_parking_brake("A"), TransportAction.COLLISION)

        sim.step(_IDLE, _IDLE, 0.3)
        self.assertLess(sim.vehicle("A").truck.z_m, departure.truck.z_m)
        self.assertIsNone(sim.delivery_result)
        for _ in range(120):
            sim.step(_IDLE, _IDLE, 0.02)
            if sim.delivery_result:
                break
        vehicle = sim.vehicle("A")
        self.assertEqual(vehicle.collision, "fall")
        self.assertEqual(vehicle.health, 0.0)
        self.assertEqual(vehicle.impact.collision_count, 0)
        self.assertFalse(sim.delivery_result.succeeded)
        self.assertEqual(sim.delivery_result.falling_truck, "A")
        self.assertEqual(sim.vehicle("B").health, 100.0)
        sim.reset()
        self.assertIsNone(sim.vehicle("A").fall)
        self.assertIsNone(sim.delivery_result)

    def test_all_formal_routes_share_an_open_valley_section_away_from_bays_and_stations(self):
        for route in ("short", "medium", "long"):
            _, sim = build_delivery(route)
            gap, = sim.road.guardrail_gaps_m
            self.assertFalse(sim.road.has_guardrail(sum(gap) / 2))
            self.assertTrue(sim.road.has_guardrail(gap[0] - 1))
            self.assertLess(sim.delivery.start_m + 30.0, gap[0])
            self.assertLess(gap[1], sim.delivery.end_m - 30.0)
            self.assertFalse(gap[0] < sim.road.bay_end_m and sim.road.bay_start_m < gap[1])

    def test_truck_follows_mesh_edges_at_station_taper_hairpin_and_bay(self):
        _, sim = build_delivery("short")
        dimensions = sim.vehicle("A").truck.dimensions
        # Signed clearances from clipping the real truck rectangle to each exported road quad.
        for station, lateral, gap, edge in (
            (5191.25, -5.66, 0.05698, "guardrail"),
            (5195.75, 3.71, 0.03805, "rock_wall"),
            (5351.25, 2.56, -0.02713, "rock_wall"),
            (5621.00, -2.56, 0.04174, "guardrail"),
        ):
            with self.subTest(station=station):
                truck = _at_road_point(sim.road.at(station), lateral, dimensions)
                boundary = sim.road.pavement_boundary(_footprint(truck), station, include_open=True)
                self.assertEqual(boundary.kind, edge)
                self.assertAlmostEqual(boundary.gap_m, gap, delta=0.001)
                # The left pavement edge here borders a shoulder, not a visible wall.
                self.assertIsNone(_road_contact(sim.road, _footprint(truck), near_station_m=station))

    def test_actual_stacked_crossing_keeps_each_vehicle_on_its_own_deck(self):
        _, sim = build_delivery("long", ai_truck=None)
        for name, station in (("A", 4395.57), ("B", 4560.02)):
            vehicle = sim.vehicle(name)
            truck = _at_road_point(sim.road.at(station), 0, vehicle.truck.dimensions, reverse=name == "B")
            sim._vehicles[name] = replace(vehicle, truck=truck)
            contact = _road_boundary(sim.road, truck)
            self.assertLess(abs(contact.station_m - station), 6.0)
            self.assertGreater(contact.gap_m, 1.8)
        sim.step(_IDLE, _IDLE, 0.02)
        for name in ("A", "B"):
            self.assertIsNone(sim.vehicle(name).impact.contact)
            self.assertEqual(sim.vehicle(name).health, 100.0)

    def test_valley_gap_starts_fall_only_when_centre_crosses_rendered_edge(self):
        _, sim = build_delivery("short", ai_truck=None)
        road = sim.road
        stations = road.pavement_stations_m
        index = bisect_right(stations, 5412)
        a, b = stations[index - 1:index + 1]
        x, y = (sum(pair) / 2 for pair in zip(*(road.at(s).offset_xy(road.bounds(s)[0]) for s in (a, b))))
        station = (a + b) / 2
        heading = road.at(station).heading_rad
        vehicle = sim.vehicle("A")
        for offset in (0.001, -0.001):
            xy = x - offset * sin(heading), y + offset * cos(heading)
            projection = road.project(*xy, near_station_m=station)
            truck = replace(_at_road_point(projection.point, projection.lateral_m, vehicle.truck.dimensions),
                            x_m=xy[0], y_m=xy[1])
            sim._vehicles["A"] = replace(vehicle, truck=truck)
            sim.step(_IDLE, _IDLE, 0.02)
            self.assertEqual(sim.vehicle("A").fall is not None, offset < 0)

    def test_small_drop_strands_the_truck_but_preserves_remaining_health_in_each_difficulty(self):
        sim = self._simulation(lambda x, y: 38.0)
        for difficulty in Difficulty:
            with self.subTest(difficulty=difficulty):
                sim.reset()
                sim.difficulty = difficulty
                self._place(sim, 44, -4.99, heading=-pi / 2, speed=2.0)
                sim.step(_IDLE, _IDLE, 1.0)
                truck = sim.vehicle("A")
                self.assertEqual(truck.truck.z_m, 38.0)
                self.assertEqual(truck.health, 75.0)
                self.assertEqual(truck.collision, "fall")
                self.assertFalse(sim.delivery_result.succeeded)
