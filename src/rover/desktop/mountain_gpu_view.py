"""OpenGL canvas for the Tianmen driving window and all four mirror views."""

import logging
from time import perf_counter
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from rover.desktop.mountain_view import _TIANMEN_MIRROR_M, _visible_chunk_indices

if TYPE_CHECKING:
    from rover.desktop.mountain_gpu_renderer import GpuRenderer
    from rover.desktop.mountain_view import MountainWindow, _Camera, _Face


_LOG = logging.getLogger(__name__)
_SOFTWARE_DRIVERS = ("llvmpipe", "softpipe", "software rasterizer", "gdi generic", "swiftshader", "basic render")


class MountainGpuView(QOpenGLWidget):
    failed = Signal()

    def __init__(self, window: "MountainWindow", *, require_hardware: bool) -> None:
        super().__init__(window)
        self._window = window
        self._require_hardware = require_hardware
        self._renderer: GpuRenderer | None = None
        self._failed = False
        self.renderer_info: dict[str, str] | None = None
        self.draw_seconds = 0.0
        self._chunk_keys = tuple(window._world_chunks)
        self._guardrail_groups = {
            key: faces for key, faces in window._world_chunks.items()
            if any(face.guardrail_stations_m for face in faces)
        }
        self._bent_groups = set()
        self._guardrail_revision = 0
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        surface = QSurfaceFormat()
        surface.setVersion(3, 3)
        surface.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        surface.setDepthBufferSize(24)
        self.setFormat(surface)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(250, self._check_context)

    def _check_context(self) -> None:
        if self.isVisible() and not self.isValid():
            self._report_failure("could not create an OpenGL context")

    def _report_failure(self, message: str) -> None:
        if not self._failed:
            self._failed = True
            _LOG.warning("Tianmen switched to software rendering: %s", message)
            self.failed.emit()

    def initializeGL(self) -> None:
        try:
            from rover.desktop.mountain_gpu_renderer import GpuRenderer

            self._renderer = GpuRenderer()
            self.context().aboutToBeDestroyed.connect(self._release_context)
            self.renderer_info = self._renderer.info
            renderer_name = self.renderer_info.get("renderer", "").lower()
            if self._require_hardware and any(token in renderer_name for token in _SOFTWARE_DRIVERS):
                self._report_failure(f"OpenGL selected {renderer_name}")
                return
            self._renderer.set_static(self._window._world_chunks)
            self._bent_groups.clear()
            self._guardrail_revision = 0
        except Exception as exc:
            _LOG.debug("Unable to initialize Tianmen OpenGL", exc_info=True)
            self._report_failure(str(exc))

    def _release_context(self) -> None:
        if self._renderer is None:
            return
        self.makeCurrent()
        try:
            self._renderer.release()
        finally:
            self._renderer = None
            self.doneCurrent()

    def _sync_guardrail(self, renderer: "GpuRenderer") -> None:
        window = self._window
        revision = window.simulation.guardrail_revision
        if revision == self._guardrail_revision:
            return
        bent_groups = set()
        for key, faces in self._guardrail_groups.items():
            adjusted = window._deform_road_faces(faces)
            if adjusted is not faces and any(a is not b for a, b in zip(adjusted, faces)):
                bent_groups.add(key)
                renderer.replace_static(key, adjusted)
            elif key in self._bent_groups:
                renderer.replace_static(key, faces)
        self._bent_groups = bent_groups
        self._guardrail_revision = revision

    def _draw_scene(
        self, painter: QPainter, camera: "_Camera", *, region: QRectF | None = None,
        dynamic: "list[_Face] | None" = None,
    ) -> None:
        pixel_scale = self.devicePixelRatioF()
        pixel_width, pixel_height = round(self.width() * pixel_scale), round(self.height() * pixel_scale)
        if region is None:
            viewport = (0, 0, pixel_width, pixel_height)
        else:
            left, right = round(region.left() * pixel_scale), round(region.right() * pixel_scale)
            top, bottom = round(region.top() * pixel_scale), round(region.bottom() * pixel_scale)
            viewport = (left, pixel_height - bottom, right - left, bottom - top)
        indices = _visible_chunk_indices(self._window._overview_chunks, camera,
                                         distance_limit_m=_TIANMEN_MIRROR_M if region is not None else None)
        keys = [self._chunk_keys[index] for index in indices]
        painter.beginNativePainting()
        started = perf_counter()
        try:
            if dynamic is not None:
                self._renderer.set_dynamic(dynamic)
            self._renderer.draw(camera, viewport, keys=keys, mirrored=region is not None, clear_color=None)
        finally:
            if region is not None:
                self._renderer.restore_viewport((0, 0, pixel_width, pixel_height))
            self.draw_seconds += perf_counter() - started
            painter.endNativePainting()

    def paintGL(self) -> None:
        if self._renderer is None or self._failed:
            return
        self.draw_seconds = 0.0
        try:
            self._paint_frame()
        except Exception as exc:
            _LOG.debug("Unable to render the Tianmen OpenGL frame", exc_info=True)
            self._report_failure(str(exc))

    def _paint_frame(self) -> None:
        self._sync_guardrail(self._renderer)
        window = self._window
        camera = window._camera()
        if window._overhead:
            # A higher near plane preserves depth precision for the map's distant lane markings.
            camera.near_m = max(camera.near_m, window._scene_span * 0.01)
        in_cab = window._in_cab()
        vehicles, own_exterior = window._vehicle_geometry(in_cab)
        mirror_vehicles = vehicles + own_exterior if in_cab else None

        def draw_mirror(painter: QPainter, glass: QRectF, mirror_camera: "_Camera") -> None:
            nonlocal mirror_vehicles
            self._draw_scene(painter, mirror_camera, region=glass, dynamic=mirror_vehicles)
            mirror_vehicles = None

        with QPainter(self) as painter:
            window._draw_backdrop(painter)
            self._draw_scene(painter, camera, dynamic=vehicles)
            window._paint_overlays(painter, camera, in_cab, draw_mirror=draw_mirror)
