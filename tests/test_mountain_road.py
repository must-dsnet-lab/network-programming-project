import math
import unittest
from rover.core.mountain_road import prototype_road


class TestMountainRoad(unittest.TestCase):
    def setUp(self):
        self.road = prototype_road(narrow=True)

    def test_practice_width_changes_only_the_bend(self):
        practice = prototype_road()
        for station_m in (4.0, 85.0, 130.0):
            with self.subTest(station_m=station_m):
                self.assertEqual(practice.bounds(station_m), self.road.bounds(station_m))
        self.assertAlmostEqual(practice.at(54.0).width_m, 6.20)
        self.assertAlmostEqual(self.road.at(54.0).width_m, 5.18)
        for old, new in zip(self.road.samples, practice.samples, strict=True):
            self.assertEqual((old.x_m, old.y_m, old.z_m), (new.x_m, new.y_m, new.z_m))

    def test_samples_cover_entire_route_at_meter_spacing(self):
        self.assertGreaterEqual(self.road.length_m, 100.0)
        self.assertLessEqual(self.road.length_m, 150.0)
        self.assertEqual(self.road.samples[0].s_m, 0.0)
        self.assertEqual(self.road.samples[-1].s_m, self.road.length_m)
        for previous, current in zip(self.road.samples, self.road.samples[1:]):
            distance_m = current.s_m - previous.s_m
            self.assertGreater(distance_m, 0.0)
            self.assertLessEqual(distance_m, 1.0)
            self.assertAlmostEqual(
                math.hypot(current.x_m - previous.x_m, current.y_m - previous.y_m),
                distance_m,
                delta=0.001,
            )

    def test_station_clamps_to_endpoints_and_interpolates_inside(self):
        self.assertEqual(self.road.at(-20.0), self.road.samples[0])
        self.assertEqual(self.road.at(1000.0), self.road.samples[-1])

        point = self.road.at(36.4)
        before, after = self.road.at(36.0), self.road.at(37.0)
        self.assertEqual(point.s_m, 36.4)
        for coordinate in ("x_m", "y_m", "z_m", "heading_rad"):
            with self.subTest(coordinate=coordinate):
                self.assertAlmostEqual(
                    getattr(point, coordinate),
                    0.6 * getattr(before, coordinate) + 0.4 * getattr(after, coordinate),
                )

    def test_project_recovers_signed_offset_and_continuous_station(self):
        point = self.road.at(35.45)
        normal_x = -math.sin(point.heading_rad)
        normal_y = math.cos(point.heading_rad)

        for lateral_m in (-1.2, 0.0, 1.7):
            with self.subTest(lateral_m=lateral_m):
                x_m, y_m = point.offset_xy(lateral_m)
                self.assertAlmostEqual(x_m, point.x_m + lateral_m * normal_x)
                self.assertAlmostEqual(y_m, point.y_m + lateral_m * normal_y)
                projection = self.road.project(x_m, y_m)
                self.assertAlmostEqual(projection.point.s_m, point.s_m, delta=0.01)
                self.assertAlmostEqual(projection.lateral_m, lateral_m, delta=0.002)

        self.assertEqual(self.road.project(-20.0, 1.0).point.s_m, 0.0)

    def test_rounded_bend_has_room_for_truck_and_smaller_vehicle(self):
        heading = [point.heading_rad for point in self.road.samples]
        self.assertGreater(max(heading) - min(heading), math.radians(45.0))
        for previous, current in zip(self.road.samples, self.road.samples[1:]):
            heading_change = abs(math.remainder(current.heading_rad - previous.heading_rad, math.tau))
            self.assertLessEqual(heading_change, (current.s_m - previous.s_m) / 16.0)
            self.assertGreaterEqual(current.width_m, 4.90)
            self.assertLess(current.width_m, 5.20)

        for station_m in range(7, int(self.road.length_m) - 6):
            point = self.road.at(station_m)
            intervals = []
            for length_m, width_m, lateral_m in ((9.243, 2.60, -1.00), (4.92, 1.80, 1.35)):
                x_m, y_m = point.offset_xy(lateral_m)
                forward_x = math.cos(point.heading_rad)
                forward_y = math.sin(point.heading_rad)
                projected_laterals = []
                for longitude in (-length_m / 2.0, length_m / 2.0):
                    for lateral in (-width_m / 2.0, width_m / 2.0):
                        projection = self.road.project(
                            x_m + longitude * forward_x - lateral * forward_y,
                            y_m + longitude * forward_y + lateral * forward_x,
                        )
                        right_edge, left_edge = self.road.bounds(projection.point.s_m)
                        self.assertLessEqual(right_edge, projection.lateral_m)
                        self.assertGreaterEqual(left_edge, projection.lateral_m)
                        projected_laterals.append(projection.lateral_m)
                intervals.append((
                    min(lateral_m - width_m / 2.0, *projected_laterals),
                    max(lateral_m + width_m / 2.0, *projected_laterals),
                ))
            with self.subTest(station_m=station_m):
                self.assertGreater(intervals[1][0], intervals[0][1])

    def test_level_bay_widens_outer_side_with_tapered_ends(self):
        start = self.road.bay_start_m
        end = self.road.bay_end_m
        middle = (start + end) / 2.0
        self.assertGreaterEqual(end - start, 18.0)
        for station_m in (start, middle, end):
            self.assertAlmostEqual(self.road.at(station_m).z_m, self.road.at(start).z_m)
            outer, inner = self.road.bounds(station_m)
            self.assertAlmostEqual(inner, 2.45)
            self.assertAlmostEqual(outer, -5.25)

        self.assertAlmostEqual(self.road.bounds(0.0)[0], -2.45)
        self.assertAlmostEqual(self.road.bounds(self.road.length_m)[0], -2.45)
        self.assertLess(self.road.bounds(start - 0.5)[0], -2.45)
        self.assertLess(self.road.bounds(end + 0.5)[0], -2.45)
        for station_m in (start, end):
            self.assertAlmostEqual(
                self.road.bounds(station_m - 0.01)[0],
                self.road.bounds(station_m + 0.01)[0],
                delta=0.001,
            )

    def test_profile_has_gentle_aprons_and_short_descent(self):
        lower, upper = self.road.samples[0], self.road.samples[-1]
        self.assertAlmostEqual(lower.z_m, self.road.at(5.0).z_m)
        self.assertAlmostEqual(upper.z_m, self.road.at(upper.s_m - 5.0).z_m)
        self.assertGreater(upper.z_m, lower.z_m + 2.0)
        self.assertGreater(self.road.at(self.road.bay_end_m).z_m, upper.z_m + 0.3)
        self.assertLessEqual(
            max(abs(a.z_m - b.z_m) / (b.s_m - a.s_m) for a, b in zip(
                self.road.samples,
                self.road.samples[1:],
            )),
            0.08,
        )
