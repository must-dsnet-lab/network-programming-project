"""A keyboard-driven 3D view of the local mountain-road simulation."""

from dataclasses import dataclass
from math import atan2, cos, hypot, pi, radians, remainder, sin, tau

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFocusEvent, QFont, QKeyEvent, QLinearGradient, QMouseEvent, QPaintEvent, QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import MountainDriveInput, MountainGear, MountainSimulation, TruckState
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.desktop.mountain_cab import draw_cab, wheel_bounds
from rover.desktop.mountain_mirrors import draw_mirrors, driver_view


type Point3 = tuple[float, float, float]

_FRAME_MS = 16
_WASD = ({Qt.Key.Key_W}, {Qt.Key.Key_S}, {Qt.Key.Key_A}, {Qt.Key.Key_D})
_ARROWS = ({Qt.Key.Key_Up}, {Qt.Key.Key_Down}, {Qt.Key.Key_Left}, {Qt.Key.Key_Right})
_SPACE_BRAKE = {Qt.Key.Key_Space}
_ENTER_BRAKE = {Qt.Key.Key_Return, Qt.Key.Key_Enter}
_A_KEYS = (*_WASD, _SPACE_BRAKE)
_B_KEYS = (*_ARROWS, _ENTER_BRAKE)
_SINGLE_TRUCK_KEYS = tuple(letters | arrows for letters, arrows in zip(_WASD, _ARROWS)) + (_SPACE_BRAKE,)
_DRIVE_KEYS = set.union(*_A_KEYS, *_B_KEYS)
_GEAR_KEYS = {
    Qt.Key.Key_G: MountainGear.AUTO,
    Qt.Key.Key_N: MountainGear.NEUTRAL,
    Qt.Key.Key_1: MountainGear.FIRST,
    Qt.Key.Key_2: MountainGear.SECOND,
    Qt.Key.Key_3: MountainGear.THIRD,
}
_THROTTLE_LIMIT_KEYS: dict[Qt.Key, tuple[TruckId, int]] = {
    Qt.Key.Key_Q: ("A", -5), Qt.Key.Key_E: ("A", 5),
    Qt.Key.Key_PageDown: ("B", -5), Qt.Key.Key_PageUp: ("B", 5),
}
_CENTER_KEYS: dict[Qt.Key, TruckId] = {Qt.Key.Key_X: "A", Qt.Key.Key_End: "B"}
_STEER_KEYS: dict[Qt.Key, TruckId] = {
    Qt.Key.Key_A: "A", Qt.Key.Key_D: "A", Qt.Key.Key_Left: "B", Qt.Key.Key_Right: "B",
}
_STEER_TAP = 0.025
_KEYBOARD_STEER_PER_S = 0.8
_PEDAL_PRESS_PER_S = 1.4
_SOLO_DRIVE_HINT = "W/↑ 前进   S/↓ 倒车   A/D 或 ←/→ 转向   空格 制动"
_SOLO_TRIM_HINT = "Q/E 或 PgDn/PgUp 减/加油门上限   X/End 方向盘回中"
_TRAFFIC_COLORS: dict[TruckId, str] = {"A": "#d9aa58", "B": "#6eb5b1"}
_COLLISIONS = {"rock_wall": "擦碰岩壁", "guardrail": "撞到护栏", "oncoming": "两车碰撞"}
_CHASE_DISTANCE_M = hypot(15.5, 1.45, 5.4)
_CHASE_YAW = atan2(1.45, 15.5)
_CHASE_PITCH = atan2(5.4, hypot(15.5, 1.45))
_MIN_ORBIT_PITCH, _MAX_ORBIT_PITCH = radians(12), radians(75)
_ORBIT_RAD_PER_PIXEL = 0.006


@dataclass
class _DriverControls:
    steering: float = 0.0
    throttle: float = 0.0
    throttle_limit_pct: int = 100
    gear: MountainGear = MountainGear.AUTO
    reverse_requested: bool = False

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

    def __init__(self, eye: Point3, target: Point3, width: int, height: int):
        self.eye = eye
        dx, dy, dz = (target[i] - eye[i] for i in range(3))
        horizontal = hypot(dx, dy)
        distance = hypot(horizontal, dz)
        self.forward = (dx / distance, dy / distance, dz / distance)
        self.right = (dy / horizontal, -dx / horizontal, 0.0)
        self.up = (-dx * dz / (distance * horizontal), -dy * dz / (distance * horizontal), horizontal / distance)
        self.focal_length = min(height * 1.02, width * 0.85)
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

    def draw(self, painter: QPainter, faces: list[_Face]) -> None:
        transformed = {}
        visible = []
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


