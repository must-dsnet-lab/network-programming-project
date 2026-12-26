"""State carried from the authoritative delivery simulation to the display replica."""

from dataclasses import asdict
from math import isfinite, radians
from typing import cast

from rover.core.mountain_impacts import FallState, ImpactState
from rover.core.mountain_simulation import LARGE_TRUCK, TruckDimensions, TruckState
from rover.core.mountain_traffic import (
    BayPassingPhase, DeliveryResult, DeliveryVehicleResult, MountainTrafficSimulation, TrafficVehicle, TruckId,
)
from rover.core.tianmen_scene import TIANMEN_TRUCK


_SEATS: tuple[TruckId, TruckId] = ("A", "B")
_CONTACTS = ("guardrail", "rock_wall", "oncoming", "fall", None)


def encode_delivery_snapshot(sim: MountainTrafficSimulation) -> dict:
    route = sim.delivery
    if route is None:
        raise ValueError("a delivery route is required")
    result = sim.delivery_result
    return {
        "route": route.key,
        "difficulty": sim.difficulty.value,
        "vehicles": {seat: asdict(sim.vehicle(seat)) for seat in _SEATS},
        "elapsed_s": sim.elapsed_s,
        "bay_wait_s": sim._bay_wait_s,
        "passing_phase": sim.passing_phase.value if sim.passing_phase is not None else None,
        "yielding_truck": sim.yielding_truck,
        "closest_clearance_m": sim.closest_clearance_m,
        "guardrail_revision": sim.guardrail_revision,
        # Rail shifts are visual state. Millimeter precision keeps the snapshot
        # within the existing management record limit even over a full route.
        "guardrail_deformations": [
            (int(station), round(amount, 3)) for station, amount in sim._guardrail_deformations_m.items()
        ],
        "result": asdict(result) if result is not None else None,
    }


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("expected a delivery state object")
    return value


def _bool(value: object) -> bool:
    if type(value) is not bool:
        raise ValueError("expected a delivery state boolean")
    return value


def _number(value: object, lower: float = -float("inf"), upper: float = float("inf")) -> float:
    if type(value) not in (int, float):
        raise ValueError("expected a delivery state number")
    if not lower <= value <= upper:
        raise ValueError("delivery state number outside expected range")
    try:
        finite = isfinite(value)
    except OverflowError as error:
        raise ValueError("delivery state number outside float range") from error
    if not finite:
        raise ValueError("expected a finite delivery state number")
    return float(value)


def _count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative delivery count")
    return value


def _pair(value: object) -> tuple[object, object]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("expected a delivery state pair")
    return value[0], value[1]


def _vector(value: object) -> tuple[float, float]:
    x, y = _pair(value)
    return _number(x), _number(y)


def _contact(value: object) -> str | None:
    if value not in _CONTACTS:
        raise ValueError("unknown delivery contact")
    return cast(str | None, value)


def _seat(value: object) -> TruckId | None:
    if value is not None and value not in _SEATS:
        raise ValueError("unknown delivery seat")
    return cast(TruckId | None, value)


def _fall(value: object) -> FallState | None:
    if value is None:
        return None
    fields = _object(value)
    return FallState(
        _number(fields.get("start_z_m")), _vector(fields.get("horizontal_velocity")),
        _number(fields.get("downward_speed_mps"), 0), _bool(fields.get("landed")),
        # These optional v2 fields are absent on pre-3.2 hosts. Crossing the
        # simulation boundary must not be presented as a terrain touchdown.
        elapsed_s=_number(fields.get("elapsed_s", 0.0), 0),
        grounded_s=_number(fields.get("grounded_s", 0.0), 0),
        out_of_bounds=_bool(fields.get("out_of_bounds", False)),
    )


def _impact(value: object) -> ImpactState:
    fields = _object(value)
    return ImpactState(
        health=_number(fields.get("health"), 0, 100),
        rebound_x_mps=_number(fields.get("rebound_x_mps")),
        rebound_y_mps=_number(fields.get("rebound_y_mps")),
        contact=_contact(fields.get("contact")),
        _notice_s=_number(fields.get("_notice_s"), 0),
        _active_edge=_contact(fields.get("_active_edge")),
        _active_vehicle=_bool(fields.get("_active_vehicle")),
        collision_count=_count(fields.get("collision_count")),
        last_collision_speed_mps=_number(fields.get("last_collision_speed_mps"), 0),
        last_collision_normal=_vector(fields.get("last_collision_normal")),
        fall=_fall(fields.get("fall")),
    )


