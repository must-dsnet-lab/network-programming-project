"""Fixed-step vehicle and contact model for the local mountain-road prototype."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from enum import StrEnum
from math import atan, ceil, cos, hypot, inf, isfinite, pi, remainder, sin, tan, tau

from rover.core.driving import DriveInput
from rover.core.mountain_road import NARROW_BEND_WIDTH_M, MountainRoad, RoadPoint, prototype_road


MAX_STEP_S = 0.02
PLAYER_START_M = 7.0
PLAYER_LATERAL_M = -0.95
ONCOMING_LATERAL_M = 1.45
ONCOMING_PRACTICE_WIDTH_SHARE = 0.42
ONCOMING_WIDTH_LOOKAHEAD_M = 3.0
ONCOMING_SPEED_MPS = 1.6
DRIVE_SPEED_MPS = 5.0
REVERSE_SPEED_MPS = 1.25
EMPTY_ACCEL_MPS2 = 2.4
DESKTOP_EMPTY_ACCEL_MPS2 = 3.8
COAST_DECEL_MPS2 = 0.24
BRAKE_DECEL_MPS2 = 3.6
DOWNSHIFT_DECEL_MPS2 = 1.2
_DESKTOP_SPEED_BANDS_KMH = (0, 6, 14, 24, 36, 48)

type Point = tuple[float, float]
type Footprint = tuple[Point, ...]


class MountainGear(StrEnum):
    AUTO = "D"
    NEUTRAL = "N"
    FIRST = "1"
    SECOND = "2"
    THIRD = "3"


# Traction factors and speed limits tuned for the low-speed prototype.
_FORWARD_GEARS = {
    MountainGear.FIRST: (1.32, 2.0),
    MountainGear.SECOND: (1.06, 3.4),
    MountainGear.THIRD: (0.78, DRIVE_SPEED_MPS),
}


def _desktop_gear_speed_limit_mps(gear: MountainGear) -> float:
    if gear in (MountainGear.FIRST, MountainGear.SECOND):
        return _FORWARD_GEARS[gear][1]
    return _DESKTOP_SPEED_BANDS_KMH[-1] / 3.6


def mountain_forward_speed_limit_mps(throttle_limit_pct: int, gear: MountainGear = MountainGear.AUTO) -> float | None:
    """Return the desktop's powered forward cap, or None for neutral."""
    if type(throttle_limit_pct) is not int or throttle_limit_pct not in range(0, 101, 20):
        raise ValueError("throttle_limit_pct must be a 20-percent step from 0 to 100")
    if gear is MountainGear.NEUTRAL:
        return None
    band_mps = _DESKTOP_SPEED_BANDS_KMH[throttle_limit_pct // 20] / 3.6
    return min(band_mps, _desktop_gear_speed_limit_mps(gear))


@dataclass(frozen=True)
class MountainDriveInput(DriveInput):
    """Local mountain-road controls with a requested direction and forward gear."""

    reverse: bool = False
    gear: MountainGear = MountainGear.AUTO
    forward_speed_limit_mps: float | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if type(self.reverse) is not bool:
            raise ValueError("reverse must be a boolean")
        if not isinstance(self.gear, MountainGear):
            raise ValueError("gear must be a MountainGear")
        limit = self.forward_speed_limit_mps
        if limit is not None and (type(limit) not in (int, float) or not 0.0 <= limit <= _DESKTOP_SPEED_BANDS_KMH[-1] / 3.6):
            raise ValueError("forward_speed_limit_mps must be between 0 and the desktop maximum")


@dataclass(frozen=True)
class TruckDimensions:
    length_m: float
    width_m: float


# These use the selected body dimensions. Mass and turning radius below are
# prototype tuning values until the driving model is calibrated.
LARGE_TRUCK = TruckDimensions(9.243, 2.60)
SMALL_TRUCK = TruckDimensions(4.92, 1.80)
LARGE_TURN_RADIUS_M = 12.0
LARGE_EMPTY_MASS_KG = 15_000.0
AGGREGATE_MASS_KG = 8_000.0


@dataclass(frozen=True)
class TruckState:
    x_m: float
    y_m: float
    z_m: float
    heading_rad: float
    speed_mps: float
    s_m: float
    lateral_m: float
    dimensions: TruckDimensions
    pitch_rad: float = 0.0
    reversing: bool = False
    roll_rad: float = 0.0  # Positive when the truck's right side is lower.


def _at_road_point(
    point: RoadPoint, lateral_m: float, dimensions: TruckDimensions, *, reverse: bool = False,
) -> TruckState:
    x_m, y_m = point.offset_xy(lateral_m)
    return TruckState(
        x_m, y_m, point.z_m, point.heading_rad + (pi if reverse else 0), 0.0,
        point.s_m, lateral_m, dimensions,
    )


def _footprint(truck: TruckState) -> Footprint:
    half_length = truck.dimensions.length_m / 2
    half_width = truck.dimensions.width_m / 2
    forward_x, forward_y = cos(truck.heading_rad), sin(truck.heading_rad)
    return tuple(
        (truck.x_m + length * forward_x - width * forward_y,
         truck.y_m + length * forward_y + width * forward_x)
        for length, width in (
            (half_length, half_width), (-half_length, half_width),
            (-half_length, -half_width), (half_length, -half_width),
        )
    )


def _edges(points: Footprint) -> Iterator[tuple[Point, Point]]:
    return zip(points, points[1:] + points[:1])


def _has_separating_axis(first: Footprint, second: Footprint) -> bool:
    for start, end in _edges(first):
        axis_x, axis_y = end[1] - start[1], start[0] - end[0]
        a = [x * axis_x + y * axis_y for x, y in first]
        b = [x * axis_x + y * axis_y for x, y in second]
        if max(a) < min(b) or max(b) < min(a):
            return True
    return False


def _point_segment_distance(point: Point, start: Point, end: Point) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    px, py = point[0] - start[0], point[1] - start[1]
    fraction = max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy)))
    return hypot(px - fraction * dx, py - fraction * dy)


