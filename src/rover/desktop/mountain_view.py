"""A keyboard-driven 3D view of the local mountain-road simulation."""

from collections import defaultdict
from dataclasses import dataclass
from math import atan2, ceil, copysign, cos, floor, hypot, pi, radians, remainder, sin, tan, tau
from time import monotonic_ns
from typing import TYPE_CHECKING

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCloseEvent, QFocusEvent, QFont, QImage, QKeyEvent, QLinearGradient, QMouseEvent, QPaintEvent, QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import (
    PLAYER_LATERAL_M, REVERSE_SPEED_MPS, MountainDriveInput, MountainGear, MountainSimulation, TruckState,
    mountain_forward_speed_limit_mps,
)
from rover.core.mountain_traffic import (
    BayPassingPhase, DestinationStatus, MountainTrafficSimulation, TrafficVehicle, TransportAction, TruckId,
)
from rover.desktop.mountain_cab import draw_cab, wheel_bounds
from rover.desktop.mountain_mirrors import draw_mirrors, driver_view

if TYPE_CHECKING:
    from rover.core.tianmen_scene import TianmenScene, TianmenTerrain


type Point3 = tuple[float, float, float]
type StationZone = tuple[float, float, str]

_FRAME_MS = 16
_FRAME_NS = _FRAME_MS * 1_000_000
_MAX_FRAME_STEPS_PER_TICK = 5
_MAX_FRAME_BACKLOG_NS = 250_000_000
_SIDE_ARROWS = {Qt.Key.Key_Left, Qt.Key.Key_Right}
_STEER_KEYS = _SIDE_ARROWS | {Qt.Key.Key_Up, Qt.Key.Key_Down}
_STEERING_CHORDS = {
    frozenset((Qt.Key.Key_Up, Qt.Key.Key_Left)): 1,
    frozenset((Qt.Key.Key_Up, Qt.Key.Key_Right)): -1,
}
_PROPULSION_KEYS = {Qt.Key.Key_W, Qt.Key.Key_S}
_DRIVE_KEYS = _STEER_KEYS | _PROPULSION_KEYS | {Qt.Key.Key_Space}
_TRANSPORT_KEYS = {Qt.Key.Key_P, Qt.Key.Key_L}
_RETURN_PREPARATION_KEYS = {Qt.Key.Key_H, Qt.Key.Key_T}
_SHORTCUT_MODIFIERS = (
    Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
)
_GEAR_KEYS = {
    Qt.Key.Key_G: MountainGear.AUTO,
    Qt.Key.Key_N: MountainGear.NEUTRAL,
    Qt.Key.Key_1: MountainGear.FIRST,
    Qt.Key.Key_2: MountainGear.SECOND,
    Qt.Key.Key_3: MountainGear.THIRD,
}
_SHIFT_HOLD_MS = 500
_SHIFT_REPEAT_MS = 300
_THROTTLE_STEP_PCT = 20
_KEYBOARD_STEER_PER_S = 0.8
_STEER_RETURN_GAIN = 3.4
_MIN_STEER_RETURN_PER_S = 0.27
_MAX_STEER_RETURN_PER_S = 1.25
_PEDAL_PRESS_PER_S = 1.4
_MIN_SPEED_STEERING_FACTOR = 0.32
_STEERING_HINT = "↑+←/→ 转动   按住 ↑ 保舵   松开 ↑ 回中   X 立即回中"
_TRAFFIC_COLORS: dict[TruckId, str] = {"A": "#d9aa58", "B": "#6eb5b1"}
_COLLISIONS = {"rock_wall": "擦碰岩壁", "guardrail": "撞到护栏", "oncoming": "两车碰撞"}
_BAY_GUIDANCE = {
    BayPassingPhase.WAITING: ("等待让行", "减速驶入会车湾", "停车等 A 车让行"),
    BayPassingPhase.READY_TO_PASS: ("可以通过", "保持停稳，等 B 车通过", "沿主路低速通过"),
    BayPassingPhase.PASSING: ("正在通过", "保持停稳，等 B 车通过", "继续低速，车尾驶离湾段"),
    BayPassingPhase.READY_TO_MERGE: ("可以出湾", "确认通道后低速出湾", "已驶离湾段，继续下山"),
    BayPassingPhase.COMPLETE: ("已完成", "继续上山", "继续下山"),
    BayPassingPhase.ABORTED: ("已中止", "按 R 重新练习", "按 R 重新练习"),
}
_STATIONS: dict[TruckId, tuple[str, str, str]] = {
    "A": ("山顶工点", "卸货", "#486e69"),
    "B": ("山脚仓库", "装货", "#786c48"),
}
_CHASE_DISTANCE_M = hypot(15.5, 1.45, 5.4)
_CHASE_YAW = atan2(1.45, 15.5)
_CHASE_PITCH = atan2(5.4, hypot(15.5, 1.45))
_MIN_ORBIT_PITCH, _MAX_ORBIT_PITCH = radians(12), radians(75)
_ORBIT_RAD_PER_PIXEL = 0.006
_TIANMEN_CHUNK_M = 48.0
_TIANMEN_NEARBY_M = 175.0
_TIANMEN_CAB_M = 105.0
_TIANMEN_MIRROR_M = 62.0


class _FrameTimer(QTimer):
    frame_due = Signal()

    def __init__(self, parent: QObject):
        super().__init__(parent, interval=_FRAME_MS, timerType=Qt.TimerType.PreciseTimer)
        self._last_tick_ns: int | None = None
        self._pending_ns = 0
        self.timeout.connect(self._tick)

    def start_frames(self) -> None:
        self.reset_clock()
        self.start()

    def reset_clock(self) -> None:
        self._last_tick_ns = monotonic_ns()
        self._pending_ns = 0

    def _tick(self) -> None:
        now_ns = monotonic_ns()
        elapsed_ns = 0 if self._last_tick_ns is None else now_ns - self._last_tick_ns
        self._last_tick_ns = now_ns
        # Recover delayed frames over several ticks. A long suspension drops
        # elapsed time so the trucks cannot leap forward on resume.
        if elapsed_ns > _MAX_FRAME_BACKLOG_NS:
            elapsed_ns = _MAX_FRAME_STEPS_PER_TICK * _FRAME_NS
        pending_ns = min(self._pending_ns + elapsed_ns, _MAX_FRAME_BACKLOG_NS)
        frames = min(pending_ns // _FRAME_NS, _MAX_FRAME_STEPS_PER_TICK)
        self._pending_ns = pending_ns - frames * _FRAME_NS
        for _ in range(frames):
            self.frame_due.emit()


@dataclass
class _DriverControls:
    steering: float = 0.0
    throttle: float = 0.0
    throttle_limit_pct: int = 0
    gear: MountainGear = MountainGear.AUTO
    reverse_requested: bool = False

    @property
    def forward_speed_limit_mps(self) -> float | None:
        return mountain_forward_speed_limit_mps(self.throttle_limit_pct, self.gear)

    def set_steering(self, value: float) -> None:
        self.steering = max(-1.0, min(1.0, value))


def _movement_status(truck: TruckState) -> str:
    if truck.speed_mps == 0:
        return "已停稳"
    return "倒车中" if truck.reversing else "行驶中"


def _dot(first: Point3, second: Point3) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _road_vertex(point: RoadPoint, lateral_m: float, height_m: float = 0.0) -> Point3:
    return (*point.offset_xy(lateral_m), point.z_m + height_m)


@dataclass(frozen=True, slots=True)
class _Face:
    vertices: tuple[Point3, ...]
    color: QColor
    depth_bias: float = 0.0  # Keeps painted lines above the surface they share.


class _Camera:
    near_m = 0.35

    def __init__(self, eye: Point3, target: Point3, width: int, height: int, horizontal_fov_deg: float | None = None):
        self.eye = eye
        dx, dy, dz = (target[i] - eye[i] for i in range(3))
        horizontal = hypot(dx, dy)
        distance = hypot(horizontal, dz)
        self.forward = (dx / distance, dy / distance, dz / distance)
        self.right = (dy / horizontal, -dx / horizontal, 0.0)
        self.up = (-dx * dz / (distance * horizontal), -dy * dz / (distance * horizontal), horizontal / distance)
        self.focal_length = (min(height * 1.02, width * 0.85) if horizontal_fov_deg is None
                             else width * 0.5 / tan(radians(horizontal_fov_deg) / 2))
        self.width, self.height = width, height
        self.center_x = width * 0.5
        self.center_y = height * 0.5

    def to_camera_space(self, point: Point3) -> Point3:
        relative = (point[0] - self.eye[0], point[1] - self.eye[1], point[2] - self.eye[2])
        return (_dot(relative, self.right), _dot(relative, self.up), _dot(relative, self.forward))

    def clip_near(self, vertices: list[Point3]) -> list[Point3]:
        clipped = []
        previous = vertices[-1]
        for vertex in vertices:
            previous_visible = previous[2] >= self.near_m
            visible = vertex[2] >= self.near_m
            if previous_visible != visible:
                ratio = (self.near_m - previous[2]) / (vertex[2] - previous[2])
                x = previous[0] + ratio * (vertex[0] - previous[0])
                y = previous[1] + ratio * (vertex[1] - previous[1])
                clipped.append((x, y, self.near_m))
            if visible:
                clipped.append(vertex)
            previous = vertex
        return clipped

    def draw(self, painter: QPainter, faces: list[_Face], *, clip_screen: bool = False) -> None:
        transformed = {}
        visible = []
        left, right = -self.center_x / self.focal_length, (self.width - self.center_x) / self.focal_length
        bottom, top = (self.center_y - self.height) / self.focal_length, self.center_y / self.focal_length
        for face in faces:
            vertices = []
            for point in face.vertices:
                if point not in transformed:
                    transformed[point] = self.to_camera_space(point)
                vertices.append(transformed[point])
            if any(vertex[2] < self.near_m for vertex in vertices):
                vertices = self.clip_near(vertices)
                if len(vertices) < 3:
                    continue
            if clip_screen and (
                all(x < z * left for x, _, z in vertices)
                or all(x > z * right for x, _, z in vertices)
                or all(y < z * bottom for _, y, z in vertices)
                or all(y > z * top for _, y, z in vertices)
            ):
                continue
            depth = sum(vertex[2] for vertex in vertices) / len(vertices) + face.depth_bias
            visible.append((depth, vertices, face.color))

        painter.setPen(Qt.PenStyle.NoPen)
        for _, vertices, color in sorted(visible, key=lambda item: item[0], reverse=True):
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([
                QPointF(self.center_x + x * self.focal_length / z, self.center_y - y * self.focal_length / z)
                for x, y, z in vertices
            ]))


