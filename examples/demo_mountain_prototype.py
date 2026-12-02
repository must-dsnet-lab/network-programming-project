"""Launch the local mountain-road prototype or run its reference drive."""

import argparse
import sys
from math import atan2, cos, hypot, pi, sin

from rover.core.driving import DriveInput
from rover.core.mountain_road import MountainRoad, prototype_road
from rover.core.mountain_simulation import (
    LARGE_TURN_RADIUS_M,
    MAX_STEP_S,
    PLAYER_LATERAL_M,
    MountainSimulation,
    TruckState,
)
from rover.core.mountain_traffic import BayPassingPhase, MountainTrafficSimulation


def _steer_toward(truck: TruckState, x_m: float, y_m: float) -> float:
    dx, dy = x_m - truck.x_m, y_m - truck.y_m
    distance = hypot(dx, dy)
    aim = atan2(dy, dx) - truck.heading_rad
    curvature = 2 * sin(aim) / distance if distance > 1e-6 else 0.0
    return max(-1.0, min(1.0, curvature * LARGE_TURN_RADIUS_M))


def run_reference_drive(simulation: MountainSimulation) -> float:
    """Run a repeatable steering and speed policy, returning peak elevation in metres."""
    peak_z_m = simulation.truck.z_m
    for _ in range(round(120.0 / MAX_STEP_S)):
        truck = simulation.truck
        target = simulation.road.at(truck.s_m + 6.0)
        steering = _steer_toward(truck, *target.offset_xy(PLAYER_LATERAL_M))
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


def _follow_lane(road: MountainRoad, truck: TruckState, direction: int, speed_mps: float) -> DriveInput:
    target = road.at(truck.s_m + direction * 6.0)
    steer = _steer_toward(truck, *target.offset_xy(PLAYER_LATERAL_M * direction))
    throttle = float(truck.speed_mps < speed_mps)
    brake = max(0.0, min(1.0, (truck.speed_mps - speed_mps - 0.05) * 3.0))
    return DriveInput(throttle, brake, steer)


def _show_bay_check(simulation: MountainTrafficSimulation) -> int:
    """Replay the fixed-bay exercise with the same simulation as the windows."""
    road = simulation.road
    hold = DriveInput(0, 1, 0)
    phases = [simulation.passing_phase]

    def advance(a_controls: DriveInput = hold, b_controls: DriveInput = hold) -> None:
        simulation.step(a_controls, b_controls, MAX_STEP_S)
        phase = simulation.passing_phase
        if phase != phases[-1]:
            phases.append(phase)

    park_station_m = road.bay_end_m - 7.0
    entry_m = road.bay_start_m - 3.0
    parked_lateral_m = -2.80
    if simulation.transport_demo:
        for truck_id in ("A", "B"):
            simulation.toggle_parking_brake(truck_id)
        for _ in range(round(80.0 / MAX_STEP_S)):
            a = simulation.vehicle("A")
            if a.collision or a.truck.s_m >= road.bay_start_m - 7.0:
                break
            advance(_follow_lane(road, a.truck, 1, 2.2))

    for _ in range(round(12.0 / MAX_STEP_S)):
        advance()
    waiting = simulation.vehicle("B").truck
    waited = waiting.speed_mps == 0 and waiting.s_m >= road.bay_end_m

    for _ in range(round(30.0 / MAX_STEP_S)):
        a = simulation.vehicle("A")
        if a.collision or a.truck.s_m >= park_station_m:
            break
        target = road.at(a.truck.s_m + 5.0)
        fraction = max(0.0, min(1.0, (target.s_m - entry_m) / (park_station_m - 1.0 - entry_m)))
        blend = 0.5 * (1.0 - cos(pi * fraction))
        lateral_m = PLAYER_LATERAL_M + (parked_lateral_m - PLAYER_LATERAL_M) * blend
        steering = _steer_toward(a.truck, *target.offset_xy(lateral_m))
        throttle = float(a.truck.speed_mps < 1.35)
        brake = max(0.0, min(1.0, (a.truck.speed_mps - 1.40) * 3.0))
        advance(DriveInput(throttle, brake, steering))

    for _ in range(round(60.0 / MAX_STEP_S)):
        a, b = simulation.vehicle("A"), simulation.vehicle("B")
        if a.collision or b.collision:
            break
        phase = simulation.passing_phase
        if phase is BayPassingPhase.READY_TO_MERGE:
            break
        b_controls = hold
        if simulation.ai_truck is None and phase in (BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING):
            target = road.at(b.truck.s_m - 4.0)
            steer = _steer_toward(b.truck, *target.offset_xy(-PLAYER_LATERAL_M))
            throttle = float(b.truck.speed_mps < 1.15)
            brake = max(0.0, min(1.0, (b.truck.speed_mps - 1.20) * 3.0))
            b_controls = DriveInput(throttle, brake, steer)
        advance(b_controls=b_controls)

    parked_a, passing_b = simulation.vehicle("A").truck, simulation.vehicle("B").truck
    if simulation.passing_phase is BayPassingPhase.READY_TO_MERGE:
        for _ in range(round(20.0 / MAX_STEP_S)):
            a = simulation.vehicle("A").truck
            target = road.at(a.s_m + 4.0)
            fraction = max(0.0, min(1.0, (target.s_m - parked_a.s_m) / 11.0))
            blend = 0.5 * (1.0 - cos(pi * fraction))
            lateral_m = parked_a.lateral_m + (PLAYER_LATERAL_M - parked_a.lateral_m) * blend
            steering = _steer_toward(a, *target.offset_xy(lateral_m))
            throttle = float(a.speed_mps < 1.20)
            brake = max(0.0, min(1.0, (a.speed_mps - 1.25) * 3.0))
            advance(DriveInput(throttle, brake, steering))
            if simulation.passing_phase in (BayPassingPhase.COMPLETE, BayPassingPhase.ABORTED):
                break

    clearance = simulation.closest_clearance_m
    passed = (
        waited and parked_a.speed_mps == 0 and parked_a.s_m >= park_station_m
        and phases == [
            BayPassingPhase.WAITING,
            BayPassingPhase.READY_TO_PASS,
            BayPassingPhase.PASSING,
            BayPassingPhase.READY_TO_MERGE,
            BayPassingPhase.COMPLETE,
        ]
        and clearance is not None and clearance > 0
    )
    print(f"Bay practice: {'passed' if passed else 'failed'}")
    print(f"Truck B waited near s={waiting.s_m:.2f} m at {waiting.speed_mps:.2f} m/s")
    print(f"Truck A parked at s={parked_a.s_m:.2f} m, lateral={parked_a.lateral_m:.2f} m")
    print(f"Truck B after passing: s={passing_b.s_m:.2f} m")
    print("Passing phases: " + " -> ".join(str(phase) for phase in phases))
    if simulation.passing_phase is BayPassingPhase.COMPLETE:
        print(f'Truck A merged at s={simulation.vehicle("A").truck.s_m:.2f} m')
    if clearance is not None:
        print(f"Minimum vehicle clearance: {clearance:.3f} m")
    a, b = simulation.vehicle("A"), simulation.vehicle("B")
    if a.collision or b.collision:
        print(f"Collision: A={a.collision}, B={b.collision}")
    return 0 if passed else 1


