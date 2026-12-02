"""Launch the local mountain-road prototype or run its reference drive."""

import argparse
import sys
from math import atan2, hypot, sin

from rover.core.driving import DriveInput
from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import (
    LARGE_TURN_RADIUS_M,
    MAX_STEP_S,
    PLAYER_LATERAL_M,
    MountainSimulation,
)
from rover.core.mountain_traffic import MountainTrafficSimulation


def run_reference_drive(simulation: MountainSimulation) -> float:
    """Run a repeatable steering and speed policy, returning peak elevation in metres."""
    peak_z_m = simulation.truck.z_m
    for _ in range(round(120.0 / MAX_STEP_S)):
        truck = simulation.truck
        target = simulation.road.at(truck.s_m + 6.0)
        x_m, y_m = target.offset_xy(PLAYER_LATERAL_M)
        dx, dy = x_m - truck.x_m, y_m - truck.y_m
        distance = hypot(dx, dy)
        aim = atan2(dy, dx) - truck.heading_rad
        curvature = 2 * sin(aim) / distance if distance > 1e-6 else 0.0
        steering = max(-1.0, min(1.0, curvature * LARGE_TURN_RADIUS_M))
        throttle = 1.0 if truck.speed_mps < 2.7 else 0.0
        brake = max(0.0, min(1.0, (truck.speed_mps - 2.75) * 3))
        simulation.step(DriveInput(throttle, brake, steering), MAX_STEP_S)
        peak_z_m = max(peak_z_m, simulation.truck.z_m)
        if simulation.finished or simulation.collision is not None:
            break
    return peak_z_m


def _show_check(simulation: MountainSimulation) -> int:
    road = simulation.road
    print(f"Road: {road.length_m:.1f} m; passing bay: {road.bay_start_m:.1f}–{road.bay_end_m:.1f} m")
    peak_z_m = run_reference_drive(simulation)
    motion_result = simulation.collision or ("completed" if simulation.finished else "timed out")
    print(
        f"Drive: {motion_result}; elapsed: {simulation.elapsed_s:.2f} s; "
        f"peak z: {peak_z_m:.3f} m; finish z: {simulation.truck.z_m:.3f} m"
    )
    if simulation.closest_clearance_m is not None:
        print(
            f"Minimum vehicle clearance: {simulation.closest_clearance_m:.3f} m "
            f"at s={simulation.closest_clearance_station_m:.1f} m"
        )
    return 0 if simulation.finished and simulation.collision is None else 1


def _show_dual_check(simulation: MountainTrafficSimulation) -> int:
    """Verify both trucks move independently while sharing the same road and clock."""
    accelerate = DriveInput(1.0, 0.0, 0.0)
    brake = DriveInput(0.0, 1.0, 0.0)
    initial_a = simulation.vehicle("A").truck.s_m
    initial_b = simulation.vehicle("B").truck.s_m
    for _ in range(round(2.0 / MAX_STEP_S)):
        simulation.step(accelerate, accelerate, MAX_STEP_S)
    moving_a = simulation.vehicle("A").truck
    moving_b = simulation.vehicle("B").truck

    # Leave the selected AI in control of its truck in the single-player checks.
    stopped_id, moving_id = ("B", "A") if simulation.ai_truck == "A" else ("A", "B")
    controls = (brake, accelerate) if stopped_id == "A" else (accelerate, brake)
    station_before_braking = simulation.vehicle(moving_id).truck.s_m
    for _ in range(round(2.0 / MAX_STEP_S)):
        simulation.step(*controls, MAX_STEP_S)
    stopped = simulation.vehicle(stopped_id)
    moving = simulation.vehicle(moving_id)
    passed = (
        moving_a.s_m > initial_a
        and moving_b.s_m < initial_b
        and stopped.truck.speed_mps == 0.0
        and moving.truck.speed_mps > 0.0
        and abs(moving.truck.s_m - station_before_braking) > 0.5
        and stopped.collision is None
        and moving.collision is None
    )
    print(f"Dual drive: {'passed' if passed else 'failed'}; elapsed: {simulation.elapsed_s:.2f} s")
    print(f"Truck A: station {initial_a:.2f} -> {moving_a.s_m:.2f} m after 2 s")
    print(f"Truck B: station {initial_b:.2f} -> {moving_b.s_m:.2f} m after 2 s")
    print(
        f"Truck {stopped_id}: {stopped.truck.speed_mps:.2f} m/s; "
        f"truck {moving_id}: still moving at {moving.truck.speed_mps:.2f} m/s"
    )
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Local short mountain-road driving prototype.")
    parser.add_argument("--check", action="store_true", help="run a deterministic drive without opening Qt")
    parser.add_argument("--solo", action="store_true", help="remove the scripted oncoming small truck")
    parser.add_argument("--empty", action="store_true", help="drive the large truck without aggregate")
    parser.add_argument("--narrow", action="store_true", help="restore the original narrow bend")
    parser.add_argument("--dual", action="store_true", help="drive two large trucks on the same road")
    parser.add_argument("--ai", choices=("A", "B"), help="assign one truck to AI in dual mode")
    args = parser.parse_args()
    if args.ai and not args.dual:
        parser.error("--ai requires --dual")
    if args.dual and (args.solo or args.empty):
        parser.error("--solo and --empty apply only to the single-truck mode")

    road = prototype_road(narrow=args.narrow)
    if args.dual:
        simulation = MountainTrafficSimulation(road, ai_truck=args.ai)
        if args.check:
            return _show_dual_check(simulation)
    else:
        simulation = MountainSimulation(road, small_truck=not args.solo, loaded=not args.empty)
        if args.check:
            return _show_check(simulation)

    from PySide6.QtWidgets import QApplication

    from rover.desktop.mountain_view import MountainWindow

    app = QApplication(sys.argv[:1])
    window = MountainWindow(simulation)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