def _rock_profile(point: RoadPoint, edge_m: float) -> tuple[tuple[float, float], ...]:
    s_m = point.s_m
    rise = 3.9 + 1.3 * sin(s_m * 0.14) + 0.5 * sin(s_m * 0.59)
    return (
        (edge_m, 0.0),
        (edge_m + 0.20 + 0.18 * sin(s_m * 0.68), rise * 0.48),
        (edge_m + 1.5 + 0.4 * sin(s_m * 0.8), rise),
        (edge_m + 7.8, rise + 1.9 + 0.9 * sin(s_m * 0.19)),
        (edge_m + 25.0, rise + 5.7),
    )


def _rock_ledge(point: RoadPoint, edge_m: float) -> tuple[Point3, ...]:
    return tuple(_road_vertex(point, lateral_m, height_m) for lateral_m, height_m in _rock_profile(point, edge_m))


def _eye_above_ledge(road: MountainRoad, pivot: Point3, eye: Point3) -> Point3:
    # Lift the camera if rock would hide the truck as it orbits to the uphill side.
    dx, dy = eye[0] - pivot[0], eye[1] - pivot[1]
    sight_z = pivot[2] - 0.6
    eye_z = eye[2]
    for fraction in (0.12, 0.18, 0.24, 0.30, 0.36, 0.44, 0.55, 0.72, 1.0):
        contact = road.project(pivot[0] + fraction * dx, pivot[1] + fraction * dy)
        point, lateral_m = contact.point, contact.lateral_m
        _, edge_m = road.bounds(point.s_m)
        if lateral_m <= edge_m:
            continue
        profile = _rock_profile(point, edge_m)
        for (inner, low), (outer, high) in zip(profile, profile[1:]):
            if lateral_m <= outer:
                slope_height = low + (high - low) * (lateral_m - inner) / (outer - inner)
                clear_z = point.z_m + slope_height + 0.65
                eye_z = max(eye_z, sight_z + (clear_z - sight_z) / fraction)
                break
    return eye[0], eye[1], eye_z


def _valley_slope(point: RoadPoint, edge_m: float) -> tuple[Point3, ...]:
    s_m = point.s_m
    return (
        _road_vertex(point, edge_m),
        _road_vertex(point, edge_m - 0.2, -2.1),
        _road_vertex(point, edge_m - 4.4, -6.1 + sin(s_m * 0.31)),
        _road_vertex(point, edge_m - 19.0, -12.0 + 2.2 * sin(s_m * 0.2)),
        (*point.offset_xy(edge_m - 42.0), -16.0),
        (*point.offset_xy(edge_m - 58.0), -15.5),
    )


def _apron_faces(road: MountainRoad) -> list[tuple[float, list[_Face]]]:
    depth = road.apron_extension_m - road.apron_taper_m
    sections = []
    for end, inward in ((0.0, 1), (road.length_m, -1)):
        edge = road.at(end)
        left, right = edge.width_m / 2, -edge.width_m / 2
        cap = tuple(_road_vertex(edge, side, height) for side, height in (
            (right, 0.0), (left, 0.0), (left, 0.78), (right, 0.78),
        ))
        top = tuple(_road_vertex(edge, side, 0.78) for side in (right, left)) + tuple(
            _road_vertex(road.at(end + inward * 0.28), side, 0.78) for side in (left, right)
        )
        sections.append((end, [_Face(cap, QColor("#878d85")), _Face(top, QColor("#c1c2af"))]))

        def marking(vertices: tuple[tuple[float, float], ...], color: str) -> _Face:
            polygon = tuple(_road_vertex(road.at(end + inward * distance), lateral, 0.027)
                            for distance, lateral in vertices)
            return _Face(polygon, QColor(color), -0.13)

        work_near, work_far = depth - 3.0, depth - 17.0
        work_lines = [marking(((work_near, y), (work_far, y), (work_far, y + 0.13), (work_near, y + 0.13)),
                              "#e8c88e") for y in (-4.3, 4.17)]
        work_lines.append(marking(((3.2, right + 0.5), (3.45, right + 0.5), (3.45, left - 0.5), (3.2, left - 0.5)),
                                  "#e8c88e"))
        # Two arrows mark the entry and exit of the open work area without imposing a parking slot.
        for outbound in (False, True):
            arrow_direction = 1 if outbound else -1
            lane = PLAYER_LATERAL_M * inward * arrow_direction
            center = depth - 7.0
            stem, tip = center - arrow_direction * 1.7, center + arrow_direction * 1.7
            shoulder = center + arrow_direction * 0.32
            work_lines.append(marking(((stem, lane - 0.13), (shoulder, lane - 0.13),
                                       (shoulder, lane - 0.53), (tip, lane), (shoulder, lane + 0.53),
                                       (shoulder, lane + 0.13), (stem, lane + 0.13)), "#eeede0"))
        sections.append((end + inward * (depth - 9.0), work_lines))
    return sections


