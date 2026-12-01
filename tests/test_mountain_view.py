import unittest
from dataclasses import replace

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import MountainSimulation
from rover.desktop.mountain_view import MountainWindow
from tests.qt_fixture import dispose_widget


class TestMountainView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.simulation = MountainSimulation(loaded=True, small_truck=True)
        self.window = MountainWindow(self.simulation, animate=False)
        self.window.resize(960, 600)
        self.window.show()
        self.addCleanup(dispose_widget, self.window)

    def test_pedal_keys_drive_and_brake_the_simulation(self):
        start = self.simulation.truck.s_m
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(60):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertGreater(self.simulation.truck.s_m, start)
        self.assertGreater(self.simulation.truck.speed_mps, 0.0)

        QTest.keyPress(self.window, Qt.Key.Key_Down)
        for _ in range(60):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Down)
        self.assertEqual(self.simulation.truck.speed_mps, 0.0)

    def test_left_and_right_keys_turn_in_opposite_directions(self):
        before = self.simulation.truck.heading_rad
        for key, direction in ((Qt.Key.Key_A, 1), (Qt.Key.Key_Right, -1)):
            with self.subTest(key=key):
                QTest.keyPress(self.window, Qt.Key.Key_Up)
                QTest.keyPress(self.window, key)
                for _ in range(20):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, key)
                QTest.keyRelease(self.window, Qt.Key.Key_Up)
                self.assertGreater(direction * (self.simulation.truck.heading_rad - before), 0)
                QTest.keyClick(self.window, Qt.Key.Key_R)

    def test_fast_steering_tap_keeps_the_heading_change_small(self):
        truck = self.simulation.truck
        x, y = self.simulation.road.at(truck.s_m).offset_xy(-0.35)
        self.simulation.truck = replace(truck, x_m=x, y_m=y, lateral_m=-0.35, speed_mps=5.0)
        QTest.keyPress(self.window, Qt.Key.Key_A)
        for _ in range(10):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_A)
        self.assertIsNone(self.simulation.collision)
        turn = self.simulation.truck.heading_rad - truck.heading_rad
        self.assertGreater(turn, 0.0)
        self.assertLess(turn, 0.04)

    def test_reset_restores_start_and_clears_held_input(self):
        start = self.simulation.truck
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        for _ in range(30):
            self.window.advance_frame()
        self.assertNotEqual(self.simulation.truck, start)
        QTest.keyClick(self.window, Qt.Key.Key_R)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier, "", True)
        self.app.sendEvent(self.window, repeat)
        for _ in range(30):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
        self.assertEqual(self.simulation.truck, start)
        self.assertTrue(self.simulation.loaded)
        self.assertIsNotNone(self.simulation.oncoming)

    def test_view_key_switches_the_3d_scene(self):
        chase = self.window.grab().toImage().copy(200, 160, 560, 320)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        overview = self.window.grab().toImage().copy(200, 160, 560, 320)
        for image in (chase, overview):
            sample_colors = {
                image.pixel(x, y)
                for y in range(0, image.height(), 8)
                for x in range(0, image.width(), 8)
            }
            self.assertGreater(len(sample_colors), 12)
        self.assertNotEqual(chase, overview)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self.window.grab().toImage().copy(200, 160, 560, 320), chase)
