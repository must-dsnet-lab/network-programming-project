import unittest

from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from rover.desktop.mountain_cab import draw_cab, wheel_bounds


class TestMountainCab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def render_cab(self, steering=0.0, **controls):
        image = QImage(760, 480, QImage.Format.Format_RGB32)
        image.fill(QColor("#b2c7c4"))
        with QPainter(image) as painter:
            draw_cab(painter, image.width(), image.height(), steering, draggable=True, **controls)
        return image

    def test_half_left_lock_moves_wheel_center_marker_through_three_quarters_of_a_turn(self):
        bounds = wheel_bounds(760, 480)
        top = (round(bounds.center().x()), round(bounds.top()))
        right = (round(bounds.right()), round(bounds.center().y()))
        centered = self.render_cab()
        half_lock = self.render_cab(steering=0.5)
        self.assertNotEqual(centered.pixel(*top), centered.pixel(*right))
        self.assertEqual(half_lock.pixel(*right), centered.pixel(*top))

    def test_pedal_fill_changes_proportionally_with_throttle(self):
        released = self.render_cab(throttle=0.0, throttle_limit=0.8)
        partial = self.render_cab(throttle=0.3, throttle_limit=0.8)
        increased = self.render_cab(throttle=0.6, throttle_limit=0.8)
        track_y = released.height() - 99

        def changed_columns(image):
            return sum(image.pixel(x, track_y) != released.pixel(x, track_y) for x in range(400, 700))

        short, long = changed_columns(partial), changed_columns(increased)
        self.assertGreater(short, 0)
        self.assertAlmostEqual(long / short, 2.0, delta=0.1)
