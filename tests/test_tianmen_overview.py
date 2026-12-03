import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import MountainSimulation
from rover.desktop.mountain_view import MountainWindow
from tests.qt_fixture import dispose_widget
from tests.test_tianmen_view import world_fixture


class TestTianmenOverview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        scene = world_fixture()
        self.window = MountainWindow(MountainSimulation(scene.road, small_truck=False), tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, self.window)

    def _drag(self, button, delta):
        start = QPoint(420, 250)
        QTest.mousePress(self.window, button, pos=start)
        QTest.mouseMove(self.window, start + delta)
        QTest.mouseRelease(self.window, button, pos=start + delta)

    def _wheel(self, steps=1):
        event = QWheelEvent(
            QPointF(420, 250), QPointF(420, 250), QPoint(), QPoint(0, 120 * steps), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        )
        QApplication.sendEvent(self.window, event)

    def test_right_drag_orbits_the_overview_and_survives_v_toggle(self):
        initial = self.window._camera()
        self._drag(Qt.MouseButton.RightButton, QPoint(75, 40))
        moved = self.window._camera()
        self.assertNotEqual(moved.forward, initial.forward)
        self.assertNotEqual(moved.eye[2], initial.eye[2])

        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertFalse(self.window._overhead)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self.window._camera().eye, moved.eye)

    def test_left_drag_pans_and_wheel_zooms_until_reset(self):
        self._drag(Qt.MouseButton.RightButton, QPoint(60, 0))
        pivot = self.window._camera()
        self._drag(Qt.MouseButton.LeftButton, QPoint(75, -25))
        panned = self.window._camera()
        self.assertNotEqual(panned.eye, pivot.eye)
        for before, after in zip(pivot.forward, panned.forward):
            self.assertAlmostEqual(before, after)

        self._wheel()
        self.assertGreater(self.window._camera().focal_length, panned.focal_length)

        QTest.keyClick(self.window, Qt.Key.Key_C)
        self.assertTrue(self.window._overhead)
        scene = world_fixture()
        fresh = MountainWindow(MountainSimulation(scene.road, small_truck=False), tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, fresh)
        self.assertEqual(self.window._camera().eye, fresh._camera().eye)
        self.assertEqual(self.window._camera().focal_length, fresh._camera().focal_length)

    def test_zoom_reaches_more_than_twice_the_previous_maximum(self):
        initial = self.window._camera().focal_length
        for _ in range(30):
            self._wheel()
        self.assertGreaterEqual(self.window._camera().focal_length, initial * 12)
        limit = self.window._camera().focal_length
        self._wheel()
        self.assertEqual(self.window._camera().focal_length, limit)

    def test_wheel_uses_cached_pixels_until_it_settles(self):
        initial = self.window.grab().toImage()
        cached = self.window._overview_image
        for _ in range(4):
            self._wheel()
            preview = self.window.grab().toImage()
            self.assertIs(self.window._overview_image, cached)
            self.assertNotEqual(preview, initial)

        QTest.qWait(200)
        self.window.grab()
        settled = self.window._overview_image
        self.assertIsNot(settled, cached)
        for _ in range(10):
            self._wheel(-1)
            self.window.grab()
            self.assertIs(self.window._overview_image, settled)
        self.assertEqual(self.window._overview_zoom, 0.5)
        QTest.qWait(200)
        self.window.grab()
        self.assertIs(self.window._overview_image, settled)

    def test_static_layer_is_rebuilt_when_the_overview_camera_moves(self):
        self.window.grab()
        cached = self.window._overview_image
        self.assertIsNotNone(cached)
        self.window.grab()
        self.assertIs(self.window._overview_image, cached)

        self._drag(Qt.MouseButton.LeftButton, QPoint(85, 30))
        self.window.grab()
        self.assertIsNot(self.window._overview_image, cached)

    def test_drag_projects_the_moving_camera_at_preview_detail_then_sharpens(self):
        self.window.grab()
        static = self.window._overview_image
        start = QPoint(420, 250)
        QTest.mousePress(self.window, Qt.MouseButton.RightButton, pos=start)
        QTest.mouseMove(self.window, start + QPoint(40, 20))
        first = self.window.grab().toImage()
        moving = self.window._overview_image
        self.assertTrue(moving.preview)
        QTest.mouseMove(self.window, start + QPoint(80, 40))
        second = self.window.grab().toImage()
        self.assertNotEqual(first, second)
        self.assertIsNot(self.window._overview_image, moving)
        self.assertTrue(self.window._overview_image.preview)

        QTest.mouseRelease(self.window, Qt.MouseButton.RightButton, pos=start + QPoint(80, 40))
        self.window.grab()
        self.assertTrue(self.window._overview_image.preview)
        QTest.qWait(200)
        self.window.grab()
        self.assertFalse(self.window._overview_image.preview)
        self.assertIsNot(self.window._overview_image, static)
