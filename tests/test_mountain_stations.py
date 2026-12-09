import unittest
from dataclasses import replace
from math import cos, hypot, radians, sin
from unittest.mock import patch

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_stations import delivery_station_faces
from rover.desktop.mountain_view import MountainWindow, _Camera, _Face, _road_scene, _truck_faces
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

    def test_station_scenery_stays_outside_the_paved_turning_space(self):
        for key in ("short", "medium", "long"):
            with self.subTest(route=key):
                _, sim = build_delivery(key)
                road = sim.road
                centers = sim.delivery.start_m, sim.delivery.end_m
                deepest_m, station_m = 0.0, 0.0
                for face in delivery_station_faces(road, sim.delivery, _Face):
                    if face.depth_bias == -0.28:
                        continue  # Painted pavement guides intentionally sit inside the road.
                    near = min(centers, key=lambda s: hypot(
                        road.at(s).x_m - face.vertices[0][0], road.at(s).y_m - face.vertices[0][1]))
                    for first, second in zip(face.vertices, face.vertices[1:] + face.vertices[:1]):
                        for weight in (0.0, 0.25, 0.5, 0.75):
                            x, y, z = (a + weight * (b - a) for a, b in zip(first, second))
                            projection = road.project(x, y, near_station_m=near)
                            if not -0.02 < z - projection.point.z_m < 5.0:
                                continue
                            right, left = road.bounds(projection.point.s_m)
                            intrusion_m = min(projection.lateral_m - right, left - projection.lateral_m)
                            if intrusion_m > deepest_m:
                                deepest_m, station_m = intrusion_m, projection.point.s_m
                self.assertLessEqual(deepest_m, 0.07, f"station scenery enters the road at {station_m:.1f} m")

    def test_delivery_bay_thresholds_mark_the_refuge_without_crossing_a_travel_lane(self):
        _, sim = build_delivery("short")
        road = sim.road
        lower, upper = sim.delivery.station_zone(worksite=False)
        zones = ((lower, upper, "#767052"),)
        sections, _ = _road_scene(road, zones, terrain_backed=True, mark_bay_thresholds=True)
        thresholds = [
            (station, face) for station, faces in sections for face in faces
            if face.color == QColor("#f5cf8d")
        ]
        self.assertEqual([station for station, _ in thresholds], [road.bay_start_m, road.bay_end_m])
        practice_sections, _ = _road_scene(road, zones, terrain_backed=True)
        self.assertFalse(any(face.color == QColor("#f5cf8d") for _, faces in practice_sections for face in faces))
        for station, face in thresholds:
            for x, y, _ in face.vertices:
                projection = road.project(x, y, near_station_m=station)
                right, _ = road.bounds(projection.point.s_m)
                self.assertGreater(projection.lateral_m, right)
                self.assertLess(projection.lateral_m, -projection.point.width_m / 2)

    def test_moving_camera_keeps_station_boundary_visible_against_the_road(self):
        scene, sim = build_delivery("short")
        for worksite in (False, True):
            near, far = sim.delivery.station_zone(worksite=worksite)
            sections, _ = _road_scene(scene.road, ((near, far, "#767052"),), terrain_backed=True)
            for station in (near, far):
                point = scene.road.at(station)
                x, y = point.offset_xy(2.0)
                faces = [face for s, section in sections if abs(s - station) < 6 for face in section]
                for yaw in (-55.0, 0.0, 55.0, 145.0, 180.0, 245.0):
                    with self.subTest(station=station, yaw=yaw):
                        heading = point.heading_rad + radians(yaw)
                        eye = (x - 3.0 * cos(heading), y - 3.0 * sin(heading), point.z_m + 2.7)
                        camera = _Camera(eye, (x, y, point.z_m), 800, 480)
                        image = QImage(800, 480, QImage.Format.Format_RGB32)
                        image.fill(0)
                        with QPainter(image) as painter:
                            camera.draw(painter, faces, clip_screen=True)
                        self.assertEqual(image.pixelColor(400, 240), QColor("#e8c88e"))

    def test_station_buildings_grow_from_supply_store_to_main_depot(self):
        for key, minimum_roof_span_m in (("short", 10.0), ("medium", 14.0), ("long", 21.0)):
            with self.subTest(route=key):
                _, sim = build_delivery(key)
                station = sim.road.at(sim.delivery.start_m)
                faces = delivery_station_faces(sim.road, sim.delivery, _Face)
                roofs = [face for face in faces if all(vertex[2] >= station.z_m + 3.0
                         and hypot(vertex[0] - station.x_m, vertex[1] - station.y_m) < 45
                         for vertex in face.vertices)]
                span = max((hypot(a[0] - b[0], a[1] - b[1]) for face in roofs
                            for a in face.vertices for b in face.vertices), default=0.0)
                self.assertGreaterEqual(span, minimum_roof_span_m)

    def test_each_delivery_load_has_its_own_visible_geometry_and_an_open_bed(self):
        _, sim = build_delivery("short")
        truck = replace(_at_road_point(sim.road.at(sim.delivery.start_m), 0.0, LARGE_TRUCK),
                        x_m=0.0, y_m=0.0, z_m=0.0, heading_rad=0.0, pitch_rad=0.0)
        samples = set()
        for material in ("short", "medium", "long"):
            with self.subTest(material=material):
                kwargs = dict(small=False, cargo_route_key=material)
                empty = _truck_faces(truck, loaded=False, **kwargs)
                loaded = _truck_faces(truck, loaded=True, **kwargs)
                added = [face for face in loaded if face not in empty]
                self.assertGreaterEqual(len(added), 12)
                samples.add(tuple((face.vertices, face.color.name()) for face in added))
                for face in empty:
                    x, y, z = zip(*face.vertices)
                    self.assertFalse(min(x) < -2.0 and max(x) > 0.0
                                     and min(y) < -0.8 and max(y) > 0.8 and min(z) > 1.4)
        self.assertEqual(len(samples), 3)

    def test_near_box_wall_occludes_cement_bags_from_an_oblique_view(self):
        _, sim = build_delivery("short")
        truck = replace(sim.vehicle("A").truck, x_m=0, y_m=0, z_m=0, heading_rad=0, pitch_rad=0)
        camera = _Camera((-8.0, 10.0, 5.1), (-0.75, 0.0, 1.5), 720, 420)
        frames = []
        for loaded in (False, True):
            image = QImage(720, 420, QImage.Format.Format_RGB32)
            image.fill(0)
            with QPainter(image) as painter:
                camera.draw(painter, _truck_faces(truck, small=False, loaded=loaded, cargo_route_key="short"))
            frames.append(image)

        # The same outer-wall points should look identical whether the load behind them is present or absent.
        for index in range(46):
            for row in range(12):
                point = (-4.4 + index * .10, truck.dimensions.width_m / 2, 1.36 + row * .045)
                x, y, depth = camera.to_camera_space(point)
                pixel = (round(camera.center_x + x * camera.focal_length / depth),
                         round(camera.center_y - y * camera.focal_length / depth))
                self.assertEqual(frames[0].pixel(*pixel), frames[1].pixel(*pixel), pixel)