def _show_transport_check(simulation: MountainTrafficSimulation) -> int:
    if _show_bay_check(simulation):
        print("Transport practice: failed at the passing bay")
        return 1

    hold = DriveInput(0, 1, 0)
    for _ in range(round(100.0 / MAX_STEP_S)):
        a, b = simulation.vehicle("A"), simulation.vehicle("B")
        if a.collision or b.collision:
            break
        a_at_station = simulation.in_destination("A")
        b_at_station = simulation.in_destination("B")
        if a_at_station and b_at_station and a.truck.speed_mps == b.truck.speed_mps == 0.0:
            break
        a_controls = hold if a_at_station else _follow_lane(simulation.road, a.truck, 1, 2.2)
        b_controls = hold if b_at_station else _follow_lane(simulation.road, b.truck, -1, 2.2)
        simulation.step(a_controls, b_controls, MAX_STEP_S)

    for truck_id in ("A", "B"):
        parked = simulation.toggle_parking_brake(truck_id)
        cargo = simulation.service_cargo(truck_id)
        station_m = simulation.vehicle(truck_id).truck.s_m
        print(f"Truck {truck_id} {cargo} at s={station_m:.2f} m (parking: {parked})")

    complete = simulation.transport_complete
    print(f"Transport practice: {'passed' if complete else 'failed'}")
    return 0 if complete else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Local short mountain-road driving prototype.")
    parser.add_argument("--check", action="store_true", help="run a deterministic drive without opening Qt")
    parser.add_argument("--solo", action="store_true", help="remove the scripted oncoming small truck")
    parser.add_argument("--empty", action="store_true", help="drive the large truck without aggregate")
    parser.add_argument("--narrow", action="store_true", help="restore the original narrow bend")
    parser.add_argument(
        "--dual", action="store_true", help="drive two large trucks with AI truck B by default in the window",
    )
    parser.add_argument("--ai", choices=("A", "B"), help="assign one truck to AI in dual mode")
    parser.add_argument(
        "--bay-practice", action="store_true",
        help="start near the passing bay with a human driving A and AI driving B",
    )
    parser.add_argument(
        "--two-windows", action="store_true",
        help="open one driving window per truck in the same local passing-bay practice",
    )
    parser.add_argument(
        "--transport-demo", action="store_true",
        help="run the local two-truck trip between the warehouse and the worksite",
    )
    args = parser.parse_args()
    if args.transport_demo and (args.bay_practice or args.two_windows):
        parser.error("--transport-demo already opens two windows and starts at the stations")
    two_windows = args.two_windows or args.transport_demo
    bay_practice = args.bay_practice or args.two_windows
    dual = args.dual or bay_practice or args.transport_demo
    if two_windows and args.ai is not None:
        parser.error("two-window modes require both trucks to be in manual mode")
    if args.bay_practice and args.ai == "A":
        parser.error("--bay-practice assigns B to AI")
    if args.ai and not dual:
        parser.error("--ai requires --dual")
    if dual and (args.solo or args.empty):
        parser.error("--solo and --empty apply only to the single-truck mode")

    road = prototype_road(narrow=args.narrow)
    if dual:
        ai_truck = args.ai
        if not two_windows and (bay_practice or (ai_truck is None and not args.check)):
            ai_truck = "B"
        simulation = MountainTrafficSimulation(
            road, ai_truck=ai_truck, bay_practice=bay_practice, transport_demo=args.transport_demo,
        )
        if args.check:
            if args.transport_demo:
                return _show_transport_check(simulation)
            return _show_bay_check(simulation) if bay_practice else _show_dual_check(simulation)
    else:
        simulation = MountainSimulation(road, small_truck=not args.solo, loaded=not args.empty)
        if args.check:
            return _show_check(simulation)

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    if two_windows:
        from rover.desktop.mountain_view import show_two_truck_windows

        window = show_two_truck_windows(simulation)
    else:
        from rover.desktop.mountain_view import MountainWindow

        window = MountainWindow(simulation)
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
