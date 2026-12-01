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


def main() -> int:
    parser = argparse.ArgumentParser(description="Local short mountain-road driving prototype.")
    parser.add_argument("--check", action="store_true", help="run a deterministic drive without opening Qt")
    parser.add_argument("--solo", action="store_true", help="remove the scripted oncoming small truck")
    parser.add_argument("--empty", action="store_true", help="drive the large truck without aggregate")
    parser.add_argument("--narrow", action="store_true", help="restore the original narrow bend")
    args = parser.parse_args()
    simulation = MountainSimulation(
        prototype_road(narrow=args.narrow), small_truck=not args.solo, loaded=not args.empty,
    )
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
