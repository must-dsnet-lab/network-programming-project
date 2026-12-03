"""Local polygon model for the Tianmen sightseeing coach."""

from __future__ import annotations

from functools import cache
from math import cos, sin, tau
from typing import TYPE_CHECKING

from PySide6.QtGui import QColor

from rover.core.tianmen_scene import TIANMEN_COACH_FRONT_OVERHANG_M, TIANMEN_COACH_REAR_OVERHANG_M

if TYPE_CHECKING:
    from rover.core.mountain_simulation import TruckState
    from rover.desktop.mountain_view import _Face


type Point3 = tuple[float, float, float]
type MeshFace = tuple[tuple[Point3, ...], QColor, float]

COACH_HEIGHT_M = 2.715
_BODY_GREEN = "#dce9c9"
_WINDOW = "#2f4d4a"


@cache
def _coach_mesh(length: float, width: float) -> tuple[MeshFace, ...]:
    half_length, half_width = length / 2, width / 2
    # Each profile gives height, front/rear setbacks, and taper from the sides.
    profile = (
        (0.52, 0.12, 0.07, 0.07),
        (0.73, 0.00, 0.00, 0.00),
        (0.93, 0.02, 0.00, 0.00),
        (1.42, 0.08, 0.00, 0.00),
        (2.30, 0.31, 0.04, 0.00),
        (2.58, 0.42, 0.10, 0.05),
        (COACH_HEIGHT_M, 0.56, 0.20, 0.16),
    )
    rings = tuple(
        ((half_length - front, half_width - side, height),
         (-half_length + rear, half_width - side, height),
         (-half_length + rear, -half_width + side, height),
         (half_length - front, -half_width + side, height))
        for height, front, rear, side in profile
    )
    panels: list[MeshFace] = []

    def face(points: tuple[Point3, ...], color: str | QColor, depth_bias: float = 0.0) -> None:
        panels.append((points, QColor(color), depth_bias))

    def strip(lo: tuple[Point3, ...], hi: tuple[Point3, ...], edge: int,
              start: float, end: float, color: str | QColor) -> None:
        following = (edge + 1) % 4

        def along(start_point: Point3, end_point: Point3, fraction: float) -> Point3:
            return tuple(a + (b - a) * fraction for a, b in zip(start_point, end_point))

        face((along(lo[edge], lo[following], start), along(lo[edge], lo[following], end),
              along(hi[edge], hi[following], end), along(hi[edge], hi[following], start)), color)

    for band, (lo, hi) in enumerate(zip(rings, rings[1:])):
        body = QColor(("#436452", "#5e8669", _BODY_GREEN, _BODY_GREEN, "#e6ebd7", "#c8d6bf")[band])
        for edge, shade in enumerate((96, 88, 100, 107)):
            color = body.lighter(shade)
            if band != 3:
                strip(lo, hi, edge, 0.0, 1.0, color)
                continue
            # Individual tinted windows and body-colored pillars make the coach
            # recognizable at the driving camera's normal distance.
            if edge % 2 == 0:
                panes = ((0.04, 0.19), (0.204, 0.37), (0.384, 0.55), (0.564, 0.73), (0.744, 0.95))
            else:
                panes = ((0.09, 0.91),)
            left = 0.0
            glass = QColor(_WINDOW).lighter(shade)
            for start, end in panes:
                strip(lo, hi, edge, left, start, color)
                strip(lo, hi, edge, start, end, glass)
                left = end
            strip(lo, hi, edge, left, 1.0, color)
    face(rings[-1], "#e4ebd8")

    def lights(front: bool, color: str) -> None:
        lower, upper = (rings[2][0][0], rings[3][0][0]) if front else (rings[2][1][0], rings[3][1][0])
        bottom_z, top_z = 1.02, 1.17
        bottom_x = lower + (upper - lower) * (bottom_z - 0.93) / (1.42 - 0.93)
        top_x = lower + (upper - lower) * (top_z - 0.93) / (1.42 - 0.93)
        for side in (-1, 1):
            inside, outside = side * half_width * 0.65, side * half_width * 0.90
            face(((bottom_x, inside, bottom_z), (bottom_x, outside, bottom_z),
                  (top_x, outside, top_z), (top_x, inside, top_z)), color, -0.025)

    lights(True, "#fbefd0")
    lights(False, "#d26457")

    tire_radius = 0.37
    axles = (TIANMEN_COACH_FRONT_OVERHANG_M, length - TIANMEN_COACH_REAR_OVERHANG_M)
    for from_nose in axles:
        x = half_length - from_nose
        for side in (-1, 1):
            outside = side * half_width
            inside = outside - side * 0.19

            def circle(radius: float, y: float) -> tuple[Point3, ...]:
                return tuple((x + cos(tau * step / 10) * radius, y, tire_radius + sin(tau * step / 10) * radius)
                             for step in range(10))

            tread_outer, tread_inner = circle(tire_radius, outside), circle(tire_radius, inside)
            for step in range(len(tread_outer)):
                following = (step + 1) % len(tread_outer)
                face((tread_outer[step], tread_outer[following], tread_inner[following], tread_inner[step]), "#202826")
            face(tread_outer, "#252e2c", -0.015)
            face(circle(tire_radius * 0.50, outside), "#a1aaa2", -0.030)
    return tuple(panels)


def coach_faces(truck: TruckState) -> list[_Face]:
    """Place the coach at the same pose and metre scale as its collision body."""
    from rover.desktop.mountain_view import _Face

    c_heading, s_heading = cos(truck.heading_rad), sin(truck.heading_rad)
    c_pitch, s_pitch = cos(truck.pitch_rad), sin(truck.pitch_rad)

    def world(point: Point3) -> Point3:
        x, y, z = point
        forward = x * c_pitch - z * s_pitch
        return (truck.x_m + forward * c_heading - y * s_heading,
                truck.y_m + forward * s_heading + y * c_heading,
                truck.z_m + x * s_pitch + z * c_pitch)

    return [
        _Face(tuple(map(world, points)), color, bias)
        for points, color, bias in _coach_mesh(truck.dimensions.length_m, truck.dimensions.width_m)
    ]