def _road_scene(
    road: MountainRoad, station_zones: tuple[StationZone, ...] = (),
    *, terrain_backed: bool = False, crossings_m: tuple[float, ...] = (),
) -> tuple[list[tuple[float, list[_Face]]], tuple[Point3, ...]]:
    # Keep road and shoulder edges on the simulation's actual collision bounds.
    zone_edges = {station for lower, upper, _ in station_zones for station in (lower, upper)}
    crossings = tuple((max(0.0, s - 5.0), min(road.length_m, s + 5.0)) for s in crossings_m)
    crossing_edges = {s for a, b in crossings for s in (a, b)}
    stations = sorted({*range(0, int(road.length_m), 2), road.length_m} | zone_edges | crossing_edges)
    points = [road.at(s_m) for s_m in stations]
    edges = [road.bounds(s_m) for s_m in stations]
    sections = []
    for index, (start, end) in enumerate(zip(points, points[1:])):
        right, left = edges[index]
        next_right, next_left = edges[index + 1]
        faces = []

        def strip(color: str, near: tuple[float, float], far: tuple[float, float], height: float = 0.0, bias: float = 0.0):
            vertices = tuple(_road_vertex(point, offset, height) for point, offset in (
                (start, near[0]), (start, near[1]), (end, far[1]), (end, far[0]),
            ))
            faces.append(_Face(vertices, QColor(color), bias))

        road_right, next_road_right = -start.width_m / 2, -end.width_m / 2
        surface = next(
            (color for lower, upper, color in station_zones if lower <= start.s_m and end.s_m <= upper),
            "#444b50",
        )
        strip(surface, (road_right, left), (next_road_right, next_left))
        if right < road_right or next_right < next_road_right:
            strip("#546666", (right, road_right), (next_right, next_road_right))
        strip("#eee3c7", (left - 0.15, left - 0.08), (next_left - 0.15, next_left - 0.08), 0.018, -0.07)
        strip("#eee3c7", (right + 0.08, right + 0.15), (next_right + 0.08, next_right + 0.15), 0.018, -0.07)
        if index % 3 == 0 and (not road.apron_extension_m or surface == "#444b50"):
            strip("#d4d3be", (-0.045, 0.045), (-0.045, 0.045), 0.018, -0.07)
            if right < road_right or next_right < next_road_right:
                strip("#deb77d", (road_right - 0.04, road_right + 0.04),
                      (next_road_right - 0.04, next_road_right + 0.04), 0.018, -0.07)

        if not terrain_backed:
            for first, last, colors in (
                (_rock_ledge(start, left), _rock_ledge(end, next_left), ("#756757", "#a48d73", "#8a8563", "#6f7757")),
                (_valley_slope(start, right), _valley_slope(end, next_right),
                 ("#645c50", "#726f55", "#627952", "#526e59", "#577979")),
            ):
                for level, color in enumerate(colors):
                    shade = QColor(color).lighter(100 + round(8 * sin(index * 1.6 + level * 0.5)))
                    boundary = (first[level], first[level + 1], last[level + 1], last[level])
                    faces.append(_Face(boundary, shade))

        if any(a <= start.s_m and end.s_m <= b for a, b in crossings):
            for near_edge, far_edge in ((right, next_right), (left, next_left)):
                faces.append(_Face((
                    _road_vertex(start, near_edge), _road_vertex(end, far_edge),
                    _road_vertex(end, far_edge, -0.75), _road_vertex(start, near_edge, -0.75),
                ), QColor("#777c77")))
            strip("#d8d9c5", (left - 0.12, left), (next_left - 0.12, next_left), 0.82)
            faces.append(_Face((
                _road_vertex(start, left, 0.64), _road_vertex(start, left, 0.82),
                _road_vertex(end, next_left, 0.82), _road_vertex(end, next_left, 0.64),
            ), QColor("#bbc0b4")))

        rail = (right - 0.03, next_right - 0.03)
        faces.append(_Face((
            _road_vertex(start, rail[0], 0.64), _road_vertex(start, rail[0], 0.82),
            _road_vertex(end, rail[1], 0.82), _road_vertex(end, rail[1], 0.64),
        ), QColor("#bbc0b4")))
        strip("#d8d9c5", (right - 0.14, right - 0.03), (next_right - 0.14, next_right - 0.03), 0.82)
        if index % 2 == 0:
            foot = _road_vertex(start, right - 0.07, -0.12)
            top = _road_vertex(start, right - 0.07, 0.84)
            dx, dy = cos(start.heading_rad) * 0.16, sin(start.heading_rad) * 0.16
            faces.append(_Face((foot, (foot[0] + dx, foot[1] + dy, foot[2]),
                                (top[0] + dx, top[1] + dy, top[2]), top), QColor("#81938e")))
        sections.append((start.s_m, faces))

    # A transverse line marks the exact station boundary used for service eligibility.
    for station in sorted(zone_edges):
        near, far = road.at(station - 0.18), road.at(station + 0.18)
        vertices = tuple(_road_vertex(point, side * (point.width_m / 2 - 0.20), 0.024) for point, side in (
            (near, -1), (near, 1), (far, 1), (far, -1),
        ))
        sections.append((station, [_Face(vertices, QColor("#e8c88e"), -0.12)]))

    if road.apron_extension_m:
        sections.extend(_apron_faces(road))
    return sections, tuple((point.x_m, point.y_m, point.z_m) for point in points)


def _terrain_faces(terrain: "TianmenTerrain", road: MountainRoad, watercourse: tuple[Point3, ...]) -> list[_Face]:
    spacing = terrain.spacing_m
    tiles = defaultdict(list)
    road_points = (road.at(station) for station in (*range(0, int(road.length_m), 3), road.length_m))
    cut_points = [(p.x_m, p.y_m, p.z_m - 0.85, p.width_m / 2 + 2.8, p.width_m / 2 + 8.0)
                  for p in road_points]
    cut_points.extend((x, y, z - 0.42, 4.5, 11.0) for x, y, z in watercourse)
    for feature in cut_points:
        x, y, _, _, reach = feature
        first_column = floor((x - reach - terrain.x0_m) / spacing)
        last_column = floor((x + reach - terrain.x0_m) / spacing)
        first_row = floor((y - reach - terrain.y0_m) / spacing)
        last_row = floor((y + reach - terrain.y0_m) / spacing)
        for row in range(first_row, last_row + 1):
            for column in range(first_column, last_column + 1):
                tiles[row, column].append(feature)

    faces = []
    for row, (lower, upper) in enumerate(zip(terrain.heights_m, terrain.heights_m[1:])):
        for column, (sw, se, nw, ne) in enumerate(zip(lower, lower[1:], upper, upper[1:])):
            landmarks = tiles.get((row, column), ())
            # The coarse DEM misses narrow cuts and can put slopes through a road surface.
            # Refine only the tiles containing road or stream, and cut those corridors.
            count = max(1, ceil(spacing / 4.0)) if landmarks else 1
            step = spacing / count
            tile = []
            for j in range(count + 1):
                fy = j / count
                y = terrain.y0_m + row * spacing + j * step
                strip = []
                for i in range(count + 1):
                    fx = i / count
                    x = terrain.x0_m + column * spacing + i * step
                    z = (1.0 - fy) * (sw + (se - sw) * fx) + fy * (nw + (ne - nw) * fx)
                    original = z
                    for center_x, center_y, base_z, core_radius, outer_radius in landmarks:
                        distance = hypot(x - center_x, y - center_y)
                        if distance < outer_radius and original > base_z:
                            influence = min(1.0, (outer_radius - distance) / (outer_radius - core_radius))
                            z = min(z, original + (base_z - original) * influence)
                    strip.append((x, y, z))
                tile.append(strip)

            for south, north in zip(tile, tile[1:]):
                for a, b, c, d in zip(south, south[1:], north, north[1:]):
                    slope_x = (b[2] + d[2] - a[2] - c[2]) / (2.0 * step)
                    slope_y = (c[2] + d[2] - a[2] - b[2]) / (2.0 * step)
                    slope = hypot(slope_x, slope_y)
                    if slope > 0.9:
                        color = QColor("#7b7b6c")
                    elif slope > 0.52:
                        color = QColor("#647553")
                    else:
                        color = QColor("#547044")
                    light = (slope_x - slope_y) / hypot(1.0, slope)
                    faces.append(_Face((a, b, d), color.lighter(round(104 + 16 * light))))
                    faces.append(_Face((a, d, c), color.lighter(round(101 + 16 * light))))
    return faces


def _watercourse_faces(points: tuple[Point3, ...]) -> list[_Face]:
    faces = []
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        span = hypot(dx, dy)
        if span <= 1e-8:
            continue
        offset_x, offset_y = -dy / span * 2.25, dx / span * 2.25
        faces.append(_Face((
            (a[0] - offset_x, a[1] - offset_y, a[2] + 0.08),
            (a[0] + offset_x, a[1] + offset_y, a[2] + 0.08),
            (b[0] + offset_x, b[1] + offset_y, b[2] + 0.08),
            (b[0] - offset_x, b[1] - offset_y, b[2] + 0.08),
        ), QColor("#287e83"), -0.14))
    return faces


def _world_chunks(faces: list[_Face]) -> dict[tuple[int, int], list[_Face]]:
    chunks = defaultdict(list)
    for face in faces:
        x, y = (
            sum(vertex[axis] for vertex in face.vertices) / len(face.vertices)
            for axis in (0, 1)
        )
        chunks[floor(x / _TIANMEN_CHUNK_M), floor(y / _TIANMEN_CHUNK_M)].append(face)
    return dict(chunks)


def _nearby_world_faces(
    chunks: dict[tuple[int, int], list[_Face]], eye: Point3, radius_m: float,
) -> list[_Face]:
    x, y, _ = eye
    faces = []
    for (column, row), chunk in chunks.items():
        low_x, low_y = column * _TIANMEN_CHUNK_M, row * _TIANMEN_CHUNK_M
        dx = max(low_x - x, x - low_x - _TIANMEN_CHUNK_M, 0)
        dy = max(low_y - y, y - low_y - _TIANMEN_CHUNK_M, 0)
        if hypot(dx, dy) <= radius_m:
            faces.extend(chunk)
    return faces


