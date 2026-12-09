import unittest
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_view import MountainWindow, _Camera
from tests.qt_fixture import dispose_widget


class TestDeliveryStationScenery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_each_itinerary_has_distinct_pickup_and_dropoff_signs(self):
        for route in ("short", "medium", "long"):
            with self.subTest(route=route):
                scene, sim = build_delivery(route)
                window = MountainWindow(sim, tianmen=scene, animate=False)
                self.addCleanup(dispose_widget, window)
                boards = [face for face in window._world_faces if getattr(face, "image", None) is not None]
                self.assertEqual(len(boards), 4)
                pickup, dropoff = boards[0].image, boards[-1].image
                self.assertFalse(pickup.isNull() or dropoff.isNull())
                self.assertNotEqual(pickup, dropoff)
                for board in boards:
                    for x, y, _ in board.vertices:
                        station = min((sim.delivery.start_m, sim.delivery.end_m),
                                      key=lambda s: (sim.road.at(s).x_m - x)**2 + (sim.road.at(s).y_m - y)**2)
                        point = sim.road.project(x, y, near_station_m=station)
                        right, left = sim.road.bounds(point.point.s_m)
                        self.assertFalse(right < point.lateral_m < left, "station board overhangs the paved road")

    def test_cab_paints_the_approaching_worksite_sign(self):
        scene, sim = build_delivery("short")
        vehicle = sim.vehicle("A")
        truck = _at_road_point(sim.road.at(sim.delivery.end_m - 36), -2.0, LARGE_TRUCK)
        sim._vehicles["A"] = replace(vehicle, truck=truck)
        window = MountainWindow(sim, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        QTest.keyClick(window, Qt.Key.Key_F)
        calls = []

        def record_sign(camera, painter, image, polygon):
            calls.append(polygon.boundingRect())
            original(camera, painter, image, polygon)

        original = getattr(_Camera, "_draw_face_image", None)
        self.assertIsNotNone(original, "3D station signs need perspective rendering")
        with patch.object(_Camera, "_draw_face_image", record_sign):
            self.assertFalse(window.grab().isNull())
        self.assertTrue(any(box.intersects(QRectF(window.rect())) and box.width() >= 45 for box in calls))
