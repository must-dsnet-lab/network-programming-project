import unittest
from dataclasses import replace
from math import cos, radians, sin

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.desktop.mountain_mirrors import draw_mirrors, driver_view, side_clearances
from rover.desktop.mountain_view import _Camera, _road_scene, _truck_faces


class TestMountainMirrors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.road = prototype_road()

    def test_driver_eye_and_focus_turn_with_the_cab_even_in_reverse_gear(self):
        point = self.road.at(87.0)
        for reverse_heading in (False, True):
            with self.subTest(reverse_heading=reverse_heading):
                truck = _at_road_point(point, 0.0, LARGE_TRUCK, reverse=reverse_heading)
                truck = replace(truck, pitch_rad=radians(3.0))
                eye, target = driver_view(truck)
                self.assertEqual(driver_view(replace(truck, reversing=True)), (eye, target))
                forward = (cos(truck.heading_rad), sin(truck.heading_rad))
                left = (-forward[1], forward[0])
                eye_offset = (eye[0] - truck.x_m, eye[1] - truck.y_m)
                self.assertGreater(sum(a * b for a, b in zip(eye_offset, forward)), 2.5)
                self.assertGreater(sum(a * b for a, b in zip(eye_offset, left)), 0.3)
                self.assertGreater(eye[2] - truck.z_m, 2.5)
                self.assertGreater(sum((target[i] - eye[i]) * forward[i] for i in (0, 1)), 12.0)

    def test_clearances_use_vehicle_sides_and_full_footprint(self):
        point = self.road.at(9.0)
        uphill = _at_road_point(point, -0.95, LARGE_TRUCK)
        downhill = _at_road_point(point, -0.95, LARGE_TRUCK, reverse=True)
        left, right = side_clearances(self.road, uphill)
        self.assertAlmostEqual(left, 2.10, places=2)
        self.assertAlmostEqual(right, 0.20, places=2)
        downhill_left, downhill_right = side_clearances(self.road, downhill)
        self.assertAlmostEqual(downhill_left, right)
        self.assertAlmostEqual(downhill_right, left)
        self.assertEqual(side_clearances(self.road, replace(uphill, reversing=True)), (left, right))
        self.assertEqual(side_clearances(self.road, replace(uphill, heading_rad=radians(8.0)))[1], 0.0)

    def test_real_scene_images_change_as_truck_moves_both_ways(self):
        sections, _ = _road_scene(self.road)
        terrain = [face for _, faces in sections for face in faces]
        for reverse_heading in (False, True):
            with self.subTest(reverse_heading=reverse_heading):
                before, after = (
                    self._render(terrain, _at_road_point(self.road.at(s), -0.60, LARGE_TRUCK, reverse=reverse_heading))
                    for s in (57.0, 63.0)
                )
                for x in (49, 635):
                    before_view = before.copy(x, 187, 72, 57)
                    after_view = after.copy(x, 187, 72, 57)
                    self.assertNotEqual(before_view, after_view)

    def test_glass_shows_the_truck_body_and_both_cameras_face_rearward(self):
        for reverse_heading in (False, True):
            with self.subTest(reverse_heading=reverse_heading):
                truck = _at_road_point(self.road.at(85.0), 0.0, LARGE_TRUCK, reverse=reverse_heading)
                views = []

                def capture(eye, target, width, height):
                    views.append((eye, target))
                    return _Camera(eye, target, width, height)

                body = self._render([], truck, capture)
                empty = self._render([], truck, include_body=False)
                forward = (cos(truck.heading_rad), sin(truck.heading_rad))
                left = (-forward[1], forward[0])
                self.assertEqual(len(views), 2)
                for x, side, (eye, target) in zip((46, 628), (1, -1), views):
                    aim = (target[0] - eye[0], target[1] - eye[1])
                    self.assertLess(sum(a * b for a, b in zip(aim, forward)), -12.0)
                    self.assertGreater(side * sum(a * b for a, b in zip(aim, left)), 2.0)
                    self.assertNotEqual(body.copy(x, 181, 80, 75), empty.copy(x, 181, 80, 75))

    def test_mirror_flips_horizontal_projection_and_clips_it_to_the_glass(self):
        class AsymmetricCamera:
            def __init__(self, eye, target, width, height):
                self.height = height

            def draw(self, painter, faces):
                painter.fillRect(QRectF(-30, self.height / 2, 40, 10), QColor("#fe37a8"))

        truck = _at_road_point(self.road.at(39.0), 0, LARGE_TRUCK)
        image = self._render([], truck, AsymmetricCamera)
        for left, right in ((33, 140), (620, 727)):
            pink = [x for x in range(left, right) if image.pixelColor(x, 222).name() == "#fe37a8"]
            self.assertGreaterEqual(len(pink), 4)
            self.assertGreater(min(pink), right - 21)
        self.assertNotEqual(image.pixelColor(158, 222).name(), "#fe37a8")

    def _render(self, terrain, truck, camera_factory=_Camera, *, include_body=True):
        image = QImage(760, 480, QImage.Format.Format_RGB32)
        image.fill(QColor("#ffffff"))
        faces = terrain + _truck_faces(truck, small=False, loaded=True) if include_body else terrain
        with QPainter(image) as painter:
            draw_mirrors(painter, image.width(), image.height(), self.road, truck, faces, camera_factory)
        return image