def _vehicle_clearance(first: Footprint, second: Footprint) -> float:
    if not (_has_separating_axis(first, second) or _has_separating_axis(second, first)):
        return 0.0
    return min(
        _point_segment_distance(point, start, end)
        for points, polygon in ((first, second), (second, first))
        for point in points
        for start, end in _edges(polygon)
    )


def _road_grade(road: MountainRoad, station_m: float, heading_rad: float) -> float:
    back = road.at(station_m - 0.5)
    ahead = road.at(station_m + 0.5)
    grade = (ahead.z_m - back.z_m) / (ahead.s_m - back.s_m)
    return grade * cos(heading_rad - road.at(station_m).heading_rad)


def _reverse_footprint_within_ends(road: MountainRoad, truck: TruckState) -> bool:
    # Near each terminal apron, the projected station clamps at the endpoint.
    # Check the actual corners against the end plane so a reversing truck
    # cannot run off the road while reporting the same clamped station.
    reach_m = hypot(truck.dimensions.length_m, truck.dimensions.width_m) / 2
    for station_m, inward in ((0.0, 1.0), (road.length_m, -1.0)):
        if abs(station_m - truck.s_m) > reach_m:
            continue
        endpoint = road.at(station_m)
        forward_x, forward_y = cos(endpoint.heading_rad), sin(endpoint.heading_rad)
        for x_m, y_m in _footprint(truck):
            depth = (x_m - endpoint.x_m) * forward_x + (y_m - endpoint.y_m) * forward_y
            if depth * inward < -1e-6:
                return False
    return True


