import unittest
from math import atan, atan2, cos, hypot, remainder, sin, tau

from rover.core.mountain_simulation import MountainDriveInput, _footprint
from rover.core.tianmen_scene import tianmen_scene


class TestTianmenCoach(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = tianmen_scene(coach=True)

    def test_coach_and_truck_keep_separate_footprints_and_road_widths(self):
        truck_scene = tianmen_scene()
        self.assertTrue(self.scene.coach)
        self.assertFalse(truck_scene.coach)
        self.assertEqual(len(self.scene.stream_crossings_m), 3)
        for station in (0, 239, 768, 1835, 3320, 4200):
            coach_point = self.scene.road.at(station)
            truck_point = truck_scene.road.project(coach_point.x_m, coach_point.y_m, near_station_m=station).point
            self.assertAlmostEqual(coach_point.x_m, truck_point.x_m)
            self.assertAlmostEqual(coach_point.y_m, truck_point.y_m)
            self.assertAlmostEqual(coach_point.z_m, truck_point.z_m)
            self.assertAlmostEqual(coach_point.width_m, 6.0)
            self.assertAlmostEqual(truck_point.width_m, 6.8)
        self.assertGreater(self.scene.road.at(self.scene.road.length_m - 15).width_m, 20)

        coach = self.scene.driving_simulation()
        truck = truck_scene.driving_simulation()
        for sim, length, width in ((coach, 7.045, 2.05), (truck, 8.557013511657715, 2.53940486907959)):
            corners = _footprint(sim.truck)
            self.assertAlmostEqual(hypot(corners[0][0] - corners[1][0], corners[0][1] - corners[1][1]), length)
            self.assertAlmostEqual(hypot(corners[1][0] - corners[2][0], corners[1][1] - corners[2][1]), width)
        self.assertAlmostEqual(coach.wheelbase_m, 3.935)
        self.assertAlmostEqual(coach.rear_axle_to_center_m, 7.045 / 2 - 1.975)
        coach.reset()
        self.assertAlmostEqual(coach.truck.dimensions.length_m, 7.045)

    def test_reference_hairpins_change_curvature_progressively(self):
        road = self.scene.road
        for start, end in ((1526, 1583), (3250, 3310)):
            with self.subTest(start_m=start):
                curvature = [remainder(road.at(s + 1).heading_rad - road.at(s).heading_rad, tau)
                             for s in range(start, end)]
                self.assertLess(max(abs(b - a) for a, b in zip(curvature, curvature[1:])), 0.025)
                self.assertLessEqual(max(map(abs, curvature)), 1 / 9.0)

    def test_coach_can_cross_representative_hairpins_at_the_practice_speed(self):
        road = self.scene.road
        for start, destination in ((220, 300), (720, 788), (1532, 1600), (2637, 2725), (3248, 3300), (3956, 4020)):
            with self.subTest(start_m=start):
                sim = self.scene.driving_simulation(start_station_m=start, recoverable_road_contacts=False)
                maximum_angle = atan(sim.wheelbase_m / sim.turn_radius_m)
                for _ in range(600):
                    truck = sim.truck
                    if truck.s_m >= destination or sim.collision is not None:
                        break
                    rear_x = truck.x_m - sim.rear_axle_to_center_m * cos(truck.heading_rad)
                    rear_y = truck.y_m - sim.rear_axle_to_center_m * sin(truck.heading_rad)
                    rear = road.project(rear_x, rear_y, near_station_m=truck.s_m).point
                    target = road.at(rear.s_m + 6.0)
                    dx, dy = target.x_m - rear_x, target.y_m - rear_y
                    curvature = 2 * sin(atan2(dy, dx) - truck.heading_rad) / hypot(dx, dy)
                    steering = atan(curvature * sim.wheelbase_m) / maximum_angle
                    sim.step(MountainDriveInput(1, 0, max(-1, min(1, steering)), forward_speed_limit_mps=14 / 3.6), 0.12)
                self.assertIsNone(sim.collision, f"s={sim.truck.s_m:.1f} m")
                self.assertGreaterEqual(sim.truck.s_m, destination)
                self.assertFalse(sim.truck.reversing)
