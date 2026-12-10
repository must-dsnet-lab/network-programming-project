"""Driver sight lines and reflected views for the mountain-road cab."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from math import ceil, cos, hypot, inf, sin
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath

from rover.core.mountain_road import MountainRoad
from rover.core.mountain_simulation import TruckState, _edges, _footprint

if TYPE_CHECKING:
    from rover.desktop.mountain_view import _Camera, _Face


type Point3 = tuple[float, float, float]
type MirrorCamera = Callable[[Point3, Point3, int, int, float], _Camera]
type MirrorDraw = Callable[[QPainter, QRectF, _Camera], None]


def _world(truck: TruckState, forward: float, lateral: float, height: float) -> Point3:
    c_heading, s_heading = cos(truck.heading_rad), sin(truck.heading_rad)
    c_pitch, s_pitch = cos(truck.pitch_rad), sin(truck.pitch_rad)
    horizontal = forward * c_pitch - height * s_pitch
    return (
        truck.x_m + horizontal * c_heading - lateral * s_heading,
        truck.y_m + horizontal * s_heading + lateral * c_heading,
        truck.z_m + forward * s_pitch + height * c_pitch,
    )


def driver_view(truck: TruckState, *, coach: bool = False) -> tuple[Point3, Point3]:
    """Place the driver's eye in the front left of the pitched cab model."""
    forward = truck.dimensions.length_m / 2 - 0.60 if coach else truck.dimensions.length_m * 0.36
    lateral = truck.dimensions.width_m * 0.20
    eye_height = 1.92 if coach else 2.72
    eye = _world(truck, forward, lateral, eye_height)
    target = _world(truck, forward + 16.0, lateral, eye_height - (1.35 if coach else 1.7))
    return eye, target


def windshield_center(truck: TruckState, *, coach: bool = False) -> Point3:
    """Reference point on the vehicle's centerline at the base of the windshield."""
    return _world(truck, truck.dimensions.length_m / 2, 0.0, 1.50 if coach else 2.05)


def side_clearances(road: MountainRoad, truck: TruckState) -> tuple[float, float]:
    """Estimate the minimum gap to each collision edge from the truck footprint."""
    road_left_m, road_right_m = inf, inf
    for start, end in _edges(_footprint(truck)):
        dx, dy = end[0] - start[0], end[1] - start[1]
        divisions = ceil(hypot(dx, dy))
        for index in range(divisions):
            fraction = index / divisions
            contact = road.project(
                start[0] + dx * fraction, start[1] + dy * fraction, near_station_m=truck.s_m,
            )
            right_edge, left_edge = road.bounds(contact.point.s_m)
            road_left_m = min(road_left_m, left_edge - contact.lateral_m)
            road_right_m = min(road_right_m, contact.lateral_m - right_edge)

    left_m, right_m = max(0.0, road_left_m), max(0.0, road_right_m)
    same_heading = cos(truck.heading_rad - road.at(truck.s_m).heading_rad) >= 0.0
    return (left_m, right_m) if same_heading else (right_m, left_m)


def _mirror_views(
    truck: TruckState, side: int, *, coach: bool = False,
) -> tuple[tuple[Point3, Point3], tuple[Point3, Point3]]:
    forward = truck.dimensions.length_m / 2 - 0.35 if coach else truck.dimensions.length_m * 0.39
    lateral = side * (truck.dimensions.width_m / 2 + (0.30 if coach else 0.46))
    main_eye = _world(truck, forward, lateral, 2.08 if coach else 2.65)
    main_target = _world(truck, forward - 24.0, lateral + side * 6.2, 0.65)
    wide_eye = _world(truck, forward, lateral, 1.85 if coach else 2.40)
    wide_target = _world(truck, forward - 5.5, lateral + side * 2.8, -1.4)
    return (main_eye, main_target), (wide_eye, wide_target)