def _drive_truck(
    road: MountainRoad, truck: TruckState, controls: DriveInput, dt_s: float, *, loaded: bool,
    turn_radius_m: float = LARGE_TURN_RADIUS_M, wheelbase_m: float = 0.0, rear_axle_to_center_m: float = 0.0,
    automatic_low_range: bool = False, empty_mass_kg: float = LARGE_EMPTY_MASS_KG,
    payload_mass_kg: float = AGGREGATE_MASS_KG,
) -> TruckState:
    local_controls = controls if isinstance(controls, MountainDriveInput) else None
    requested_reverse = local_controls is not None and local_controls.reverse
    reversing = truck.reversing if truck.speed_mps > 0.0 else requested_reverse
    gear = local_controls.gear if local_controls is not None and not reversing else MountainGear.AUTO
    changing_direction = (
        local_controls is not None and controls.throttle > 0.0 and requested_reverse != reversing
    )
    brake = 1.0 if changing_direction else controls.brake
    can_apply_throttle = brake == 0.0 and gear is not MountainGear.NEUTRAL
    if truck.speed_mps == 0.0 and (controls.throttle == 0.0 or not can_apply_throttle):
        return truck if reversing == truck.reversing else replace(truck, reversing=reversing)

    direction = -1.0 if reversing else 1.0
    grade = _road_grade(road, truck.s_m, truck.heading_rad) * direction
    mass_kg = empty_mass_kg + (payload_mass_kg if loaded else 0.0)
    drive_enabled = can_apply_throttle and requested_reverse == reversing
    requested_limit = local_controls.forward_speed_limit_mps if local_controls is not None and not reversing else None
    speed_limit = REVERSE_SPEED_MPS if reversing else DRIVE_SPEED_MPS
    traction_factor, gear_speed_mps = _FORWARD_GEARS.get(gear, (1.0, None))
    engine_accel_mps2 = EMPTY_ACCEL_MPS2
    throttle = controls.throttle
    engine_drag_mps2 = 0.0
    if gear is MountainGear.NEUTRAL:
        speed_limit = inf
    elif reversing and automatic_low_range and local_controls is not None:
        engine_accel_mps2 = DESKTOP_EMPTY_ACCEL_MPS2
        traction_factor = _FORWARD_GEARS[MountainGear.FIRST][0]
    elif requested_limit is not None:
        engine_accel_mps2 = DESKTOP_EMPTY_ACCEL_MPS2
        if automatic_low_range and gear is MountainGear.AUTO:
            # Use first-gear leverage for crawling on grades. Blend out the
            # extra traction as the hill eases or the truck gains speed.
            grade_share = max(0.0, min(1.0, (grade - 0.06) / 0.12))
            speed_share = max(0.0, min(1.0, (3.4 - truck.speed_mps) / 1.6))
            low_gear_traction = _FORWARD_GEARS[MountainGear.FIRST][0]
            traction_factor += (low_gear_traction - 1.0) * grade_share * speed_share
        # Make low pedal settings responsive without changing full-throttle power.
        throttle *= 1.35 - 0.35 * throttle
        gear_limit = _desktop_gear_speed_limit_mps(gear)
        if drive_enabled and throttle > 0.0:
            target = min(requested_limit, gear_limit)
            if truck.speed_mps > target:
                engine_drag_mps2 = DOWNSHIFT_DECEL_MPS2
            drive_enabled = target > 0.0 and truck.speed_mps <= target
            # Lowering the setting cuts drive and adds drag, preserving speed at the transition.
            speed_limit = max(truck.speed_mps, target)
        else:
            speed_limit = inf
            if gear in (MountainGear.FIRST, MountainGear.SECOND) and truck.speed_mps > gear_limit:
                engine_drag_mps2 = DOWNSHIFT_DECEL_MPS2
    elif gear_speed_mps is not None:
        if truck.speed_mps > gear_speed_mps:
            drive_enabled = False
            engine_drag_mps2 = DOWNSHIFT_DECEL_MPS2
        # A downshift reduces speed through drag over time before the new
        # gear's speed limit can take effect.
        speed_limit = max(truck.speed_mps, gear_speed_mps)

    motive_acceleration = (
        throttle * engine_accel_mps2 * empty_mass_kg / mass_kg * traction_factor
        if drive_enabled else 0.0
    )
    acceleration = (
        motive_acceleration - COAST_DECEL_MPS2 - brake * BRAKE_DECEL_MPS2
        - 9.81 * grade - engine_drag_mps2
    )
    speed = max(0.0, min(speed_limit, truck.speed_mps + acceleration * dt_s))
    distance = direction * (truck.speed_mps + speed) * dt_s / 2
    if wheelbase_m:
        maximum_angle = atan(wheelbase_m / turn_radius_m)
        half_turn = tan(controls.steering * maximum_angle) * distance / (2 * wheelbase_m)
    else:
        half_turn = controls.steering * distance / (2 * turn_radius_m)
    heading = remainder(truck.heading_rad + 2 * half_turn, tau)
    chord = distance * sin(half_turn) / half_turn if half_turn else distance
    x_m = truck.x_m + chord * cos(truck.heading_rad + half_turn)
    y_m = truck.y_m + chord * sin(truck.heading_rad + half_turn)
    if rear_axle_to_center_m:
        # The axle follows the arc and carries the chassis centre with its yaw.
        x_m += rear_axle_to_center_m * (cos(heading) - cos(truck.heading_rad))
        y_m += rear_axle_to_center_m * (sin(heading) - sin(truck.heading_rad))
    projection = road.project(x_m, y_m, near_station_m=truck.s_m)
    next_truck = replace(
        truck, x_m=x_m, y_m=y_m, z_m=projection.point.z_m, heading_rad=heading,
        speed_mps=speed, s_m=projection.point.s_m, lateral_m=projection.lateral_m,
        pitch_rad=atan(_road_grade(road, projection.point.s_m, heading)), reversing=reversing,
    )
    if reversing and not _reverse_footprint_within_ends(road, next_truck):
        return replace(truck, speed_mps=0.0, reversing=True)
    return next_truck


