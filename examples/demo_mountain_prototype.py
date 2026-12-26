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
    MountainDriveInput,
    MountainSimulation,
    TruckState,
)
from rover.core.mountain_traffic import BayPassingPhase, MountainTrafficSimulation, TransportAction, TruckId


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
    uphill_id, downhill_id = ("B", "A") if simulation.returning else ("A", "B")
    phases = [simulation.passing_phase]

    def advance(uphill_controls: DriveInput = hold, downhill_controls: DriveInput = hold) -> None:
        controls = (downhill_controls, uphill_controls) if simulation.returning else (uphill_controls, downhill_controls)
        simulation.step(*controls, MAX_STEP_S)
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
            uphill = simulation.vehicle(uphill_id)
            if uphill.collision or uphill.truck.s_m >= road.bay_start_m - 7.0:
                break
            advance(_follow_lane(road, uphill.truck, 1, 2.2))

    for _ in range(round(12.0 / MAX_STEP_S)):
        advance()
    waiting = simulation.vehicle(downhill_id).truck
    waited = waiting.speed_mps == 0 and waiting.s_m >= road.bay_end_m

    for _ in range(round(30.0 / MAX_STEP_S)):
        uphill = simulation.vehicle(uphill_id)
        if uphill.collision or uphill.truck.s_m >= park_station_m:
            break
        target = road.at(uphill.truck.s_m + 5.0)
        fraction = max(0.0, min(1.0, (target.s_m - entry_m) / (park_station_m - 1.0 - entry_m)))
        blend = 0.5 * (1.0 - cos(pi * fraction))
        lateral_m = PLAYER_LATERAL_M + (parked_lateral_m - PLAYER_LATERAL_M) * blend
        steering = _steer_toward(uphill.truck, *target.offset_xy(lateral_m))
        throttle = float(uphill.truck.speed_mps < 1.35)
        brake = max(0.0, min(1.0, (uphill.truck.speed_mps - 1.40) * 3.0))
        advance(DriveInput(throttle, brake, steering))

    for _ in range(round(60.0 / MAX_STEP_S)):
        uphill, downhill = simulation.vehicle(uphill_id), simulation.vehicle(downhill_id)
        if uphill.collision or downhill.collision:
            break
        phase = simulation.passing_phase
        if phase is BayPassingPhase.READY_TO_MERGE:
            break
        downhill_controls = hold
        if simulation.ai_truck is None and phase in (BayPassingPhase.READY_TO_PASS, BayPassingPhase.PASSING):
            if road.apron_extension_m and downhill.truck.s_m > road.bay_end_m + 15.0:
                downhill_controls = _follow_lane(road, downhill.truck, -1, 2.35)
            else:
                target = road.at(downhill.truck.s_m - 4.0)
                steer = _steer_toward(downhill.truck, *target.offset_xy(-PLAYER_LATERAL_M))
                throttle = float(downhill.truck.speed_mps < 1.15)
                brake = max(0.0, min(1.0, (downhill.truck.speed_mps - 1.20) * 3.0))
                downhill_controls = DriveInput(throttle, brake, steer)
        advance(downhill_controls=downhill_controls)

    parked = simulation.vehicle(uphill_id).truck
    passed_truck = simulation.vehicle(downhill_id).truck
    if simulation.passing_phase is BayPassingPhase.READY_TO_MERGE:
        for _ in range(round(20.0 / MAX_STEP_S)):
            uphill_truck = simulation.vehicle(uphill_id).truck
            target = road.at(uphill_truck.s_m + 4.0)
            fraction = max(0.0, min(1.0, (target.s_m - parked.s_m) / 11.0))
            blend = 0.5 * (1.0 - cos(pi * fraction))
            lateral_m = parked.lateral_m + (PLAYER_LATERAL_M - parked.lateral_m) * blend
            steering = _steer_toward(uphill_truck, *target.offset_xy(lateral_m))
            throttle = float(uphill_truck.speed_mps < 1.20)
            brake = max(0.0, min(1.0, (uphill_truck.speed_mps - 1.25) * 3.0))
            advance(DriveInput(throttle, brake, steering))
            if simulation.passing_phase in (BayPassingPhase.COMPLETE, BayPassingPhase.ABORTED):
                break

    clearance = simulation.closest_clearance_m
    passed = (
        waited and parked.speed_mps == 0 and parked.s_m >= park_station_m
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
    print(f"Truck {downhill_id} waited near s={waiting.s_m:.2f} m at {waiting.speed_mps:.2f} m/s")
    print(f"Truck {uphill_id} parked at s={parked.s_m:.2f} m, lateral={parked.lateral_m:.2f} m")
    print(f"Truck {downhill_id} after passing: s={passed_truck.s_m:.2f} m")
    print("Passing phases: " + " -> ".join(str(phase) for phase in phases))
    if simulation.passing_phase is BayPassingPhase.COMPLETE:
        print(f"Truck {uphill_id} merged at s={simulation.vehicle(uphill_id).truck.s_m:.2f} m")
    if clearance is not None:
        print(f"Minimum vehicle clearance: {clearance:.3f} m")
    a, b = simulation.vehicle("A"), simulation.vehicle("B")
    if a.collision or b.collision:
        print(f"Collision: A={a.collision}, B={b.collision}")
    return 0 if passed else 1


def _drive_to_stations(simulation: MountainTrafficSimulation) -> None:
    hold = DriveInput(0, 1, 0)
    a_direction = -1 if simulation.returning else 1
    for _ in range(round(100.0 / MAX_STEP_S)):
        a, b = simulation.vehicle("A"), simulation.vehicle("B")
        if a.collision or b.collision:
            break
        a_at_station = simulation.in_destination("A")
        b_at_station = simulation.in_destination("B")
        if a_at_station and b_at_station and a.truck.speed_mps == b.truck.speed_mps == 0.0:
            break
        a_controls = hold if a_at_station else _follow_lane(simulation.road, a.truck, a_direction, 2.2)
        b_controls = hold if b_at_station else _follow_lane(simulation.road, b.truck, -a_direction, 2.2)
        simulation.step(a_controls, b_controls, MAX_STEP_S)


def _show_transport_check(simulation: MountainTrafficSimulation) -> int:
    if _show_bay_check(simulation):
        print("Transport practice: failed at the passing bay")
        return 1

    _drive_to_stations(simulation)
    for truck_id in ("A", "B"):
        parked = simulation.toggle_parking_brake(truck_id)
        cargo = simulation.service_cargo(truck_id)
        station_m = simulation.vehicle(truck_id).truck.s_m
        print(f"Truck {truck_id} {cargo} at s={station_m:.2f} m (parking: {parked})")

    complete = simulation.transport_complete
    print(f"Transport practice: {'passed' if complete else 'failed'}")
    if not complete:
        return 1
    return _show_return_check(simulation) if simulation.round_trip else 0


def _apron_turn_path(simulation: MountainTrafficSimulation, truck_id: TruckId) -> list[tuple[float, float]]:
    """A shallow lane change, a semicircle, and a straightened exit at either apron."""
    truck = simulation.vehicle(truck_id).truck
    lower, upper = simulation.destination_zone(truck_id)
    direction, entrance = (1, lower) if truck_id == "A" else (-1, upper)
    starting_depth = direction * (truck.s_m - entrance)
    starting_lateral = direction * truck.lateral_m
    radius_m = LARGE_TURN_RADIUS_M + 1.0
    tangent_depth = 34.0
    path = []

    def add_point(depth_m: float, lateral_m: float) -> None:
        point = simulation.road.at(entrance + direction * depth_m)
        path.append(point.offset_xy(direction * lateral_m))

    for index in range(1, 61):
        fraction = index / 60
        blend = (1.0 - cos(pi * fraction)) / 2
        add_point(starting_depth + (tangent_depth - starting_depth) * fraction,
                  starting_lateral + (-radius_m - starting_lateral) * blend)
    for index in range(1, 81):
        angle = pi * index / 80
        add_point(tangent_depth + radius_m * sin(angle), -radius_m * cos(angle))
    for index in range(1, 51):
        fraction = index / 50
        blend = (1.0 - cos(pi * fraction)) / 2
        add_point(tangent_depth + (10.0 - tangent_depth) * fraction,
                  radius_m + (-PLAYER_LATERAL_M - radius_m) * blend)
    for index in range(1, 8):
        add_point(10.0 - index * 0.5, -PLAYER_LATERAL_M)
    return path


def _drive_apron_turn(simulation: MountainTrafficSimulation, truck_id: TruckId) -> bool:
    """Drive the same physics as the windows, then commission the return by parking."""
    path = _apron_turn_path(simulation, truck_id)
    hold = DriveInput(0, 1, 0)
    if simulation.toggle_parking_brake(truck_id) is not TransportAction.RELEASED:
        return False
    index = 0
    for _ in range(round(90.0 / MAX_STEP_S)):
        vehicle = simulation.vehicle(truck_id)
        truck = vehicle.truck
        if vehicle.collision:
            print(f"Truck {truck_id} touched {vehicle.collision} during its apron turn")
            return False

        while index < len(path) - 1 and hypot(path[index][0] - truck.x_m, path[index][1] - truck.y_m) < 3.2:
            index += 1
        target_x, target_y = path[index]
        distance = hypot(target_x - truck.x_m, target_y - truck.y_m)
        if index == len(path) - 1 and distance < 0.6:
            controls = hold
            if truck.speed_mps == 0.0:
                parked = simulation.toggle_parking_brake(truck_id)
                vehicle = simulation.vehicle(truck_id)
                return parked is TransportAction.PARKED and vehicle.turned_for_return and vehicle.truck == truck
        else:
            limit = 1.2 if index == len(path) - 1 else 2.6
            steering = _steer_toward(truck, target_x, target_y)
            throttle = float(truck.speed_mps < limit)
            brake = max(0.0, min(1.0, (truck.speed_mps - limit - 0.05) * 3.0))
            controls = DriveInput(throttle, brake, steering)
        if truck_id == "A":
            simulation.step(controls, hold, MAX_STEP_S)
        else:
            simulation.step(hold, controls, MAX_STEP_S)
    return False


def _show_return_check(simulation: MountainTrafficSimulation) -> int:
    handoff = simulation.handoff("A")
    if simulation.driver("A") != "C":
        print(f"Round trip: handoff failed ({handoff})")
        return 1
    print("Handoff: A -> C (truck A parked)")
    for truck_id, apron in (("A", "upper"), ("B", "lower")):
        if not _drive_apron_turn(simulation, truck_id):
            print(f"Round trip: truck {truck_id} failed the driving check on the {apron} apron")
            return 1
        print(f"Truck {truck_id} drove a U-turn on the {apron} apron and parked facing its return lane")

    if not simulation.returning or _show_bay_check(simulation):
        print("Round trip: failed at the second passing bay encounter")
        return 1
    _drive_to_stations(simulation)
    for truck_id in ("A", "B"):
        simulation.toggle_parking_brake(truck_id)

    a, b = simulation.vehicle("A"), simulation.vehicle("B")
    if simulation.round_trip_complete:
        print(f"Driver C returned to warehouse at s={a.truck.s_m:.2f} m and parked empty")
    worksite_reached = simulation.in_destination("B") and b.parking_brake and b.loaded and not b.collision
    if worksite_reached:
        print(f"Truck B reached worksite loaded at s={b.truck.s_m:.2f} m and parked")
    complete = simulation.round_trip_complete and worksite_reached
    print(f"Round trip: {'passed' if complete else 'failed'}")
    return 0 if complete else 1


def _show_delivery_check(simulation: MountainTrafficSimulation) -> int:
    """Replay the two default driving policies through one delivery encounter."""
    road = simulation.road
    start_m = simulation.vehicle("A").truck.s_m
    b_start_m = simulation.vehicle("B").truck.s_m
    print(f"Tianmen delivery: A starts at {start_m:.1f} m; B starts at {b_start_m:.1f} m", flush=True)
    print(f"Passing bay: {road.bay_start_m:.1f}–{road.bay_end_m:.1f} m", flush=True)
    hold = MountainDriveInput(0.0, 1.0, 0.0)
    phase = simulation.passing_phase
    print(f"Passing: {phase}", flush=True)
    time_limit_s = 180.0 + (b_start_m - start_m) / 1.6
    for _ in range(round(time_limit_s / MAX_STEP_S)):
        left = hold if simulation.ai_truck == "A" else simulation.delivery_controls("A")
        right = hold if simulation.ai_truck == "B" else simulation.delivery_controls("B")
        simulation.step(left, right, MAX_STEP_S)
        if simulation.passing_phase != phase:
            phase = simulation.passing_phase
            print(f"Passing: {phase} at {simulation.elapsed_s:.1f} s", flush=True)
        if simulation.delivery_result is not None:
            break

    for truck_id in ("A", "B"):
        vehicle = simulation.vehicle(truck_id)
        print(f"Truck {truck_id}: station {vehicle.truck.s_m:.1f} m, "
              f"parked={vehicle.parking_brake}, cargo_serviced={vehicle.cargo_serviced}, "
              f"health={vehicle.health:.1f}, collision={vehicle.collision}", flush=True)
    result = simulation.delivery_result
    complete = result is not None and result.succeeded
    print(f"Delivery: {'passed' if complete else 'failed'}; elapsed: {simulation.elapsed_s:.1f} s", flush=True)
    if result is not None:
        print(f"Parked bay wait: {result.bay_wait_s:.1f} s", flush=True)
        for vehicle in result.vehicles:
            print(f"Truck {vehicle.truck_id}: damaging collisions={vehicle.collision_count}", flush=True)
    return 0 if complete else 1


def _run_delivery(args: argparse.Namespace) -> int:
    if args.check:
        from rover.core.tianmen_delivery import build_delivery

        ai_truck = {"ab": None, "a": "B", "b": "A"}[args.role or "a"]
        _, simulation = build_delivery(args.route or "short", args.difficulty or "normal", ai_truck)
        return _show_delivery_check(simulation)

    from rover.desktop.mountain_delivery_session import run_delivery_app

    options = {"edition": args.edition} if args.edition else {}
    return run_delivery_app(render_backend=args.renderer or "auto", **options)


def main() -> int:
    parser = argparse.ArgumentParser(description="Local mountain-road driving prototype.")
    parser.add_argument("--check", action="store_true", help="run a deterministic drive without opening Qt")
    parser.add_argument("--tianmen", action="store_true", help="open the full Tianmen upper-road terrain and stream")
    tianmen_vehicle = parser.add_mutually_exclusive_group()
    tianmen_vehicle.add_argument("--coach", action="store_true", help="use the Tianmen scenic coach and direct steering")
    tianmen_vehicle.add_argument(
        "--scaled-truck", action="store_true", help="fit the Tianmen coach route to the large truck",
    )
    parser.add_argument("--tianmen-from", type=float, metavar="METRES", help="choose the starting station on the Tianmen road")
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
    parser.add_argument(
        "--round-trip", action="store_true", help="add a station handoff and return leg to --transport-demo",
    )
    parser.add_argument("--delivery", action="store_true", help="choose a Tianmen two-truck delivery mission")
    parser.add_argument("--edition", choices=("ue5", "pyside6"), help="select the desktop transport menu")
    parser.add_argument("--route", choices=("short", "medium", "long"), help="delivery route for --check")
    parser.add_argument("--role", choices=("ab", "a", "b"), help="delivery seats for --check (default: a)")
    parser.add_argument("--difficulty", choices=("easy", "normal", "hard"), help="delivery difficulty for --check")
    parser.add_argument("--renderer", choices=("auto", "gpu", "software"), help="choose the graphical delivery renderer")
    args = parser.parse_args()
    if any((args.route, args.role, args.difficulty)) and not (args.delivery and args.check):
        parser.error("--route, --role and --difficulty apply to --delivery --check")
    if args.edition and (not args.delivery or args.check):
        parser.error("--edition applies to graphical --delivery")
    if args.renderer is not None and (not args.delivery or args.check):
        parser.error("--renderer applies to graphical --delivery")
    if args.delivery:
        if any((args.tianmen, args.coach, args.scaled_truck, args.tianmen_from is not None, args.solo, args.empty,
                args.narrow, args.dual, args.ai, args.bay_practice, args.two_windows, args.transport_demo, args.round_trip)):
            parser.error("--delivery starts its own route and role selection")
        return _run_delivery(args)
    if args.round_trip and not args.transport_demo:
        parser.error("--round-trip requires --transport-demo")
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
    if args.tianmen and (dual or args.narrow):
        parser.error("--tianmen is a single-truck scene with its own road width")
    if args.coach and not args.tianmen:
        parser.error("--coach requires --tianmen")
    if args.scaled_truck and not args.tianmen:
        parser.error("--scaled-truck requires --tianmen")
    if args.tianmen_from is not None and not args.tianmen:
        parser.error("--tianmen-from requires --tianmen")

    tianmen = None
    if args.tianmen:
        from rover.core.tianmen_scene import TIANMEN_TRUCK_ALIGNMENT_SCALE, tianmen_scene

        tianmen = tianmen_scene(coach=args.coach, scaled_truck=args.scaled_truck)
        road = tianmen.road
        try:
            simulation = tianmen.driving_simulation(loaded=not args.empty, start_station_m=args.tianmen_from)
        except ValueError as error:
            parser.error(str(error))
        if args.check:
            simulation.step(MountainDriveInput(1.0, 0.0, 0.0, forward_speed_limit_mps=6.0 / 3.6), 0.5)
            moving = simulation.truck.speed_mps > 0.0 and simulation.collision is None
            elevations = road.at(road.length_m).z_m - road.at(0.0).z_m
            print(f"Road: {road.length_m:.1f} m; net climb: {elevations:.1f} m")
            print(f"Water crossings: {len(tianmen.stream_crossings_m)}")
            if args.coach or args.scaled_truck:
                vehicle = simulation.truck.dimensions
                label = "Coach" if args.coach else "Scaled truck"
                print(f"{label}: {vehicle.length_m:.3f} x {vehicle.width_m:.2f} m; roadway: {road.at(0).width_m:.2f} m")
            alignment_scale = TIANMEN_TRUCK_ALIGNMENT_SCALE if args.scaled_truck else 1.0
            passed = 4200 < road.length_m / alignment_scale < 4500 and len(tianmen.stream_crossings_m) == 3 and moving
            print(f"Tianmen scene: {'passed' if passed else 'failed'} (geometry and initial motion)")
            return 0 if passed else 1
    else:
        road = prototype_road(narrow=args.narrow, turnaround_aprons=args.round_trip)

    if dual:
        ai_truck = args.ai
        if not two_windows and (bay_practice or (ai_truck is None and not args.check)):
            ai_truck = "B"
        simulation = MountainTrafficSimulation(
            road, ai_truck=ai_truck, bay_practice=bay_practice, transport_demo=args.transport_demo,
            round_trip=args.round_trip,
        )
        if args.check:
            if args.transport_demo:
                return _show_transport_check(simulation)
            return _show_bay_check(simulation) if bay_practice else _show_dual_check(simulation)
    elif tianmen is None:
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

        window = MountainWindow(simulation, tianmen=tianmen) if tianmen is not None else MountainWindow(simulation)
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
