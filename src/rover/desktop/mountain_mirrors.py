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


def _world(truck: TruckState, forward: float, lateral: float, height: float) -> Point3:
    c_heading, s_heading = cos(truck.heading_rad), sin(truck.heading_rad)
    c_pitch, s_pitch = cos(truck.pitch_rad), sin(truck.pitch_rad)
    horizontal = forward * c_pitch - height * s_pitch
    return (
        truck.x_m + horizontal * c_heading - lateral * s_heading,
        truck.y_m + horizontal * s_heading + lateral * c_heading,
        truck.z_m + forward * s_pitch + height * c_pitch,
    )


def driver_view(truck: TruckState) -> tuple[Point3, Point3]:
    """Place the driver's eye in the front left of the pitched cab model."""
    forward = truck.dimensions.length_m * 0.36
    lateral = truck.dimensions.width_m * 0.20
    eye_height = 2.72
    eye = _world(truck, forward, lateral, eye_height)
    target = _world(truck, forward + 16.0, lateral, eye_height - 1.7)
    return eye, target


def side_clearances(road: MountainRoad, truck: TruckState) -> tuple[float, float]:
    """Estimate the minimum gap to each collision edge from the truck footprint."""
    road_left_m, road_right_m = inf, inf
    for start, end in _edges(_footprint(truck)):
        dx, dy = end[0] - start[0], end[1] - start[1]
        divisions = ceil(hypot(dx, dy))
        for index in range(divisions):
            fraction = index / divisions
            contact = road.project(start[0] + dx * fraction, start[1] + dy * fraction)
            right_edge, left_edge = road.bounds(contact.point.s_m)
            road_left_m = min(road_left_m, left_edge - contact.lateral_m)
            road_right_m = min(road_right_m, contact.lateral_m - right_edge)

    left_m, right_m = max(0.0, road_left_m), max(0.0, road_right_m)
    same_heading = cos(truck.heading_rad - road.at(truck.s_m).heading_rad) >= 0.0
    return (left_m, right_m) if same_heading else (right_m, left_m)


def _mirror_view(truck: TruckState, side: int) -> tuple[Point3, Point3]:
    forward = truck.dimensions.length_m * 0.39
    lateral = side * (truck.dimensions.width_m / 2 + 0.32)
    eye_height = 2.55
    eye = _world(truck, forward, lateral, eye_height)
    target = _world(truck, forward - 14.0, lateral + side * 2.9, eye_height - 2.30)
    return eye, target


def _rear_scene(truck: TruckState, scene_faces: Sequence[_Face]) -> list[_Face]:
    # Both mirrors share a cut of the scene. Include the own truck exterior
    # and any nearby face that reaches rearward or alongside the windshield.
    heading_x, heading_y = cos(truck.heading_rad), sin(truck.heading_rad)
    front = truck.dimensions.length_m / 2 + 1.0
    return [
        face for face in scene_faces
        if any(
            -52.0 <= (x - truck.x_m) * heading_x + (y - truck.y_m) * heading_y <= front
            for x, y, _ in face.vertices
        )
    ]


def draw_mirrors(
    painter: QPainter, width: int, height: int, road: MountainRoad, truck: TruckState,
    scene_faces: Sequence[_Face], camera_factory: Callable[[Point3, Point3, int, int], _Camera],
) -> None:
    """Draw live mirror glass and clearance readouts within the cab frame."""
    mirror_w = min(130, max(100, round(width * 0.135)))
    mirror_h = min(134, max(91, round(height * 0.19)))
    inset = min(55, round(width * 0.047))
    top = max(172, round(height * 0.30))
    rear_faces = _rear_scene(truck, scene_faces)
    left_gap, right_gap = side_clearances(road, truck)
    for side, x, label, clearance in (
        (1, inset, "左侧净距", left_gap),
        (-1, width - inset - mirror_w, "右侧净距", right_gap),
    ):
        frame = QRectF(x, top, mirror_w, mirror_h)
        glass = frame.adjusted(4, 4, -4, -4)
        painter.save()
        painter.setPen(QColor("#718782"))
        painter.setBrush(QColor("#182628"))
        painter.drawRoundedRect(frame, 8, 8)

        clip = QPainterPath()
        clip.addRoundedRect(glass, 5, 5)
        painter.save()
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        sky = QLinearGradient(0, glass.top(), 0, glass.bottom())
        sky.setColorAt(0.0, QColor("#a0b3b5"))
        sky.setColorAt(1.0, QColor("#839485"))
        painter.fillRect(glass, sky)
        painter.translate(glass.right(), glass.top())
        painter.scale(-1, 1)
        # Match the main 3D pass. Antialiasing the clipped terrain polygons in
        # the small glass doubles the frame time on the Windows Qt renderer.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        eye, target = _mirror_view(truck, side)
        camera_factory(eye, target, int(glass.width()), int(glass.height())).draw(painter, rear_faces)
        painter.restore()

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
