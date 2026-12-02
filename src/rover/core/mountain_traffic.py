"""Two independently driven large trucks on one local simulation clock."""

from dataclasses import dataclass, replace
from math import atan2, ceil, cos, hypot, isfinite, sin
from typing import Literal

from rover.core.driving import DriveInput
from rover.core.mountain_road import MountainRoad, prototype_road
from rover.core.mountain_simulation import (
    LARGE_TRUCK,
    LARGE_TURN_RADIUS_M,
    MAX_STEP_S,
    PLAYER_LATERAL_M,
    PLAYER_START_M,
    TruckState,
    _at_road_point,
    _drive_truck,
    _footprint,
    _road_contact,
    _vehicle_clearance,
)


type TruckId = Literal["A", "B"]

AI_LOOKAHEAD_M = 6.0
AI_CRUISE_MPS = 2.4
AI_STOP_MARGIN_M = 2.0
AI_BRAKING_DECEL_MPS2 = 2.5


@dataclass(frozen=True)
class TrafficVehicle:
    truck: TruckState
    loaded: bool
    collision: str | None = None
    finished: bool = False

    @property
    def stopped_by_scene(self) -> bool:
        return self.collision is not None or self.finished


class MountainTrafficSimulation:
    """Use one pre-step snapshot to advance A uphill and B downhill."""

    def __init__(
        self, road: MountainRoad | None = None, *, ai_truck: TruckId | None = None,
    ) -> None:
        if ai_truck not in (None, "A", "B"):
            raise ValueError("ai_truck must be A, B, or None")
        self.road = prototype_road() if road is None else road
        self.ai_truck = ai_truck
        self.reset()

    def reset(self) -> None:
        start_m = min(PLAYER_START_M, self.road.length_m / 4)
        self._vehicles = {
            "A": TrafficVehicle(
                _at_road_point(self.road.at(start_m), PLAYER_LATERAL_M, LARGE_TRUCK),
                loaded=True,
            ),
            "B": TrafficVehicle(
                _at_road_point(
                    self.road.at(self.road.length_m - start_m), -PLAYER_LATERAL_M,
                    LARGE_TRUCK, reverse=True,
                ),
                loaded=False,
            ),
        }
        self.elapsed_s = 0.0
        self.closest_clearance_m: float | None = None

    def vehicle(self, vehicle_id: TruckId) -> TrafficVehicle:
        return self._vehicles[vehicle_id]

    def _ai_controls(self, truck: TruckState, other: TruckState, *, uphill: bool) -> DriveInput:
        direction = 1.0 if uphill else -1.0
        lateral_m = PLAYER_LATERAL_M * direction
        target = self.road.at(truck.s_m + direction * AI_LOOKAHEAD_M)
        x_m, y_m = target.offset_xy(lateral_m)
        dx, dy = x_m - truck.x_m, y_m - truck.y_m
        distance = hypot(dx, dy)
        aim = atan2(dy, dx) - truck.heading_rad
        curvature = 2 * sin(aim) / distance if distance > 1e-6 else 0.0
        steering = max(-1.0, min(1.0, curvature * LARGE_TURN_RADIUS_M))

        separation_m = direction * (other.s_m - truck.s_m)
        if separation_m > 0.0:
            half_lengths_m = (truck.dimensions.length_m + other.dimensions.length_m) / 2
            road_heading = self.road.at(other.s_m).heading_rad
            opposing_speed = max(0.0, -direction * other.speed_mps * cos(other.heading_rad - road_heading))
            braking_time = truck.speed_mps / AI_BRAKING_DECEL_MPS2
            closing_room_m = braking_time * (truck.speed_mps / 2 + opposing_speed)
            if separation_m <= half_lengths_m + AI_STOP_MARGIN_M + closing_room_m:
                return DriveInput(0.0, 1.0, steering)

        throttle = float(truck.speed_mps < AI_CRUISE_MPS)
        brake = max(0.0, min(1.0, (truck.speed_mps - AI_CRUISE_MPS - 0.05) * 3))
        return DriveInput(throttle, brake, steering)

    def _move_vehicle(
        self, vehicle: TrafficVehicle, controls: DriveInput, dt_s: float, *, uphill: bool,
    ) -> TrafficVehicle:
        if vehicle.stopped_by_scene:
            return vehicle
        truck = _drive_truck(self.road, vehicle.truck, controls, dt_s, loaded=vehicle.loaded)
        if truck == vehicle.truck:
            return vehicle
        collision = _road_contact(self.road, _footprint(truck))
        if collision is not None:
            return replace(vehicle, truck=replace(vehicle.truck, speed_mps=0.0), collision=collision)
        end_distance_m = self.road.length_m - truck.s_m if uphill else truck.s_m
        if end_distance_m <= truck.dimensions.length_m / 2 + 0.5:
            return replace(vehicle, truck=replace(truck, speed_mps=0.0), finished=True)
        return replace(vehicle, truck=truck)

    def _advance(self, a_controls: DriveInput, b_controls: DriveInput, dt_s: float) -> None:
        a = self.vehicle("A")
        b = self.vehicle("B")
        if self.ai_truck == "A" and not a.stopped_by_scene:
            a_controls = self._ai_controls(a.truck, b.truck, uphill=True)
        elif self.ai_truck == "B" and not b.stopped_by_scene:
            b_controls = self._ai_controls(b.truck, a.truck, uphill=False)

        next_a = self._move_vehicle(a, a_controls, dt_s, uphill=True)
        next_b = self._move_vehicle(b, b_controls, dt_s, uphill=False)
        # The candidate states already hold the previous pose of any truck
        # that hit a road edge, so its held footprint still blocks the other.
        clearance = _vehicle_clearance(_footprint(next_a.truck), _footprint(next_b.truck))
        if self.closest_clearance_m is None or clearance < self.closest_clearance_m:
            self.closest_clearance_m = clearance
        if clearance == 0.0:
            next_a = replace(a, truck=replace(a.truck, speed_mps=0.0), collision=next_a.collision or "oncoming")
            next_b = replace(b, truck=replace(b.truck, speed_mps=0.0), collision=next_b.collision or "oncoming")

        self._vehicles = {"A": next_a, "B": next_b}
        self.elapsed_s += dt_s

    def step(self, a_controls: DriveInput, b_controls: DriveInput, dt_s: float) -> None:
        if not isfinite(dt_s) or dt_s < 0.0:
            raise ValueError("dt_s must be finite and non-negative")
        if dt_s == 0.0:
            return
        count = ceil(dt_s / MAX_STEP_S)
        for _ in range(count):
            if self.vehicle("A").stopped_by_scene and self.vehicle("B").stopped_by_scene:
                break
            self._advance(a_controls, b_controls, dt_s / count)