def _mirror_scenes(truck: TruckState, scene_faces: Sequence[_Face]) -> tuple[list[_Face], list[_Face]]:
    # The lower lenses only need the adjacent road and vehicle geometry.
    heading_x, heading_y = cos(truck.heading_rad), sin(truck.heading_rad)
    origin = truck.x_m * heading_x + truck.y_m * heading_y
    front = origin + truck.dimensions.length_m / 2 + 1.0
    rear_limit, nearby_limit = origin - 52.0, origin - 13.0
    rear, nearby = [], []
    for face in scene_faces:
        stations = tuple(x * heading_x + y * heading_y for x, y, _ in face.vertices)
        if min(stations) <= front:
            nearest = max(stations)
            if nearest >= rear_limit:
                rear.append(face)
            if nearest >= nearby_limit:
                nearby.append(face)
    return rear, nearby


def _draw_glass(
    painter: QPainter, glass: QRectF, view: tuple[Point3, Point3], horizontal_fov_deg: float,
    faces: list[_Face], camera_factory: MirrorCamera, draw_scene: MirrorDraw | None,
) -> None:
    clip = QPainterPath()
    clip.addRoundedRect(glass, 4, 4)
    painter.save()
    # Keep the fast raster path for the terrain and the small glass clip.
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    sky = QLinearGradient(0, glass.top(), 0, glass.bottom())
    sky.setColorAt(0.0, QColor("#a3b8bd"))
    sky.setColorAt(1.0, QColor("#a6b3a0"))
    painter.fillRect(glass, sky)
    camera = camera_factory(*view, int(glass.width()), int(glass.height()), horizontal_fov_deg)
    if draw_scene is not None:
        draw_scene(painter, glass, camera)
    else:
        painter.translate(glass.right(), glass.top())
        painter.scale(-1, 1)
        camera.draw(painter, faces)
    painter.restore()


def draw_mirrors(
    painter: QPainter, width: int, height: int, road: MountainRoad, truck: TruckState,
    scene_faces: Sequence[_Face], camera_factory: MirrorCamera, *, coach: bool = False,
    draw_scene: MirrorDraw | None = None,
) -> None:
    """Draw the main and convex-style views with a clearance readout on each side."""
    mirror_w = min(132, max(108, round(width * 0.135)))
    main_h = min(148, max(94, round(height * 0.195)))
    wide_h = min(72, max(42, round(height * 0.09)))
    inset = min(55, round(width * 0.047))
    top = max(172, round(height * 0.30))
    rear_faces, nearby_faces = _mirror_scenes(truck, scene_faces) if draw_scene is None else ([], [])
    left_gap, right_gap = side_clearances(road, truck)
    for side, x, label, clearance in (
        (1, inset, "左侧净距", left_gap),
        (-1, width - inset - mirror_w, "右侧净距", right_gap),
    ):
        frame = QRectF(x, top, mirror_w, main_h + wide_h)
        main_glass = QRectF(x, top, mirror_w, main_h).adjusted(4, 4, -4, -2)
        wide_glass = QRectF(x, top + main_h, mirror_w, wide_h).adjusted(4, 2, -4, -4)
        painter.save()
        painter.setPen(QColor("#657c79"))
        painter.setBrush(QColor("#122123"))
        painter.drawRoundedRect(frame, 7, 7)
        main_view, wide_view = _mirror_views(truck, side, coach=coach)
        _draw_glass(painter, main_glass, main_view, 46.0, rear_faces, camera_factory, draw_scene)
        _draw_glass(painter, wide_glass, wide_view, 90.0, nearby_faces, camera_factory, draw_scene)

        readout = QRectF(x, frame.bottom() + 5, mirror_w, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ed172527"))
        painter.drawRoundedRect(readout, 5, 5)
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#f7c482" if clearance < 0.30 else "#dce6df"))
        painter.drawText(readout, Qt.AlignmentFlag.AlignCenter, f"{label}  {clearance:.2f} m")
        painter.restore()
