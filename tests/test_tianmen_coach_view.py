import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import MountainSimulation
from rover.desktop.mountain_view import MountainWindow
from tests.qt_fixture import dispose_widget
from tests.test_tianmen_view import world_fixture


class TestTianmenCoachView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        scene = world_fixture()
        scene.coach = True
        self.simulation = MountainSimulation(scene.road, small_truck=False)
        self.window = MountainWindow(self.simulation, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, self.window)

    def test_forward_and_turn_work_without_shift_or_up(self):
        self.assertFalse(self.window._overhead)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        QTest.keyPress(self.window, Qt.Key.Key_Left)
        for _ in range(10):
            controls = self.window._driver_input("A", self.simulation.truck)
        self.assertGreater(controls.throttle, 0.0)
        self.assertGreater(controls.steering, 0.75)
        self.assertLess(controls.forward_speed_limit_mps, 10 / 3.6)

        QTest.keyRelease(self.window, Qt.Key.Key_Left)
        for _ in range(12):
            controls = self.window._driver_input("A", self.simulation.truck)
        self.assertEqual(controls.steering, 0.0)
        self.assertAlmostEqual(controls.forward_speed_limit_mps, 14 / 3.6)

    def test_cab_can_be_used_without_virtual_steering_wheel(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        with patch("rover.desktop.mountain_cab._draw_wheel") as draw_wheel:
            self.window.grab()
        draw_wheel.assert_not_called()
        self.assertIn("←/→", self.window._cab_hint())