def _road_contact(road: MountainRoad, footprint: Footprint, *, near_station_m: float | None = None) -> str | None:
    if road.pavement_stations_m and near_station_m is not None:
        contact = road.pavement_boundary(footprint, near_station_m)
        return contact.kind if contact.gap_m < -1e-6 else None
    # Along a curved wall, a truck's side can cross a boundary between its
    # corners. Check intermediate points at roughly metre-scale intervals.
    for start, end in _edges(footprint):
        subdivisions = ceil(hypot(end[0] - start[0], end[1] - start[1]))
        for step in range(subdivisions):
            t = step / subdivisions
            point = road.project(
                start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t,
                near_station_m=near_station_m,
            )
            lower, upper = road.bounds(point.point.s_m)
            if point.lateral_m > upper + 1e-6:
                return "rock_wall"
            if point.lateral_m < lower - 1e-6:
                return "guardrail"
    return None


class MountainSimulation:
    """A manually driven vehicle with an optional scripted oncoming truck."""

    def __init__(
        self, road: MountainRoad | None = None, *, small_truck: bool = True, loaded: bool = True,
        start_station_m: float | None = None, turn_radius_m: float = LARGE_TURN_RADIUS_M,
        wheelbase_m: float = 0.0, rear_axle_to_center_m: float = 0.0, automatic_low_range: bool = False,
        recoverable_road_contacts: bool = False, dimensions: TruckDimensions = LARGE_TRUCK,
        empty_mass_kg: float = LARGE_EMPTY_MASS_KG, payload_mass_kg: float = AGGREGATE_MASS_KG,
    ) -> None:
        self.road = prototype_road() if road is None else road
        if not isfinite(turn_radius_m) or turn_radius_m <= 0.0:
            raise ValueError("turn radius must be positive and finite")
        if not isfinite(wheelbase_m) or wheelbase_m < 0.0 or not 0.0 <= rear_axle_to_center_m < dimensions.length_m / 2:
            raise ValueError("invalid vehicle axle geometry")
        if not isfinite(empty_mass_kg) or empty_mass_kg <= 0.0 or not isfinite(payload_mass_kg) or payload_mass_kg < 0.0:
            raise ValueError("invalid vehicle mass")
        self.turn_radius_m = turn_radius_m
        self.wheelbase_m = wheelbase_m
        self.rear_axle_to_center_m = rear_axle_to_center_m
        self._automatic_low_range = automatic_low_range
        self._dimensions = dimensions
        self._empty_mass_kg = empty_mass_kg
        self._payload_mass_kg = payload_mass_kg
        end_margin_m = dimensions.length_m / 2 + 0.5
        if start_station_m is not None and (
            not isfinite(start_station_m) or not end_margin_m <= start_station_m <= self.road.length_m - end_margin_m
        ):
            raise ValueError("start station must leave room for the vehicle at either end of the road")
        self._start_station_m = PLAYER_START_M if start_station_m is None else start_station_m
        self.loaded = loaded
        self._has_oncoming = small_truck
        self._recoverable_road_contacts = recoverable_road_contacts
        self.reset()

    def reset(self) -> None:
        self.truck = _at_road_point(self.road.at(self._start_station_m), PLAYER_LATERAL_M, self._dimensions)
        self.truck = replace(self.truck, pitch_rad=atan(_road_grade(self.road, self.truck.s_m, self.truck.heading_rad)))
        self.oncoming = (
            _at_road_point(
                self.road.at(self.road.bay_start_m + 6.0), ONCOMING_LATERAL_M, SMALL_TRUCK,
                reverse=True,
            )
            if self._has_oncoming else None
        )
        self.elapsed_s = 0.0
        self.closest_clearance_m: float | None = None
        self.closest_clearance_station_m: float | None = None
        self.collision: str | None = None
        self.road_contact_notice: str | None = None
        self.finished = False
        self.parking_brake = False
        self._traffic_started = False

    def toggle_parking_brake(self) -> bool:
        if self.truck.speed_mps != 0.0 or self.collision is not None or self.finished:
            return False
        self.parking_brake = not self.parking_brake
        return True

    def _passing_truck(self, dt_s: float) -> TruckState | None:
        if self.oncoming is None or not self._traffic_started:
            return self.oncoming
        station = max(3.0, self.oncoming.s_m - dt_s * ONCOMING_SPEED_MPS)
        point = self.road.at(station)
        lateral_m = self.oncoming.lateral_m + (
            self._oncoming_practice_offset(station) - self._oncoming_practice_offset(self.oncoming.s_m)
        )
        state = _at_road_point(
            point, lateral_m, SMALL_TRUCK, reverse=True,
        )
        return replace(
            state, speed_mps=ONCOMING_SPEED_MPS if station > 3.0 else 0.0,
            pitch_rad=atan(_road_grade(self.road, station, state.heading_rad)),
        )

    def _oncoming_practice_offset(self, station_m: float) -> float:
        # Use the narrowest width under the truck, including room beyond its
        # 2.46 m half-length for a corner projecting farther along the bend.
        width_m = min(
            self.road.at(station_m - ONCOMING_WIDTH_LOOKAHEAD_M).width_m,
            self.road.at(station_m).width_m,
            self.road.at(station_m + ONCOMING_WIDTH_LOOKAHEAD_M).width_m,
        )
        return ONCOMING_PRACTICE_WIDTH_SHARE * max(0.0, width_m - NARROW_BEND_WIDTH_M)

    def _road_contact(self, footprint: Footprint, *, near_station_m: float | None = None) -> str | None:
        return _road_contact(self.road, footprint, near_station_m=near_station_m)

    def _advance(self, controls: DriveInput, dt_s: float) -> None:
        next_truck = self.truck if self.parking_brake else _drive_truck(
            self.road, self.truck, controls, dt_s, loaded=self.loaded, turn_radius_m=self.turn_radius_m,
            wheelbase_m=self.wheelbase_m, rear_axle_to_center_m=self.rear_axle_to_center_m,
            automatic_low_range=self._automatic_low_range, empty_mass_kg=self._empty_mass_kg,
            payload_mass_kg=self._payload_mass_kg,
        )
        self._traffic_started = self._traffic_started or next_truck.speed_mps > 0.0
        next_oncoming = self._passing_truck(dt_s)
        self.elapsed_s += dt_s
        footprint = _footprint(next_truck)
        collision = self._road_contact(footprint, near_station_m=next_truck.s_m)
        if next_oncoming is not None:
            clearance = _vehicle_clearance(footprint, _footprint(next_oncoming))
            if self.closest_clearance_m is None or clearance < self.closest_clearance_m:
                self.closest_clearance_m = clearance
                self.closest_clearance_station_m = next_truck.s_m
            if clearance == 0.0:
                collision = "oncoming" if self._recoverable_road_contacts else collision or "oncoming"
        if collision is not None:
            self.truck = replace(self.truck, speed_mps=0.0)
            if self._recoverable_road_contacts and collision in {"rock_wall", "guardrail"}:
                self.road_contact_notice = collision
                self.oncoming = next_oncoming
                return
            self.collision = collision
            if self.oncoming is not None:
                self.oncoming = replace(self.oncoming, speed_mps=0.0)
            return
        if next_truck.speed_mps > 0.0:
            self.road_contact_notice = None
        self.truck = next_truck
        self.oncoming = next_oncoming
        finish_station_m = self.road.length_m - self.truck.dimensions.length_m / 2 - 0.5
        if not self.truck.reversing and self.truck.s_m >= finish_station_m:
            self.finished = True
            self.truck = replace(self.truck, speed_mps=0.0)

    def step(self, controls: DriveInput, dt_s: float) -> None:
        if not isfinite(dt_s) or dt_s < 0.0:
            raise ValueError("dt_s must be finite and non-negative")
        if dt_s == 0.0 or self.finished or self.collision is not None:
            return
        count = ceil(dt_s / MAX_STEP_S)
        for _ in range(count):
            self._advance(controls, dt_s / count)
            if self.finished or self.collision is not None:
                break
