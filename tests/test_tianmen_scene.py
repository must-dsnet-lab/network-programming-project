import unittest
from math import hypot

from rover.core.mountain_simulation import MountainSimulation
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

    def test_station_hint_keeps_each_deck_of_the_overpass(self):
        road = self.scene.road
        samples = road.samples
        lower = [(a, b) for a, b in zip(samples, samples[1:]) if 3200 < a.s_m < 3280]
        upper = [(a, b) for a, b in zip(samples, samples[1:]) if 3310 < a.s_m < 3390]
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
