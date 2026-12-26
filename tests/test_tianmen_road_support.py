"""Wheel support and visible obstacles share the Tianmen export geometry."""

from dataclasses import replace
from math import isinf
import unittest

from rover.core.mountain_impacts import _road_boundary
from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.core.tianmen_scene import TIANMEN_TRUCK


class TianmenRoadSupportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene, cls.sim = build_delivery("short", ai_truck=None)
        cls.road = cls.scene.road

    def sample(self, station, offset, *, left=True):
        road = self.road
        lateral = road.bounds(station)[int(left)] + (offset if left else -offset)
        return road.support_at(*road.at(station).offset_xy(lateral), station)

    def test_no_wall_contact_at_unwalled_station_and_shoulder(self):
        for station in (5186, 5236, 5352, 5410):
            with self.subTest(station=station):
                left = self.road.bounds(station)[1]
                truck = _at_road_point(self.road.at(station), left - 1, TIANMEN_TRUCK)
                self.assertGreater(_road_boundary(self.road, truck).gap_m, 0)

    def test_wall_and_rail_still_stop_the_body(self):
        for station, side, kind in ((5500, 1, "rock_wall"), (5380, 0, "guardrail")):
            lateral = self.road.bounds(station)[side] + (1 if not side else -1)
            truck = _at_road_point(self.road.at(station), lateral, TIANMEN_TRUCK)
            boundary = _road_boundary(self.road, truck)
            self.assertLess(boundary.gap_m, 0)
            self.assertEqual(boundary.kind, kind)
        truck = _at_road_point(self.road.at(5410), 0, TIANMEN_TRUCK)
        self.assertTrue(isinf(_road_boundary(self.road, truck).gap_m))

    def test_support_distinguishes_inner_bench_from_bare_and_open_edges(self):
        self.assertEqual(self.sample(5236, -0.05).kind, "pavement")
        bench = self.sample(5236, 0.55)
        self.assertEqual(bench.kind, "shoulder")
        self.assertTrue(bench.supported)
        self.assertAlmostEqual(bench.z_m, self.road.at(5236).z_m - 0.05, places=6)
        self.assertFalse(self.sample(5186, 0.05).supported)
        self.assertFalse(self.sample(5410, 0.05, left=False).supported)

    def test_contact_deck_and_cut_terrain_are_distinct(self):
        # At 4395.5674 the actual GLB diagonal is 3.95 cm below the
        # interpolated centerline. The two surfaces share XY, not Z.
        for station, height in ((4395.5674, 293.48521), (4560.0185, 320.60285), (5410, 378.96913)):
            p = self.road.at(station)
            sample = self.road.support_at(p.x_m, p.y_m, station)
            self.assertAlmostEqual(sample.z_m, height, delta=0.001)
            self.assertAlmostEqual(sample.station_m, station, delta=0.1)
            ground = self.road.terrain_height_at(p.x_m, p.y_m)
            self.assertLess(ground, sample.z_m - 0.5)
            self.assertEqual(self.sim._fall_floor_at(p.x_m, p.y_m), ground)

    def test_front_crossing_beyond_the_end_cap_needs_an_actual_overlap(self):
        # Full throttle from 4395 m at the 99th 20 ms step. The nose is
        # already 46 cm off the pavement when it reaches the start of a
        # 30 cm wide barrier. Extending its end plane would catch air.
        truck = _at_road_point(self.road.at(4402.39808828), 0, TIANMEN_TRUCK)
        truck = replace(truck, x_m=-361.64746581, y_m=-549.44763350, heading_rad=-2.91613575)
        self.assertGreater(_road_boundary(self.road, truck).gap_m, 0)

    def test_raised_hillside_blocks_beyond_the_bench_but_the_bench_itself_does_not(self):
        point = self.road.at(5236)
        right, left = self.road.bounds(point.s_m)
        self.assertLess(right, 0)
        for extension, blocked in ((0.55, False), (2.25, True)):
            with self.subTest(extension=extension):
                body = _at_road_point(point, left + extension - TIANMEN_TRUCK.width_m / 2, TIANMEN_TRUCK)
                contact = _road_boundary(self.road, body)
                self.assertEqual(contact.gap_m < 0, blocked)
                if blocked:
                    self.assertEqual(contact.kind, "rock_wall")
                    ground = self.road.terrain_height_at(*contact.contact_point)
                    self.assertGreater(ground, self.road.at(contact.station_m).z_m + 0.55)

    def test_cache_is_warm_before_first_step_and_other_modes_stay_opt_out(self):
        self.assertFalse(prototype_road().has_surface_model)
        other = build_delivery("medium", ai_truck=None)[1]
        self.assertTrue(other.road.has_surface_model)
        self.assertIn("_pavement_sections", vars(other.road))
        self.assertIn("_pavement_edges", vars(other.road))
        self.assertIsNone(other.road.terrain_height_at(1e6, -1e6))
