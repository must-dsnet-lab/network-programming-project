"""Compare a Tianmen.Physics.Baseline log with the Python delivery motion kernel.

Run with python -m tests.check_tianmen_cpp_physics --cpp-log <UE or standalone log>.
This uses the production UE pedal adapter and delivery geometry on an isolated
straight test surface. No steering controller, collision solver, AI, IO or renderer.
"""

import argparse
import json
from math import cos, isclose, isfinite, sin
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import (
    AGGREGATE_MASS_KG, LARGE_EMPTY_MASS_KG, MAX_STEP_S, MountainDriveInput, TruckState, _drive_truck,
)
from rover.core.mountain_traffic import TrafficVehicle
from rover.core.tianmen_scene import (
    TIANMEN_TRUCK, TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, TIANMEN_TRUCK_TURN_RADIUS_M, TIANMEN_TRUCK_WHEELBASE_M,
)
from rover.core.tianmen_ue_session import UEPedals


_STEP = 1 / 120
_MARKER = "TIANMEN_PHYSICS_BASELINE "


def _cpp_values(path: Path) -> dict[str, float]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for line in reversed(lines):
        if _MARKER in line:
            values = dict(token.split("=", 1) for token in line.partition(_MARKER)[2].split())
            return {key: float(value) for key, value in values.items()}
    raise ValueError(f"Missing {_MARKER.strip()} in {path}")


def _surface(grade: float) -> MountainRoad:
    # The origin is 50 m from the end, clear of grade clamping even during a full circle.
    return MountainRoad(tuple(RoadPoint(x + 50, x, 0, grade * x, 0, 100) for x in (-50, 250)), 200, 220)


def _advance(
    road: MountainRoad, truck: TruckState, controls: MountainDriveInput, dt: float, loaded: bool,
) -> TruckState:
    return _drive_truck(
        road, truck, controls, dt, loaded=loaded,
        turn_radius_m=TIANMEN_TRUCK_TURN_RADIUS_M, wheelbase_m=TIANMEN_TRUCK_WHEELBASE_M,
        rear_axle_to_center_m=TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, automatic_low_range=True,
    )


def _run(
    loaded: bool, grade: float, dt: float, *, start_kmh: float = 14, throttle: float = 0,
    brake: bool = False, steer: float = 0,
) -> tuple[TruckState, float]:
    road = _surface(grade)
    truck = TruckState(0, 0, 0, 0, start_kmh / 3.6, 50, 0, TIANMEN_TRUCK)
    pedals = UEPedals()
    duration = 5 if throttle else 3
    for step in range(1, round(duration / dt) + 1):
        controls = pedals.controls(
            TrafficVehicle(truck, loaded), dt, throttle=throttle, steer=steer, brake=brake, limit=48,
        )
        truck = _advance(road, truck, controls, dt, loaded)
        if brake and truck.speed_mps == 0:
            return truck, step * dt
    if brake:
        raise AssertionError("Truck failed to stop within three seconds")
    return truck, duration


def _step_us() -> float:
    # Same 14 km/h constant-speed turn as C++. Include road projection and grade sampling.
    road = _surface(0)
    truck = TruckState(0, 0, 0, 0, 14 / 3.6, 50, 0, TIANMEN_TRUCK)
    controls = MountainDriveInput(1, 0, -1, forward_speed_limit_mps=14 / 3.6)
    steps = 12000
    start_ns = perf_counter_ns()
    for _ in range(steps):
        truck = _advance(road, truck, controls, _STEP, False)
    return (perf_counter_ns() - start_ns) / steps / 1000


def _measure(loaded: bool, grade: float, dt: float = _STEP) -> dict[str, float]:
    pull, _ = _run(loaded, grade, dt, start_kmh=0, throttle=1)
    coast, _ = _run(loaded, grade, dt)
    brake, elapsed = _run(loaded, grade, dt, brake=True)
    idle, _ = _run(loaded, grade, dt, start_kmh=0)
    values = {
        "mass_kg": LARGE_EMPTY_MASS_KG + (AGGREGATE_MASS_KG if loaded else 0),
        "grade": grade, "step_s": dt,
        "gas_5s_kmh": pull.speed_mps * 3.6, "gas_5s_m": pull.x_m,
        "coast_3s_kmh": coast.speed_mps * 3.6, "coast_3s_m": coast.x_m,
        "brake_s": elapsed, "brake_m": brake.x_m,
        "unparked_idle_from_rest_3s_m": idle.x_m,
    }
    if grade == 0:
        right, _ = _run(loaded, 0, dt, steer=1)
        # Python is left-positive. Convert the result back to UE's right-positive frame.
        yaw = -right.heading_rad
        rear_x = right.x_m + TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M * (1 - cos(yaw))
        values.update(turn_radius_m=rear_x / sin(yaw), right_yaw_rad=yaw, right_x_m=right.x_m, right_y_m=-right.y_m)
    return values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpp-log", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cpp = _cpp_values(args.cpp_log)
    if not all(isfinite(value) for value in cpp.values()) or cpp["median_step_us"] <= 0:
        raise AssertionError("Invalid C++ result")
    rows = [_measure(loaded, grade) for loaded in (False, True) for grade in (0, 0.08, -0.08)]
    for row in rows:
        if row["grade"] != 0:
            continue
        # Only compare shared passive kinematics. Full throttle, payload and grade are model differences.
        for key in ("step_s", "coast_3s_kmh", "coast_3s_m", "brake_s", "brake_m",
                    "turn_radius_m", "right_yaw_rad", "right_x_m", "right_y_m"):
            if not isclose(row[key], cpp[key], abs_tol=1e-7):
                raise AssertionError(f"{key} differs: Python {row[key]}, C++ {cpp[key]}")
    _step_us()
    samples = [_step_us() for _ in range(9)]
    result = {
        "cpp_free_drive_flat_no_payload_input": cpp,
        "python_delivery": rows,
        "python_flat_loaded_largest_substep": _measure(True, 0, MAX_STEP_S),
        "python_median_step_us_including_road_projection": median(samples),
        "timing": "9 batches of 12000 steps after warm-up. Different workloads. Not a frame-time comparison.",
    }
    output = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