def _dimensions(truck: dict) -> TruckDimensions:
    # Pre-UE hosts use the original body. Keep their footprint on a new
    # replica instead of resizing the host's vehicle to match local assets.
    if "dimensions" not in truck:
        return LARGE_TRUCK
    dimensions = _object(truck["dimensions"])
    body = TruckDimensions(_number(dimensions.get("length_m")), _number(dimensions.get("width_m")))
    if body not in (LARGE_TRUCK, TIANMEN_TRUCK):
        raise ValueError("unknown delivery truck dimensions")
    return body


def _vehicle(value: object, road_length_m: float) -> TrafficVehicle:
    fields = _object(value)
    truck = _object(fields.get("truck"))
    return TrafficVehicle(
        truck=TruckState(
            x_m=_number(truck.get("x_m")), y_m=_number(truck.get("y_m")), z_m=_number(truck.get("z_m")),
            heading_rad=_number(truck.get("heading_rad")), speed_mps=_number(truck.get("speed_mps"), 0),
            s_m=_number(truck.get("s_m"), 0, road_length_m), lateral_m=_number(truck.get("lateral_m")),
            dimensions=_dimensions(truck), pitch_rad=_number(truck.get("pitch_rad")), reversing=_bool(truck.get("reversing")),
            roll_rad=_number(truck.get("roll_rad", 0.0), -radians(70), radians(70)),
        ),
        loaded=_bool(fields.get("loaded")), collision=_contact(fields.get("collision")),
        finished=_bool(fields.get("finished")), parking_brake=_bool(fields.get("parking_brake")),
        cargo_serviced=_bool(fields.get("cargo_serviced")), turned_for_return=_bool(fields.get("turned_for_return")),
        impact=_impact(fields.get("impact")),
    )


def decode_delivery_result(value: object, route_label: str) -> DeliveryResult | None:
    if value is None:
        return None
    fields = _object(value)
    if fields.get("route_label") != route_label:
        raise ValueError("delivery result reports a different route")
    reason = fields.get("reason")
    if reason not in (None, "both_left"):
        raise ValueError("unknown delivery result reason")
    results = []
    for seat, value in zip(_SEATS, _pair(fields.get("vehicles")), strict=True):
        record = _object(value)
        if record.get("truck_id") != seat:
            raise ValueError("delivery result reports a different seat")
        results.append(DeliveryVehicleResult(
            seat, _bool(record.get("cargo_serviced")), _count(record.get("collision_count")),
            _number(record.get("health"), 0, 100),
        ))
    return DeliveryResult(
        route_label, _bool(fields.get("succeeded")), _number(fields.get("elapsed_s"), 0),
        _number(fields.get("bay_wait_s"), 0), tuple(results), _seat(fields.get("falling_truck")),
        reason,
    )


def apply_delivery_snapshot(sim: MountainTrafficSimulation, state: object) -> None:
    """Update a locally built delivery replica only after validating the whole snapshot."""
    fields = _object(state)
    route = sim.delivery
    if route is None or fields.get("route") != route.key or fields.get("difficulty") != sim.difficulty.value:
        raise ValueError("delivery snapshot does not match the local route or difficulty")
    vehicles = _object(fields.get("vehicles"))
    updated = {seat: _vehicle(vehicles.get(seat), sim.road.length_m) for seat in _SEATS}
    elapsed = _number(fields.get("elapsed_s"), 0)
    bay_wait = _number(fields.get("bay_wait_s"), 0)
    phase_value = fields.get("passing_phase")
    phase = None if phase_value is None else BayPassingPhase(phase_value)
    yielding = _seat(fields.get("yielding_truck"))
    clearance_value = fields.get("closest_clearance_m")
    clearance = None if clearance_value is None else _number(clearance_value)
    revision = _count(fields.get("guardrail_revision"))
    deformation_value = fields.get("guardrail_deformations")
    if not isinstance(deformation_value, list):
        raise ValueError("expected a list of delivery guardrail deformations")
    deformations = {}
    for value in deformation_value:
        station, amount = _pair(value)
        deformations[_number(station, 0, sim.road.length_m + 1)] = _number(amount, 0, 0.68)
    result = decode_delivery_result(fields.get("result"), route.label)

    sim._vehicles = updated
    sim.elapsed_s = elapsed
    sim._bay_wait_s = bay_wait
    sim.passing_phase = phase
    sim.yielding_truck = yielding
    sim.closest_clearance_m = clearance
    sim.guardrail_revision = revision
    sim._guardrail_deformations_m = deformations
    sim._delivery_result = result
