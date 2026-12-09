import unittest
from unittest.mock import patch

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from examples.demo_mountain_prototype import main
from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_mirrors import draw_mirrors
from rover.desktop.mountain_view import MountainWindow, _Camera
from tests.qt_fixture import dispose_widget


class TestMountainGpuDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_delivery_entry_accepts_an_explicit_renderer(self):
        with (
            patch("sys.argv", ["demo", "--delivery", "--renderer", "gpu"]),
            patch("rover.desktop.mountain_delivery_session.run_delivery_app", return_value=0) as launch,
        ):
            self.assertEqual(main(), 0)
        launch.assert_called_once_with(render_backend="gpu")

    def test_automatic_renderer_uses_software_on_an_offscreen_platform(self):
        scene, sim = build_delivery("short")
        with patch.object(QApplication, "platformName", return_value="offscreen"):
            view = MountainWindow(sim, tianmen=scene, animate=False, render_backend="auto")
        self.addCleanup(dispose_widget, view)
        self.assertEqual(view.render_backend, "software")
        self.assertIsNone(view.gpu_view)

    def test_native_mirror_draws_four_cameras_in_the_existing_glass_rectangles(self):
        road = prototype_road()
        truck = _at_road_point(road.at(39), 0.0, LARGE_TRUCK)
        image = QImage(760, 480, QImage.Format.Format_RGB32)
        seen = []

        def draw_scene(_painter, glass, camera):
            seen.append((glass.x(), glass.y(), camera.width, camera.height))

        with QPainter(image) as painter:
            draw_mirrors(painter, 760, 480, road, truck, (), _Camera, draw_scene=draw_scene)

        self.assertEqual(len(seen), 4)
        self.assertEqual(seen[0][2:], seen[2][2:])
        self.assertEqual(seen[1][2:], seen[3][2:])
        self.assertLess(seen[0][0], seen[2][0])
        self.assertLess(seen[0][1], seen[1][1])
        self.assertGreater(seen[0][3], seen[1][3])