def _truck_faces(truck: TruckState, *, small: bool, loaded: bool, color: str | None = None) -> list[_Face]:
    half_length = truck.dimensions.length_m / 2
    half_width = truck.dimensions.width_m / 2
    cos_heading, sin_heading = cos(truck.heading_rad), sin(truck.heading_rad)
    cos_pitch, sin_pitch = cos(truck.pitch_rad), sin(truck.pitch_rad)
    faces = []

    def world(x: float, y: float, z: float) -> Point3:
        forward = x * cos_pitch - z * sin_pitch
        return (
            truck.x_m + forward * cos_heading - y * sin_heading,
            truck.y_m + forward * sin_heading + y * cos_heading,
            truck.z_m + x * sin_pitch + z * cos_pitch,
        )

    def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, color: str):
        frame = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        bottom = [world(x, y, z0) for x, y in frame]
        top = tuple(world(x, y, z1) for x, y in frame)
        paint = QColor(color)
        faces.append(_Face(top, paint.lighter(114)))
        for i, light in enumerate((88, 108, 97, 76)):
            j = (i + 1) % 4
            faces.append(_Face((bottom[i], bottom[j], top[j], top[i]), paint.lighter(light)))

    cab_start = half_length * (0.24 if small else 0.36)
    deck_height = 0.88 if small else 1.18
    cab_roof = 2.28 if small else 3.21
    body_color = color or ("#dc7554" if small else "#d9aa58")
    box(-half_length, half_length, -half_width * 0.87, half_width * 0.87, 0.42, deck_height, "#252f32")
    box(cab_start, half_length, -half_width, half_width, deck_height, cab_roof, body_color)
    box(cab_start + 0.14, half_length + 0.002, -half_width * 1.002, half_width * 1.002,
        cab_roof - 0.69, cab_roof - 0.17, "#475c61")
    box(-half_length + 0.08, cab_start - 0.08, -half_width, half_width, deck_height,
        deck_height + (0.34 if small else 1.23), body_color)
    if loaded:
        box(-half_length + 0.20, cab_start - 0.26, -half_width * 0.82, half_width * 0.82,
            deck_height + 1.15, deck_height + 1.43, "#857b67")

    wheel_radius = 0.33 if small else 0.49
    axles = (-0.54, 0.66) if small else (-0.78, -0.48, 0.66)
    for axle in axles:
        x = axle * half_length
        for y0, y1 in ((-half_width, -half_width * 0.68), (half_width * 0.68, half_width)):
            box(x - wheel_radius, x + wheel_radius, y0, y1, 0.05, wheel_radius * 2, "#262d31")
    for y in (-half_width * 0.71, half_width * 0.71):
        box(-half_length - 0.002, -half_length + 0.07, y - 0.12, y + 0.12,
            deck_height + 0.06, deck_height + 0.19, "#f66d52")
        box(half_length - 0.07, half_length + 0.002, y - 0.12, y + 0.12,
            deck_height + 0.06, deck_height + 0.19, "#ffedbd")
    return faces


