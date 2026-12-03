import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import MountainSimulation
from rover.core.tianmen_scene import tianmen_scene
from rover.desktop.mountain_view import MountainWindow
from tests.qt_fixture import dispose_widget


def world_fixture():
    road = MountainRoad(
        (
            RoadPoint(0, 0, 0, 4, 0, 6),
            RoadPoint(120, 120, 0, 9, 0, 6),
        ),
        bay_start_m=0,
        bay_end_m=0,
        _bay_extra_width_m=0,
    )
    terrain = SimpleNamespace(
        x0_m=-20,
        y0_m=-60,
        spacing_m=10,
        heights_m=tuple(tuple(0 for _ in range(17)) for _ in range(13)),
    )
    return SimpleNamespace(
        road=road, terrain=terrain, watercourse=((60, -50, 0.35), (60, 50, 0.35)),
        stream_crossings_m=(60,),
    )


class TestTianmenView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_overview_draws_the_road_and_watercourse_from_the_same_scene(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        self.assertTrue(window._overhead)

        image = window.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        pixels = image.constBits().tobytes()
        self.assertIn(bytes((0x50, 0x4B, 0x44, 0xFF)), pixels)
        self.assertIn(bytes((0x83, 0x7E, 0x28, 0xFF)), pixels)

    def test_tianmen_view_supports_cab_chase_and_overview(self):
        scene = world_fixture()
        window = MountainWindow(MountainSimulation(scene.road, small_truck=False), tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)

        QTest.keyClick(window, Qt.Key.Key_F)
        self.assertTrue(window._in_cab())
        self.assertFalse(window.grab().isNull())
        QTest.keyClick(window, Qt.Key.Key_C)
        self.assertFalse(window._overhead)
        self.assertFalse(window._in_cab())
        QTest.keyClick(window, Qt.Key.Key_V)
        self.assertTrue(window._overhead)

    def test_cab_reaches_full_steering_at_hairpin_speed_and_damps_at_road_speed(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        QTest.keyClick(window, Qt.Key.Key_F)
        truck = replace(simulation.truck, speed_mps=4.0)
        with patch("rover.desktop.mountain_view.monotonic_ns", return_value=0) as clock:
            QTest.keyPress(window, Qt.Key.Key_Up)
            QTest.keyPress(window, Qt.Key.Key_Left)
            clock.return_value = 2_000_000_000
            low_speed = window._driver_input("A", truck)
            QTest.keyRelease(window, Qt.Key.Key_Left)
        self.assertEqual(low_speed.steering, 1.0)
        fast = window._driver_input("A", replace(truck, speed_mps=13.3))
        self.assertLess(fast.steering, 0.4)
        with patch("rover.desktop.mountain_cab._draw_steering_readout") as steering_readout:
            window.grab()
        self.assertEqual(steering_readout.call_args.args[2], 720.0)

    def test_steering_taps_use_elapsed_time_even_between_frames_or_during_catchup(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        with patch("rover.desktop.mountain_view.monotonic_ns", return_value=0) as clock:
            QTest.keyPress(window, Qt.Key.Key_Up)
            QTest.keyPress(window, Qt.Key.Key_Left)
            clock.return_value = 12_000_000
            QTest.keyRelease(window, Qt.Key.Key_Left)
            self.assertAlmostEqual(window._driver_input("A", simulation.truck).steering, 0.006)

            clock.return_value = 20_000_000
            QTest.keyPress(window, Qt.Key.Key_Right)
            clock.return_value = 24_000_000
            for _ in range(5):
                self.assertAlmostEqual(window._driver_input("A", simulation.truck).steering, 0.004)
            QTest.keyRelease(window, Qt.Key.Key_Right)
            clock.return_value = 50_000_000
            self.assertAlmostEqual(window._driver_input("A", simulation.truck).steering, 0.004)

    def test_first_speed_band_climbs_a_slope_without_increasing_the_speed_limit(self):
        scene = tianmen_scene()
        for station in (3277, 3300):
            with self.subTest(station=station):
                simulation = scene.driving_simulation(start_station_m=station)
                window = MountainWindow(simulation, tianmen=scene, animate=False)
                self.addCleanup(dispose_widget, window)
                QTest.keyClick(window, Qt.Key.Key_Shift)
                QTest.keyPress(window, Qt.Key.Key_W)
                for _ in range(250):
                    window.advance_frame()
                    self.assertLessEqual(simulation.truck.speed_mps, 6 / 3.6)
                QTest.keyRelease(window, Qt.Key.Key_W)
                self.assertGreater(simulation.truck.s_m, station + 3.0)
                self.assertIsNone(simulation.road_contact_notice)
                self.assertIsNone(simulation.collision)

    def test_steering_taps_use_elapsed_time_without_overview_points(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        window._tianmen_overview_points = ()

        with patch("rover.desktop.mountain_view.monotonic_ns", return_value=0) as clock:
            QTest.keyPress(window, Qt.Key.Key_Up)
            QTest.keyPress(window, Qt.Key.Key_Left)
            clock.return_value = 12_000_000
            QTest.keyRelease(window, Qt.Key.Key_Left)
            self.assertAlmostEqual(window._driver_input("A", simulation.truck).steering, 0.006)

    def test_hairpin_speed_keeps_full_steering_without_world_faces(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        window._world_faces.clear()
        truck = replace(simulation.truck, speed_mps=4.0)

        with patch("rover.desktop.mountain_view.monotonic_ns", return_value=0) as clock:
            QTest.keyPress(window, Qt.Key.Key_Up)
            QTest.keyPress(window, Qt.Key.Key_Left)
            clock.return_value = 2_000_000_000
            self.assertEqual(window._driver_input("A", truck).steering, 1.0)

    def test_first_speed_band_uses_full_pedal_range_without_overview_points(self):
        scene = world_fixture()
        simulation = MountainSimulation(scene.road, small_truck=False)
        window = MountainWindow(simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        window._tianmen_overview_points = ()
        QTest.keyClick(window, Qt.Key.Key_Shift)
        QTest.keyPress(window, Qt.Key.Key_W)
        for _ in range(50):
            controls = window._driver_input("A", simulation.truck)

        self.assertEqual(controls.throttle, 1.0)
        self.assertAlmostEqual(controls.forward_speed_limit_mps, 6 / 3.6)
        self.assertIn("限速档 20%", window._pedal_hint())

    def test_coarse_terrain_is_cut_below_the_road_ribbon(self):
        scene = world_fixture()
        scene.terrain.heights_m = tuple(tuple(20 for _ in row) for row in scene.terrain.heights_m)
        window = MountainWindow(MountainSimulation(scene.road, small_truck=False), tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)

        terrain_on_centerline = {
            z for face in window._world_faces for x, y, z in face.vertices
            if x == 40 and y == 0 and z != scene.road.at(x).z_m and z != scene.road.at(x).z_m + 0.018
        }
        self.assertTrue(terrain_on_centerline)
        self.assertLess(max(terrain_on_centerline), scene.road.at(40).z_m)
