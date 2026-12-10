import unittest
from math import cos, sin
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLFramebufferObject
from PySide6.QtWidgets import QApplication


def _rect(depth, color, image=None):
    return SimpleNamespace(
        vertices=((-1.5, 1.5, depth), (1.5, 1.5, depth), (1.5, -1.5, depth), (-1.5, -1.5, depth)),
        color=QColor(color),
        image=image,
    )


def _camera(*, rear=False, size=64):
    sign = -1 if rear else 1
    return SimpleNamespace(
        eye=(0, 0, 6 if rear else 0),
        right=(sign, 0, 0),
        up=(0, 1, 0),
        forward=(0, 0, sign),
        focal_length=size / 2,
        center_x=size / 2,
        center_y=size / 2,
        width=size,
        height=size,
        near_m=0.35,
    )


class MountainGpuRendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        if cls.application.platformName() in {"offscreen", "minimal", "minimalegl"}:
            raise unittest.SkipTest("Use a desktop Qt platform for the native OpenGL context")
        surface_format = QSurfaceFormat()
        surface_format.setVersion(3, 3)
        surface_format.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        surface_format.setDepthBufferSize(24)
        cls.context = QOpenGLContext()
        cls.context.setFormat(surface_format)
        if not cls.context.create():
            raise unittest.SkipTest("OpenGL core context unavailable")
        cls.surface = QOffscreenSurface()
        cls.surface.setFormat(cls.context.format())
        cls.surface.create()
        if not cls.surface.isValid() or not cls.context.makeCurrent(cls.surface):
            raise unittest.SkipTest("OpenGL frame surface unavailable")
        cls.context.doneCurrent()

    @classmethod
    def tearDownClass(cls):
        cls.surface.destroy()

    def setUp(self):
        self.assertTrue(self.context.makeCurrent(self.surface))
        self.addCleanup(self.context.doneCurrent)
        self.fbo = QOpenGLFramebufferObject(64, 64, QOpenGLFramebufferObject.Attachment.Depth)
        self.assertTrue(self.fbo.bind())
        self.addCleanup(self.fbo.release)
        from rover.desktop.mountain_gpu_renderer import GpuRenderer

        self.renderer = GpuRenderer()
        self.addCleanup(self.renderer.release)

    def assertColor(self, x, y, expected):
        color = self.fbo.toImage().pixelColor(x, y)
        self.assertEqual(color.rgb(), QColor(expected).rgb(), color.name())

    def test_depth_keeps_near_face_visible_in_both_upload_orders(self):
        near = _rect(2, "#ff0000")
        far = _rect(4, "#00ff00")
        for faces in ((near, far), (far, near)):
            self.renderer.set_static({"chunk": faces})
            self.renderer.draw(_camera(), (0, 0, 64, 64), clear_color=(0, 0, 0, 1))
            self.assertColor(32, 32, "#ff0000")

    def test_pickup_threshold_stays_visible_on_downhill_approach(self):
        from rover.core.tianmen_delivery import build_delivery
        from rover.desktop.mountain_view import _Camera, _road_scene

        frame = QOpenGLFramebufferObject(800, 480, QOpenGLFramebufferObject.Attachment.Depth)
        self.assertTrue(frame.bind())
        try:
            for route in ("short", "long"):
                scene, simulation = build_delivery(route)
                near, far = simulation.delivery.station_zone(worksite=False)
                sections, _ = _road_scene(scene.road, ((near, far, "#767052"),), terrain_backed=True)
                for station in (near, far):
                    point = scene.road.at(station)
                    x, y = point.offset_xy(2.0)
                    eye = (x + 18.0 * cos(point.heading_rad), y + 18.0 * sin(point.heading_rad), point.z_m + 2.7)
                    camera = _Camera(eye, (x, y, point.z_m), 800, 480)
                    faces = [face for s, section in sections if abs(s - station) < 6 for face in section]
                    self.renderer.set_static({"road": faces})
                    for pixel_offset in (0.0, 0.5):
                        with self.subTest(route=route, station=station, pixel_offset=pixel_offset):
                            camera.center_y = 240.0 + pixel_offset
                            self.renderer.draw(camera, (0, 0, 800, 480), clear_color=(0, 0, 0, 1))
                            self.assertEqual(frame.toImage().pixelColor(400, 240).rgb(), QColor("#e8c88e").rgb())
        finally:
            frame.release()

    def test_scissor_and_optional_selected_batches_preserve_neighboring_pixels(self):
        self.renderer.set_static({"near": (_rect(2, "#ff0000"),), "far": (_rect(4, "#00ff00"),)})
        self.renderer.draw(_camera(), (0, 0, 64, 64), keys=("near",), clear_color=(0, 0, 0, 1))
        self.renderer.draw(_camera(size=32), (0, 0, 32, 32), keys=("far",), clear_color=None)
        self.assertColor(16, 48, "#00ff00")
        self.assertColor(40, 32, "#ff0000")

    def test_sign_is_readable_on_either_side_and_reversed_in_mirror(self):
        image = QImage(8, 4, QImage.Format.Format_RGBA8888)
        for y in range(4):
            for x in range(8):
                image.setPixelColor(x, y, Qt.GlobalColor.red if x < 4 else Qt.GlobalColor.blue)
        self.renderer.set_static({"sign": (_rect(3, "#ffffff", image),)})
        for rear in (False, True):
            self.renderer.draw(_camera(rear=rear), (0, 0, 64, 64), clear_color=(0, 0, 0, 1))
            self.assertColor(22, 32, "#ff0000")
            self.assertColor(42, 32, "#0000ff")

        self.renderer.draw(_camera(), (0, 0, 64, 64), mirrored=True, clear_color=(0, 0, 0, 1))
        self.assertColor(22, 32, "#0000ff")
        self.assertColor(42, 32, "#ff0000")

    def test_replacing_one_static_group_keeps_other_groups(self):
        self.renderer.set_static({"near": (_rect(2, "#ff0000"),), "far": (_rect(4, "#00ff00"),)})
        self.renderer.replace_static("near", ())
        self.renderer.draw(_camera(), (0, 0, 64, 64), clear_color=(0, 0, 0, 1))
        self.assertColor(32, 32, "#00ff00")

    def test_dynamic_batch_participates_in_the_same_depth_test(self):
        self.renderer.set_static({"chunk": (_rect(3, "#ff0000"),)})
        for depth, expected in ((4, "#ff0000"), (2, "#0000ff")):
            self.renderer.set_dynamic((_rect(depth, "#0000ff"),))
            self.renderer.draw(_camera(), (0, 0, 64, 64), clear_color=(0, 0, 0, 1))
            self.assertColor(32, 32, expected)