class MountainWindow(QWidget):
    reset_requested = Signal()

    def __init__(
        self, simulation: MountainSimulation | MountainTrafficSimulation, *, animate: bool = True,
        local_truck: TruckId | None = None, tianmen: "TianmenScene | None" = None,
    ):
        super().__init__()
        self.simulation = simulation
        self._pressed: set[int] = set()
        self._shared_clock = local_truck is not None
        self._overhead = tianmen is not None or (
            isinstance(simulation, MountainTrafficSimulation) and not self._shared_clock
        )
        self._first_person = False
        self._local_truck: TruckId = local_truck or (
            "B" if isinstance(simulation, MountainTrafficSimulation) and simulation.ai_truck == "A" else "A"
        )
        self._followed: TruckId = self._local_truck
        self._orbit_yaw = 0.0
        self._orbit_pitch = _CHASE_PITCH
        self._orbit_drag_position: QPointF | None = None
        self._wheel_drag_x: float | None = None
        self._wheel_drag_origin = 0.0
        self._controls = _DriverControls()
        self._transport_feedback: TransportAction | None = None
        self._shift_held = QElapsedTimer()
        self._shift_hold_triggered = False
        self._shift_timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._shift_timer.timeout.connect(self._repeat_throttle_reduction)
        station_zones = ()
        if isinstance(simulation, MountainTrafficSimulation) and simulation.transport_demo:
            station_zones = tuple(
                (*simulation.destination_zone(truck_id), _STATIONS["A" if simulation.is_uphill(truck_id) else "B"][2])
                for truck_id in _STATIONS
            )
        self._sections, points = _road_scene(
            simulation.road, station_zones, terrain_backed=tianmen is not None,
            crossings_m=() if tianmen is None else tianmen.stream_crossings_m,
        )
        self._world_faces = []
        self._world_chunks = {}
        self._overview_image: QImage | None = None
        self._tianmen_overview_points: tuple[Point3, ...] = ()
        self._stream_crossing_count = 0
        if tianmen is not None:
            terrain_faces = _terrain_faces(tianmen.terrain, simulation.road, tianmen.watercourse)
            self._world_faces = [
                *terrain_faces,
                *_watercourse_faces(tianmen.watercourse),
                *(face for _, section in self._sections for face in section),
            ]
            self._world_chunks = _world_chunks(self._world_faces)
            self._stream_crossing_count = len(tianmen.stream_crossings_m)
            # Frame the road and valley without filling the view with the empty DEM margin.
            self._tianmen_overview_points = (*points[::8], points[-1], *tianmen.watercourse)
            points += tianmen.watercourse
        bounds = tuple((min(axis), max(axis)) for axis in zip(*points))
        self._scene_center = tuple((low + high) / 2 for low, high in bounds)
        self._scene_span = hypot(bounds[0][1] - bounds[0][0], bounds[1][1] - bounds[1][0])
        if self._shared_clock:
            self._update_driver_title()
        elif tianmen is not None:
            self.setWindowTitle("Rover · 天门山通天大道")
            self.setAccessibleName("天门山通天大道驾驶场景")
        else:
            self.setWindowTitle("Rover · 盘山便道双车" if self._overhead else "Rover · 盘山便道")
            self.setAccessibleName("盘山便道双车驾驶原型" if self._overhead else "盘山便道驾驶原型")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(760, 480)
        self.resize(1080, 680)
        self._timer = None
        if not self._shared_clock:
            self._timer = _FrameTimer(self)
            self._timer.frame_due.connect(self.advance_frame)
            if animate:
                self._timer.start_frames()

    def _update_driver_title(self) -> None:
        sim = self.simulation
        driver = sim.driver(self._local_truck) if isinstance(sim, MountainTrafficSimulation) and sim.round_trip else None
        name = f"{self._local_truck} 车驾驶"
        if driver and driver != self._local_truck:
            name += f" · {driver} 接班"
        self.setWindowTitle(f"Rover · 盘山便道 · {name}")
        self.setAccessibleName(f"{name}窗口")

    def advance_frame(self) -> None:
        if self._shared_clock:
            return
        sim = self.simulation
        dt_s = _FRAME_MS / 1000
        if isinstance(sim, MountainTrafficSimulation):
            sim.step(self._driver_input("A", sim.vehicle("A").truck),
                     self._driver_input("B", sim.vehicle("B").truck), dt_s)
        else:
            sim.step(self._driver_input("A", sim.truck), dt_s)
        self.update()

    def _driver_input(self, truck_id: TruckId, truck: TruckState) -> MountainDriveInput:
        if truck_id != self._local_truck:
            return MountainDriveInput(0, 0, 0)
        forward = Qt.Key.Key_W in self._pressed
        reverse = Qt.Key.Key_S in self._pressed
        brake = Qt.Key.Key_Space in self._pressed
        sim = self.simulation
        if isinstance(sim, MountainTrafficSimulation) and sim.transport_demo and sim.vehicle(truck_id).parking_brake:
            forward = reverse = False
        controls = self._controls
        dt_s = _FRAME_MS / 1000
        arrows = self._pressed & _STEER_KEYS
        turn = _STEERING_CHORDS.get(frozenset(arrows), 0)
        if turn:
            controls.set_steering(controls.steering + turn * _KEYBOARD_STEER_PER_S * dt_s)
        elif Qt.Key.Key_Up not in arrows and self._wheel_drag_x is None:
            angle = abs(controls.steering)
            # Limit the release from full lock and ease out before reaching center.
            rate = max(_MIN_STEER_RETURN_PER_S, min(_MAX_STEER_RETURN_PER_S, angle * _STEER_RETURN_GAIN))
            controls.steering = copysign(max(0.0, angle - rate * dt_s), controls.steering)

        reverse_requested = reverse and not forward
        if brake or forward == reverse or reverse_requested != controls.reverse_requested:
            controls.throttle = 0.0
        controls.reverse_requested = reverse_requested
        if not brake and forward != reverse:
            limit = controls.throttle_limit_pct / 100
            controls.throttle = min(limit, controls.throttle + _PEDAL_PRESS_PER_S * dt_s)

        # Keep steering damped at higher speeds while allowing the road's curve radius.
        steering_factor = max(_MIN_SPEED_STEERING_FACTOR, 2.2 / max(2.2, truck.speed_mps))
        return MountainDriveInput(
            controls.throttle, int(brake), controls.steering * steering_factor, reverse_requested, controls.gear,
            forward_speed_limit_mps=controls.forward_speed_limit_mps,
        )

    def _adjust_throttle_limit(self, change_pct: int) -> None:
        controls = self._controls
        controls.throttle_limit_pct = max(0, min(100, controls.throttle_limit_pct + change_pct))
        controls.throttle = min(controls.throttle, controls.throttle_limit_pct / 100)
        self.update()

    def _repeat_throttle_reduction(self) -> None:
        self._shift_hold_triggered = True
        self._adjust_throttle_limit(-_THROTTLE_STEP_PCT)
        if self._controls.throttle_limit_pct > 0:
            self._shift_timer.start(_SHIFT_REPEAT_MS)

    def _cancel_shift(self) -> None:
        self._shift_timer.stop()
        self._shift_held.invalidate()
        self._shift_hold_triggered = False

    def _in_cab(self) -> bool:
        return self._first_person and not self._overhead

    def _manual_cab(self) -> bool:
        return self._followed == self._local_truck

    def _cab_hint(self) -> str:
        return "拖动方向盘 · 松手回中" if self._manual_cab() else "旁观 · 方向盘只读"

    def _pedal_hint(self) -> str:
        keys = "W/S 前进/倒车   空格 制动"
        shift = "Shift 点按升/长按连降"
        if self._in_cab() and self._manual_cab():
            return f"{keys}   {shift}"
        sim = self.simulation
        truck = sim.vehicle(self._local_truck).truck if isinstance(sim, MountainTrafficSimulation) else sim.truck
        return f"{keys}   油门上限 {self._controls.throttle_limit_pct}% · {self._speed_limit_label(truck)}   {shift}"

    def _speed_limit_label(self, truck: TruckState) -> str:
        limit = REVERSE_SPEED_MPS if truck.reversing else self._controls.forward_speed_limit_mps
        return "空挡滑行" if limit is None else f"限速 {limit * 3.6:.3g} km/h"

    def _viewed_truck(self) -> TruckState:
        sim = self.simulation
        return sim.vehicle(self._followed).truck if isinstance(sim, MountainTrafficSimulation) else sim.truck

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            self._clear_active_input()
        elif event.type() == QEvent.Type.UngrabMouse:
            self._end_pointer_drag()
        # QWidget reserves Tab for focus traversal before short-cut key handling.
        if (
            event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent)
            and not (event.modifiers() & _SHORTCUT_MODIFIERS)
            and event.key() == Qt.Key.Key_Tab and isinstance(self.simulation, MountainTrafficSimulation)
        ):
            if not event.isAutoRepeat():
                self._end_pointer_drag()
                self._followed = "B" if self._followed == "A" else "A"
                self._overhead = False
                self.update()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() & _SHORTCUT_MODIFIERS:
            super().keyPressEvent(event)
            return
        key = event.key()
        if key in _DRIVE_KEYS:
            if not event.isAutoRepeat():
                self._pressed.add(key)
                if key in _PROPULSION_KEYS:
                    self._transport_feedback = None
                if key in _SIDE_ARROWS and self._wheel_drag_x is not None:
                    self._end_pointer_drag()
        elif self._is_transport_key(key):
            if not event.isAutoRepeat():
                self._transport_action(key)
        elif key == Qt.Key.Key_X:
            if not event.isAutoRepeat():
                self._pressed.difference_update(_STEER_KEYS)
                if self._wheel_drag_x is not None:
                    self._end_pointer_drag()
                self._controls.steering = 0.0
                self.update()
        elif key == Qt.Key.Key_Shift:
            if not event.isAutoRepeat() and not self._shift_held.isValid():
                self._shift_held.start()
                self._shift_timer.start(_SHIFT_HOLD_MS)
        elif key in _GEAR_KEYS:
            if not event.isAutoRepeat():
                self._controls.gear = _GEAR_KEYS[key]
                self.update()
        elif key == Qt.Key.Key_V:
            if not event.isAutoRepeat():
                self._end_pointer_drag()
                self._overhead = not self._overhead
                self.update()
        elif key == Qt.Key.Key_F:
            if not event.isAutoRepeat():
                self._end_pointer_drag()
                self._first_person = not self._in_cab()
                self._overhead = False
                self.update()
        elif key == Qt.Key.Key_C:
            if not event.isAutoRepeat():
                self._end_pointer_drag()
                self._overhead = False
                self._first_person = False
                self._orbit_yaw = 0.0
                self._orbit_pitch = _CHASE_PITCH
                self.update()
        elif key == Qt.Key.Key_R:
            if not event.isAutoRepeat():
                if self._shared_clock:
                    self.reset_requested.emit()
                else:
                    self.simulation.reset()
                    self._reset_controls()
                    if self._timer is not None:
                        self._timer.reset_clock()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _is_transport_key(self, key: int) -> bool:
        sim = self.simulation
        return isinstance(sim, MountainTrafficSimulation) and (
            sim.transport_demo and key in _TRANSPORT_KEYS
            or sim.round_trip and key in _RETURN_PREPARATION_KEYS
        )

    def _transport_action(self, key: Qt.Key) -> None:
        sim = self.simulation
        if key == Qt.Key.Key_H:
            outcome = sim.handoff(self._local_truck)
            if outcome is TransportAction.HANDED_OFF:
                self._reset_controls()
        elif key == Qt.Key.Key_T:
            outcome = sim.prepare_return(self._local_truck)
            if outcome is TransportAction.TURNED_AROUND:
                self._clear_active_input()
        elif key == Qt.Key.Key_P:
            outcome = sim.toggle_parking_brake(self._local_truck)
            if outcome in (TransportAction.PARKED, TransportAction.RELEASED):
                self._pressed.difference_update(_PROPULSION_KEYS)
                self._controls.throttle = 0.0
        else:
            outcome = sim.service_cargo(self._local_truck)
        self._transport_feedback = outcome
        self.update()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() in _DRIVE_KEYS:
            if not event.isAutoRepeat():
                self._pressed.discard(event.key())
            event.accept()
        elif event.key() == Qt.Key.Key_Shift:
            if not event.isAutoRepeat() and self._shift_held.isValid():
                if not self._shift_hold_triggered:
                    # Release can arrive before the timer callback when painting takes longer than a frame.
                    held_long = self._shift_held.elapsed() >= _SHIFT_HOLD_MS
                    change = -_THROTTLE_STEP_PCT if held_long else _THROTTLE_STEP_PCT
                    self._adjust_throttle_limit(change)
                self._cancel_shift()
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def _clear_active_input(self) -> None:
        self._pressed.clear()
        self._cancel_shift()
        self._end_pointer_drag()
        self._controls.steering = self._controls.throttle = 0.0

    def _reset_controls(self) -> None:
        self._clear_active_input()
        self._controls = _DriverControls()
        self._transport_feedback = None
        if self._shared_clock:
            self._update_driver_title()
        self.update()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._clear_active_input()
        super().focusOutEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._timer is not None:
            self._timer.stop()
        if self._shared_clock and isinstance(self.simulation, MountainTrafficSimulation):
            self._clear_active_input()
            self.simulation.halt(self._local_truck)
        super().closeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._overhead:
            super().mousePressEvent(event)
            return
        if self._in_cab():
            bounds = wheel_bounds(self.width(), self.height())
            delta = event.position() - bounds.center()
            if not self._manual_cab() or hypot(delta.x(), delta.y()) > bounds.width() / 2 + 5:
                super().mousePressEvent(event)
                return
            self._wheel_drag_x = event.position().x()
            self._wheel_drag_origin = self._controls.steering
            self._pressed.difference_update(_STEER_KEYS)
        else:
            self._orbit_drag_position = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._wheel_drag_x is not None:
            delta_x = self._wheel_drag_x - event.position().x()
            span = max(100.0, wheel_bounds(self.width(), self.height()).width() * 1.10)
            self._controls.set_steering(self._wheel_drag_origin + delta_x / span)
        elif self._orbit_drag_position is not None:
            delta = event.position() - self._orbit_drag_position
            self._orbit_drag_position = event.position()
            self._orbit_yaw = remainder(self._orbit_yaw - delta.x() * _ORBIT_RAD_PER_PIXEL, tau)
            pitch = self._orbit_pitch - delta.y() * _ORBIT_RAD_PER_PIXEL
            self._orbit_pitch = max(_MIN_ORBIT_PITCH, min(_MAX_ORBIT_PITCH, pitch))
        else:
            super().mouseMoveEvent(event)
            return
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and (
            self._wheel_drag_x is not None or self._orbit_drag_position is not None
        ):
            self._end_pointer_drag()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _end_pointer_drag(self) -> None:
        if self._orbit_drag_position is not None or self._wheel_drag_x is not None:
            self._orbit_drag_position = None
            self._wheel_drag_x = None
            self.unsetCursor()
            self.update()

    def _cab_camera(self, truck: TruckState) -> _Camera:
        eye, target = driver_view(truck)
        camera = _Camera(eye, target, self.width(), self.height())
        camera.focal_length *= 0.94
        return camera

    def _camera(self) -> _Camera:
        sim = self.simulation
        if self._overhead:
            x, y, z = self._scene_center
            span = max(self._scene_span, 30.0)
            camera = _Camera((x + 0.12 * span, y - 0.33 * span, z + 0.78 * span),
                             self._scene_center, self.width(), self.height())
            if self._tianmen_overview_points:
                projected = [(x / z, y / z) for x, y, z in
                             map(camera.to_camera_space, self._tianmen_overview_points) if z > camera.near_m]
                x_axis, y_axis = zip(*projected)
                left, right = min(x_axis), max(x_axis)
                bottom, top = min(y_axis), max(y_axis)
                content_top, content_bottom = 104.0, self.height() - 102.0
                camera.focal_length = min(
                    0.80 * self.width() / max(0.05, right - left),
                    (content_bottom - content_top) / max(0.05, top - bottom),
                )
                camera.center_x = self.width() * 0.5 - (left + right) / 2 * camera.focal_length
                camera.center_y = (content_top + content_bottom) / 2 + (top + bottom) / 2 * camera.focal_length
            elif isinstance(sim, MountainTrafficSimulation) and sim.transport_demo:
                # Leave both station aprons below the taller transport cards.
                camera.focal_length *= 0.86
                camera.center_y += 20.0
            return camera

        road = sim.road
        truck = self._viewed_truck()
        if self._in_cab():
            return self._cab_camera(truck)
        direction = 1
        if isinstance(sim, MountainTrafficSimulation):
            downhill = (self._followed == "B") != sim.vehicle(self._followed).turned_for_return
            direction = -1 if downhill else 1
        on_apron = 0.0 < road.apron_extension_m and min(truck.s_m, road.length_m - truck.s_m) <= road.apron_extension_m
        heading = truck.heading_rad if on_apron else road.at(truck.s_m).heading_rad + (pi if direction < 0 else 0)
        pivot = (truck.x_m, truck.y_m, truck.z_m + 1.4)
        yaw = heading + _CHASE_YAW + self._orbit_yaw
        reach = _CHASE_DISTANCE_M * cos(self._orbit_pitch)
        eye = (pivot[0] - reach * cos(yaw), pivot[1] - reach * sin(yaw),
               pivot[2] + _CHASE_DISTANCE_M * sin(self._orbit_pitch))
        if self._orbit_yaw and not self._world_faces:
            eye = _eye_above_ledge(road, pivot, eye)

        if on_apron or not 0.0 < truck.s_m + direction * 8.0 < road.length_m:
            forward = (truck.x_m + 13.0 * cos(heading), truck.y_m + 13.0 * sin(heading), truck.z_m + 1.0)
        else:
            forward = _road_vertex(road.at(truck.s_m + direction * 13.0), -0.45 * direction, 1.0)
        # Keep the approaching road in view from behind, and center the truck during inspection.
        look_ahead = max(0.0, cos(self._orbit_yaw)) ** 2 * min(1.0, reach / (_CHASE_DISTANCE_M * cos(_CHASE_PITCH)))
        target = tuple(center + (ahead - center) * look_ahead for center, ahead in zip(pivot, forward))
        return _Camera(eye, target, self.width(), self.height())

    def _draw_tianmen_overview(self, painter: QPainter, camera: _Camera) -> None:
        # The overview camera is fixed, so the terrain only needs rebuilding on resize.
        if self._overview_image is None or self._overview_image.size() != self.size():
            self._overview_image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
            self._overview_image.fill(Qt.GlobalColor.transparent)
            with QPainter(self._overview_image) as layer:
                camera.draw(layer, self._world_faces, clip_screen=True)
        painter.drawImage(0, 0, self._overview_image)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            self._draw_backdrop(painter)
            sim = self.simulation
            in_cab = self._in_cab()
            own_exterior: list[_Face] = []
            camera = self._camera()
            if self._world_faces:
                if self._overhead:
                    self._draw_tianmen_overview(painter, camera)
                    faces = []
                else:
                    radius = _TIANMEN_CAB_M if in_cab else _TIANMEN_NEARBY_M
                    faces = _nearby_world_faces(self._world_chunks, camera.eye, radius)
            elif isinstance(sim, MountainTrafficSimulation):
                faces = [face for _, section in self._sections for face in section]
            else:
                faces = [face for s_m, section in self._sections
                         if in_cab or self._overhead or self._orbit_yaw or s_m >= sim.truck.s_m - 22.0
                         for face in section]

            fixed_face_count = len(faces)
            if isinstance(sim, MountainTrafficSimulation):
                for truck_id, color in _TRAFFIC_COLORS.items():
                    vehicle = sim.vehicle(truck_id)
                    truck_faces = _truck_faces(vehicle.truck, small=False, loaded=vehicle.loaded, color=color)
                    if in_cab and truck_id == self._followed:
                        own_exterior = truck_faces
                    else:
                        faces.extend(truck_faces)
            else:
                truck_faces = _truck_faces(sim.truck, small=False, loaded=sim.loaded)
                if in_cab:
                    own_exterior = truck_faces
                else:
                    faces.extend(truck_faces)
                if sim.oncoming is not None:
                    faces.extend(_truck_faces(sim.oncoming, small=True, loaded=False))
            camera.draw(painter, faces, clip_screen=bool(self._world_faces))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            if in_cab:
                controls = self._controls
                truck = self._viewed_truck()
                gear = "R" if truck.reversing else controls.gear.value
                draw_cab(
                    painter, self.width(), self.height(), controls.steering, draggable=self._manual_cab(),
                    throttle=controls.throttle, throttle_limit=controls.throttle_limit_pct / 100, gear=gear,
                    speed_limit_label=self._speed_limit_label(truck),
                )
                mirror_faces = faces
                if self._world_faces:
                    mirror_faces = _nearby_world_faces(self._world_chunks, camera.eye, _TIANMEN_MIRROR_M)
                    mirror_faces.extend(faces[fixed_face_count:])
                draw_mirrors(painter, self.width(), self.height(), sim.road, truck, mirror_faces + own_exterior, _Camera)
            if isinstance(sim, MountainTrafficSimulation):
                self._draw_traffic_hud(painter, sim)
            else:
                self._draw_hud(painter, sim)

    def _draw_backdrop(self, painter: QPainter) -> None:
        if self._overhead:
            painter.fillRect(self.rect(), QColor("#566e60"))
            return
        sky = QLinearGradient(0, 0, 0, self.height() * 0.72)
        sky.setColorAt(0, QColor("#8eabb3"))
        sky.setColorAt(0.56, QColor("#d3d9c6"))
        sky.setColorAt(1, QColor("#a2ad93"))
        painter.fillRect(self.rect(), sky)
        painter.setPen(Qt.PenStyle.NoPen)
        for color, ridge in (
            ("#a1afa1", (0.43, 0.39, 0.26, 0.37, 0.3, 0.43, 0.44, 0.33, 0.26, 0.36, 0.28)),
            ("#879786", (0.46, 0.43, 0.38, 0.45, 0.37, 0.48, 0.48, 0.41, 0.36, 0.44, 0.39)),
            ("#778d7c", (0.53, 0.45, 0.51, 0.52, 0.49, 0.53, 0.43, 0.48, 0.43, 0.49, 0.46)),
        ):
            points = [QPointF(self.width() * index / (len(ridge) - 1), self.height() * height)
                      for index, height in enumerate(ridge)]
            points.extend((QPointF(self.width(), self.height()), QPointF(0, self.height())))
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF(points))

    @staticmethod
    def _panel(painter: QPainter, rect: QRectF, color: str = "#eb142123") -> None:
        painter.setPen(QColor("#56737b75"))
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(rect, 10, 10)

    @staticmethod
    def _text(painter: QPainter, x: float, y: float, text: str, size: int = 13,
              color: str = "#f0f1e8", *, bold: bool = False) -> None:
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(size)
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(QPointF(x, y), text)

    def _draw_traffic_hud(self, painter: QPainter, sim: MountainTrafficSimulation) -> None:
        if sim.transport_demo:
            self._draw_transport_hud(painter, sim)
            return

        width = self.width()
        muted, amber = "#a7bab5", "#f5c87f"
        for truck_id, color in _TRAFFIC_COLORS.items():
            vehicle = sim.vehicle(truck_id)
            truck = vehicle.truck
            left = 22 if truck_id == "A" else width - 253
            self._panel(painter, QRectF(left, 22, 231, 126))
            self._text(painter, left + 16, 49, f"{truck_id}  大货车", 17, color, bold=True)
            if truck_id == self._local_truck:
                driver = "本窗" if self._shared_clock else "本机"
            elif sim.ai_truck == truck_id:
                driver = "AI"
            else:
                driver = "另一窗" if self._shared_clock else "未接入"
            load = "重载" if vehicle.loaded else "空载"
            self._text(painter, left + 143, 48, f"{driver} · {load}", 12, muted)
            self._text(painter, left + 16, 91, f"{truck.speed_mps * 3.6:04.1f}", 29, bold=True)
            self._text(painter, left + 83, 91, "km/h", 11, muted)
            self._text(painter, left + 129, 90, f"里程  {truck.s_m:.1f} m", 12, muted)
            if vehicle.collision:
                status = _COLLISIONS.get(vehicle.collision, "车辆发生碰撞")
            elif vehicle.finished:
                status = "抵达终点"
            else:
                status = _movement_status(truck)
                if truck.speed_mps == 0 and truck_id == self._local_truck:
                    status += " · W 起步" if self._controls.throttle_limit_pct else " · Shift 升档"
            highlight = vehicle.collision or truck.reversing
            self._text(painter, left + 16, 126, status, 13, amber if highlight else muted)
            self._text(painter, left + 129, 126, f"高程  {truck.z_m:.1f} m", 12, muted)

        left = width / 2 - 100
        self._panel(painter, QRectF(left, 22, 200, 126))
        if self._overhead:
            camera = "全局俯视"
            detail = f"会车湾  {sim.road.bay_start_m:g}–{sim.road.bay_end_m:g} m"
        elif self._in_cab():
            camera = f"驾驶室  {self._followed}"
            detail = self._cab_hint()
        else:
            camera = f"跟车视角  {self._followed}"
            detail = "左键拖动环视"
        self._text(painter, left + 16, 48, camera, 15, bold=True)
        gap = abs(sim.vehicle("B").truck.s_m - sim.vehicle("A").truck.s_m)
        self._text(painter, left + 16, 74, f"沿路相距  {gap:.1f} m", 12, muted)
        if sim.passing_phase is None:
            clearance = "—" if sim.closest_clearance_m is None else f"{sim.closest_clearance_m:.2f} m"
            self._text(painter, left + 16, 97, f"最近会车净距  {clearance}", 12, amber)
        else:
            phase, a_instruction, b_instruction = _BAY_GUIDANCE[sim.passing_phase]
            self._text(painter, left + 16, 97, f"会车 1 · {phase}", 13, amber, bold=True)
            detail = a_instruction if self._local_truck == "A" else b_instruction
        self._text(painter, left + 16, 125, detail, 11, muted)
        self._draw_traffic_controls(painter, sim)

    def _draw_traffic_controls(self, painter: QPainter, sim: MountainTrafficSimulation) -> None:
        width, height = self.width(), self.height()
        self._panel(painter, QRectF(22, height - 80, width - 44, 58))
        self._text(painter, 39, height - 63, f"{self._local_truck}   {self._pedal_hint()}", 12,
                   _TRAFFIC_COLORS[self._local_truck], bold=True)
        self._text(painter, 39, height - 47, _STEERING_HINT, 12, "#a7bab5")
        if sim.transport_demo:
            keys = "P 驻车/解除" if sim.returning else "P 驻车/解除   L 装卸"
            self._text(painter, width - 176, height - 47, keys, 12, "#f5c87f")
        if sim.round_trip and not sim.returning:
            keys = "H 换班   T 辅助掉头" if self._local_truck == "A" else "T 辅助掉头"
            self._text(painter, width - 176, height - 63, keys, 12, "#f5c87f")

        self._draw_view_keys(painter, ("Tab  切换视角", "F  驾驶室", "V  切换俯视", "C  镜头回正", "R  重开"))

    def _draw_transport_hud(self, painter: QPainter, sim: MountainTrafficSimulation) -> None:
        width = self.width()
        muted, amber, green = "#a7bab5", "#f5c87f", "#a8d6be"
        truck_id = self._local_truck
        vehicle = sim.vehicle(truck_id)
        truck = vehicle.truck
        destination = sim.destination_status(truck_id)
        uphill = sim.is_uphill(truck_id)
        station = _STATIONS["A" if uphill else "B"][0]
        half_length = truck.dimensions.length_m / 2
        beyond_bay = (truck.s_m - half_length > sim.road.bay_end_m if uphill
                      else truck.s_m + half_length < sim.road.bay_start_m)
        phase = None if beyond_bay else sim.passing_phase

        self._panel(painter, QRectF(22, 22, 190, 144))
        self._text(painter, 38, 49, f"本车 {truck_id}", 19, _TRAFFIC_COLORS[truck_id], bold=True)
        self._text(painter, 151, 49, "重载" if vehicle.loaded else "空载", 13, muted)
        self._text(painter, 38, 100, f"{truck.speed_mps * 3.6:04.1f}", 35, bold=True)
        self._text(painter, 132, 99, "km/h", 11, muted)
        motion = (_COLLISIONS.get(vehicle.collision, "发生碰撞") if vehicle.collision
                  else "驻车制动" if vehicle.parking_brake else _movement_status(truck))
        self._text(painter, 38, 138, motion, 13, amber if vehicle.parking_brake or vehicle.collision else muted)
        self._text(painter, 125, 138, f"{truck.s_m:.1f} m", 12, muted)

        left = width / 2 - 148
        self._panel(painter, QRectF(left, 22, 296, 144))
        camera = "全局俯视" if self._overhead else f"{'驾驶室' if self._in_cab() else '跟车视角'} {self._followed}"
        if sim.round_trip:
            camera += f" · {sim.driver(truck_id)} 驾驶"
        self._text(painter, left + 16, 48, camera, 12, muted)
        if destination.ready:
            distance = "整车已入站"
        elif destination.remaining_m == 0.0:
            distance = "需对齐站区"
        else:
            remaining = destination.remaining_m
            gap = "<0.1 m" if remaining < 0.1 else f"{remaining:.1f} m"
            distance = f"整车还差 {gap}"
        self._text(painter, left + 16, 72, f"{station} · {distance}", 13)
        action, detail = self._transport_guidance(sim, vehicle, destination, phase)
        complete = action in ("首程完成", "整轮完成", "到站待卸")
        self._text(painter, left + 16, 111, action, 20, green if complete else amber, bold=True)
        if detail:
            self._text(painter, left + 16, 140, detail, 12, muted)

        right = width - 212
        self._panel(painter, QRectF(right, 22, 190, 144))
        header, progress = self._transport_progress(sim)
        self._text(painter, right + 16, 48, header, 15, bold=True)
        for index, (seat, (label, done)) in enumerate(zip(_STATIONS, progress)):
            collision = sim.vehicle(seat).collision
            mark = "✓" if done else "×" if collision else "○"
            color = green if done else amber if collision else muted
            self._text(painter, right + 16, 82 + index * 25, f"{mark} {label}", 12, color)
        if phase is not None and (sim.returning or not sim.transport_complete):
            encounter = 2 if sim.returning else 1
            self._text(painter, right + 16, 140, f"会车 {encounter} · {_BAY_GUIDANCE[phase][0]}", 12, muted)
        self._draw_traffic_controls(painter, sim)

    def _transport_progress(self, sim: MountainTrafficSimulation) -> tuple[str, tuple[tuple[str, bool], ...]]:
        a, b = sim.vehicle("A"), sim.vehicle("B")
        if sim.returning:
            a_done = sim.round_trip_complete
            b_done = b.parking_brake and sim.in_destination("B")
            return "返程进度", (("C 已回场" if a_done else "C 空车下山", a_done),
                               ("B 到站待卸" if b_done else "B 载货上山", b_done))
        if sim.round_trip and sim.transport_complete:
            driver = sim.driver("A")
            a_label = "C 已掉头" if a.turned_for_return else "C 等待掉头" if driver == "C" else "A 等待换班"
            return "返程准备", ((a_label, a.turned_for_return),
                               ("B 已掉头" if b.turned_for_return else "B 等待掉头", b.turned_for_return))
        return "首程进度", tuple((f"{seat} {station}{cargo_action}", sim.vehicle(seat).cargo_serviced)
                                 for seat, (station, cargo_action, _) in _STATIONS.items())

    def _transport_guidance(
        self, sim: MountainTrafficSimulation, vehicle: TrafficVehicle, destination: DestinationStatus,
        phase: BayPassingPhase | None,
    ) -> tuple[str, str]:
        truck_id = self._local_truck
        truck = vehicle.truck
        if not sim.round_trip and sim.transport_complete:
            return "首程完成", ""
        if vehicle.collision:
            return "按 R 重开", _COLLISIONS.get(vehicle.collision, "车辆发生碰撞")
        if vehicle.cargo_serviced and not sim.round_trip:
            return "等待另一车", ""
        if sim.returning and truck_id == "A" and sim.round_trip_complete:
            return "整轮完成", "C 已完成山脚回场"
        if sim.round_trip and not sim.returning and vehicle.cargo_serviced:
            if vehicle.turned_for_return:
                peer = "B" if truck_id == "A" else "A"
                return f"保持驻车，等待 {peer} 车", "两车准备就绪后发车"
            end_distance = sim.road.length_m - truck.s_m if sim.is_uphill(truck_id) else truck.s_m
            on_apron = 0.0 < sim.road.apron_extension_m and end_distance <= sim.road.apron_extension_m
            needs_handoff = truck_id == "A" and sim.driver("A") == "A"
            if (destination.ready or on_apron) and vehicle.parking_brake:
                if needs_handoff:
                    if not destination.ready:
                        return "返回作业区换班", "整车进站，停稳后按 P 驻车"
                    return "按 H 交给 C", "驻车期间换班"
                if self._transport_feedback is TransportAction.ALIGN_WITH_ROAD:
                    return "调整站内停车位置", "按 P 解除驻车，调整后再驻车"
                if sim.road.apron_extension_m:
                    return "按 T 辅助掉头", "也可解除驻车，在站坪内自行掉头"
                return "按 T 辅助掉头", "掉头后保持驻车"
            if on_apron and not needs_handoff:
                return "站坪内低速掉头", "对正出口车道，停稳后按 P 驻车"
        if truck.speed_mps > 0.0 and (destination.ready or self._transport_feedback is TransportAction.MOVING):
            return "按空格停稳", "停稳后按 P 驻车"
        if destination.ready:
            if sim.returning:
                if not vehicle.parking_brake:
                    return "按 P 驻车", ""
                if truck_id == "A":
                    if sim.vehicle("B").collision:
                        return "C 已回场", "B 车发生碰撞，按 R 重开"
                    return "回场待确认", "需完成第二次会车"
                return ("整轮完成", "B 已到站待卸") if sim.round_trip_complete else ("到站待卸", "等待 C 回场")
            if vehicle.parking_brake:
                return f"按 L {_STATIONS[truck_id][1]}", ""
            if sim.round_trip and vehicle.cargo_serviced:
                return "按 P 驻车", "驻车后继续准备返程"
            return "按 P 驻车", "驻车后按 L 装卸"

        uphill = sim.is_uphill(truck_id)
        peer = "B" if truck_id == "A" else "A"
        peer_driver = sim.driver(peer) if sim.round_trip else peer
        if phase in (BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING):
            if uphill:
                return f"保持停稳，等 {peer_driver} 车通过", "等候出湾提示"
            if vehicle.parking_brake:
                return "按 P 解除驻车后通行", "沿主路低速通过"
            return _BAY_GUIDANCE[phase][2], "车尾驶离湾段后再停稳"
        if phase is BayPassingPhase.READY_TO_MERGE:
            if uphill and vehicle.parking_brake:
                return "按 P 解除驻车后出湾", "确认通道后低速并回主路"
            return _BAY_GUIDANCE[phase][1 if uphill else 2], ""
        if phase is BayPassingPhase.ABORTED:
            return "按 R 重开", "本次会车已中止"
        if phase is BayPassingPhase.WAITING:
            if vehicle.parking_brake:
                if not uphill:
                    return f"保持驻车，等 {peer_driver} 车让行", "收到通行提示后再解除驻车"
                return "按 P 解除驻车", "驶向会车湾"
            detail = "整车入站后才能装卸" if self._transport_feedback is TransportAction.OUTSIDE_STATION else ""
            return ("靠右驶入会车湾停稳" if uphill else f"到湾口停车等 {peer_driver} 车让行"), detail

        if destination.remaining_m > 0.0:
            road_heading = sim.road.at(truck.s_m).heading_rad
            facing_uphill = cos(truck.heading_rad - road_heading) >= 0.0
            key = "W" if facing_uphill == uphill else "S"
            instruction = f"按 {key} 继续进站"
        else:
            key = None
            instruction = "调整车身位置"
        if vehicle.parking_brake:
            return "按 P 解除驻车", f"解除后{instruction}"
        if key is not None and truck.speed_mps > 0.0 and truck.reversing != (key == "S"):
            detail = "停稳后按 S 倒车调整" if key == "S" else "停稳后按 W 前进"
            return "按空格停稳", detail
        if key and self._controls.throttle_limit_pct == 0:
            return instruction, "油门上限 0%，先点按 Shift"
        detail = "整车入站后停稳并驻车" if sim.returning or vehicle.cargo_serviced else "整车入站后才能装卸"
        return instruction, detail

    def _draw_view_keys(self, painter: QPainter, labels: tuple[str, ...]) -> None:
        for index, label in enumerate(labels):
            x = 39 + index * (self.width() - 75) / len(labels)
            self._text(painter, x, self.height() - 31, label, 12, "#f5c87f")

    def _draw_hud(self, painter: QPainter, sim: MountainSimulation) -> None:
        width, height = self.width(), self.height()
        truck = sim.truck
        muted, amber = "#a7bab5", "#f5c87f"
        self._panel(painter, QRectF(22, 22, 304, 117))
        self._text(painter, 39, 49, "天门山通天大道" if self._world_faces else "盘山便道", 18, bold=True)
        self._text(painter, 232, 49, "重载大货车" if sim.loaded else "空载大货车", 12, amber)
        self._text(painter, 39, 106, f"{truck.speed_mps * 3.6:04.1f}", 37, bold=True)
        self._text(painter, 129, 105, "km/h", 13, muted)
        self._text(painter, 39, 126, _movement_status(truck), 12, amber if truck.reversing else muted)
        distance = (f"{truck.s_m / 1000:.3f} / {sim.road.length_m / 1000:.2f} km" if self._world_faces else
                    f"{truck.s_m:.1f} / {sim.road.length_m:g} m")
        self._text(painter, 172 if self._world_faces else 184, 81, f"里程  {distance}", 12)
        self._text(painter, 184, 105, f"高程  {truck.z_m:.1f} m", 12, muted)

        self._panel(painter, QRectF(width - 246, 22, 224, 142))
        if self._overhead:
            camera, camera_hint = "全局俯视", "C  返回正后方"
        elif self._in_cab():
            camera, camera_hint = "驾驶室", self._cab_hint()
        else:
            camera, camera_hint = "第三人称", "左键拖动环视     C  镜头回正"
        self._text(painter, width - 229, 49, camera, 16, bold=True)
        if self._world_faces:
            self._text(painter, width - 229, 75, f"跨溪路段  {self._stream_crossing_count} 处", 13)
        else:
            if sim.oncoming is None:
                traffic = "对向小货车  未启用"
            else:
                separation = sim.oncoming.s_m - truck.s_m
                passed = separation < -(truck.dimensions.length_m + sim.oncoming.dimensions.length_m) / 2
                traffic = "对向小货车  已通过" if passed else f"对向小货车  {max(0.0, separation):.0f} m"
            self._text(painter, width - 229, 75, traffic, 13)
            clearance = "—" if sim.closest_clearance_m is None else f"{sim.closest_clearance_m:.2f} m"
            self._text(painter, width - 229, 99, f"最近会车净距  {clearance}", 13, amber)
            self._text(painter, width - 229, 120,
                       f"会车湾  {sim.road.bay_start_m:g}–{sim.road.bay_end_m:g} m", 11, muted)
        self._text(painter, width - 229, 146, camera_hint, 12)

        self._panel(painter, QRectF(22, height - 80, width - 44, 58))
        self._text(painter, 39, height - 63, self._pedal_hint(), 12, "#f0f1e8", bold=True)
        self._text(painter, 39, height - 47, _STEERING_HINT, 12, muted)
        self._draw_view_keys(painter, ("F  驾驶室", "V  切换俯视", "C  镜头回正", "R  重开"))

        if sim.collision or sim.finished:
            message = _COLLISIONS.get(sim.collision, "车辆发生碰撞") if sim.collision else "抵达终点"
            left, top = 22, height - 176
            self._panel(painter, QRectF(left, top, 228, 84), "#f3382b25" if sim.collision else "#f3233932")
            self._text(painter, left + 23, top + 33, message, 20, amber, bold=True)
            self._text(painter, left + 23, top + 60, "按 R 重新开始", 13)