def _road_scene(road: MountainRoad) -> tuple[list[tuple[float, list[_Face]]], tuple[Point3, ...]]:
    # Keep road and shoulder edges on the simulation's actual collision bounds.
    stations = [*range(0, int(road.length_m), 2), road.length_m]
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
        strip("#444b50", (road_right, left), (next_road_right, next_left))
        if right < road_right or next_right < next_road_right:
            strip("#546666", (right, road_right), (next_right, next_road_right))
        strip("#eee3c7", (left - 0.15, left - 0.08), (next_left - 0.15, next_left - 0.08), 0.018, -0.07)
        strip("#eee3c7", (right + 0.08, right + 0.15), (next_right + 0.08, next_right + 0.15), 0.018, -0.07)
        if index % 3 == 0:
            strip("#d4d3be", (-0.045, 0.045), (-0.045, 0.045), 0.018, -0.07)
            if right < road_right or next_right < next_road_right:
                strip("#deb77d", (road_right - 0.04, road_right + 0.04),
                      (next_road_right - 0.04, next_road_right + 0.04), 0.018, -0.07)

        for first, last, colors in (
            (_rock_ledge(start, left), _rock_ledge(end, next_left), ("#756757", "#a48d73", "#8a8563", "#6f7757")),
            (_valley_slope(start, right), _valley_slope(end, next_right),
             ("#645c50", "#726f55", "#627952", "#526e59", "#577979")),
        ):
            for level, color in enumerate(colors):
                shade = QColor(color).lighter(100 + round(8 * sin(index * 1.6 + level * 0.5)))
                boundary = (first[level], first[level + 1], last[level + 1], last[level])
                faces.append(_Face(boundary, shade))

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

    return sections, tuple((point.x_m, point.y_m, point.z_m) for point in points)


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
    def __init__(self, simulation: MountainSimulation | MountainTrafficSimulation, *, animate: bool = True):
        super().__init__()
        self.simulation = simulation
        self._pressed: set[int] = set()
        self._overhead = isinstance(simulation, MountainTrafficSimulation)
        self._first_person = False
        self._followed: TruckId = (
            "B" if isinstance(simulation, MountainTrafficSimulation) and simulation.ai_truck == "A" else "A"
        )
        self._orbit_yaw = 0.0
        self._orbit_pitch = _CHASE_PITCH
        self._orbit_drag_position: QPointF | None = None
        self._wheel_drag_x: float | None = None
        self._wheel_drag_origin = 0.0
        self._driver_controls: dict[TruckId, _DriverControls] = {"A": _DriverControls(), "B": _DriverControls()}
        self._sections, points = _road_scene(simulation.road)
        bounds = tuple((min(axis), max(axis)) for axis in zip(*points))
        self._scene_center = tuple((low + high) / 2 for low, high in bounds)
        self._scene_span = hypot(bounds[0][1] - bounds[0][0], bounds[1][1] - bounds[1][0])
        self.setWindowTitle("Rover · 盘山便道双车" if self._overhead else "Rover · 盘山便道")
        self.setAccessibleName("盘山便道双车驾驶原型" if self._overhead else "盘山便道驾驶原型")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(760, 480)
        self.resize(1080, 680)
        self._timer = QTimer(self, interval=_FRAME_MS, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.advance_frame)
        if animate:
            self._timer.start()

    def advance_frame(self) -> None:
        sim = self.simulation
        dt_s = _FRAME_MS / 1000
        if isinstance(sim, MountainTrafficSimulation):
            sim.step(self._driver_input("A", sim.vehicle("A").truck),
                     self._driver_input("B", sim.vehicle("B").truck), dt_s)
        else:
            sim.step(self._driver_input("A", sim.truck), dt_s)
        self.update()

    def _keyboard_driver(self, dual_driver: TruckId) -> TruckId:
        sim = self.simulation
        if isinstance(sim, MountainTrafficSimulation):
            if sim.ai_truck is None:
                return dual_driver
            return "B" if sim.ai_truck == "A" else "A"
        return "A"

    def _drive_bindings(self, truck_id: TruckId) -> tuple[set[Qt.Key], ...]:
        sim = self.simulation
        if isinstance(sim, MountainTrafficSimulation) and sim.ai_truck is None:
            return _A_KEYS if truck_id == "A" else _B_KEYS
        return _SINGLE_TRUCK_KEYS

    def _driver_input(self, truck_id: TruckId, truck: TruckState) -> MountainDriveInput:
        sim = self.simulation
        if isinstance(sim, MountainTrafficSimulation) and truck_id == sim.ai_truck:
            return MountainDriveInput(0, 0, 0)
        forward, reverse, left, right, brake = (bool(self._pressed & keys) for keys in self._drive_bindings(truck_id))
        controls = self._driver_controls[truck_id]
        dt_s = _FRAME_MS / 1000
        if left != right:
            turn = 1 if left else -1
            controls.set_steering(controls.steering + turn * _KEYBOARD_STEER_PER_S * dt_s)

        reverse_requested = reverse and not forward
        if brake or forward == reverse or reverse_requested != controls.reverse_requested:
            controls.throttle = 0.0
        controls.reverse_requested = reverse_requested
        if not brake and forward != reverse:
            limit = controls.throttle_limit_pct / 100
            controls.throttle = min(limit, controls.throttle + _PEDAL_PRESS_PER_S * dt_s)

        steering = controls.steering * (2.2 / max(2.2, truck.speed_mps))
        return MountainDriveInput(controls.throttle, int(brake), steering, reverse_requested, controls.gear)

    def _in_cab(self) -> bool:
        return self._first_person and not self._overhead

    def _manual_cab(self) -> bool:
        sim = self.simulation
        return not isinstance(sim, MountainTrafficSimulation) or sim.ai_truck != self._followed

    def _cab_hint(self) -> str:
        return "拖动方向盘 · 松手保持" if self._manual_cab() else "AI 驾驶 · 方向盘只读"

    def _viewed_truck(self) -> TruckState:
        sim = self.simulation
        return sim.vehicle(self._followed).truck if isinstance(sim, MountainTrafficSimulation) else sim.truck

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.UngrabMouse:
            self._end_pointer_drag()
        # QWidget reserves Tab for focus traversal before short-cut key handling.
        if (
            event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent)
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
        key = event.key()
        if key in _DRIVE_KEYS:
            if not event.isAutoRepeat():
                self._pressed.add(key)
                if key in _STEER_KEYS:
                    truck_id = self._keyboard_driver(_STEER_KEYS[key])
                    _, _, left_keys, right_keys, _ = self._drive_bindings(truck_id)
                    left, right = bool(self._pressed & left_keys), bool(self._pressed & right_keys)
                    if left != right:
                        if truck_id == self._followed and self._wheel_drag_x is not None:
                            self._end_pointer_drag()
                        controls = self._driver_controls[truck_id]
                        controls.set_steering(controls.steering + (_STEER_TAP if left else -_STEER_TAP))
                        self.update()
        elif key in _CENTER_KEYS:
            if not event.isAutoRepeat():
                truck_id = self._keyboard_driver(_CENTER_KEYS[key])
                _, _, left_keys, right_keys, _ = self._drive_bindings(truck_id)
                self._pressed.difference_update(left_keys, right_keys)
                if truck_id == self._followed and self._wheel_drag_x is not None:
                    self._end_pointer_drag()
                self._driver_controls[truck_id].set_steering(0.0)
                self.update()
        elif key in _THROTTLE_LIMIT_KEYS:
            if not event.isAutoRepeat():
                self._pressed.add(key)
            if key in self._pressed:
                dual_driver, change = _THROTTLE_LIMIT_KEYS[key]
                controls = self._driver_controls[self._keyboard_driver(dual_driver)]
                controls.throttle_limit_pct = max(0, min(100, controls.throttle_limit_pct + change))
                controls.throttle = min(controls.throttle, controls.throttle_limit_pct / 100)
                self.update()
        elif key in _GEAR_KEYS:
            if not event.isAutoRepeat() and self._manual_cab():
                self._driver_controls[self._followed].gear = _GEAR_KEYS[key]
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
                self._pressed.clear()
                self._end_pointer_drag()
                self._driver_controls = {"A": _DriverControls(), "B": _DriverControls()}
                self.simulation.reset()
                self.update()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() in _DRIVE_KEYS or event.key() in _THROTTLE_LIMIT_KEYS:
            if not event.isAutoRepeat():
                self._pressed.discard(event.key())
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._pressed.clear()
        self._end_pointer_drag()
        for controls in self._driver_controls.values():
            controls.steering = controls.throttle = 0.0
        super().focusOutEvent(event)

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
            self._wheel_drag_origin = self._driver_controls[self._followed].steering
            _, _, left_keys, right_keys, _ = self._drive_bindings(self._followed)
            self._pressed.difference_update(left_keys, right_keys)
        else:
            self._orbit_drag_position = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._wheel_drag_x is not None:
            delta_x = self._wheel_drag_x - event.position().x()
            span = max(100.0, wheel_bounds(self.width(), self.height()).width() * 1.10)
            self._driver_controls[self._followed].set_steering(self._wheel_drag_origin + delta_x / span)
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
        if self._overhead:
            x, y, z = self._scene_center
            span = max(self._scene_span, 30.0)
            return _Camera((x + 0.12 * span, y - 0.33 * span, z + 0.78 * span),
                           self._scene_center, self.width(), self.height())

        sim = self.simulation
        road = sim.road
        truck = self._viewed_truck()
        if self._in_cab():
            return self._cab_camera(truck)
        direction = -1 if isinstance(sim, MountainTrafficSimulation) and self._followed == "B" else 1
        heading = road.at(truck.s_m).heading_rad + (pi if direction < 0 else 0)
        pivot = (truck.x_m, truck.y_m, truck.z_m + 1.4)
        yaw = heading + _CHASE_YAW + self._orbit_yaw
        reach = _CHASE_DISTANCE_M * cos(self._orbit_pitch)
        eye = (pivot[0] - reach * cos(yaw), pivot[1] - reach * sin(yaw),
               pivot[2] + _CHASE_DISTANCE_M * sin(self._orbit_pitch))
        if self._orbit_yaw:
            eye = _eye_above_ledge(road, pivot, eye)

        if not 0.0 < truck.s_m + direction * 8.0 < road.length_m:
            forward = (truck.x_m + 13.0 * cos(heading), truck.y_m + 13.0 * sin(heading), truck.z_m + 1.0)
        else:
            forward = _road_vertex(road.at(truck.s_m + direction * 13.0), -0.45 * direction, 1.0)
        # Keep the approaching road in view from behind, and center the truck during inspection.
        look_ahead = max(0.0, cos(self._orbit_yaw)) ** 2 * min(1.0, reach / (_CHASE_DISTANCE_M * cos(_CHASE_PITCH)))
        target = tuple(center + (ahead - center) * look_ahead for center, ahead in zip(pivot, forward))
        return _Camera(eye, target, self.width(), self.height())

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            self._draw_backdrop(painter)
            sim = self.simulation
            in_cab = self._in_cab()
            own_exterior: list[_Face] = []
            if isinstance(sim, MountainTrafficSimulation):
                faces = [face for _, section in self._sections for face in section]
                for truck_id, color in _TRAFFIC_COLORS.items():
                    vehicle = sim.vehicle(truck_id)
                    truck_faces = _truck_faces(vehicle.truck, small=False, loaded=vehicle.loaded, color=color)
                    if in_cab and truck_id == self._followed:
                        own_exterior = truck_faces
                    else:
                        faces.extend(truck_faces)
            else:
                faces = [face for s_m, section in self._sections
                         if in_cab or self._overhead or self._orbit_yaw or s_m >= sim.truck.s_m - 22.0
                         for face in section]
                truck_faces = _truck_faces(sim.truck, small=False, loaded=sim.loaded)
                if in_cab:
                    own_exterior = truck_faces
                else:
                    faces.extend(truck_faces)
                if sim.oncoming is not None:
                    faces.extend(_truck_faces(sim.oncoming, small=True, loaded=False))
            self._camera().draw(painter, faces)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            if in_cab:
                controls = self._driver_controls[self._followed]
                truck = self._viewed_truck()
                gear = "R" if truck.reversing else controls.gear.value
                draw_cab(
                    painter, self.width(), self.height(), controls.steering, draggable=self._manual_cab(),
                    throttle=controls.throttle, throttle_limit=controls.throttle_limit_pct / 100, gear=gear,
                )
                draw_mirrors(painter, self.width(), self.height(), sim.road, truck, faces + own_exterior, _Camera)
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
        width, height = self.width(), self.height()
        muted, amber = "#a7bab5", "#f5c87f"
        for truck_id, color in _TRAFFIC_COLORS.items():
            vehicle = sim.vehicle(truck_id)
            truck = vehicle.truck
            left = 22 if truck_id == "A" else width - 253
            self._panel(painter, QRectF(left, 22, 231, 126))
            self._text(painter, left + 16, 49, f"{truck_id}  大货车", 17, color, bold=True)
            driver = "AI" if sim.ai_truck == truck_id else "玩家"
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
                if truck.speed_mps == 0 and driver == "玩家":
                    pedal = "W/↑" if sim.ai_truck else ("W" if truck_id == "A" else "↑")
                    status += f" · {pedal} 起步"
            self._text(painter, left + 16, 126, status, 13, amber if vehicle.collision or truck.reversing else muted)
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
        clearance = "—" if sim.closest_clearance_m is None else f"{sim.closest_clearance_m:.2f} m"
        self._text(painter, left + 16, 97, f"最近会车净距  {clearance}", 12, amber)
        self._text(painter, left + 16, 125, detail, 11, muted)

        self._panel(painter, QRectF(22, height - 80, width - 44, 58))
        if sim.ai_truck is None:
            self._text(painter, 39, height - 63, "A   W/S 前进/倒车   A/D 转向   空格 制动",
                       12, _TRAFFIC_COLORS["A"], bold=True)
            self._text(painter, width / 2, height - 63, "B   ↑/↓ 前进/倒车   ←/→ 转向   Enter 制动",
                       12, _TRAFFIC_COLORS["B"], bold=True)
            self._text(painter, 39, height - 47, "Q/E 减/加油门上限   X 方向盘回中", 12, muted)
            self._text(painter, width / 2, height - 47, "PgDn/PgUp 减/加油门上限   End 方向盘回中", 12, muted)
        else:
            player = "B" if sim.ai_truck == "A" else "A"
            self._text(painter, 39, height - 63, f"{player}   {_SOLO_DRIVE_HINT}", 12,
                       _TRAFFIC_COLORS[player], bold=True)
            self._text(painter, 39, height - 47, _SOLO_TRIM_HINT, 12, muted)

        self._draw_view_keys(painter, ("Tab  切换视角", "F  驾驶室", "V  切换俯视", "C  镜头回正", "R  重开"))

    def _draw_view_keys(self, painter: QPainter, labels: tuple[str, ...]) -> None:
        for index, label in enumerate(labels):
            x = 39 + index * (self.width() - 75) / len(labels)
            self._text(painter, x, self.height() - 31, label, 12, "#f5c87f")

    def _draw_hud(self, painter: QPainter, sim: MountainSimulation) -> None:
        width, height = self.width(), self.height()
        truck = sim.truck
        muted, amber = "#a7bab5", "#f5c87f"
        self._panel(painter, QRectF(22, 22, 304, 117))
        self._text(painter, 39, 49, "盘山便道", 18, bold=True)
        self._text(painter, 232, 49, "重载大货车" if sim.loaded else "空载大货车", 12, amber)
        self._text(painter, 39, 106, f"{truck.speed_mps * 3.6:04.1f}", 37, bold=True)
        self._text(painter, 129, 105, "km/h", 13, muted)
        self._text(painter, 39, 126, _movement_status(truck), 12, amber if truck.reversing else muted)
        self._text(painter, 184, 81, f"里程  {truck.s_m:.1f} / {sim.road.length_m:g} m", 12)
        self._text(painter, 184, 105, f"高程  {truck.z_m:.1f} m", 12, muted)

        self._panel(painter, QRectF(width - 246, 22, 224, 142))
        if self._overhead:
            camera, camera_hint = "全局俯视", "C  返回正后方"
        elif self._in_cab():
            camera, camera_hint = "驾驶室", self._cab_hint()
        else:
            camera, camera_hint = "第三人称", "左键拖动环视     C  镜头回正"
        self._text(painter, width - 229, 49, camera, 16, bold=True)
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
        self._text(painter, 39, height - 63, _SOLO_DRIVE_HINT, 12, "#f0f1e8", bold=True)
        self._text(painter, 39, height - 47, _SOLO_TRIM_HINT, 12, muted)
        self._draw_view_keys(painter, ("F  驾驶室", "V  切换俯视", "C  镜头回正", "R  重开"))

        if sim.collision or sim.finished:
            message = _COLLISIONS.get(sim.collision, "车辆发生碰撞") if sim.collision else "抵达终点"
            left, top = 22, height - 176
            self._panel(painter, QRectF(left, top, 228, 84), "#f3382b25" if sim.collision else "#f3233932")
            self._text(painter, left + 23, top + 33, message, 20, amber, bold=True)
            self._text(painter, left + 23, top + 60, "按 R 重新开始", 13)
