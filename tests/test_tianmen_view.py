import unittest
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import MountainSimulation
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