class _TwoTruckWindows(QObject):
    def __init__(self, simulation: MountainTrafficSimulation, *, animate: bool):
        super().__init__()
        self.simulation = simulation
        self.windows = (
            MountainWindow(simulation, animate=False, local_truck="A"),
            MountainWindow(simulation, animate=False, local_truck="B"),
        )
        for window in self.windows:
            window.reset_requested.connect(self.reset)
        self._arrange()
        # Show A last so the driver who must approach the bay starts with focus.
        for window in reversed(self.windows):
            window.show()
        self.windows[0].setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._timer = _FrameTimer(self)
        self._timer.frame_due.connect(self.advance_frame)
        if animate:
            self._timer.start_frames()

    def _arrange(self) -> None:
        a, b = self.windows
        screen = a.screen().availableGeometry()
        height = min(a.height(), max(a.minimumHeight(), screen.height() - 80))
        gap = 22
        side_by_side = (screen.width() - gap - 24) // 2
        if side_by_side >= a.minimumWidth():
            width = min(a.width(), side_by_side)
            left = screen.left() + (screen.width() - 2 * width - gap) // 2
            top = screen.top() + (screen.height() - height) // 2
            a.move(left, top)
            b.move(left + width + gap, top)
        else:
            width = min(a.width(), max(a.minimumWidth(), screen.width() - 68))
            # Keep both titles reachable when the desktop cannot fit two views side by side.
            a.move(screen.left() + 52, screen.top() + 44)
            b.move(screen.left() + 10, screen.top() + 8)
        for window in self.windows:
            window.resize(width, height)

    def advance_frame(self) -> None:
        a, b = self.windows
        if not (a.isVisible() or b.isVisible()):
            self._timer.stop()
            return
        stopped = MountainDriveInput(0, 1, 0)
        a_controls = a._driver_input("A", self.simulation.vehicle("A").truck) if a.isVisible() else stopped
        b_controls = b._driver_input("B", self.simulation.vehicle("B").truck) if b.isVisible() else stopped
        self.simulation.step(a_controls, b_controls, _FRAME_MS / 1000)
        for window in self.windows:
            window.update()

    def reset(self) -> None:
        self.simulation.reset()
        for window in self.windows:
            window._reset_controls()
        self._timer.reset_clock()


def show_two_truck_windows(simulation: MountainTrafficSimulation, *, animate: bool = True) -> _TwoTruckWindows:
    """Open two independently focused seats and return the owner of their shared clock."""
    if simulation.ai_truck is not None:
        raise ValueError("two driving windows require both trucks to be manual")
    return _TwoTruckWindows(simulation, animate=animate)
