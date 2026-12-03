import unittest
from dataclasses import replace
from math import atan, atan2, cos, hypot, remainder, sin, tau

from rover.core.mountain_simulation import (
    MountainDriveInput, MountainSimulation,
)
from rover.core.tianmen_scene import _crossing_fraction, tianmen_scene


class TestTianmenScene(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = tianmen_scene()

    def test_road_includes_the_full_crop_and_terminal(self):
        road = self.scene.road
        self.assertTrue(4200 < road.length_m < 4500)
        self.assertAlmostEqual(road.at(0).z_m, 0)
        self.assertAlmostEqual(road.at(road.length_m).z_m, 306.3, delta=1.0)
        self.assertAlmostEqual(road.at(road.length_m - 80).z_m, road.at(road.length_m).z_m, delta=1.0)
        self.assertGreater(road.at(road.length_m - 15).width_m, 20)

    def test_projection_on_each_fold_returns_the_same_station(self):
        road = self.scene.road
        for station in range(5, int(road.length_m), 7):
            point = road.at(station)
            projection = road.project(point.x_m, point.y_m)
            self.assertAlmostEqual(projection.point.s_m, station, places=5)

    def test_hairpins_fit_a_truck_using_their_radius_instead_of_wide_paving(self):
        road = self.scene.road
        regular_road = [point for point in road.samples if point.s_m < road.length_m - 100]
        self.assertLessEqual(max(point.width_m for point in regular_road), 8.0)
        for first, second in zip(regular_road, regular_road[1:]):
            heading_change = abs(remainder(second.heading_rad - first.heading_rad, tau))
            curvature = heading_change / (second.s_m - first.s_m)
            self.assertLessEqual(curvature, 1 / 9.0, f"s={first.s_m:.1f} m")

    def test_parallel_contour_roads_have_ground_between_the_pavement_edges(self):
        road = self.scene.road
        for station in range(2150, 2191, 2):
            upper = road.at(station)
            lower = road.project(upper.x_m, upper.y_m, near_station_m=2020).point
            separation = hypot(upper.x_m - lower.x_m, upper.y_m - lower.y_m)
            self.assertGreater(separation - (upper.width_m + lower.width_m) / 2, 1.5)

    def test_station_hint_keeps_each_deck_of_the_overpass(self):
        road = self.scene.road
        samples = road.samples
        lower = [(a, b) for a, b in zip(samples, samples[1:]) if 3250 < a.s_m < 3300]
        upper = [(a, b) for a, b in zip(samples, samples[1:]) if 3380 < a.s_m < 3420]
        for a, b in lower:
            for c, d in upper:
                first = _crossing_fraction((a.x_m, a.y_m), (b.x_m, b.y_m), (c.x_m, c.y_m), (d.x_m, d.y_m))
                if first is None:
                    continue
                point = road.at(a.s_m + first * (b.s_m - a.s_m))
                other = road.project(point.x_m, point.y_m, near_station_m=c.s_m).point
                same = road.project(point.x_m, point.y_m, near_station_m=a.s_m).point
                self.assertAlmostEqual(same.s_m, point.s_m, places=4)
                self.assertGreater(abs(other.z_m - same.z_m), 15.0)
                return
        self.fail("Expected a vertically separated road crossing")

    def test_stream_stays_below_all_three_road_crossings(self):
        scene = self.scene
        self.assertEqual(len(scene.stream_crossings_m), 3)
        for crossing, reference in zip(scene.stream_crossings_m, (1300, 1831, 2334)):
            self.assertAlmostEqual(crossing, reference, delta=170)
            road = scene.road.at(crossing)
            stream = min(scene.watercourse, key=lambda p: hypot(p[0] - road.x_m, p[1] - road.y_m))
            self.assertLess(hypot(stream[0] - road.x_m, stream[1] - road.y_m), 5)
            self.assertGreater(road.z_m - stream[2], 2.5)

    def test_stream_profile_blends_between_dem_and_crossing_elevations(self):
        stream = self.scene.watercourse
        for low, high in zip(stream, stream[1:]):
            distance = hypot(high[0] - low[0], high[1] - low[1])
            self.assertGreaterEqual(high[2], low[2])
            self.assertLessEqual(high[2] - low[2], distance * 1.25 + 1e-6)

    def test_terrain_covers_the_road_and_watercourse(self):
        scene = self.scene
        grid = scene.terrain
        xmax = grid.x0_m + grid.spacing_m * (len(grid.heights_m[0]) - 1)
        ymax = grid.y0_m + grid.spacing_m * (len(grid.heights_m) - 1)
        for x, y in [(p.x_m, p.y_m) for p in scene.road.samples] + [p[:2] for p in scene.watercourse]:
            self.assertTrue(grid.x0_m < x < xmax and grid.y0_m < y < ymax)
        heights = [height for row in grid.heights_m for height in row]
        self.assertGreater(max(heights) - min(heights), 250)

    def test_preview_can_start_and_reset_near_any_crossing(self):
        station = self.scene.stream_crossings_m[1] - 22.0
        simulation = MountainSimulation(self.scene.road, small_truck=False, start_station_m=station)
        self.assertAlmostEqual(simulation.truck.s_m, station)
        self.assertAlmostEqual(simulation.truck.z_m, self.scene.road.at(station).z_m)
        simulation.reset()
        self.assertAlmostEqual(simulation.truck.s_m, station)

    def test_calibrated_truck_turns_more_at_the_same_low_speed_and_steering(self):
        road = self.scene.road
        baseline = MountainSimulation(road, small_truck=False, start_station_m=220)
        tianmen = self.scene.driving_simulation(start_station_m=220, recoverable_road_contacts=False)
        for simulation in (baseline, tianmen):
            simulation.truck = replace(simulation.truck, speed_mps=2.0)
        initial_heading = baseline.truck.heading_rad
        controls = MountainDriveInput(1, 0, 1, forward_speed_limit_mps=2.0)
        baseline.step(controls, 0.2)
        tianmen.step(controls, 0.2)
        self.assertIsNone(tianmen.collision)
        baseline_turn = baseline.truck.heading_rad - initial_heading
        self.assertGreater(tianmen.truck.heading_rad - initial_heading, 1.35 * baseline_turn)

    def _follow_hairpin(self, start: float, end: float) -> None:
        road = self.scene.road
        simulation = self.scene.driving_simulation(start_station_m=start, recoverable_road_contacts=False)
        simulation.truck = replace(simulation.truck, speed_mps=2.0)
        axle_offset = simulation.rear_axle_to_center_m
        wheelbase = simulation.wheelbase_m
        maximum_angle = atan(wheelbase / simulation.turn_radius_m)
        for _ in range(500):
            truck = simulation.truck
            if truck.s_m >= end or simulation.collision is not None:
                break
            rear_x = truck.x_m - axle_offset * cos(truck.heading_rad)
            rear_y = truck.y_m - axle_offset * sin(truck.heading_rad)
            rear_station = road.project(rear_x, rear_y, near_station_m=truck.s_m).point.s_m
            target = road.at(rear_station + 6.0)
            dx, dy = target.x_m - rear_x, target.y_m - rear_y
            curvature = 2 * sin(atan2(dy, dx) - truck.heading_rad) / hypot(dx, dy)
            steering = atan(curvature * wheelbase) / maximum_angle
            controls = MountainDriveInput(1, 0, max(-1, min(1, steering)), forward_speed_limit_mps=2.0)
            simulation.step(controls, 0.12)
        self.assertIsNone(simulation.collision, f"s={simulation.truck.s_m:.1f} m")
        self.assertGreaterEqual(simulation.truck.s_m, end)
        self.assertFalse(simulation.truck.reversing)

    def test_loaded_truck_can_drive_through_first_hairpin_without_reversing(self):
        self._follow_hairpin(220, 300)

    def test_loaded_truck_can_climb_other_tight_hairpins_at_low_speed(self):
        for start, end in (
            (352, 415), (620, 674), (720, 788), (878, 948), (1003, 1080), (1532, 1600), (2070, 2148),
            (2548, 2610), (2637, 2725), (3120, 3228), (3248, 3300), (3317, 3387), (3738, 3805), (3956, 4020),
        ):
            with self.subTest(start=start):
                self._follow_hairpin(start, end)
