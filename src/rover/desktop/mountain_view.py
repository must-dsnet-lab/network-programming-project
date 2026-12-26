"""A keyboard-driven 3D view of the local mountain-road simulation."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from math import atan2, ceil, copysign, cos, floor, hypot, pi, radians, remainder, sin, tan, tau
from time import monotonic_ns
from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QCloseEvent, QFocusEvent, QFont, QImage, QKeyEvent, QLinearGradient, QMouseEvent, QPaintEvent, QPainter,
    QPolygonF, QTransform, QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from rover.core.mountain_impacts import ImpactState
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import (
    PLAYER_LATERAL_M, REVERSE_SPEED_MPS, MountainDriveInput, MountainGear, MountainSimulation, TruckState,
    mountain_forward_speed_limit_mps,
)
from rover.core.mountain_traffic import (
    BayPassingPhase, DestinationStatus, MountainTrafficSimulation, TrafficVehicle, TransportAction, TruckId,
)
from rover.desktop.mountain_cab import STEERING_WHEEL_LOCK_DEG, draw_cab, wheel_bounds
from rover.desktop.mountain_cargo import cargo_mesh
from rover.desktop.mountain_coach import coach_faces
from rover.desktop.mountain_mirrors import MirrorDraw, draw_mirrors, driver_view, windshield_center
from rover.desktop.mountain_stations import delivery_station_faces, delivery_station_terraces
from rover.desktop.tianmen_drive_menu import DriveMenu
from rover.desktop.tianmen_dual_windows import Rect, dual_windows

if TYPE_CHECKING:
    from rover.core.tianmen_scene import TianmenScene, TianmenTerrain
    from rover.desktop.mountain_gpu_view import MountainGpuView


type Point3 = tuple[float, float, float]
type RenderBackend = Literal["auto", "gpu", "software"]
type StationZone = tuple[float, float, str]
type TerrainTiles = dict[tuple[int, int], list[list[Point3]]]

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
_TIANMEN_KEYBOARD_STEER_PER_S = 0.5
_COACH_STEER_PER_S = 6.0
_TIANMEN_FULL_STEER_SPEED_MPS = 4.0
_TIANMEN_STEERING_WHEEL_LOCK_DEG = 720.0
_STEER_RETURN_GAIN = 3.4
_MIN_STEER_RETURN_PER_S = 0.27
_MAX_STEER_RETURN_PER_S = 1.25
_PEDAL_PRESS_PER_S = 1.4
_MIN_SPEED_STEERING_FACTOR = 0.32
_STEERING_HINT = "↑+←/→ 转动   按住 ↑ 保舵   松开 ↑ 回中   X 立即回中"
_TRAFFIC_COLORS: dict[TruckId, str] = {"A": "#d9aa58", "B": "#6eb5b1"}
_COLLISIONS = {"rock_wall": "擦碰岩壁", "guardrail": "撞到护栏", "oncoming": "两车碰撞", "fall": "车辆坠落"}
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
_OVERVIEW_YAW = atan2(-0.33, 0.12)
_OVERVIEW_PITCH = atan2(0.78, hypot(0.12, 0.33))
_OVERVIEW_DISTANCE_FACTOR = hypot(0.12, 0.33, 0.78)
_MIN_OVERVIEW_PITCH, _MAX_OVERVIEW_PITCH = radians(22), radians(85)
_MIN_OVERVIEW_ZOOM, _MAX_OVERVIEW_ZOOM = 0.5, 24.0
_OVERVIEW_SETTLE_MS = 125
_TIANMEN_CHUNK_M = 48.0
_TIANMEN_NEARBY_M = 175.0
_TIANMEN_CAB_M = 105.0
_TIANMEN_MIRROR_M = 62.0
_COLLISION_JOLT_NS = 260_000_000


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


@dataclass(frozen=True, slots=True)
class DeliveryLinks:
    """Connection state takes precedence over the last vehicle poses in the HUD."""

    control_alert: str = ""
    peer: str = ""
    paused: bool = False

    def partner(self, sim: MountainTrafficSimulation, seat: TruckId) -> str:
        other = "B" if seat == "A" else "A"
        vehicle = sim.vehicle(other)
        label = f"{other} 车"
        finished = sim.delivery_result is not None
        if not finished:
            if self.control_alert:
                return "暂无数据"
            if self.peer == "offline":
                return label + "已断线"
            if self.peer == "protected":
                return label + "控制中断"
            if self.peer == "left":
                return label + "已退出"
            if self.peer == "waiting":
                return label + "未入场"
        if not finished and sim.ai_truck == other:
            label += " AI 驾驶"
        elif vehicle.cargo_serviced:
            return label + "已" + _STATIONS[other][1]
        else:
            label += "已驻车" if vehicle.parking_brake else "行驶中" if vehicle.truck.speed_mps > 0 else "已停稳"
        if finished or self.paused or vehicle.cargo_serviced or sim.vehicle(seat).cargo_serviced:
            return label
        # Both seats see the same phase, even after one truck passes the end of the bay.
        if sim.passing_phase is BayPassingPhase.READY_TO_MERGE:
            if sim.yielding_truck is None:
                return label
            return label + (" · 已通过" if sim.yielding_truck == seat else " · 可并线")
        phase = {
            BayPassingPhase.WAITING: "待会车", BayPassingPhase.READY_TO_PASS: "准备会车",
            BayPassingPhase.PASSING: "会车中", BayPassingPhase.COMPLETE: "会车完成",
            BayPassingPhase.ABORTED: "会车中断",
        }.get(sim.passing_phase)
        return f"{label} · {phase}" if phase else label


def _dot(first: Point3, second: Point3) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _road_vertex(point: RoadPoint, lateral_m: float, height_m: float = 0.0) -> Point3:
    return (*point.offset_xy(lateral_m), point.z_m + height_m)


@dataclass(frozen=True, slots=True)
class _Face:
    vertices: tuple[Point3, ...]
    color: QColor
    depth_bias: float = 0.0  # Keeps painted lines above the surface they share.
    image: QImage | None = None
    guardrail_stations_m: tuple[float, ...] = ()
    pavement: bool = False


@dataclass(frozen=True, slots=True)
class _OverviewRaster:
    image: QImage
    viewport: tuple[int, int]
    focal_length: float
    origin_x: float
    origin_y: float
    preview: bool

    def target(self, camera: "_Camera") -> QRectF:
        scale = camera.focal_length / self.focal_length
        return QRectF(
            camera.center_x - self.origin_x * scale, camera.center_y - self.origin_y * scale,
            self.image.width() * scale, self.image.height() * scale,
        )

    def draw(self, painter: QPainter, target: QRectF, viewport: QRectF) -> None:
        visible = target.intersected(viewport)
        scale = self.image.width() / target.width()
        source = QRectF(
            (visible.left() - target.left()) * scale, (visible.top() - target.top()) * scale,
            visible.width() * scale, visible.height() * scale,
        )
        painter.drawImage(visible, self.image, source)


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

    def screen_slopes(self, pad_x: int = 0, pad_y: int = 0) -> tuple[float, float, float, float]:
        return (
            (-pad_x - self.center_x) / self.focal_length,
            (self.width + pad_x - self.center_x) / self.focal_length,
            (self.center_y - self.height - pad_y) / self.focal_length,
            (self.center_y + pad_y) / self.focal_length,
        )

    @staticmethod
    def _clip_frame(vertices: list[Point3], slopes: tuple[float, float, float, float]) -> list[Point3]:
        for axis, slope, side in zip((0, 0, 1, 1), slopes, (1, -1, 1, -1)):
            distances = [side * (point[axis] - point[2] * slope) for point in vertices]
            if min(distances) >= 0.0:
                continue
            if max(distances) < 0.0:
                return []
            clipped = []
            previous, previous_distance = vertices[-1], distances[-1]
            for point, distance in zip(vertices, distances):
                if (previous_distance >= 0.0) != (distance >= 0.0):
                    weight = previous_distance / (previous_distance - distance)
                    clipped.append(tuple(a + (b - a) * weight for a, b in zip(previous, point)))
                if distance >= 0.0:
                    clipped.append(point)
                previous, previous_distance = point, distance
            vertices = clipped
        return vertices

    @staticmethod
    def _pavement_strips(vertices: list[Point3]) -> list[list[Point3]]:
        a, b, c, d = vertices
        span = max(abs(a[2] - b[2]), abs(d[2] - c[2]))
        if min(a[2], b[2], c[2], d[2]) > 65.0 or span <= 3.0:
            return [vertices]
        count = min(8, ceil(span / 2.5))
        # A nearby lane seen crosswise can fill the screen. Sort short lateral strips so its
        # near half still covers the cut terrain under it even if its far half is much deeper.
        near, far = [a], [d]
        for index in range(1, count):
            weight = index / count
            near.append(tuple(start + weight * (stop - start) for start, stop in zip(a, b)))
            far.append(tuple(start + weight * (stop - start) for start, stop in zip(d, c)))
        near.append(b)
        far.append(c)
        return [[near[index], near[index + 1], far[index + 1], far[index]] for index in range(count)]

    def draw(
        self, painter: QPainter, faces: list[_Face], *, clip_screen: bool = False,
        pad_x: int = 0, pad_y: int = 0,
    ) -> None:
        transformed = {}
        visible = []
        slopes = self.screen_slopes(pad_x, pad_y)
        for face in faces:
            vertices = []
            for point in face.vertices:
                if point not in transformed:
                    transformed[point] = self.to_camera_space(point)
                vertices.append(transformed[point])
            parts = self._pavement_strips(vertices) if clip_screen and face.pavement else [vertices]
            for part in parts:
                image = face.image
                if any(vertex[2] < self.near_m for vertex in part):
                    part = self.clip_near(part)
                    if len(part) < 3:
                        continue
                    image = None
                visible_part = self._clip_frame(part, slopes) if clip_screen else part
                if len(visible_part) < 3:
                    continue
                # A rock's near corner outside the viewport must not pull the depth of its far visible face forward.
                depth = sum(vertex[2] for vertex in visible_part) / len(visible_part) + face.depth_bias
                # Preserve the full quad's texture mapping. QPainter clips it at the viewport.
                visible.append((depth, part if image is not None else visible_part, face.color, image))

        painter.setPen(Qt.PenStyle.NoPen)
        for _, vertices, color, image in sorted(visible, key=lambda item: item[0], reverse=True):
            polygon = QPolygonF([
                QPointF(self.center_x + x * self.focal_length / z, self.center_y - y * self.focal_length / z)
                for x, y, z in vertices
            ])
            if image is not None:
                self._draw_face_image(painter, image, polygon)
            else:
                painter.setBrush(color)
                painter.drawPolygon(polygon)

    def _draw_face_image(self, painter: QPainter, image: QImage, polygon: QPolygonF) -> None:
        # The same lettering is visible from the reverse side of the board.
        top, side = polygon[1] - polygon[0], polygon[3] - polygon[0]
        if top.x() * side.y() - top.y() * side.x() < 0:
            polygon = QPolygonF([polygon[index] for index in (1, 0, 3, 2)])
        width, height = image.width(), image.height()
        source = QPolygonF([QPointF(0, 0), QPointF(width, 0), QPointF(width, height), QPointF(0, height)])
        transform = QTransform.quadToQuad(source, polygon)
        if transform is not None:
            painter.save()
            painter.setWorldTransform(transform, combine=True)
            painter.drawImage(QPointF(0, 0), image)
            painter.restore()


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


def _stream_bridge_spans(road: MountainRoad, crossings_m: tuple[float, ...]) -> tuple[tuple[float, float], ...]:
    return tuple((max(0.0, station - 5.0), min(road.length_m, station + 5.0)) for station in crossings_m)


def _guardrail_faces(start: RoadPoint, end: RoadPoint, right: float, next_right: float, *, post: bool) -> list[_Face]:
    near, far = start.s_m, end.s_m
    stations = (near, near, far, far)
    faces = [
        _Face((
            _road_vertex(start, right - 0.03, 0.64), _road_vertex(start, right - 0.03, 0.82),
            _road_vertex(end, next_right - 0.03, 0.82), _road_vertex(end, next_right - 0.03, 0.64),
        ), QColor("#bbc0b4"), guardrail_stations_m=stations),
        _Face((
            _road_vertex(start, right - 0.14, 0.82), _road_vertex(start, right - 0.03, 0.82),
            _road_vertex(end, next_right - 0.03, 0.82), _road_vertex(end, next_right - 0.14, 0.82),
        ), QColor("#d8d9c5"), guardrail_stations_m=stations),
    ]
    if post:
        foot = _road_vertex(start, right - 0.07, -0.12)
        top = _road_vertex(start, right - 0.07, 0.84)
        dx, dy = cos(start.heading_rad) * 0.16, sin(start.heading_rad) * 0.16
        faces.append(_Face((foot, (foot[0] + dx, foot[1] + dy, foot[2]),
                            (top[0] + dx, top[1] + dy, top[2]), top), QColor("#81938e"),
                           guardrail_stations_m=(near,) * 4))
    return faces


def _road_scene(
    road: MountainRoad, station_zones: tuple[StationZone, ...] = (),
    *, terrain_backed: bool = False, crossings_m: tuple[float, ...] = (), mark_bay_thresholds: bool = False,
) -> tuple[list[tuple[float, list[_Face]]], tuple[Point3, ...]]:
    # Keep road and shoulder edges on the simulation's actual collision bounds.
    zone_edges = {station for lower, upper, _ in station_zones for station in (lower, upper)}
    half_stripe_m = 0.35
    station_lines = tuple((max(0.0, s - half_stripe_m), min(road.length_m, s + half_stripe_m))
                          for s in sorted(zone_edges))
    crossings = _stream_bridge_spans(road, crossings_m)
    crossing_edges = {s for a, b in crossings for s in (a, b)}
    rail_edges = {station for gap in road.guardrail_gaps_m for station in gap}
    road_stations = sorted({*range(0, int(road.length_m), 2), road.length_m} | zone_edges | crossing_edges | rail_edges)
    stations = sorted(set(road_stations) | {s for line in station_lines for s in line})
    points = [road.at(s_m) for s_m in stations]
    edges = [road.bounds(s_m) for s_m in stations]
    sections = []
    for index, (start, end) in enumerate(zip(points, points[1:])):
        road_index = bisect_right(road_stations, start.s_m) - 1
        right, left = edges[index]
        next_right, next_left = edges[index + 1]
        faces = []

        def strip(
            color: str, near: tuple[float, float], far: tuple[float, float], height: float = 0.0, bias: float = 0.0,
            *, pavement: bool = False,
        ) -> None:
            vertices = tuple(_road_vertex(point, offset, height) for point, offset in (
                (start, near[0]), (start, near[1]), (end, far[1]), (end, far[0]),
            ))
            faces.append(_Face(vertices, QColor(color), bias, pavement=pavement))

        road_right, next_road_right = -start.width_m / 2, -end.width_m / 2
        surface = next(
            (color for lower, upper, color in station_zones if lower <= start.s_m and end.s_m <= upper),
            "#444b50",
        )
        station_line = any(a <= start.s_m and end.s_m <= b for a, b in station_lines)
        if station_line:
            # The stripe occupies the middle of the paved cross-section. The
            # three parts meet on shared edges with no road beneath the stripe.
            margin = 0.20
            for paint, near, far in (
                (surface, (road_right, road_right + margin), (next_road_right, next_road_right + margin)),
                ("#e8c88e", (road_right + margin, left - margin), (next_road_right + margin, next_left - margin)),
                (surface, (left - margin, left), (next_left - margin, next_left)),
            ):
                strip(paint, near, far, pavement=True)
        else:
            strip(surface, (road_right, left), (next_road_right, next_left), pavement=True)
        if right < road_right or next_right < next_road_right:
            strip("#546666", (right, road_right), (next_right, next_road_right), pavement=True)
        strip("#eee3c7", (left - 0.15, left - 0.08), (next_left - 0.15, next_left - 0.08), 0.018, -0.07)
        strip("#eee3c7", (right + 0.08, right + 0.15), (next_right + 0.08, next_right + 0.15), 0.018, -0.07)
        if (not station_line and road_index % 3 == 0
                and (not road.apron_extension_m or surface == "#444b50")):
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
                    shade = QColor(color).lighter(100 + round(8 * sin(road_index * 1.6 + level * 0.5)))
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

        if road.has_guardrail((start.s_m + end.s_m) / 2):
            post = (road_index % 2 == 0 and start.s_m == road_stations[road_index]) or start.s_m in rail_edges
            faces.extend(_guardrail_faces(start, end, right, next_right, post=post))
        sections.append((start.s_m, faces))

    if mark_bay_thresholds:
        # Mark the usable bay ends on the widened pavement clear of the through lanes.
        for station in (road.bay_start_m, road.bay_end_m):
            vertices = []
            for s, outer in ((station - 0.19, True), (station - 0.19, False),
                             (station + 0.19, False), (station + 0.19, True)):
                point = road.at(s)
                lateral = road.bounds(s)[0] + 0.42 if outer else -point.width_m / 2 - 0.42
                vertices.append(_road_vertex(point, lateral, 0.04))
            sections.append((station, [_Face(tuple(vertices), QColor("#f5cf8d"), -0.13)]))

    if road.apron_extension_m:
        sections.extend(_apron_faces(road))
    return sections, tuple((point.x_m, point.y_m, point.z_m) for point in points)


def _with_guardrail_deformation(
    road: MountainRoad, faces: list[_Face], deflection_at: Callable[[float], float],
) -> list[_Face]:
    shifts: dict[float, tuple[RoadPoint, float]] = {}
    adjusted = []
    for face in faces:
        if not face.guardrail_stations_m:
            adjusted.append(face)
            continue
        vertices = []
        for (x, y, z), station in zip(face.vertices, face.guardrail_stations_m):
            if station not in shifts:
                shifts[station] = road.at(station), deflection_at(station)
            point, deflection = shifts[station]
            # Hold the foot of each post in place and bend its top with the rail.
            fraction = min(1.0, max(0.0, (z - point.z_m) / 0.64))
            offset = deflection * fraction
            vertices.append((x + sin(point.heading_rad) * offset,
                             y - cos(point.heading_rad) * offset, z - 0.28 * offset))
        geometry = tuple(vertices)
        adjusted.append(replace(face, vertices=geometry) if geometry != face.vertices else face)
    return adjusted


_LANDSCAPE_HAZE = QColor("#566e60")


def _ground_color(slope_x: float, slope_y: float, lighting: int = 104) -> QColor:
    slope = hypot(slope_x, slope_y)
    rock = min(1.0, max(0.0, (slope - 0.42) / 0.65))
    color = QColor(round(84 + 39 * rock), round(112 + 11 * rock), round(68 + 40 * rock))
    light = (slope_x - slope_y) / hypot(1.0, slope)
    return color.lighter(round(lighting + 16 * light))


def _landscape_color(a: Point3, b: Point3, c: Point3, haze: float = 0.0) -> QColor:
    ux, uy, uz = (b[i] - a[i] for i in range(3))
    vx, vy, vz = (c[i] - a[i] for i in range(3))
    determinant = ux * vy - uy * vx
    color = _ground_color((uz * vy - uy * vz) / determinant, (ux * vz - uz * vx) / determinant)
    if haze:
        color = QColor.fromRgbF(
            (1.0 - haze) * color.redF() + haze * _LANDSCAPE_HAZE.redF(),
            (1.0 - haze) * color.greenF() + haze * _LANDSCAPE_HAZE.greenF(),
            (1.0 - haze) * color.blueF() + haze * _LANDSCAPE_HAZE.blueF(),
        )
    return color


def _perimeter_faces(terrain: "TianmenTerrain") -> list[_Face]:
    rings = getattr(terrain, "perimeter_rings", ())
    faces = []
    for index, (inner, outer) in enumerate(zip(rings, rings[1:])):
        haze = max(0.0, (index - 2) / max(1, len(rings) - 4)) ** 1.6
        step = 1 if len(inner) == len(outer) else 2
        for column, (c, d) in enumerate(zip(outer, outer[1:] + outer[:1])):
            start = column * step
            end = min(start + step, len(inner))
            a, b = inner[start], inner[end % len(inner)]
            color = _landscape_color(a, b, d, haze)
            # At a level-of-detail transition, split the wider face at the
            # inner ring's extra vertex so both edges stay watertight.
            faces.append(_Face((a, d, c), color))
            if end == start + 2:
                middle = inner[start + 1]
                faces.append(_Face((a, middle, d), color))
                faces.append(_Face((middle, b, d), color))
            else:
                faces.append(_Face((a, b, d), color))
    return faces


def _distant_terrain_faces(terrain: "TianmenTerrain") -> list[_Face]:
    # The undetailed DEM cuts beneath the near-road surface in driving view
    # and joins the far rings at the same perimeter vertices.
    if not getattr(terrain, "perimeter_rings", ()):
        return []
    faces = _perimeter_faces(terrain)
    rows, columns = len(terrain.heights_m) - 1, len(terrain.heights_m[0]) - 1

    def vertex(row: int, col: int) -> Point3:
        return (terrain.x0_m + col * terrain.spacing_m, terrain.y0_m + row * terrain.spacing_m,
                terrain.heights_m[row][col])

    def add_triangle(a: Point3, b: Point3, c: Point3) -> None:
        faces.append(_Face((a, b, c), _landscape_color(a, b, c)))

    for row in range(0, rows, 2):
        north = min(row + 2, rows)
        for col in range(0, columns, 2):
            east = min(col + 2, columns)
            corners = (vertex(row, col), vertex(row, east), vertex(north, east), vertex(north, col))
            horizontal = east - col == 2
            vertical = north - row == 2
            subdivide = (
                vertex(row, col + 1) if horizontal and row == 0 else None,
                vertex(row + 1, east) if vertical and east == columns else None,
                vertex(north, col + 1) if horizontal and north == rows else None,
                vertex(row + 1, col) if vertical and col == 0 else None,
            )
            if any(subdivide):
                boundary = [point for pair in zip(corners, subdivide) for point in pair if point is not None]
                center = tuple(sum(axis) / 4 for axis in zip(*corners))
                for a, b in zip(boundary, boundary[1:] + boundary[:1]):
                    add_triangle(center, a, b)
            else:
                a, b, c, d = corners
                add_triangle(a, b, c)
                add_triangle(a, c, d)
    return faces


def _terrain_tile(terrain: "TianmenTerrain", x: float, y: float) -> tuple[int, int]:
    return floor((y - terrain.y0_m) / terrain.spacing_m), floor((x - terrain.x0_m) / terrain.spacing_m)


def _terrain_mesh_height(terrain: "TianmenTerrain", mesh: TerrainTiles, x: float, y: float) -> float | None:
    row, column = _terrain_tile(terrain, x, y)
    tile = mesh.get((row, column))
    if tile is None:
        return None
    count = len(tile) - 1
    sub_x = count * ((x - terrain.x0_m) / terrain.spacing_m - column)
    sub_y = count * ((y - terrain.y0_m) / terrain.spacing_m - row)
    i, j = min(floor(sub_x), count - 1), min(floor(sub_y), count - 1)
    u, v = sub_x - i, sub_y - j
    a, b, c, d = tile[j][i][2], tile[j][i + 1][2], tile[j + 1][i][2], tile[j + 1][i + 1][2]
    return a + v * (d - a) + (u - v) * (b - a) if u >= v else a + u * (d - a) + (v - u) * (c - a)


def _terrain_clear_camera(terrain: "TianmenTerrain", mesh: TerrainTiles, pivot: Point3, eye: Point3) -> Point3:
    offset = tuple(b - a for a, b in zip(pivot, eye))

    def along(fraction: float) -> Point3:
        x, y, z = (a + fraction * b for a, b in zip(pivot, offset))
        return x, y, z

    def obstructed(fraction: float) -> bool:
        x, y, z = along(fraction)
        ground = _terrain_mesh_height(terrain, mesh, x, y)
        return ground is not None and z < ground + 0.5

    # Test the whole sight line. A camera outside the rock may still be behind the nearest ridge.
    clear = 0.0
    for step in range(1, 17):
        blocked = step / 16
        if not obstructed(blocked):
            clear = blocked
            continue
        for _ in range(5):
            middle = (clear + blocked) / 2
            if obstructed(middle):
                blocked = middle
            else:
                clear = middle
        return along(max(0.01, clear))
    return eye


def _left_cliff_barrier_faces(road: MountainRoad, stations: Sequence[float]) -> list[_Face]:
    cross_sections = []
    for station in stations:
        point = road.at(station)
        _, left_edge = road.bounds(station)
        cross_sections.append(tuple(_road_vertex(point, left_edge + offset, height) for offset, height in (
            (0.0, 0.0), (0.0, 0.74), (0.22, 0.74), (0.30, -0.10),
        )))

    road_face, cap, cliff_face = QColor("#878980"), QColor("#b8b8a7"), QColor("#777c76")
    faces = [_Face(cross_sections[0], road_face), _Face(cross_sections[-1], road_face)]
    for first, last in zip(cross_sections, cross_sections[1:]):
        for i, color in enumerate((road_face, cap, cliff_face)):
            faces.append(_Face((first[i], last[i], last[i + 1], first[i + 1]), color))
    return faces


def _terrain_faces(
    terrain: "TianmenTerrain", road: MountainRoad, watercourse: tuple[Point3, ...],
    crossings_m: tuple[float, ...] = (), *,
    station_terraces: tuple[tuple[float, float, int, float], ...] = (), mesh: TerrainTiles | None = None,
    show_left_cliff_barriers: bool = False,
) -> list[_Face]:
    spacing = terrain.spacing_m
    fine_count = max(1, ceil(spacing / 4.0))
    fine_step = spacing / fine_count
    mesh_diagonal = hypot(fine_step, fine_step)
    terrace_transition = mesh_diagonal + 5.0
    road_tiles = defaultdict(list)
    terrace_tiles = defaultdict(list)
    gap_tiles = defaultdict(list)
    stream_tiles = defaultdict(list)
    if mesh is None:
        mesh = {}

    def index_feature(tiles, feature, x: float, y: float, reach: float) -> None:
        first_column = floor((x - reach - terrain.x0_m) / spacing)
        last_column = floor((x + reach - terrain.x0_m) / spacing)
        first_row = floor((y - reach - terrain.y0_m) / spacing)
        last_row = floor((y + reach - terrain.y0_m) / spacing)
        for row in range(first_row, last_row + 1):
            for column in range(first_column, last_column + 1):
                tiles[row, column].append(feature)

    road_points = [road.at(station) for station in (*range(0, int(road.length_m), 2), road.length_m)]
    for point in road_points:
        edges = road.bounds(point.s_m)
        radius = max(abs(edge) for edge in edges)
        index_feature(road_tiles, (point, radius), point.x_m, point.y_m, radius + 11.0)
        for start, end in road.guardrail_gaps_m:
            distance = max(start - point.s_m, point.s_m - end, 0.0)
            if distance < mesh_diagonal + 4.0:
                strength = min(1.0, (mesh_diagonal + 4.0 - distance) / 4.0)
                gap = point, cos(point.heading_rad), sin(point.heading_rad), edges[0], strength
                index_feature(gap_tiles, gap, point.x_m, point.y_m, radius + 13.0)
        for start, end, side, extent in station_terraces:
            distance = max(start - point.s_m, point.s_m - end, 0.0)
            if distance < 5.0:
                edge = edges[0 if side < 0 else 1] * side
                feature = point, cos(point.heading_rad), sin(point.heading_rad), side, edge, extent, 1 - distance / 5
                index_feature(terrace_tiles, feature, point.x_m, point.y_m, radius + extent + terrace_transition + 1.0)
    for point in watercourse:
        index_feature(stream_tiles, point, point[0], point[1], 11.0)

    faces = _perimeter_faces(terrain)
    for row, (lower, upper) in enumerate(zip(terrain.heights_m, terrain.heights_m[1:])):
        for column, (sw, se, nw, ne) in enumerate(zip(lower, lower[1:], upper, upper[1:])):
            road_grade = road_tiles.get((row, column), ())
            terraces = terrace_tiles.get((row, column), ())
            gaps = gap_tiles.get((row, column), ())
            stream_grade = stream_tiles.get((row, column), ())
            count = fine_count if road_grade or terraces or stream_grade else 1
            step = spacing / count
            tile = []
            near_road = []
            for j in range(count + 1):
                fy = j / count
                y = terrain.y0_m + row * spacing + j * step
                strip = []
                roadside = []
                for i in range(count + 1):
                    fx = i / count
                    x = terrain.x0_m + column * spacing + i * step
                    original = (1.0 - fy) * (sw + (se - sw) * fx) + fy * (nw + (ne - nw) * fx)
                    fill, ceiling = original, float("inf")
                    under_deck = False
                    # Include the vertices of triangles that straddle the open edge.
                    # Otherwise a raised under-deck vertex lifts the visible slope
                    # above the terrain used by a falling truck just outside the road.
                    exposed = 0.0
                    for point, forward_x, forward_y, edge, strength in gaps:
                        dx, dy = x - point.x_m, y - point.y_m
                        along = abs(forward_x * dx + forward_y * dy)
                        outward = edge - (forward_x * dy - forward_y * dx)
                        if along < 4.0 and outward > -mesh_diagonal - 2.0:
                            exposed = max(exposed, strength * min(1.0, (4.0 - along) / 2.0,
                                                                   (outward + mesh_diagonal + 2.0) / 2.0))
                    for point, radius in road_grade:
                        shoulder_distance = hypot(x - point.x_m, y - point.y_m) - radius
                        under_deck = under_deck or shoulder_distance < 2.0
                        if shoulder_distance < 11.0:
                            blend = min(1.0, (11.0 - shoulder_distance) / 5.5)
                            bed_z = point.z_m - 0.85
                            fill = max(fill, original + (bed_z - original) * blend * (1.0 - exposed))
                            # A lower road constrains the ground even where the upper road requires fill.
                            ceiling = min(ceiling, bed_z + (1.0 - blend) * max(12.0, original - bed_z))
                    z = min(fill, ceiling)
                    for point, forward_x, forward_y, side, edge, extent, end_blend in terraces:
                        dx, dy = x - point.x_m, y - point.y_m
                        along = abs(forward_x * dx + forward_y * dy)
                        outward = side * (forward_x * dy - forward_y * dx) - edge
                        # Cut every vertex of a triangle crossing the terrace edge
                        # before tapering into the original upper slope.
                        shoulder = extent + terrace_transition - outward
                        if along < 6.0 and outward > -2.0 and shoulder > 0.0:
                            fade = end_blend * min(1.0, (6.0 - along) / 4.0, shoulder / 5.0)
                            floor_z = point.z_m - 0.85
                            z = min(z, original + min(0.0, floor_z - original) * fade)
                    graded = z
                    for stream_x, stream_y, stream_z in stream_grade:
                        distance = hypot(x - stream_x, y - stream_y)
                        if distance < 11.0 and graded > stream_z - 0.42:
                            blend = min(1.0, (11.0 - distance) / 6.5)
                            z = min(z, graded + (stream_z - 0.42 - graded) * blend)
                    strip.append((x, y, z))
                    roadside.append(under_deck)
                tile.append(strip)
                near_road.append(roadside)
            mesh[row, column] = tile

            for j, (south, north) in enumerate(zip(tile, tile[1:])):
                for i, (a, b, c, d) in enumerate(zip(south, south[1:], north, north[1:])):
                    slope_x = (b[2] + d[2] - a[2] - c[2]) / (2.0 * step)
                    slope_y = (c[2] + d[2] - a[2] - b[2]) / (2.0 * step)
                    # The painter sorts whole polygons by average depth. Near the road,
                    # ground triangles can otherwise paint over a physically higher deck.
                    common_edge = near_road[j][i] or near_road[j + 1][i + 1]
                    depth_bias = step * 0.62
                    faces.append(_Face((a, b, d), _ground_color(slope_x, slope_y),
                                       depth_bias if common_edge or near_road[j][i + 1] else 0.0))
                    faces.append(_Face((a, d, c), _ground_color(slope_x, slope_y, 101),
                                       depth_bias if common_edge or near_road[j + 1][i] else 0.0))

    def location(x: float, y: float) -> tuple[int, int]:
        return _terrain_tile(terrain, x, y)

    def support_base(vertex: Point3) -> Point3:
        x, y, z = vertex
        ground = _terrain_mesh_height(terrain, mesh, x, y)
        return (x, y, z - 0.75 if ground is None else min(ground - 0.16, z - 0.26))

    def crosses_lower_surface(vertex: Point3, station: float) -> bool:
        x, y, z = vertex
        cell = location(x, y)

        def passes_above(point: RoadPoint) -> bool:
            return abs(point.s_m - station) > 25.0 and z - point.z_m > 3.0

        if any(
            passes_above(point)
            and hypot(x - point.x_m, y - point.y_m) <= radius + 0.8
            for point, radius in road_tiles.get(cell, ())
        ):
            return True
        # Buildings and aprons extend beyond the lower route's paved lanes.
        for point, forward_x, forward_y, side, edge, extent, end_blend in terrace_tiles.get(cell, ()):
            if end_blend < 0.8 or not passes_above(point):
                continue
            dx, dy = x - point.x_m, y - point.y_m
            outward = side * (forward_x * dy - forward_y * dx) - edge
            if abs(forward_x * dx + forward_y * dy) < 3.0 and -0.8 <= outward <= extent + 0.8:
                return True
        return False

    bridges = _stream_bridge_spans(road, crossings_m)
    stations = sorted({point.s_m for point in road_points} | {s for span in bridges for s in span})
    edges = [
        tuple(_road_vertex(road.at(station), lateral) for lateral in road.bounds(station))
        for station in stations
    ]
    retaining_face = (QColor("#777667"), QColor("#8b8576"))
    deck_face = QColor("#777c77")
    left_cliffs: list[tuple[int, int]] = []
    for index, (first, last) in enumerate(zip(edges, edges[1:])):
        start, end = stations[index:index + 2]
        if any(lower <= start and end <= upper for lower, upper in bridges):
            continue  # The road mesh already supplies the stream bridge fascia.
        for side, (a, b) in enumerate(zip(first, last)):
            mid = tuple((near + far) / 2 for near, far in zip(a, b))
            x, y, z = mid
            open_channel = any(
                z - stream_z > 1.5 and hypot(x - stream_x, y - stream_y) < 4.3
                for stream_x, stream_y, stream_z in stream_tiles.get(location(x, y), ())
            )
            if open_channel or any(crosses_lower_surface(point, (start + end) / 2) for point in (a, mid, b)):
                faces.append(_Face((a, b, (b[0], b[1], b[2] - 0.75), (a[0], a[1], a[2] - 0.75)), deck_face))
            else:
                faces.append(_Face((a, b, support_base(b), support_base(a)), retaining_face[side]))

        if not show_left_cliff_barriers:
            continue
        middle = (start + end) / 2
        if any(lower <= middle <= upper and side == 1 for lower, upper, side, _ in station_terraces):
            continue
        point = road.at(middle)
        _, left_edge = road.bounds(middle)
        near_ground = _terrain_mesh_height(terrain, mesh, *point.offset_xy(left_edge + 0.4))
        far_ground = _terrain_mesh_height(terrain, mesh, *point.offset_xy(left_edge + 3.0))
        if (near_ground is not None and near_ground < point.z_m - 2.0
                and far_ground is not None and far_ground < point.z_m - 4.0):
            # The existing collision line still applies where the uphill side
            # borders a drop instead of meeting rock. Make that edge visible.
            if left_cliffs and left_cliffs[-1][1] == index:
                left_cliffs[-1] = (left_cliffs[-1][0], index + 1)
            else:
                left_cliffs.append((index, index + 1))

    for start, end in left_cliffs:
        if stations[end] - stations[start] >= 8.0:
            faces.extend(_left_cliff_barrier_faces(road, stations[start:end + 1]))
    for a, b in (edges[0], edges[-1]):
        faces.append(_Face((a, b, support_base(b), support_base(a)), retaining_face[0]))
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


def _bound_world_chunks(chunks: dict[tuple[int, int], list[_Face]]) -> list[tuple[Point3, float, list[_Face]]]:
    # Bound every vertex, including polygons that extend beyond their assigned tile.
    bounds = []
    for chunk in chunks.values():
        axes = tuple(zip(*(point for face in chunk for point in face.vertices)))
        ranges = [(min(axis), max(axis)) for axis in axes]
        center = tuple((low + high) / 2 for low, high in ranges)
        radius = hypot(*((high - low) / 2 for low, high in ranges))
        bounds.append((center, radius, chunk))
    return bounds


def _visible_world_faces(
    chunks: list[tuple[Point3, float, list[_Face]]], camera: _Camera, pad_x: int, pad_y: int,
) -> list[_Face]:
    return [face for index in _visible_chunk_indices(chunks, camera, pad_x, pad_y) for face in chunks[index][2]]


def _visible_chunk_indices(
    chunks: list[tuple[Point3, float, list[_Face]]], camera: _Camera, pad_x: int = 0, pad_y: int = 0,
    *, distance_limit_m: float | None = None,
) -> Iterator[int]:
    left, right, bottom, top = camera.screen_slopes(pad_x, pad_y)
    left_scale, right_scale, bottom_scale, top_scale = (hypot(1.0, edge) for edge in (left, right, bottom, top))
    for index, (center, radius, _) in enumerate(chunks):
        x, y, depth = camera.to_camera_space(center)
        if (depth + radius < camera.near_m
                or x + radius * left_scale < depth * left or x - radius * right_scale > depth * right
                or y + radius * bottom_scale < depth * bottom or y - radius * top_scale > depth * top):
            continue
        if distance_limit_m is None or hypot(x, y, depth) <= distance_limit_m + radius:
            yield index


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


def _wheel_ground_offset(road: MountainRoad, truck: TruckState, foot: Point3) -> float:
    projection = road.project(*foot[:2], near_station_m=truck.s_m)
    right, left = road.bounds(projection.point.s_m)
    if not right <= projection.lateral_m <= left:
        return 0.0
    # Suspension is visual only. Fit this wheel to the local deck without moving the simulated truck.
    return max(-0.5, min(0.5, projection.point.z_m - foot[2]))


def _truck_faces(
    truck: TruckState, *, small: bool, loaded: bool, color: str | None = None,
    cargo_route_key: str | None = None, support_road: MountainRoad | None = None,
) -> list[_Face]:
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

    def box(
        x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, color: str,
        *, divide: int = 1,
    ):
        frame = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        bottom = [world(x, y, z0) for x, y in frame]
        top = tuple(world(x, y, z1) for x, y in frame)
        paint = QColor(color)
        for i in range(divide):
            start = x0 + (x1 - x0) * i / divide
            end = x0 + (x1 - x0) * (i + 1) / divide
            faces.append(_Face((world(start, y0, z1), world(end, y0, z1), world(end, y1, z1),
                                world(start, y1, z1)), paint.lighter(114)))
            # Short panels sort by their own depth instead of the entire vehicle side.
            for y, light in ((y0, 88), (y1, 97)):
                faces.append(_Face((world(start, y, z0), world(end, y, z0), world(end, y, z1),
                                    world(start, y, z1)), paint.lighter(light)))
        for i, light in ((1, 108), (3, 76)):
            j = (i + 1) % 4
            faces.append(_Face((bottom[i], bottom[j], top[j], top[i]), paint.lighter(light)))

    cab_start = half_length * (0.24 if small else 0.36)
    deck_height = 0.88 if small else 1.18
    cab_roof = 2.28 if small else 3.21
    body_color = color or ("#dc7554" if small else "#d9aa58")
    box(-half_length, half_length, -half_width * 0.87, half_width * 0.87, 0.42, deck_height, "#252f32",
        divide=1 if cargo_route_key is None else 10)
    box(cab_start, half_length, -half_width, half_width, deck_height, cab_roof, body_color)
    box(cab_start + 0.14, half_length + 0.002, -half_width * 1.002, half_width * 1.002,
        cab_roof - 0.69, cab_roof - 0.17, "#475c61")
    if cargo_route_key is None:
        box(-half_length + 0.08, cab_start - 0.08, -half_width, half_width, deck_height,
            deck_height + (0.34 if small else 1.23), body_color)
        if loaded:
            box(-half_length + 0.20, cab_start - 0.26, -half_width * 0.82, half_width * 0.82,
                deck_height + 1.15, deck_height + 1.43, "#857b67")
    else:
        bed_start, bed_end = -half_length + .08, cab_start - .14
        inner_width, floor = half_width - .13, deck_height + .12
        box(bed_start, bed_end, -half_width, half_width, deck_height, floor, "#526163", divide=10)
        box(bed_start, bed_end, -half_width, -inner_width, floor, floor + .73, body_color, divide=14)
        box(bed_start, bed_end, inner_width, half_width, floor, floor + .73, body_color, divide=14)
        box(bed_start, bed_start + .13, -inner_width, inner_width, floor, floor + .66, body_color)
        box(bed_end - .13, bed_end, -inner_width, inner_width, floor, floor + .93, body_color)
        if loaded:
            center = (bed_start + bed_end) / 2
            length = bed_end - bed_start - .40
            for vertices, paint in cargo_mesh(cargo_route_key):
                faces.append(_Face(tuple(world(center + x * length, y * 1.92 * inner_width, floor + z * 1.12)
                                         for x, y, z in vertices), QColor(paint)))

    wheel_radius = 0.33 if small else 0.49
    axles = (-0.54, 0.66) if small else (-0.78, -0.48, 0.66)
    angles = tuple(tau * i / 10 for i in range(10))
    for axle in axles:
        x = axle * half_length
        for y0, y1 in ((-half_width, -half_width * 0.68), (half_width * 0.68, half_width)):
            if cargo_route_key is None:
                box(x - wheel_radius, x + wheel_radius, y0, y1, 0.05, wheel_radius * 2, "#262d31")
                continue
            outer_y = y0 if y0 < 0.0 else y1
            offset_z = (0.0 if support_road is None else
                        _wheel_ground_offset(support_road, truck, world(x, (y0 + y1) / 2, 0.0)))

            def rim(y: float, radius: float) -> tuple[Point3, ...]:
                points = (world(x + radius * sin(angle), y, wheel_radius - radius * cos(angle)) for angle in angles)
                return tuple((px, py, pz + offset_z) for px, py, pz in points)

            inner, outer = rim(y1 if outer_y == y0 else y0, wheel_radius), rim(outer_y, wheel_radius)
            for i, start in enumerate(inner):
                end = (i + 1) % len(angles)
                color_index = ("#303a3e", "#252c30", "#20272a")[i % 3]
                faces.append(_Face((start, inner[end], outer[end], outer[i]), QColor(color_index)))
            faces.append(_Face(outer, QColor("#242d31")))
            hub_y = outer_y + copysign(0.010, outer_y)
            faces.append(_Face(rim(hub_y, wheel_radius * .55), QColor("#647579"), -.016))
    for y in (-half_width * 0.71, half_width * 0.71):
        box(-half_length - 0.002, -half_length + 0.07, y - 0.12, y + 0.12,
            deck_height + 0.06, deck_height + 0.19, "#f66d52")
        box(half_length - 0.07, half_length + 0.002, y - 0.12, y + 0.12,
            deck_height + 0.06, deck_height + 0.19, "#ffedbd")
    return faces


class MountainWindow(QWidget):
    reset_requested = Signal()
    pause_requested = Signal()
    closed = Signal()
    _online_drive = False

    def __init__(
        self, simulation: MountainSimulation | MountainTrafficSimulation, *, animate: bool = True,
        local_truck: TruckId | None = None, tianmen: "TianmenScene | None" = None,
        render_backend: RenderBackend = "software",
    ):
        super().__init__()
        self.gpu_view: MountainGpuView | None = None
        self.simulation = simulation
        self._is_tianmen = tianmen is not None
        self._coach = bool(getattr(tianmen, "coach", False))
        self._pressed: set[int] = set()
        self._steering_tick_ns: int | None = None
        self._shared_clock = local_truck is not None
        self._pause_dialog: DriveMenu | None = None
        self._delivery = simulation.delivery if isinstance(simulation, MountainTrafficSimulation) else None
        self._overhead = not self._delivery and (
            (self._is_tianmen and not self._coach)
            or (isinstance(simulation, MountainTrafficSimulation) and not self._shared_clock)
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
        self._overview_yaw = _OVERVIEW_YAW
        self._overview_pitch = _OVERVIEW_PITCH
        self._overview_zoom = 1.0
        self._overview_pan = QPointF()
        self._overview_drag_position: QPointF | None = None
        self._overview_drag_button = Qt.MouseButton.NoButton
        self._overview_settle_timer = QTimer(self, singleShot=True, interval=_OVERVIEW_SETTLE_MS)
        self._overview_settle_timer.timeout.connect(self.update)
        self._controls = _DriverControls(throttle_limit_pct=40 if self._coach else 0)
        self._transport_feedback: TransportAction | None = None
        self._last_visible_impact: ImpactState | None = None
        self._collision_jolt_start_ns: int | None = None
        self._drawn_guardrail_revision = 0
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
            mark_bay_thresholds=self._delivery is not None,
        )
        self._world_faces = []
        self._terrain = tianmen.terrain if tianmen is not None else None
        self._terrain_tiles: TerrainTiles = {}
        self._world_chunks = {}
        self._driving_landscape: list[_Face] = []
        self._overview_image: _OverviewRaster | None = None
        self._overview_wide_image: _OverviewRaster | None = None
        self._overview_chunks: list[tuple[Point3, float, list[_Face]]] = []
        self._overview_preview_layers: tuple[list[tuple[Point3, float, list[_Face]]], ...] = ()
        self._tianmen_overview_points: tuple[Point3, ...] = ()
        self._stream_crossing_count = 0
        if tianmen is not None:
            terrain_faces = _terrain_faces(
                tianmen.terrain, simulation.road, tianmen.watercourse, tianmen.stream_crossings_m,
                station_terraces=delivery_station_terraces(self._delivery) if self._delivery is not None else (),
                mesh=self._terrain_tiles,
                show_left_cliff_barriers=self._delivery is not None,
            )
            self._driving_landscape = _distant_terrain_faces(tianmen.terrain)
            water_faces = _watercourse_faces(tianmen.watercourse)
            self._world_faces = [
                *terrain_faces,
                *water_faces,
                *(face for _, section in self._sections for face in section),
            ]
            if self._delivery is not None:
                self._world_faces.extend(delivery_station_faces(simulation.road, self._delivery, _Face))
            self._world_chunks = _world_chunks(self._world_faces)
            # Keep the full paved surface, including the station stripes, in the
            # simplified view over coarse terrain while the map is moving.
            preview_landscape = self._driving_landscape or terrain_faces
            preview_route = [*water_faces, *(face for _, section in self._sections
                                             for face in section if face.pavement or face is section[0])]
            self._overview_preview_layers = tuple(
                _bound_world_chunks(_world_chunks(faces)) for faces in (preview_landscape, preview_route)
            )
            self._stream_crossing_count = len(tianmen.stream_crossings_m)
            # Frame the road and valley without filling the view with the empty DEM margin.
            self._tianmen_overview_points = (*points[::8], points[-1], *tianmen.watercourse)
            self._overview_chunks = _bound_world_chunks(self._world_chunks)
            points += tianmen.watercourse
        bounds = tuple((min(axis), max(axis)) for axis in zip(*points))
        self._scene_center = tuple((low + high) / 2 for low, high in bounds)
        self._scene_span = hypot(bounds[0][1] - bounds[0][0], bounds[1][1] - bounds[1][0])
        if self._shared_clock or self._delivery:
            self._update_driver_title()
        elif self._coach:
            self.setWindowTitle("Rover · 天门山景区中巴")
            self.setAccessibleName("天门山景区中巴驾驶场景")
        elif self._is_tianmen:
            self.setWindowTitle("Rover · 天门山通天大道")
            self.setAccessibleName("天门山通天大道驾驶场景")
        else:
            self.setWindowTitle("Rover · 盘山便道双车" if self._overhead else "Rover · 盘山便道")
            self.setAccessibleName("盘山便道双车驾驶原型" if self._overhead else "盘山便道驾驶原型")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(760, 480)
        self.resize(1080, 680)
        use_gpu = render_backend == "gpu" or (
            render_backend == "auto" and QApplication.platformName() == "windows"
        )
        if use_gpu and self._delivery is not None and self._world_chunks:
            from rover.desktop.mountain_gpu_view import MountainGpuView

            self.gpu_view = MountainGpuView(self, require_hardware=render_backend == "auto")
            self.gpu_view.failed.connect(self._use_software_renderer, Qt.ConnectionType.QueuedConnection)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.gpu_view)
        self._timer = None
        if not self._shared_clock:
            self._timer = _FrameTimer(self)
            self._timer.frame_due.connect(self.advance_frame)
            if animate:
                self._timer.start_frames()

    @property
    def render_backend(self) -> Literal["gpu", "software"]:
        return "gpu" if self.gpu_view is not None else "software"

    def _use_software_renderer(self) -> None:
        view = self.gpu_view
        if view is not None:
            self.gpu_view = None
            view.hide()
            view.deleteLater()
            self.update()

    def update(self, *args) -> None:
        super().update(*args)
        if self.gpu_view is not None:
            self.gpu_view.update()

    def _update_driver_title(self) -> None:
        sim = self.simulation
        driver = sim.driver(self._local_truck) if isinstance(sim, MountainTrafficSimulation) and sim.round_trip else None
        name = f"{self._local_truck} 车驾驶"
        if driver and driver != self._local_truck:
            name += f" · {driver} 接班"
        scene_name = "天门山运输" if self._delivery else "盘山便道"
        mode = ""
        if self._delivery:
            mode = " · 本机双窗" if self._shared_clock else " · 本机驾驶"
        self.setWindowTitle(f"Rover · {scene_name} · {name}{mode}")
        self.setAccessibleName(f"{name}窗口")

    def advance_frame(self) -> None:
        if self._shared_clock or self.pause_menu_open:
            return
        sim = self.simulation
        dt_s = _FRAME_MS / 1000
        if isinstance(sim, MountainTrafficSimulation):
            settled = sim.delivery_result is not None
            if not settled:
                sim.step(self._driver_input("A", sim.vehicle("A").truck),
                         self._driver_input("B", sim.vehicle("B").truck), dt_s)
            self._refresh_drive_frame(settled=settled)
        else:
            sim.step(self._driver_input("A", sim.truck), dt_s)
            self.update()

    def _refresh_drive_frame(self, *, settled: bool) -> None:
        if self._delivery is not None:
            sim = self.simulation
            if self._drawn_guardrail_revision != sim.guardrail_revision:
                self._drawn_guardrail_revision = sim.guardrail_revision
                self._clear_overview_rasters()
            impact = sim.vehicle(self._local_truck).impact
            seen = self._last_visible_impact
            if impact is not None and impact.collision_count > (seen.collision_count if seen else 0):
                self._last_visible_impact = impact
                self._collision_jolt_start_ns = monotonic_ns()
        if self._collision_jolt_start_ns is not None:
            if monotonic_ns() - self._collision_jolt_start_ns >= _COLLISION_JOLT_NS:
                self._collision_jolt_start_ns = None
            self.update()
        elif not settled:
            self.update()

    @property
    def collision_feedback_active(self) -> bool:
        start_ns = self._collision_jolt_start_ns
        return (start_ns is not None and not self._overhead and self._followed == self._local_truck
                and monotonic_ns() - start_ns < _COLLISION_JOLT_NS)

    def _driver_input(self, truck_id: TruckId, truck: TruckState) -> MountainDriveInput:
        if truck_id != self._local_truck:
            return MountainDriveInput(0, 0, 0)
        forward = Qt.Key.Key_W in self._pressed
        reverse = Qt.Key.Key_S in self._pressed
        sim = self.simulation
        parked = sim.vehicle(truck_id).parking_brake if isinstance(sim, MountainTrafficSimulation) else sim.parking_brake
        if parked:
            forward = reverse = False
        controls = self._controls
        dt_s = _FRAME_MS / 1000
        arrows = self._pressed & _STEER_KEYS
        turn = _STEERING_CHORDS.get(frozenset(arrows), 0)
        if self._coach:
            target = int(Qt.Key.Key_Left in arrows) - int(Qt.Key.Key_Right in arrows)
            difference = target - controls.steering
            step = _COACH_STEER_PER_S * dt_s
            controls.set_steering(target if abs(difference) <= step else controls.steering + copysign(step, difference))
        else:
            if self._is_tianmen:
                self._apply_timed_steering(monotonic_ns())
            elif turn:
                controls.set_steering(controls.steering + turn * _KEYBOARD_STEER_PER_S * dt_s)
            if not turn and Qt.Key.Key_Up not in arrows and self._wheel_drag_x is None:
                angle = abs(controls.steering)
                # Limit the release from full lock and ease out before reaching center.
                rate = max(_MIN_STEER_RETURN_PER_S, min(_MAX_STEER_RETURN_PER_S, angle * _STEER_RETURN_GAIN))
                controls.steering = copysign(max(0.0, angle - rate * dt_s), controls.steering)

        reverse_requested = reverse and not forward
        changing_direction = forward != reverse and truck.speed_mps > 0.0 and reverse_requested != truck.reversing
        brake = Qt.Key.Key_Space in self._pressed or (forward and reverse) or changing_direction
        if brake or forward == reverse or reverse_requested != controls.reverse_requested:
            controls.throttle = 0.0
        controls.reverse_requested = reverse_requested
        limit = controls.throttle_limit_pct / 100
        speed_band = self._is_tianmen and (controls.gear is not MountainGear.NEUTRAL or reverse_requested)
        if not brake and forward != reverse:
            pedal_rate = _PEDAL_PRESS_PER_S * limit if speed_band else _PEDAL_PRESS_PER_S
            controls.throttle = min(limit, controls.throttle + pedal_rate * dt_s)
        # The selected range sets a speed ceiling. It still needs the full pedal
        # range to build wheel torque when crawling uphill.
        throttle = controls.throttle / limit if speed_band and limit > 0 else controls.throttle

        # Keep steering damped at higher speeds while allowing the road's curve radius.
        full_steer_speed = _TIANMEN_FULL_STEER_SPEED_MPS if self._is_tianmen else 2.2
        steering_factor = max(_MIN_SPEED_STEERING_FACTOR, full_steer_speed / max(full_steer_speed, truck.speed_mps))
        return MountainDriveInput(
            throttle, int(brake), controls.steering * steering_factor, reverse_requested, controls.gear,
            forward_speed_limit_mps=self._forward_speed_limit_mps(),
        )

    def _apply_timed_steering(self, now_ns: int) -> None:
        # Settle the old chord before each key transition so sub-frame taps
        # and several simulation steps in one timer tick use the same clock.
        previous_ns = self._steering_tick_ns
        self._steering_tick_ns = now_ns
        turn = _STEERING_CHORDS.get(frozenset(self._pressed & _STEER_KEYS), 0)
        if turn and previous_ns is not None:
            elapsed_s = (now_ns - previous_ns) / 1_000_000_000
            self._controls.set_steering(self._controls.steering + turn * _TIANMEN_KEYBOARD_STEER_PER_S * elapsed_s)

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
        if self._coach:
            return "←/→ 直接转向 · 松开回正"
        return "拖动方向盘 · 松手回中" if self._manual_cab() else "旁观 · 方向盘只读"

    def _pedal_hint(self) -> str:
        keys = "W/S 前进/倒车   空格 制动"
        if self._coach:
            return keys
        shift = "Shift 点按升/长按连降"
        if self._in_cab() and self._manual_cab():
            return f"{keys}   {shift}"
        sim = self.simulation
        truck = sim.vehicle(self._local_truck).truck if isinstance(sim, MountainTrafficSimulation) else sim.truck
        range_label = "限速档" if self._is_tianmen else "油门上限"
        return f"{keys}   {range_label} {self._controls.throttle_limit_pct}% · {self._speed_limit_label(truck)}   {shift}"

    def _forward_speed_limit_mps(self) -> float | None:
        if self._coach:
            return (14.0 - 6.0 * abs(self._controls.steering)) / 3.6
        return self._controls.forward_speed_limit_mps

    def _speed_limit_label(self, truck: TruckState) -> str:
        limit = REVERSE_SPEED_MPS if truck.reversing else self._forward_speed_limit_mps()
        return "空挡滑行" if limit is None else f"限速 {limit * 3.6:.3g} km/h"

    def _viewed_truck(self) -> TruckState:
        sim = self.simulation
        return sim.vehicle(self._followed).truck if isinstance(sim, MountainTrafficSimulation) else sim.truck

    @property
    def pause_menu_open(self) -> bool:
        return self._pause_dialog is not None

    def _can_open_pause_menu(self) -> bool:
        return True

    def dismiss_pause_menu(self) -> None:
        """Connection recovery and the final result must supersede the menu."""
        if self._pause_dialog is not None:
            self._pause_dialog.reject()

    def _request_pause_menu(self) -> None:
        if self._shared_clock and not self._online_drive:
            self.pause_requested.emit()
        else:
            self._open_pause_menu()

    def _open_pause_menu(self, pair: "_TwoTruckWindows | None" = None) -> None:
        if self.pause_menu_open or self.simulation.delivery_result is not None or not self._can_open_pause_menu():
            return
        windows = pair.windows if pair is not None else (self,)
        menu = DriveMenu(self, seat=self._local_truck, route=self._delivery.label,
                         difficulty=self.simulation.difficulty, dual=pair is not None, online=self._online_drive)
        for window in windows:
            window._clear_active_input()
            window._pause_dialog = menu

        def finish(_code: int) -> None:
            for window in windows:
                window._pause_dialog = None
                window._clear_active_input()
            timer = pair._timer if pair is not None else self._timer
            if timer is not None:
                timer.reset_clock()
            menu.deleteLater()
            if menu.action == "leave":
                # Closing a LAN window routes the request through the existing room handshake.
                for window in windows:
                    window.close()
            elif menu.action == "retry" and not self._online_drive:
                (pair if pair is not None else self).reset()

        menu.finished.connect(finish)
        menu.show()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            self._clear_active_input()
        elif event.type() == QEvent.Type.UngrabMouse:
            self._end_pointer_drag()
        elif event.type() == QEvent.Type.KeyPress and self.pause_menu_open:
            # A queued key on either desk must not start driving or reset a paused round.
            event.accept()
            return True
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
        if key == Qt.Key.Key_Escape and self._delivery is not None:
            if not event.isAutoRepeat():
                self._request_pause_menu()
        elif key in _DRIVE_KEYS:
            if not event.isAutoRepeat():
                if key in _STEER_KEYS and self._is_tianmen and not self._coach:
                    self._apply_timed_steering(monotonic_ns())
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
        elif key == Qt.Key.Key_Shift and not self._coach:
            if not event.isAutoRepeat() and not self._shift_held.isValid():
                self._shift_held.start()
                self._shift_timer.start(_SHIFT_HOLD_MS)
        elif key in _GEAR_KEYS and not self._coach:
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
                if self._overhead and self._tianmen_overview_points:
                    self._overview_yaw = _OVERVIEW_YAW
                    self._overview_pitch = _OVERVIEW_PITCH
                    self._overview_zoom = 1.0
                    self._overview_pan = QPointF()
                    self._clear_overview_rasters()
                else:
                    self._overhead = False
                    self._first_person = False
                    self._orbit_yaw = 0.0
                    self._orbit_pitch = _CHASE_PITCH
                self.update()
        elif key == Qt.Key.Key_R:
            result_pending = self._delivery is not None and self.simulation.delivery_result is not None
            if not event.isAutoRepeat() and not result_pending:
                if self._delivery is not None and not self._online_drive:
                    self._request_pause_menu()
                    if self._pause_dialog is not None:
                        self._pause_dialog.ask_restart()
                elif self._shared_clock:
                    self.reset_requested.emit()
                else:
                    self.reset()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _is_transport_key(self, key: int) -> bool:
        sim = self.simulation
        if isinstance(sim, MountainSimulation):
            return key == Qt.Key.Key_P
        return (
            sim.transport_demo and key in _TRANSPORT_KEYS
            or sim.round_trip and key in _RETURN_PREPARATION_KEYS
        )

    def _transport_action(self, key: Qt.Key) -> None:
        sim = self.simulation
        if isinstance(sim, MountainSimulation):
            if sim.toggle_parking_brake():
                outcome = TransportAction.PARKED if sim.parking_brake else TransportAction.RELEASED
            else:
                outcome = TransportAction.MOVING
        elif key == Qt.Key.Key_H:
            outcome = sim.handoff(self._local_truck)
            if outcome is TransportAction.HANDED_OFF:
                self._reset_controls()
        elif key == Qt.Key.Key_T:
            outcome = sim.prepare_return(self._local_truck)
            if outcome is TransportAction.TURNED_AROUND:
                self._clear_active_input()
        elif key == Qt.Key.Key_P:
            outcome = sim.toggle_parking_brake(self._local_truck)
        else:
            outcome = sim.service_cargo(self._local_truck)
        if outcome in (TransportAction.PARKED, TransportAction.RELEASED):
            self._pressed.difference_update(_PROPULSION_KEYS)
            self._controls.throttle = 0.0
        self._transport_feedback = outcome
        self.update()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() in _DRIVE_KEYS:
            if not event.isAutoRepeat():
                if event.key() in _STEER_KEYS and self._is_tianmen and not self._coach:
                    self._apply_timed_steering(monotonic_ns())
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
        self._steering_tick_ns = None
        self._cancel_shift()
        self._end_pointer_drag()
        self._controls.steering = self._controls.throttle = 0.0

    def _reset_controls(self) -> None:
        self._clear_active_input()
        self._controls = _DriverControls(throttle_limit_pct=40 if self._coach else 0)
        self._transport_feedback = None
        self._last_visible_impact = None
        self._collision_jolt_start_ns = None
        if self._drawn_guardrail_revision:
            self._drawn_guardrail_revision = 0
            self._clear_overview_rasters()
        if self._shared_clock:
            self._update_driver_title()
        self.update()

    def reset(self) -> None:
        self.simulation.reset()
        self._reset_controls()
        if self._timer is not None:
            self._timer.reset_clock()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._clear_active_input()
        super().focusOutEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.dismiss_pause_menu()
        if self._timer is not None:
            self._timer.stop()
        if self._shared_clock and isinstance(self.simulation, MountainTrafficSimulation):
            self._clear_active_input()
            self.simulation.halt(self._local_truck)
        super().closeEvent(event)
        if event.isAccepted():
            self.closed.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._overhead and self._tianmen_overview_points and event.button() in (
            Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton,
        ):
            self._overview_drag_position = event.position()
            self._overview_drag_button = event.button()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton or self._overhead:
            super().mousePressEvent(event)
            return
        if self._in_cab():
            bounds = wheel_bounds(self.width(), self.height())
            delta = event.position() - bounds.center()
            if self._coach or not self._manual_cab() or hypot(delta.x(), delta.y()) > bounds.width() / 2 + 5:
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
        if self._overview_drag_position is not None:
            delta = event.position() - self._overview_drag_position
            self._overview_drag_position = event.position()
            if self._overview_drag_button == Qt.MouseButton.RightButton:
                self._overview_yaw = remainder(self._overview_yaw - delta.x() * _ORBIT_RAD_PER_PIXEL, tau)
                pitch = self._overview_pitch - delta.y() * _ORBIT_RAD_PER_PIXEL
                self._overview_pitch = max(_MIN_OVERVIEW_PITCH, min(_MAX_OVERVIEW_PITCH, pitch))
            else:
                self._pan_overview(delta)
            self._clear_overview_rasters()
        elif self._wheel_drag_x is not None:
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
        if self._overview_drag_position is not None and event.button() == self._overview_drag_button:
            self._end_pointer_drag()
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton and (
            self._wheel_drag_x is not None or self._orbit_drag_position is not None
        ):
            self._end_pointer_drag()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _end_pointer_drag(self) -> None:
        if (self._overview_drag_position is not None or self._orbit_drag_position is not None
                or self._wheel_drag_x is not None):
            if self._overview_drag_position is not None:
                self._overview_settle_timer.start()
            self._overview_drag_position = None
            self._overview_drag_button = Qt.MouseButton.NoButton
            self._orbit_drag_position = None
            self._wheel_drag_x = None
            self.unsetCursor()
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._overhead and self._tianmen_overview_points:
            steps = event.angleDelta().y() / 120 or event.pixelDelta().y() / 50
            if steps:
                zoom = self._overview_zoom * 1.18 ** max(-8.0, min(8.0, steps))
                zoom = max(_MIN_OVERVIEW_ZOOM, min(_MAX_OVERVIEW_ZOOM, zoom))
                if zoom != self._overview_zoom:
                    self._overview_zoom = zoom
                    self._overview_settle_timer.start()
                    self.update()
                event.accept()
                return
        super().wheelEvent(event)

    def _pan_overview(self, delta: QPointF) -> None:
        camera = self._camera()
        span = max(self._scene_span, 30.0)
        metres_per_pixel = _OVERVIEW_DISTANCE_FACTOR * span / camera.focal_length
        # Pan horizontally in world space while following the screen drag.
        # A lower view angle makes the ground appear vertically compressed.
        vertical_scale = sin(self._overview_pitch) ** 2
        pan = self._overview_pan + QPointF(*(
            metres_per_pixel * (-delta.x() * right + delta.y() * up / vertical_scale)
            for right, up in zip(camera.right[:2], camera.up[:2])
        ))
        distance = hypot(pan.x(), pan.y())
        self._overview_pan = pan * (span / distance) if distance > span else pan

    def _cab_camera(self, truck: TruckState) -> _Camera:
        eye, target = driver_view(truck, coach=self._coach)
        camera = _Camera(eye, target, self.width(), self.height())
        camera.focal_length *= 0.94
        # Frame more of the passenger side while preserving the truck's forward sight line.
        camera.center_x = wheel_bounds(self.width(), self.height()).center().x()
        return camera

    def _apply_collision_jolt(self, camera: _Camera, scale: float) -> _Camera:
        impact, start_ns = self._last_visible_impact, self._collision_jolt_start_ns
        if impact is None or start_ns is None or self._followed != self._local_truck:
            return camera
        progress = (monotonic_ns() - start_ns) / _COLLISION_JOLT_NS
        if progress >= 1.0:
            return camera
        strength = min(1.0, impact.last_collision_speed_mps / 6.0)
        pulse = scale * strength * (1.0 - progress)**2 * cos(tau * 1.25 * progress)
        side = sum(axis * normal for axis, normal in zip(camera.right, impact.last_collision_normal))
        camera.center_x += camera.width * 0.018 * side * pulse
        camera.center_y += camera.height * 0.032 * pulse
        roll = radians(1.4) * side * pulse
        right, up = camera.right, camera.up
        camera.right = tuple(x * cos(roll) + y * sin(roll) for x, y in zip(right, up))
        camera.up = tuple(y * cos(roll) - x * sin(roll) for x, y in zip(right, up))
        return camera

    def _tianmen_overview_camera(self, span: float) -> _Camera:
        x, y, z = self._scene_center
        distance = _OVERVIEW_DISTANCE_FACTOR * span
        reach = distance * cos(self._overview_pitch)
        eye = (x + reach * cos(self._overview_yaw), y + reach * sin(self._overview_yaw),
               z + distance * sin(self._overview_pitch))
        camera = _Camera(eye, self._scene_center, self.width(), self.height())
        projected = [(x / z, y / z) for x, y, z in
                     map(camera.to_camera_space, self._tianmen_overview_points) if z > camera.near_m]
        if projected:
            x_axis, y_axis = zip(*projected)
            left, right = min(x_axis), max(x_axis)
            bottom, top = min(y_axis), max(y_axis)
            content_top, content_bottom = 104.0*self._hud_scale(), self.height() - 102.0*self._hud_scale()
            camera.focal_length = self._overview_zoom * min(
                0.80 * self.width() / max(0.05, right - left),
                (content_bottom - content_top) / max(0.05, top - bottom),
            )
            camera.center_x = self.width() * 0.5 - (left + right) / 2 * camera.focal_length
            camera.center_y = (content_top + content_bottom) / 2 + (top + bottom) / 2 * camera.focal_length
        # Keep the framing and orientation from the orbit; translate the eye
        # and its virtual target together to inspect any part of the map.
        camera.eye = (eye[0] + self._overview_pan.x(), eye[1] + self._overview_pan.y(), eye[2])
        return camera

    def _camera(self) -> _Camera:
        sim = self.simulation
        if self._overhead:
            x, y, z = self._scene_center
            span = max(self._scene_span, 30.0)
            if self._tianmen_overview_points:
                return self._tianmen_overview_camera(span)
            camera = _Camera((x + 0.12 * span, y - 0.33 * span, z + 0.78 * span),
                             self._scene_center, self.width(), self.height())
            if isinstance(sim, MountainTrafficSimulation) and sim.transport_demo:
                # Leave both station aprons below the taller transport cards.
                camera.focal_length *= 0.86
                camera.center_y += 20.0
            return camera

        road = sim.road
        truck = self._viewed_truck()
        if self._in_cab():
            return self._apply_collision_jolt(self._cab_camera(truck), 1.0)
        direction = 1
        falling = False
        if isinstance(sim, MountainTrafficSimulation):
            viewed_vehicle = sim.vehicle(self._followed)
            downhill = (self._followed == "B") != viewed_vehicle.turned_for_return
            direction = -1 if downhill else 1
            falling = viewed_vehicle.fall is not None
        on_apron = 0.0 < road.apron_extension_m and min(truck.s_m, road.length_m - truck.s_m) <= road.apron_extension_m
        heading = truck.heading_rad if on_apron else road.at(truck.s_m).heading_rad + (pi if direction < 0 else 0)
        pivot = (truck.x_m, truck.y_m, truck.z_m + 1.4)
        yaw = heading + _CHASE_YAW + self._orbit_yaw
        reach = _CHASE_DISTANCE_M * cos(self._orbit_pitch)
        eye = (pivot[0] - reach * cos(yaw), pivot[1] - reach * sin(yaw),
               pivot[2] + _CHASE_DISTANCE_M * sin(self._orbit_pitch))
        if self._terrain is not None:
            eye = _terrain_clear_camera(self._terrain, self._terrain_tiles, pivot, eye)
        elif self._orbit_yaw:
            eye = _eye_above_ledge(road, pivot, eye)

        if falling:
            return _Camera(eye, pivot, self.width(), self.height())
        if on_apron or not 0.0 < truck.s_m + direction * 8.0 < road.length_m:
            forward = (truck.x_m + 13.0 * cos(heading), truck.y_m + 13.0 * sin(heading), truck.z_m + 1.0)
        else:
            forward = _road_vertex(road.at(truck.s_m + direction * 13.0), -0.45 * direction, 1.0)
        # Keep the approaching road in view from behind, and center the truck during inspection.
        look_ahead = max(0.0, cos(self._orbit_yaw)) ** 2 * min(1.0, reach / (_CHASE_DISTANCE_M * cos(_CHASE_PITCH)))
        target = tuple(center + (ahead - center) * look_ahead for center, ahead in zip(pivot, forward))
        return self._apply_collision_jolt(_Camera(eye, target, self.width(), self.height()), 0.45)

    def _clear_overview_rasters(self) -> None:
        self._overview_image = self._overview_wide_image = None
        self._overview_settle_timer.stop()

    def _deform_road_faces(self, faces: list[_Face]) -> list[_Face]:
        sim = self.simulation
        if self._delivery is not None and sim.has_guardrail_deformation:
            return _with_guardrail_deformation(sim.road, faces, sim.guardrail_deflection_m)
        return faces

    def _render_overview(self, camera: _Camera, *, preview: bool) -> _OverviewRaster:
        # Keep some detail outside the viewport so wheel zoom-out has pixels immediately.
        width, height = camera.width, camera.height
        # Retain the complete overview down to 0.5×, including the framing offset.
        pad_x, pad_y = min(960, width // 2 + 2), min(560, height // 2 + 2)
        layers = (self._overview_chunks,)
        if preview:
            pad_x, pad_y = 0, 0
            layers = self._overview_preview_layers
        image = QImage(width + 2 * pad_x, height + 2 * pad_y, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as layer:
            layer.translate(pad_x, pad_y)
            for chunks in layers:
                faces = _visible_world_faces(chunks, camera, pad_x, pad_y)
                if not preview:
                    faces = self._deform_road_faces(faces)
                camera.draw(layer, faces, clip_screen=True, pad_x=pad_x, pad_y=pad_y)
        raster = _OverviewRaster(image, (width, height), camera.focal_length,
                                 camera.center_x + pad_x, camera.center_y + pad_y, preview)
        if not preview and (
            self._overview_wide_image is None or camera.focal_length <= self._overview_wide_image.focal_length
        ):
            self._overview_wide_image = raster
        self._overview_image = raster
        return raster

    def _draw_tianmen_overview(self, painter: QPainter, camera: _Camera) -> None:
        raster = self._overview_image
        if raster is not None and raster.viewport != (camera.width, camera.height):
            self._clear_overview_rasters()
            raster = None
        moving = self._overview_drag_position is not None or self._overview_settle_timer.isActive()
        if raster is None:
            raster = self._render_overview(camera, preview=moving)

        target = raster.target(camera)
        viewport = QRectF(0, 0, camera.width, camera.height)
        wide = self._overview_wide_image or raster
        wide_target = wide.target(camera)
        covered = target.contains(viewport)
        wide_covers = wide_target.contains(viewport)
        full_detail = (covered and not raster.preview and raster.focal_length >= camera.focal_length
                       or wide_covers and not wide.preview and wide.focal_length >= camera.focal_length)
        if (not covered and not wide_covers) or (not full_detail and not moving):
            raster = self._render_overview(camera, preview=moving)
            target = raster.target(camera)
            covered = True

        # A wheel step only changes the focal length. The cached pixels can be
        # rescaled without changing perspective, then sharpened once the wheel stops.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if not covered:
            wide.draw(painter, wide_target, viewport)
        raster.draw(painter, target, viewport)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

    def _vehicle_geometry(self, in_cab: bool) -> tuple[list[_Face], list[_Face]]:
        sim = self.simulation
        faces = []
        own_exterior = []
        if isinstance(sim, MountainTrafficSimulation):
            cargo_route_key = self._delivery.key if self._delivery is not None else None
            for truck_id, color in _TRAFFIC_COLORS.items():
                vehicle = sim.vehicle(truck_id)
                support_road = sim.road if cargo_route_key is not None and vehicle.fall is None else None
                truck_faces = _truck_faces(vehicle.truck, small=False, loaded=vehicle.loaded, color=color,
                                           cargo_route_key=cargo_route_key, support_road=support_road)
                if in_cab and truck_id == self._followed:
                    own_exterior = truck_faces
                else:
                    faces.extend(truck_faces)
        else:
            truck_faces = coach_faces(sim.truck) if self._coach else _truck_faces(
                sim.truck, small=False, loaded=sim.loaded,
            )
            if in_cab:
                own_exterior = truck_faces
            else:
                faces.extend(truck_faces)
            if sim.oncoming is not None:
                faces.extend(_truck_faces(sim.oncoming, small=True, loaded=False))
        return faces, own_exterior

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.gpu_view is not None:
            return
        with QPainter(self) as painter:
            self._draw_backdrop(painter)
            sim = self.simulation
            in_cab = self._in_cab()
            camera = self._camera()
            if self._world_faces:
                if self._overhead:
                    self._draw_tianmen_overview(painter, camera)
                    faces = []
                else:
                    if self._driving_landscape:
                        camera.draw(painter, self._driving_landscape, clip_screen=True)
                    radius = _TIANMEN_CAB_M if in_cab else _TIANMEN_NEARBY_M
                    faces = _nearby_world_faces(self._world_chunks, camera.eye, radius)
            elif isinstance(sim, MountainTrafficSimulation):
                faces = [face for _, section in self._sections for face in section]
            else:
                faces = [face for s_m, section in self._sections
                         if in_cab or self._overhead or self._orbit_yaw or s_m >= sim.truck.s_m - 22.0
                         for face in section]

            vehicle_faces, own_exterior = self._vehicle_geometry(in_cab)
            faces = self._deform_road_faces(faces)
            camera.draw(painter, faces + vehicle_faces, clip_screen=bool(self._world_faces))
            mirror_faces = ()
            if in_cab:
                surroundings = faces
                if self._world_faces:
                    surroundings = _nearby_world_faces(self._world_chunks, camera.eye, _TIANMEN_MIRROR_M)
                    surroundings = self._deform_road_faces(surroundings)
                mirror_faces = surroundings + vehicle_faces + own_exterior
            self._paint_overlays(painter, camera, in_cab, mirror_faces)

    def _paint_overlays(
        self, painter: QPainter, camera: _Camera, in_cab: bool, mirror_faces: Sequence[_Face] = (),
        *, draw_mirror: MirrorDraw | None = None,
    ) -> None:
        sim = self.simulation
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if in_cab:
            controls = self._controls
            truck = self._viewed_truck()
            gear = "R" if truck.reversing else controls.gear.value
            pedal_limit = controls.throttle_limit_pct / 100
            pedal = controls.throttle
            if self._is_tianmen and pedal_limit:
                pedal /= pedal_limit
                pedal_limit = 1.0
            center_x, _, depth = camera.to_camera_space(windshield_center(truck, coach=self._coach))
            centerline_x = camera.center_x + center_x * camera.focal_length / depth
            draw_cab(
                painter, self.width(), self.height(), controls.steering, draggable=self._manual_cab(),
                throttle=pedal, throttle_limit=pedal_limit, gear=gear, centerline_x=centerline_x,
                speed_limit_label=self._speed_limit_label(truck), show_wheel=not self._coach,
                steering_wheel_lock_deg=(
                    _TIANMEN_STEERING_WHEEL_LOCK_DEG if self._is_tianmen else STEERING_WHEEL_LOCK_DEG
                ),
            )
            draw_mirrors(painter, self.width(), self.height(), sim.road, truck, mirror_faces, _Camera,
                         coach=self._coach, draw_scene=draw_mirror)
        if isinstance(sim, MountainTrafficSimulation):
            # Compact dual windows still need all three panels and the key strip.
            # Keep the scene, mirrors and wheel hit testing in real widget coordinates.
            scale = self._hud_scale()
            painter.save()
            painter.scale(scale, scale)
            self._draw_traffic_hud(painter, sim)
            painter.restore()
        else:
            self._draw_hud(painter, sim)

    def _hud_scale(self) -> float:
        return min(1.0, self.width()/760, self.height()/480) if self._shared_clock else 1.0

    def _draw_backdrop(self, painter: QPainter) -> None:
        if self._overhead:
            painter.fillRect(self.rect(), _LANDSCAPE_HAZE)
            return
        sky = QLinearGradient(0, 0, 0, self.height() * 0.72)
        sky.setColorAt(0, QColor("#8eabb3"))
        sky.setColorAt(0.56, QColor("#d3d9c6"))
        sky.setColorAt(1, QColor("#a2ad93"))
        painter.fillRect(self.rect(), sky)
        if self._driving_landscape:
            return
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

        width = self.width()/self._hud_scale()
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
        scale = self._hud_scale()
        width, height = self.width()/scale, self.height()/scale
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

        labels = ("Tab  切换视角", "F  驾驶室", "V  切换俯视", "C  镜头回正")
        if not self._online_drive:
            labels += ("R  重开",)
        if self._delivery is not None:
            labels += ("Esc  菜单",)
        self._draw_view_keys(painter, labels)

    def _delivery_links(self) -> DeliveryLinks:
        return DeliveryLinks()

    def _draw_transport_hud(self, painter: QPainter, sim: MountainTrafficSimulation) -> None:
        width = self.width()/self._hud_scale()
        muted, amber, green = "#a7bab5", "#f5c87f", "#a8d6be"
        truck_id = self._local_truck
        vehicle = sim.vehicle(truck_id)
        truck = vehicle.truck
        destination = sim.destination_status(truck_id)
        uphill = sim.is_uphill(truck_id)
        station = _STATIONS["A" if uphill else "B"][0]
        if self._delivery:
            station = "山顶工程站" if uphill else self._delivery.start_label
        half_length = truck.dimensions.length_m / 2
        beyond_bay = (truck.s_m - half_length > sim.road.bay_end_m if uphill
                      else truck.s_m + half_length < sim.road.bay_start_m)
        phase = None if beyond_bay else sim.passing_phase

        links = self._delivery_links()
        alert = links.control_alert
        cargo = "重载" if vehicle.loaded else "空载"
        if self._delivery:
            cargo = "已" + _STATIONS[truck_id][1] if vehicle.cargo_serviced else "满载" if vehicle.loaded else "空载"
        self._panel(painter, QRectF(22, 22, 190, 144))
        self._text(painter, 38, 49, f"本车 {truck_id}", 19, _TRAFFIC_COLORS[truck_id], bold=True)
        self._text(painter, 151, 49, "离线" if alert else cargo, 13, muted)
        self._text(painter, 38, 100, "—" if alert else f"{truck.speed_mps * 3.6:04.1f}", 35, bold=True)
        self._text(painter, 132, 99, "km/h", 11, muted)
        impact = vehicle.impact.contact if vehicle.impact is not None else None
        contact = vehicle.collision or ("fall" if vehicle.fall is not None else impact)
        if alert:
            self._text(painter, 38, 138, alert, 13, "#ff9f81", bold=True)
        else:
            if contact:
                motion = _COLLISIONS.get(contact, "发生碰撞")
            elif self._delivery:
                motion = "P 驻车" if vehicle.parking_brake else "R 倒车" if truck.reversing else "D 前进"
            else:
                motion = "驻车制动" if vehicle.parking_brake else _movement_status(truck)
            self._text(painter, 38, 138, motion, 13, amber if vehicle.parking_brake or contact else muted)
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
        self._text(painter, left + 16, 72, station if alert else f"{station} · {distance}", 13)
        action, detail = self._transport_guidance(sim, vehicle, destination, phase)
        complete = action in ("首程完成", "整轮完成", "到站待卸", "运输完成", "已卸货", "已装货")
        self._text(painter, left + 16, 111, action, 20, green if complete else amber, bold=True)
        if detail:
            self._text(painter, left + 16, 140, detail, 12, muted)

        right = width - 212
        self._panel(painter, QRectF(right, 22, 190, 144))
        if self._delivery:
            self._draw_delivery_progress(painter, sim, right, links)
            self._draw_traffic_controls(painter, sim)
            return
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

    def _draw_delivery_progress(
        self, painter: QPainter, sim: MountainTrafficSimulation, left: float, links: DeliveryLinks,
    ) -> None:
        partner = links.partner(sim, self._local_truck)
        if links.control_alert:
            self._text(painter, left + 16, 48, "队友", 15, bold=True)
            self._text(painter, left + 16, 88, partner, 13, "#a7bab5")
            return
        self._text(painter, left + 16, 48, f"{self._delivery.label}进度", 15, bold=True)
        self._text(painter, left + 128, 48, "耐久", 12, "#a7bab5")
        for index, (seat, (_, cargo_action, _)) in enumerate(_STATIONS.items()):
            vehicle = sim.vehicle(seat)
            health = vehicle.health
            if health is None:
                continue
            y = 72 + 30 * index
            status = "✓" if vehicle.cargo_serviced else "×" if health == 0 else "○"
            who = " · AI" if sim.ai_truck == seat else ""
            color = "#d89780" if health <= 25 else _TRAFFIC_COLORS[seat]
            action = f"已{cargo_action}" if vehicle.cargo_serviced else cargo_action
            self._text(painter, left + 16, y, f"{status} {seat} {action}{who}", 12, color)
            self._text(painter, left + 128, y, "100%" if health == 100 else f"{health:.1f}%", 12, color)
            track = QRectF(left + 16, y + 5, 158, 5)
            painter.fillRect(track, QColor("#38494a"))
            painter.fillRect(QRectF(track.left(), track.top(), track.width() * health / 100, track.height()), QColor(color))
        warning = links.peer in ("offline", "protected")
        self._text(painter, left + 16, 141, partner, 12,
                   "#ff9f81" if warning else "#a8d6be", bold=warning)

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
        if self._delivery:
            return self._delivery_guidance(sim, vehicle, destination, phase)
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

    def _delivery_guidance(
        self, sim: MountainTrafficSimulation, vehicle: TrafficVehicle, destination: DestinationStatus,
        phase: BayPassingPhase | None,
    ) -> tuple[str, str]:
        seat = self._local_truck
        peer = "B" if seat == "A" else "A"
        action = _STATIONS[seat][1]
        if sim.delivery_result is not None and sim.delivery_result.reason == "both_left":
            return "运输失败", "两名驾驶员均已退出房间"
        if sim.transport_complete:
            return "运输完成", "A 已卸货，B 已回站装货"
        for truck_id in _STATIONS:
            affected = sim.vehicle(truck_id)
            if affected.collision == "fall":
                return "运输失败", f"{truck_id} 车坠落"
            if affected.fall is not None:
                return f"{truck_id} 车正在坠落", "车辆已驶离临崖路缘"
        if any(sim.vehicle(truck_id).collision for truck_id in _STATIONS):
            return "运输失败", "车辆耐久耗尽"
        if vehicle.cargo_serviced:
            return f"已{action}", f"等待 {peer} 车完成站点作业"
        if destination.ready:
            if vehicle.truck.speed_mps > 0.0:
                return "按空格停稳", "停稳后按 P 驻车"
            if not vehicle.parking_brake:
                return "按 P 驻车", f"驻车后按 L {action}"
            return f"按 L {action}", ""

        station = vehicle.truck.s_m
        direction = "上山" if seat == "A" else "下山"
        depart = "按 P 解除驻车" if vehicle.parking_brake else f"沿路{direction}"
        if phase is BayPassingPhase.WAITING:
            distance = sim.road.bay_start_m - station if seat == "A" else station - sim.road.bay_end_m
            if distance > 45.0:
                return depart, f"距会车湾约 {distance:.0f} 米"
            if sim.yielding_truck is None:
                return "接近会车湾", "先到入口的一车入湾"
            if sim.yielding_truck == seat:
                return "驶入谷侧会车湾", "整车入湾停稳后按 P 驻车"
            return f"湾前等 {peer} 车入湾", "收到通行提示后再经过"
        if phase in (BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING):
            if sim.yielding_truck == seat:
                return f"湾内等 {peer} 车通过", "等候出湾提示"
            title = "按 P 解除驻车后通过" if vehicle.parking_brake else "沿主路低速通过"
            return title, "车尾完全驶离湾段"
        if phase is BayPassingPhase.READY_TO_MERGE and sim.yielding_truck == seat:
            title = "按 P 解除驻车后出湾" if vehicle.parking_brake else "低速并回主路"
            return title, "确认通道后驶离会车湾"
        return depart, "整车进站后停稳并驻车"

    def _draw_view_keys(self, painter: QPainter, labels: tuple[str, ...]) -> None:
        scale = self._hud_scale()
        for index, label in enumerate(labels):
            x = 39 + index * (self.width()/scale - 75) / len(labels)
            self._text(painter, x, self.height()/scale - 31, label, 12, "#f5c87f")

    def _draw_hud(self, painter: QPainter, sim: MountainSimulation) -> None:
        width, height = self.width(), self.height()
        truck = sim.truck
        muted, amber = "#a7bab5", "#f5c87f"
        self._panel(painter, QRectF(22, 22, 304, 117))
        self._text(painter, 39, 49, "天门山通天大道" if self._is_tianmen else "盘山便道", 18, bold=True)
        vehicle_label = "景区中巴" if self._coach else "重载大货车" if sim.loaded else "空载大货车"
        self._text(painter, 232, 49, vehicle_label, 12, amber)
        self._text(painter, 39, 106, f"{truck.speed_mps * 3.6:04.1f}", 37, bold=True)
        self._text(painter, 129, 105, "km/h", 13, muted)
        parking_blocked = self._transport_feedback is TransportAction.MOVING and truck.speed_mps > 0.0
        motion = "驻车制动" if sim.parking_brake else "停稳后按 P 驻车" if parking_blocked else _movement_status(truck)
        self._text(painter, 39, 126, motion, 12, amber if sim.parking_brake or parking_blocked or truck.reversing else muted)
        distance = (f"{truck.s_m / 1000:.3f} / {sim.road.length_m / 1000:.2f} km" if self._is_tianmen else
                    f"{truck.s_m:.1f} / {sim.road.length_m:g} m")
        self._text(painter, 172 if self._is_tianmen else 184, 81, f"里程  {distance}", 12)
        self._text(painter, 184, 105, f"高程  {truck.z_m:.1f} m", 12, muted)

        self._panel(painter, QRectF(width - 246, 22, 224, 142))
        if self._overhead:
            camera = "全局俯视"
            camera_hint = "滚轮缩放   C 复位" if self._tianmen_overview_points else "C  返回正后方"
        elif self._in_cab():
            camera, camera_hint = "驾驶室", self._cab_hint()
        else:
            camera, camera_hint = "第三人称", "左键拖动环视     C  镜头回正"
        self._text(painter, width - 229, 49, camera, 16, bold=True)
        if self._is_tianmen:
            self._text(painter, width - 229, 75, f"跨溪路段  {self._stream_crossing_count} 处", 13)
            if self._overhead:
                self._text(painter, width - 229, 120, "左键平移   右键旋转", 12)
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
        steering_hint = "←/→ 转向   松开回正   转弯时自动降低目标车速" if self._coach else _STEERING_HINT
        self._text(painter, 39, height - 47, steering_hint, 12, muted)
        self._draw_view_keys(painter, ("P  驻车/解除", "F  驾驶室", "V  切换俯视", "C  镜头回正", "R  重开"))

        if sim.collision or sim.finished:
            message = _COLLISIONS.get(sim.collision, "车辆发生碰撞") if sim.collision else "抵达终点"
            left, top = 22, height - 176
            self._panel(painter, QRectF(left, top, 228, 84), "#f3382b25" if sim.collision else "#f3233932")
            self._text(painter, left + 23, top + 33, message, 20, amber, bold=True)
            self._text(painter, left + 23, top + 60, "按 R 重新开始", 13)
        elif sim.road_contact_notice:
            left, top = 22, height - 168
            self._panel(painter, QRectF(left, top, 228, 74), "#f3382b25")
            self._text(painter, left + 17, top + 29, _COLLISIONS[sim.road_contact_notice], 17, amber, bold=True)
            self._text(painter, left + 17, top + 54, "已停下，可退开后继续试车", 13)


class _TwoTruckWindows(QObject):
    def __init__(
        self, simulation: MountainTrafficSimulation, *, animate: bool,
        tianmen: "TianmenScene | None" = None, focus_truck: TruckId = "A",
        render_backend: RenderBackend = "software",
    ):
        super().__init__()
        self.simulation = simulation
        self.windows = tuple(
            MountainWindow(simulation, animate=False, local_truck=seat, tianmen=tianmen,
                           render_backend=render_backend) for seat in ("A", "B")
        )
        for window in self.windows:
            window.reset_requested.connect(self.reset)
            window.pause_requested.connect(self._pause)
        focused, peer = self.windows if focus_truck == "A" else self.windows[::-1]
        for window in (peer, focused):
            window.setScreen(QApplication.primaryScreen())
            window.show()
        self._arrange()
        focused.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._timer = _FrameTimer(self)
        self._timer.frame_due.connect(self.advance_frame)
        if animate:
            self._timer.start_frames()

    def _pause(self) -> None:
        self.sender()._open_pause_menu(self)

    def _arrange(self) -> None:
        # Qt reports logical pixels, including decorations only after the first show().
        screen = QApplication.primaryScreen().availableGeometry()
        margins = self.windows[0].windowHandle().frameMargins()
        frame = margins.left(), margins.top(), margins.right(), margins.bottom()
        plans = dual_windows(Rect(*screen.getRect()), frame, max_width=1080)
        for window, plan in zip(self.windows, plans):
            window.setMinimumSize(min(760, plan.client.width), min(480, plan.client.height))
            window.resize(plan.client.width, plan.client.height)
            window.move(plan.outer.x, plan.outer.y)

    def advance_frame(self) -> None:
        a, b = self.windows
        if a.pause_menu_open:
            return
        if not (a.isVisible() or b.isVisible()):
            self._timer.stop()
            return
        settled = self.simulation.delivery_result is not None
        if not settled:
            stopped = MountainDriveInput(0, 1, 0)
            a_controls = a._driver_input("A", self.simulation.vehicle("A").truck) if a.isVisible() else stopped
            b_controls = b._driver_input("B", self.simulation.vehicle("B").truck) if b.isVisible() else stopped
            self.simulation.step(a_controls, b_controls, _FRAME_MS / 1000)
        for window in self.windows:
            window._refresh_drive_frame(settled=settled)

    def reset(self) -> None:
        self.simulation.reset()
        for window in self.windows:
            window._reset_controls()
        self._timer.reset_clock()

    def close(self) -> None:
        self._timer.stop()
        for window in self.windows:
            window.close()
            window.deleteLater()


def show_two_truck_windows(
    simulation: MountainTrafficSimulation, *, animate: bool = True,
    tianmen: "TianmenScene | None" = None, focus_truck: TruckId = "A",
    render_backend: RenderBackend = "software",
) -> _TwoTruckWindows:
    """Open two independently focused seats and return the owner of their shared clock."""
    if simulation.ai_truck is not None:
        raise ValueError("two driving windows require both trucks to be manual")
    return _TwoTruckWindows(simulation, animate=animate, tianmen=tianmen, focus_truck=focus_truck,
                            render_backend=render_backend)
