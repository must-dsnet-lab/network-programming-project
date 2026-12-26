"""Two independently driven large trucks on one local simulation clock."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from math import atan, atan2, ceil, cos, hypot, isfinite, radians, remainder, sin, sqrt, tau
from typing import TYPE_CHECKING, Literal

from rover.core.driving import DriveInput
from rover.core.mountain_impacts import Difficulty, FallFloor, FallState, ImpactState, resolve_impacts
from rover.core.mountain_road import MountainRoad, RoadProjection, _ramp, prototype_road
from rover.core.mountain_simulation import (
    AGGREGATE_MASS_KG,
    LARGE_EMPTY_MASS_KG,
    LARGE_TRUCK,
    LARGE_TURN_RADIUS_M,
    MAX_STEP_S,
    PLAYER_LATERAL_M,
    PLAYER_START_M,
    MountainDriveInput,
    TruckState,
    _at_road_point,
    _drive_truck,
    _footprint,
    _reverse_footprint_within_ends,
    _road_contact,
    _road_grade,
    _vehicle_clearance,
)
from rover.core.tianmen_scene import (
    TIANMEN_TRUCK,
    TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M,
    TIANMEN_TRUCK_TURN_RADIUS_M,
    TIANMEN_TRUCK_WHEELBASE_M,
)

if TYPE_CHECKING:
    from rover.core.tianmen_delivery import DeliveryRoute


type TruckId = Literal["A", "B"]
type DriverId = Literal["A", "B", "C"]

AI_LOOKAHEAD_M = 6.0
AI_CRUISE_MPS = 2.4
AI_STOP_MARGIN_M = 2.0
AI_BRAKING_DECEL_MPS2 = 2.5
AI_PASS_SPEED_MPS = 1.15
AI_PASS_CLEARANCE_M = 0.50
AI_PASS_SAMPLE_M = 0.50
AI_PASS_INTERSAMPLE_MARGIN_M = 0.30
DESTINATION_ZONE_M = 16.0
APRON_SPAWN_CLEARANCE_M = 10.0
RETURN_LANE_TOLERANCE_M = 1.0
RETURN_HEADING_MIN_COS = cos(radians(15.0))
_DELIVERY_BAY_APPROACH_M = 20.0
_GUARDRAIL_DEFORMATION_SPACING_M = 2.0
_GUARDRAIL_DEFORMATION_RADIUS_M = 4.5
_GUARDRAIL_YIELD_SPEED_MPS = 3.5


class BayPassingPhase(StrEnum):
    WAITING = "waiting"
    READY_TO_PASS = "ready_to_pass"
    PASSING = "passing"
    READY_TO_MERGE = "ready_to_merge"
    COMPLETE = "complete"
    ABORTED = "aborted"


class TransportAction(StrEnum):
    PARKED = "parked"
    RELEASED = "released"
    MOVING = "moving"
    COLLISION = "collision"
    OUTSIDE_STATION = "outside_station"
    PARKING_BRAKE_REQUIRED = "parking_brake_required"
    ALREADY_SERVICED = "already_serviced"
    LOADED = "loaded"
    UNLOADED = "unloaded"
    HANDED_OFF = "handed_off"
    TURNED_AROUND = "turned_around"
    CARGO_REQUIRED = "cargo_required"
    HANDOFF_REQUIRED = "handoff_required"
    ALREADY_HANDED_OFF = "already_handed_off"
    ALREADY_TURNED_AROUND = "already_turned_around"
    WAITING_FOR_RETURN = "waiting_for_return"
    ALIGN_WITH_ROAD = "align_with_road"
    INACTIVE = "inactive"


@dataclass(frozen=True)
class DestinationStatus:
    ready: bool
    remaining_m: float


@dataclass(frozen=True)
class DeliveryVehicleResult:
    truck_id: TruckId
    cargo_serviced: bool
    collision_count: int
    health: float


@dataclass(frozen=True)
class DeliveryResult:
    route_label: str
    succeeded: bool
    elapsed_s: float
    bay_wait_s: float
    vehicles: tuple[DeliveryVehicleResult, ...]
    falling_truck: TruckId | None = None
    reason: Literal["both_left"] | None = None

    @property
    def failure_reason(self) -> str:
        """Classify the outcome without changing the authoritative result fields."""
        if self.succeeded:
            return ""
        if self.falling_truck:
            return "fall"
        if self.reason:
            return self.reason
        return "damage" if any(vehicle.health <= 0 for vehicle in self.vehicles) else "collision"


@dataclass(frozen=True)
class TrafficVehicle:
    truck: TruckState
    loaded: bool
    collision: str | None = None
    finished: bool = False
    parking_brake: bool = False
    cargo_serviced: bool = False
    turned_for_return: bool = False
    impact: ImpactState | None = None

    @property
    def health(self) -> float | None:
        return self.impact.health if self.impact is not None else None

    @property
    def fall(self) -> FallState | None:
        return self.impact.fall if self.impact is not None else None

    @property
    def stopped_by_scene(self) -> bool:
        return self.collision is not None or self.finished


class MountainTrafficSimulation:
    """Advance both trucks from one snapshot on the shared road."""

    def __init__(
        self, road: MountainRoad | None = None, *,
        ai_truck: TruckId | None = None, bay_practice: bool = False,
        transport_demo: bool = False, round_trip: bool = False,
        delivery: DeliveryRoute | None = None, difficulty: Difficulty = Difficulty.NORMAL,
        fall_floor_at: FallFloor | None = None,
    ) -> None:
        if ai_truck not in (None, "A", "B"):
            raise ValueError("ai_truck must be A, B, or None")
        if round_trip and (not transport_demo or ai_truck is not None):
            raise ValueError("round_trip requires a manual transport demo")
        if delivery is not None and (road is None or round_trip or not transport_demo):
            raise ValueError("a delivery requires an outbound transport road")
        self.road = prototype_road(turnaround_aprons=round_trip) if road is None else road
        self._initial_ai_truck = ai_truck
        self.bay_practice = bay_practice
        self.transport_demo = transport_demo
        self.round_trip = round_trip
        self.delivery = delivery
        self.difficulty = difficulty
        self._fall_floor_at = fall_floor_at
        self.reset()

    def reset(self) -> None:
        self.ai_truck = self._initial_ai_truck
        self._departed_seats: set[TruckId] = set()
        start_m = min(PLAYER_START_M, self.road.length_m / 4)
        if self._has_turnaround_aprons:
            start_m = self.road.apron_extension_m - self.road.apron_taper_m - APRON_SPAWN_CLEARANCE_M
        a_station_m, b_station_m = start_m, self.road.length_m - start_m
        if self.bay_practice and not self.transport_demo:
            a_station_m = max(a_station_m, self.road.bay_start_m - 7.0)
            b_station_m = min(b_station_m, self.road.bay_end_m + 20.0)
        if self.delivery is not None:
            a_station_m, b_station_m = self.delivery.start_m, self.delivery.end_m
        lateral_m = PLAYER_LATERAL_M if self.delivery is None else 0.0
        body = LARGE_TRUCK if self.delivery is None else TIANMEN_TRUCK
        impact = ImpactState() if self.delivery is not None else None
        self._vehicles = {
            "A": TrafficVehicle(
                _at_road_point(self.road.at(a_station_m), lateral_m, body),
                loaded=True,
                parking_brake=self.transport_demo,
                impact=impact,
            ),
            "B": TrafficVehicle(
                _at_road_point(self.road.at(b_station_m), -lateral_m, body, reverse=True),
                loaded=False,
                parking_brake=self.transport_demo,
                impact=impact,
            ),
        }
        if self.delivery is not None:
            for vehicle_id, vehicle in self._vehicles.items():
                truck = vehicle.truck
                grade = _road_grade(self.road, truck.s_m, truck.heading_rad)
                self._vehicles[vehicle_id] = replace(vehicle, truck=replace(truck, pitch_rad=atan(grade)))
        self.elapsed_s = 0.0
        self._bay_wait_s = 0.0
        self._delivery_result: DeliveryResult | None = None
        self._advancing_delivery = False
        self.returning = False
        self._handed_off_to_c = False
        self._round_trip_complete = False
        self.closest_clearance_m: float | None = None
        self.passing_phase: BayPassingPhase | None = (
            BayPassingPhase.WAITING if self.bay_practice or self.transport_demo else None
        )
        self.yielding_truck: TruckId | None = None
        self._checked_parked_truck: TruckState | None = None
        self._parked_min_station_m: float | None = None
        self._guardrail_deformations_m: dict[float, float] = {}
        self.guardrail_revision = 0

    @property
    def has_guardrail_deformation(self) -> bool:
        return bool(self._guardrail_deformations_m)

    def guardrail_deflection_m(self, station_m: float) -> float:
        """Outside deflection of the affected rail near this station."""
        return max((
            amount_m * (1.0 - _ramp(abs(station_m - centre_m), 0.0, _GUARDRAIL_DEFORMATION_RADIUS_M))
            for centre_m, amount_m in self._guardrail_deformations_m.items()
        ), default=0.0)

    def _deform_guardrail(self, station_m: float, closing_speed_mps: float, mass_kg: float) -> None:
        excess = closing_speed_mps - _GUARDRAIL_YIELD_SPEED_MPS
        if excess <= 0.0:
            return
        centre_m = round(station_m / _GUARDRAIL_DEFORMATION_SPACING_M) * _GUARDRAIL_DEFORMATION_SPACING_M
        amount_m = min(0.68, 0.12 * excess * sqrt(mass_kg / LARGE_EMPTY_MASS_KG))
        if amount_m > self._guardrail_deformations_m.get(centre_m, 0.0):
            self._guardrail_deformations_m[centre_m] = amount_m
            self.guardrail_revision += 1

    def vehicle(self, vehicle_id: TruckId) -> TrafficVehicle:
        return self._vehicles[vehicle_id]

    def driver(self, vehicle_id: TruckId) -> DriverId:
        return "C" if vehicle_id == "A" and self._handed_off_to_c else vehicle_id

    def is_uphill(self, vehicle_id: TruckId) -> bool:
        return (vehicle_id == "A") != self.returning

    @property
    def transport_complete(self) -> bool:
        return (
            self.transport_demo
            and self.vehicle("A").cargo_serviced
            and self.vehicle("B").cargo_serviced
        )

    @property
    def delivery_result(self) -> DeliveryResult | None:
        return self._delivery_result

    @property
    def round_trip_complete(self) -> bool:
        return self._round_trip_complete

    @property
    def _has_turnaround_aprons(self) -> bool:
        return self.round_trip and self.road.apron_extension_m > 0.0

    def destination_zone(self, vehicle_id: TruckId) -> tuple[float, float]:
        if self.delivery is not None:
            return self.delivery.station_zone(worksite=vehicle_id == "A")
        zone_length_m = (self.road.apron_extension_m - self.road.apron_taper_m
                         if self._has_turnaround_aprons else min(DESTINATION_ZONE_M, self.road.length_m / 2))
        return self._terminal_zone(self.is_uphill(vehicle_id), zone_length_m)

    def _terminal_zone(self, uphill: bool, depth_m: float) -> tuple[float, float]:
        if uphill:
            return self.road.length_m - depth_m, self.road.length_m
        return 0.0, depth_m

    def _return_preparation_zone(self, vehicle_id: TruckId) -> tuple[float, float]:
        # A manually turned truck may park and confirm at the station exit as
        # well as in the wider cargo area.
        if self._has_turnaround_aprons:
            return self._terminal_zone(self.is_uphill(vehicle_id), self.road.apron_extension_m)
        return self.destination_zone(vehicle_id)

    def _footprint_in_destination(
        self, truck: TruckState, corners: tuple[RoadProjection, ...], start_m: float, end_m: float,
    ) -> bool:
        # Projected stations clamp at the road ends. Also test the physical
        # footprint against the apron end planes.
        return _reverse_footprint_within_ends(self.road, truck) and all(
            start_m <= corner.point.s_m <= end_m
            and abs(corner.lateral_m) <= corner.point.width_m / 2
            for corner in corners
        )

    def in_destination(self, vehicle_id: TruckId) -> bool:
        truck = self.vehicle(vehicle_id).truck
        return self._truck_in_zone(truck, *self.destination_zone(vehicle_id))

    def _truck_in_zone(self, truck: TruckState, start_m: float, end_m: float) -> bool:
        if not start_m <= truck.s_m <= end_m:
            return False
        return self._footprint_in_destination(truck, self._project_corners(truck), start_m, end_m)

    def destination_status(self, vehicle_id: TruckId) -> DestinationStatus:
        """Estimate how far forward the whole truck still has to enter its station."""
        truck = self.vehicle(vehicle_id).truck
        start_m, end_m = self.destination_zone(vehicle_id)
        corners = self._project_corners(truck)
        if self.is_uphill(vehicle_id):
            remaining_m = start_m - min(corner.point.s_m for corner in corners)
        else:
            remaining_m = max(corner.point.s_m for corner in corners) - end_m
        ready = start_m <= truck.s_m <= end_m and self._footprint_in_destination(truck, corners, start_m, end_m)
        return DestinationStatus(ready=ready, remaining_m=max(0.0, remaining_m))

    def _transport_action_blocked(self, vehicle: TrafficVehicle) -> TransportAction | None:
        if not self.transport_demo:
            return TransportAction.INACTIVE
        if vehicle.collision is not None or vehicle.fall is not None:
            return TransportAction.COLLISION
        if vehicle.truck.speed_mps != 0.0:
            return TransportAction.MOVING
        if vehicle.impact is not None and hypot(vehicle.impact.rebound_x_mps, vehicle.impact.rebound_y_mps) > 0.02:
            return TransportAction.MOVING
        return None

    def toggle_parking_brake(self, vehicle_id: TruckId) -> TransportAction:
        vehicle = self.vehicle(vehicle_id)
        blocked = self._transport_action_blocked(vehicle)
        if blocked is not None:
            return blocked
        if self._delivery_result is not None or (self.delivery is not None and vehicle.finished):
            return TransportAction.INACTIVE
        if vehicle.turned_for_return and not self.returning:
            return TransportAction.WAITING_FOR_RETURN
        engaged = not vehicle.parking_brake
        self._vehicles[vehicle_id] = replace(vehicle, parking_brake=engaged)
        if engaged:
            if self._has_turnaround_aprons and not self.returning and self._aligned_for_return(vehicle_id, vehicle.truck):
                self.prepare_return(vehicle_id)
            if vehicle_id == "A":
                self._mark_round_trip_complete()
        return TransportAction.PARKED if engaged else TransportAction.RELEASED

    def service_cargo(self, vehicle_id: TruckId) -> TransportAction:
        vehicle = self.vehicle(vehicle_id)
        blocked = self._transport_action_blocked(vehicle)
        if blocked is not None:
            return blocked
        if vehicle.cargo_serviced:
            return TransportAction.ALREADY_SERVICED
        if self._delivery_result is not None:
            return TransportAction.INACTIVE
        if not self.in_destination(vehicle_id):
            return TransportAction.OUTSIDE_STATION
        if not vehicle.parking_brake:
            return TransportAction.PARKING_BRAKE_REQUIRED
        loaded = vehicle_id == "B"
        self._vehicles[vehicle_id] = replace(
            vehicle, loaded=loaded, cargo_serviced=True, finished=self.delivery is not None or vehicle.finished,
        )
        if not self._advancing_delivery:
            self._settle_delivery()
        return TransportAction.LOADED if loaded else TransportAction.UNLOADED

    def seat_departed(self, vehicle_id: TruckId) -> bool:
        return vehicle_id in self._departed_seats

    def leave_delivery_seat(self, vehicle_id: TruckId) -> None:
        """Give a voluntarily vacated seat to the delivery pilot at its current pose."""
        if self.delivery is None or self._delivery_result is not None or self.seat_departed(vehicle_id):
            return
        self._departed_seats.add(vehicle_id)
        self.halt(vehicle_id)
        if len(self._departed_seats) == 2:
            self.ai_truck = None
            for seat in ("A", "B"):
                self.halt(seat)
            self._settle_delivery(reason="both_left")
        else:
            self.ai_truck = vehicle_id

    def reclaim_delivery_seat(self, vehicle_id: TruckId) -> None:
        """Park the AI truck at its current pose before returning it to a driver."""
        if self._delivery_result is not None or not self.seat_departed(vehicle_id):
            return
        vehicle = self.vehicle(vehicle_id)
        assert vehicle.impact is not None
        self._vehicles[vehicle_id] = replace(
            vehicle,
            truck=replace(vehicle.truck, speed_mps=0.0),
            impact=replace(vehicle.impact, rebound_x_mps=0.0, rebound_y_mps=0.0),
            parking_brake=True,
        )
        self._departed_seats.remove(vehicle_id)
        self.ai_truck = None

    def _settle_delivery(self, *, reason: Literal["both_left"] | None = None) -> None:
        if self.delivery is None or self._delivery_result is not None:
            return
        failed = reason is not None or any(
            vehicle.collision is not None or vehicle.health == 0.0 for vehicle in self._vehicles.values()
        )
        if not (failed or self.transport_complete):
            return

        results = []
        for truck_id in ("A", "B"):
            vehicle = self.vehicle(truck_id)
            assert vehicle.impact is not None
            results.append(DeliveryVehicleResult(
                truck_id, vehicle.cargo_serviced, vehicle.impact.collision_count, vehicle.impact.health,
            ))
        self._delivery_result = DeliveryResult(
            self.delivery.label, not failed, self.elapsed_s, self._bay_wait_s, tuple(results),
            next((truck_id for truck_id, vehicle in self._vehicles.items() if vehicle.collision == "fall"), None),
            reason,
        )

    def _return_action_blocked(self, vehicle_id: TruckId, zone: tuple[float, float]) -> TransportAction | None:
        vehicle = self.vehicle(vehicle_id)
        blocked = self._transport_action_blocked(vehicle)
        if blocked is not None:
            return blocked
        if not vehicle.cargo_serviced:
            return TransportAction.CARGO_REQUIRED
        if not self._truck_in_zone(vehicle.truck, *zone):
            return TransportAction.OUTSIDE_STATION
        if not vehicle.parking_brake:
            return TransportAction.PARKING_BRAKE_REQUIRED
        return None

    def handoff(self, vehicle_id: TruckId) -> TransportAction:
        if not self.round_trip or vehicle_id != "A":
            return TransportAction.INACTIVE
        if self._handed_off_to_c:
            return TransportAction.ALREADY_HANDED_OFF
        blocked = self._return_action_blocked(vehicle_id, self.destination_zone(vehicle_id))
        if blocked is not None:
            return blocked
        self._handed_off_to_c = True
        return TransportAction.HANDED_OFF

    def _outbound_lane_m(self, vehicle_id: TruckId) -> float:
        return -PLAYER_LATERAL_M if self.is_uphill(vehicle_id) else PLAYER_LATERAL_M

    def _aligned_for_return(self, vehicle_id: TruckId, truck: TruckState) -> bool:
        road_heading = self.road.at(truck.s_m).heading_rad
        forward_alignment = cos(truck.heading_rad - road_heading)
        outbound_alignment = -forward_alignment if self.is_uphill(vehicle_id) else forward_alignment
        return (
            outbound_alignment >= RETURN_HEADING_MIN_COS
            and abs(truck.lateral_m - self._outbound_lane_m(vehicle_id)) <= RETURN_LANE_TOLERANCE_M
        )

    def prepare_return(self, vehicle_id: TruckId) -> TransportAction:
        if not self.round_trip:
            return TransportAction.INACTIVE
        vehicle = self.vehicle(vehicle_id)
        if vehicle.turned_for_return:
            return TransportAction.ALREADY_TURNED_AROUND
        zone = self._return_preparation_zone(vehicle_id)
        blocked = self._return_action_blocked(vehicle_id, zone)
        if blocked is not None:
            return blocked
        if vehicle_id == "A" and not self._handed_off_to_c:
            return TransportAction.HANDOFF_REQUIRED

        turned = vehicle.truck
        if not self._has_turnaround_aprons or not self._aligned_for_return(vehicle_id, turned):
            # The optional assist stages the parked vehicle at the same route
            # station. A manually aligned truck retains its exact pose.
            point = self.road.at(turned.s_m)
            turned = _at_road_point(
                point, self._outbound_lane_m(vehicle_id), turned.dimensions, reverse=self.is_uphill(vehicle_id),
            )
            turned = replace(turned, pitch_rad=atan(_road_grade(self.road, turned.s_m, turned.heading_rad)))
        footprint = _footprint(turned)
        other = self.vehicle("B" if vehicle_id == "A" else "A")
        if (
            not self._truck_in_zone(turned, *zone)
            or _road_contact(self.road, footprint) is not None
            or _vehicle_clearance(footprint, _footprint(other.truck)) == 0.0
        ):
            return TransportAction.ALIGN_WITH_ROAD

        self._vehicles[vehicle_id] = replace(vehicle, truck=turned, finished=False, turned_for_return=True)
        if other.turned_for_return:
            self.returning = True
            self.closest_clearance_m = None
            self.passing_phase = BayPassingPhase.WAITING
            self._checked_parked_truck = None
            self._parked_min_station_m = None
        return TransportAction.TURNED_AROUND

    def _mark_round_trip_complete(self) -> None:
        a = self.vehicle("A")
        if (
            self.returning and self.passing_phase is BayPassingPhase.COMPLETE
            and not self._round_trip_complete and a.parking_brake
            and self.vehicle("B").collision is None
            and a.collision is None and a.truck.speed_mps == 0.0 and self.in_destination("A")
        ):
            self._round_trip_complete = True

    def halt(self, vehicle_id: TruckId) -> None:
        """Stop this truck at its current pose without removing its footprint."""
        vehicle = self.vehicle(vehicle_id)
        if vehicle.truck.speed_mps != 0.0:
            self._vehicles[vehicle_id] = replace(vehicle, truck=replace(vehicle.truck, speed_mps=0.0))

    def halt_and_park(self, vehicle_id: TruckId) -> None:
        """Stop and park a disconnected truck at its current pose."""
        vehicle = self.vehicle(vehicle_id)
        impact = vehicle.impact
        moving = vehicle.truck.speed_mps != 0.0
        rebounding = impact is not None and (impact.rebound_x_mps != 0.0 or impact.rebound_y_mps != 0.0)
        if moving or rebounding or not vehicle.parking_brake:
            self._vehicles[vehicle_id] = replace(
                vehicle, parking_brake=True,
                truck=replace(vehicle.truck, speed_mps=0.0) if moving else vehicle.truck,
                impact=replace(impact, rebound_x_mps=0.0, rebound_y_mps=0.0) if rebounding else impact,
            )

    def _check_parked_truck(self, other: TruckState, *, passing_uphill: bool = False) -> float | None:
        """Return the sheltered truck's lowest station when the through lane is clear."""
        if not self.road.bay_start_m <= other.s_m <= self.road.bay_end_m:
            return None
        footprint = _footprint(other)
        near = other.s_m if self.delivery is not None else None
        stations = [self.road.project(x_m, y_m, near_station_m=near).point.s_m for x_m, y_m in footprint]
        lower_m, upper_m = min(stations), max(stations)
        if lower_m < self.road.bay_start_m or upper_m > self.road.bay_end_m:
            return None
        if _road_contact(self.road, footprint, near_station_m=near) is not None:
            return None

        # Sample the passing truck's footprint along the through lane. The extra
        # margin covers half a sample interval and the turn at the approach.
        body = self.vehicle("A" if passing_uphill else "B").truck.dimensions
        reach_m = body.length_m / 2 + AI_PASS_CLEARANCE_M
        start_m = lower_m - reach_m
        span_m = upper_m - lower_m + 2 * reach_m
        sample_count = ceil(span_m / AI_PASS_SAMPLE_M)
        for index in range(sample_count + 1):
            station_m = start_m + index * span_m / sample_count
            passing = _at_road_point(self.road.at(station_m), -PLAYER_LATERAL_M, body, reverse=not passing_uphill)
            if _vehicle_clearance(_footprint(passing), footprint) < AI_PASS_CLEARANCE_M + AI_PASS_INTERSAMPLE_MARGIN_M:
                return None
        return lower_m

    def _parked_min_station(self, truck: TruckState, *, passing_uphill: bool = False) -> float | None:
        if truck != self._checked_parked_truck:
            self._parked_min_station_m = self._check_parked_truck(truck, passing_uphill=passing_uphill)
            self._checked_parked_truck = truck
        return self._parked_min_station_m

    def _project_corners(self, truck: TruckState) -> tuple[RoadProjection, ...]:
        near = truck.s_m if self.delivery is not None else None
        return tuple(self.road.project(x_m, y_m, near_station_m=near) for x_m, y_m in _footprint(truck))

    def _update_passing_phase(
        self, uphill: TrafficVehicle, downhill: TrafficVehicle, previous_uphill_station_m: float,
    ) -> None:
        phase = self.passing_phase
        if phase is None or phase in (BayPassingPhase.COMPLETE, BayPassingPhase.ABORTED):
            return
        if uphill.collision is not None or downhill.collision is not None:
            self.passing_phase = BayPassingPhase.ABORTED
            return

        sheltered = uphill.truck.speed_mps == 0.0 and self._parked_min_station(uphill.truck) is not None
        if not sheltered and phase is not BayPassingPhase.READY_TO_MERGE:
            self.passing_phase = BayPassingPhase.WAITING
            return

        downhill_stations = [projection.point.s_m for projection in self._project_corners(downhill.truck)]
        if max(downhill_stations) < self.road.bay_start_m:
            # A truck already beyond the bay has not completed this encounter
            # unless it entered the passage while the uphill truck was safely stopped.
            if phase not in (BayPassingPhase.PASSING, BayPassingPhase.READY_TO_MERGE):
                self.passing_phase = BayPassingPhase.WAITING
                return
            self.passing_phase = BayPassingPhase.READY_TO_MERGE
            if uphill.truck.s_m > previous_uphill_station_m and all(
                abs(corner.lateral_m) <= corner.point.width_m / 2
                for corner in self._project_corners(uphill.truck)
            ):
                self.passing_phase = BayPassingPhase.COMPLETE
                self._mark_round_trip_complete()
        elif not sheltered:
            self.passing_phase = BayPassingPhase.WAITING
        elif min(downhill_stations) <= self.road.bay_end_m:
            self.passing_phase = BayPassingPhase.PASSING
        else:
            self.passing_phase = BayPassingPhase.READY_TO_PASS

    def _downhill_pass_speed(self, truck: TruckState, other: TruckState, *, other_moving: bool) -> float | None:
        if other_moving or other.speed_mps > 0.0 or abs(truck.s_m - other.s_m) > 26.0:
            return None
        lowest_m = self._parked_min_station(other)
        tail_m = truck.s_m + truck.dimensions.length_m / 2
        if lowest_m is None or tail_m + AI_PASS_CLEARANCE_M < lowest_m:
            return None
        clearance = _vehicle_clearance(_footprint(truck), _footprint(other))
        braking_room_m = truck.speed_mps ** 2 / (2 * AI_BRAKING_DECEL_MPS2)
        if clearance <= AI_PASS_CLEARANCE_M + braking_room_m:
            return 0.0
        return AI_PASS_SPEED_MPS

    def _ai_controls(
        self, truck: TruckState, other: TruckState, *, uphill: bool, other_moving: bool = False,
    ) -> DriveInput:
        direction = 1.0 if uphill else -1.0
        lateral_m = PLAYER_LATERAL_M * direction
        target = self.road.at(truck.s_m + direction * AI_LOOKAHEAD_M)
        x_m, y_m = target.offset_xy(lateral_m)
        dx, dy = x_m - truck.x_m, y_m - truck.y_m
        distance = hypot(dx, dy)
        aim = atan2(dy, dx) - truck.heading_rad
        curvature = 2 * sin(aim) / distance if distance > 1e-6 else 0.0
        steering = max(-1.0, min(1.0, curvature * LARGE_TURN_RADIUS_M))

        pass_speed = None if uphill else self._downhill_pass_speed(truck, other, other_moving=other_moving)
        if pass_speed == 0.0:
            return DriveInput(0.0, 1.0, steering)
        separation_m = direction * (other.s_m - truck.s_m)
        half_lengths_m = (truck.dimensions.length_m + other.dimensions.length_m) / 2
        if pass_speed is None and not uphill and self.bay_practice and truck.s_m > self.road.bay_end_m:
            hold_m = self.road.bay_end_m + truck.dimensions.length_m / 2 + AI_STOP_MARGIN_M
            braking_room_m = truck.speed_mps ** 2 / (2 * AI_BRAKING_DECEL_MPS2)
            if truck.s_m <= hold_m + braking_room_m:
                return DriveInput(0.0, 1.0, steering)
        blocking = separation_m > 0.0 or (not uphill and separation_m > -half_lengths_m - AI_PASS_CLEARANCE_M)
        if pass_speed is None and blocking:
            road_heading = self.road.at(other.s_m).heading_rad
            travel_sign = -1.0 if other.reversing else 1.0
            opposing_speed = max(0.0, -direction * other.speed_mps * cos(other.heading_rad - road_heading) * travel_sign)
            braking_time = truck.speed_mps / AI_BRAKING_DECEL_MPS2
            closing_room_m = braking_time * (truck.speed_mps / 2 + opposing_speed)
            if separation_m <= half_lengths_m + AI_STOP_MARGIN_M + closing_room_m:
                return DriveInput(0.0, 1.0, steering)

        target_speed_mps = AI_CRUISE_MPS if pass_speed is None else pass_speed
        throttle = float(truck.speed_mps < target_speed_mps)
        brake = max(0.0, min(1.0, (truck.speed_mps - target_speed_mps - 0.05) * 3))
        return DriveInput(throttle, brake, steering)

    def _move_vehicle(
        self, vehicle: TrafficVehicle, controls: DriveInput, dt_s: float, *, uphill: bool,
    ) -> TrafficVehicle:
        if vehicle.stopped_by_scene or vehicle.parking_brake:
            return vehicle
        truck = _drive_truck(self.road, vehicle.truck, controls, dt_s, loaded=vehicle.loaded)
        if truck == vehicle.truck:
            return vehicle
        collision = _road_contact(self.road, _footprint(truck))
        if collision is not None:
            return replace(vehicle, truck=replace(vehicle.truck, speed_mps=0.0), collision=collision)
        if self._has_turnaround_aprons:
            if not _reverse_footprint_within_ends(self.road, truck) or (
                vehicle.cargo_serviced and not self.returning
                and not self._truck_in_zone(truck, *self._terminal_zone(uphill, self.road.apron_extension_m))
            ):
                return replace(vehicle, truck=replace(vehicle.truck, speed_mps=0.0))
            return replace(vehicle, truck=truck)
        end_distance_m = self.road.length_m - truck.s_m if uphill else truck.s_m
        if not truck.reversing and end_distance_m <= truck.dimensions.length_m / 2 + 0.5:
            return replace(vehicle, truck=replace(truck, speed_mps=0.0), finished=True)
        return replace(vehicle, truck=truck)

    def delivery_controls(self, vehicle_id: TruckId) -> MountainDriveInput:
        """Pilot either delivery truck, including its parked arrival and cargo action."""
        if self.delivery is None:
            raise ValueError("delivery pilot requires an active delivery")
        vehicle = self.vehicle(vehicle_id)
        stopped = MountainDriveInput(0.0, 1.0, 0.0)
        if vehicle.stopped_by_scene or vehicle.fall is not None:
            return stopped

        truck = vehicle.truck
        uphill = vehicle_id == "A"
        direction = 1.0 if uphill else -1.0
        mission_stop = self.delivery.end_m if uphill else self.delivery.start_m
        if self._transport_action_blocked(vehicle) is None and self.in_destination(vehicle_id):
            if not vehicle.parking_brake:
                self.toggle_parking_brake(vehicle_id)
            self.service_cargo(vehicle_id)
            return stopped

        stop_station = self._delivery_stop_station(vehicle_id, truck.s_m, mission_stop)
        room = direction * (stop_station - truck.s_m) - 1.0
        # On a grade the truck can stop just short of the planned bay centre.
        # Do not chase that target once the other driver has been cleared.
        hold_for_pass = vehicle_id == self.yielding_truck and self.passing_phase in (
            BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING,
        )
        if (room <= 0.0 or hold_for_pass) and truck.speed_mps == 0.0:
            if not vehicle.parking_brake:
                self.toggle_parking_brake(vehicle_id)
            return stopped
        if vehicle.parking_brake:
            self.toggle_parking_brake(vehicle_id)

        axle_x = truck.x_m - TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M * cos(truck.heading_rad)
        axle_y = truck.y_m - TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M * sin(truck.heading_rad)
        axle_station = self.road.project(axle_x, axle_y, near_station_m=truck.s_m).point.s_m
        target = self.road.at(axle_station + direction * AI_LOOKAHEAD_M)
        offset = self._delivery_lane(target.s_m, vehicle_id)
        dx, dy = target.offset_xy(offset)
        dx -= axle_x
        dy -= axle_y
        distance = hypot(dx, dy)
        curvature = 2.0 * sin(atan2(dy, dx) - truck.heading_rad) / max(0.01, distance)
        maximum = atan(TIANMEN_TRUCK_WHEELBASE_M / TIANMEN_TRUCK_TURN_RADIUS_M)
        steering = max(-1.0, min(1.0, atan(curvature * TIANMEN_TRUCK_WHEELBASE_M) / maximum))

        # Keep tight folds at the verified 11 km/h pace, with room to stop on a grade.
        preview = self.road.at(truck.s_m + direction * 12.0)
        turn_ahead = abs(remainder(preview.heading_rad - self.road.at(truck.s_m).heading_rad, tau))
        cruise_speed = min(6.0, 11 / 3.6 + max(0.0, 0.55 - turn_ahead) * 5.35)
        if self.road.bay_start_m - 32 <= truck.s_m <= self.road.bay_end_m + 20:
            cruise_speed = min(cruise_speed, 2.1)
        speed_limit = min(cruise_speed, sqrt(1.4 * max(room, 0.0)))
        brake = 1.0 if room <= 0.0 else min(1.0, max(0.0, (truck.speed_mps - speed_limit - 0.02) * 2.5))
        return MountainDriveInput(float(not brake), brake, steering, forward_speed_limit_mps=speed_limit)

    def _delivery_stop_station(self, vehicle_id: TruckId, station_m: float, destination_m: float) -> float:
        phase = self.passing_phase
        if self.yielding_truck is None:
            return destination_m
        if vehicle_id == self.yielding_truck and phase in (
            BayPassingPhase.WAITING, BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING,
        ):
            return (self.road.bay_start_m + self.road.bay_end_m) / 2
        if vehicle_id != self.yielding_truck and phase is BayPassingPhase.WAITING:
            margin = self.vehicle(vehicle_id).truck.dimensions.length_m / 2 + 5.0
            if vehicle_id == "A" and station_m <= self.road.bay_start_m:
                return self.road.bay_start_m - margin
            if vehicle_id == "B" and station_m >= self.road.bay_end_m:
                return self.road.bay_end_m + margin
        return destination_m

    def _delivery_lane(self, station_m: float, vehicle_id: TruckId) -> float:
        if self.yielding_truck is None:
            return 0.0
        if vehicle_id != self.yielding_truck:
            entry = self.road.bay_start_m - 18.0
            exit_station = self.road.bay_end_m + 18.0
            return -PLAYER_LATERAL_M * min(
                _ramp(station_m, entry, entry + 26.0), 1.0 - _ramp(station_m, exit_station - 26.0, exit_station),
            )
        phase = self.passing_phase
        bay_offset_m = -4.8
        direction = 1.0 if vehicle_id == "A" else -1.0
        along_m = direction * station_m
        if phase in (BayPassingPhase.READY_TO_MERGE, BayPassingPhase.COMPLETE):
            center = direction * (self.road.bay_start_m + self.road.bay_end_m) / 2
            return bay_offset_m * (1.0 - _ramp(along_m, center + 2.0, center + 28.0))
        entrance = self.road.bay_start_m if vehicle_id == "A" else -self.road.bay_end_m
        return bay_offset_m * _ramp(along_m, entrance - _DELIVERY_BAY_APPROACH_M, entrance + 6.0)

    def _delivery_bay_entry(self, before: TruckState, after: TruckState, truck_id: TruckId) -> float | None:
        # Measure the fraction of this step at the approach line, rather than
        # comparing the trucks' distances before the step.
        direction = 1.0 if truck_id == "A" else -1.0
        edge = self.road.bay_start_m if truck_id == "A" else self.road.bay_end_m
        entry_m = direction * edge - _DELIVERY_BAY_APPROACH_M
        remaining_m = entry_m - direction * before.s_m
        progress_m = direction * (after.s_m - before.s_m)
        if remaining_m <= 0.0:
            return 0.0
        if progress_m >= remaining_m:
            return remaining_m / progress_m
        return None

    def _update_delivery_passing(self, previous: tuple[TruckState, TruckState]) -> None:
        phase = self.passing_phase
        if phase is None or phase in (BayPassingPhase.COMPLETE, BayPassingPhase.ABORTED):
            return
        a, b = self.vehicle("A"), self.vehicle("B")
        if a.collision or b.collision:
            self.passing_phase = BayPassingPhase.ABORTED
            return
        nose_to_tail = (a.truck.dimensions.length_m + b.truck.dimensions.length_m) / 2
        if phase is BayPassingPhase.WAITING and a.truck.s_m - b.truck.s_m > nose_to_tail:
            a_tail = min(corner.point.s_m for corner in self._project_corners(a.truck))
            b_tail = max(corner.point.s_m for corner in self._project_corners(b.truck))
            if a_tail > b_tail + 1.0:
                # Drivers can safely clear each other without a full bay maneuver.
                self.passing_phase = BayPassingPhase.COMPLETE
                return

        if phase in (BayPassingPhase.WAITING, BayPassingPhase.READY_TO_PASS) and (a.cargo_serviced or b.cargo_serviced):
            # An independent station completion must release any stale bay wait.
            self.passing_phase = None
            self.yielding_truck = None
            return

        if self.yielding_truck is None:
            entries = [(entry, truck_id) for truck_id, before, after in
                       (("A", previous[0], a.truck), ("B", previous[1], b.truck))
                       if (entry := self._delivery_bay_entry(before, after, truck_id)) is not None]
            if not entries:
                return
            _, self.yielding_truck = min(entries)

        yielding_uphill = self.yielding_truck == "A"
        sheltered, passing = (a, b) if yielding_uphill else (b, a)
        if phase is BayPassingPhase.READY_TO_MERGE:
            previous_station_m = previous[0 if yielding_uphill else 1].s_m
            advance_m = (sheltered.truck.s_m - previous_station_m) * (1.0 if yielding_uphill else -1.0)
            if advance_m > 0.0 and all(abs(corner.lateral_m) <= corner.point.width_m / 2
                                       for corner in self._project_corners(sheltered.truck)):
                self.passing_phase = BayPassingPhase.COMPLETE
            return

        if phase is not BayPassingPhase.PASSING and (
            self._transport_action_blocked(sheltered) is not None
            or self._parked_min_station(sheltered.truck, passing_uphill=not yielding_uphill) is None
        ):
            self.passing_phase = BayPassingPhase.WAITING
            return

        stations = [corner.point.s_m for corner in self._project_corners(passing.truck)]
        clear = (max(stations) < self.road.bay_start_m if yielding_uphill
                 else min(stations) > self.road.bay_end_m)
        if clear:
            self.passing_phase = BayPassingPhase.READY_TO_MERGE
        elif min(stations) <= self.road.bay_end_m and max(stations) >= self.road.bay_start_m:
            self.passing_phase = BayPassingPhase.PASSING
        else:
            self.passing_phase = BayPassingPhase.READY_TO_PASS

    def _advance_delivery(self, a_controls: DriveInput, b_controls: DriveInput, dt_s: float) -> None:
        if (
            self.yielding_truck is not None
            and self.passing_phase in (BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING)
            and self.vehicle(self.yielding_truck).parking_brake
        ):
            self._bay_wait_s += dt_s

        # The AI can service the final cargo before this step advances the clock.
        self._advancing_delivery = True
        try:
            if self.ai_truck == "A":
                a_controls = self.delivery_controls("A")
            elif self.ai_truck == "B":
                b_controls = self.delivery_controls("B")
        finally:
            self._advancing_delivery = False
        a, b = self.vehicle("A"), self.vehicle("B")
        assert a.impact is not None and b.impact is not None
        proposals = tuple(
            vehicle.truck if vehicle.stopped_by_scene or vehicle.parking_brake or vehicle.fall is not None else _drive_truck(
                self.road, vehicle.truck, controls, dt_s, loaded=vehicle.loaded,
                turn_radius_m=TIANMEN_TRUCK_TURN_RADIUS_M, wheelbase_m=TIANMEN_TRUCK_WHEELBASE_M,
                rear_axle_to_center_m=TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, automatic_low_range=True,
            )
            for vehicle, controls in ((a, a_controls), (b, b_controls))
        )
        masses = tuple(LARGE_EMPTY_MASS_KG + (AGGREGATE_MASS_KG if v.loaded else 0.0) for v in (a, b))
        trucks, impacts = resolve_impacts(
            self.road, (a.truck, b.truck), proposals, (a.impact, b.impact), dt_s,
            difficulty=self.difficulty, masses_kg=masses,
            on_guardrail_impact=self._deform_guardrail, fall_floor_at=self._fall_floor_at,
        )
        for vehicle_id, vehicle, truck, impact in zip(("A", "B"), (a, b), trucks, impacts):
            moving = truck.speed_mps > 0.02 or hypot(impact.rebound_x_mps, impact.rebound_y_mps) > 0.02
            ended_fall = impact.fall is not None and (impact.fall.landed or impact.fall.out_of_bounds)
            collision = vehicle.collision or (impact.contact if ended_fall or not impact.health else None)
            self._vehicles[vehicle_id] = replace(
                vehicle, truck=truck, impact=impact, collision=collision,
                parking_brake=vehicle.parking_brake and not moving and impact.fall is None,
            )
        next_a, next_b = self.vehicle("A"), self.vehicle("B")
        both_on_road = next_a.fall is None and next_b.fall is None
        if both_on_road and abs(next_a.truck.z_m - next_b.truck.z_m) < 4.0:
            clearance = _vehicle_clearance(_footprint(next_a.truck), _footprint(next_b.truck))
            if self.closest_clearance_m is None or clearance < self.closest_clearance_m:
                self.closest_clearance_m = clearance
        if both_on_road or next_a.collision is not None or next_b.collision is not None:
            self._update_delivery_passing((a.truck, b.truck))
        self.elapsed_s += dt_s
        self._settle_delivery()

    def _advance(self, a_controls: DriveInput, b_controls: DriveInput, dt_s: float) -> None:
        if self.delivery is not None:
            self._advance_delivery(a_controls, b_controls, dt_s)
            return
        a = self.vehicle("A")
        b = self.vehicle("B")
        if self.ai_truck == "A" and not a.stopped_by_scene:
            a_controls = self._ai_controls(a.truck, b.truck, uphill=True)
        elif self.ai_truck == "B" and not b.stopped_by_scene:
            driving_a = (
                not (a.stopped_by_scene or a.parking_brake)
                and a_controls.throttle > 0.0 and a_controls.brake == 0.0
            )
            b_controls = self._ai_controls(b.truck, a.truck, uphill=False, other_moving=driving_a)

        a_uphill = self.is_uphill("A")
        next_a = self._move_vehicle(a, a_controls, dt_s, uphill=a_uphill)
        next_b = self._move_vehicle(b, b_controls, dt_s, uphill=not a_uphill)
        # The candidate states already hold the previous pose of any truck
        # that hit a road edge, so its held footprint still blocks the other.
        clearance = _vehicle_clearance(_footprint(next_a.truck), _footprint(next_b.truck))
        if self.closest_clearance_m is None or clearance < self.closest_clearance_m:
            self.closest_clearance_m = clearance
        if clearance == 0.0:
            next_a = replace(a, truck=replace(a.truck, speed_mps=0.0), collision=next_a.collision or "oncoming")
            next_b = replace(b, truck=replace(b.truck, speed_mps=0.0), collision=next_b.collision or "oncoming")

        self._vehicles = {"A": next_a, "B": next_b}
        if a_uphill:
            self._update_passing_phase(next_a, next_b, a.truck.s_m)
        else:
            self._update_passing_phase(next_b, next_a, b.truck.s_m)
        self.elapsed_s += dt_s

    def step(self, a_controls: DriveInput, b_controls: DriveInput, dt_s: float) -> None:
        if not isfinite(dt_s) or dt_s < 0.0:
            raise ValueError("dt_s must be finite and non-negative")
        if dt_s == 0.0:
            return
        count = ceil(dt_s / MAX_STEP_S)
        for _ in range(count):
            if self._delivery_result is not None:
                break
            if self.vehicle("A").stopped_by_scene and self.vehicle("B").stopped_by_scene:
                break
            self._advance(a_controls, b_controls, dt_s / count)
