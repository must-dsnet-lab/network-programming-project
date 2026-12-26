"""Trace the open edge through the delivery simulation and optionally a real Win64 child.

Use a fresh evidence directory. Test-only starting poses and inputs, no account or history writes.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from math import atan, hypot, radians
from pathlib import Path
import re
from threading import Event
from time import monotonic
from unittest.mock import patch

from rover.core.mountain_impacts import _road_boundary
from rover.core.mountain_simulation import PLAYER_LATERAL_M, _at_road_point, _road_grade
from rover.core.tianmen_ue_session import TianmenUESession
from rover.desktop.tianmen_ue_process import DeliveryHost, run_ue_delivery


def _place(session: TianmenUESession, speed: int) -> None:
    sim, role = session.simulation, session.player
    # A uses the ValleyEdgeTest approach. B enters from the opposite end of this same opening.
    station, lateral, yaw = (5406, PLAYER_LATERAL_M, -20) if role == "A" else (5415, 0.0, 25)
    v = sim.vehicle(role)
    truck = _at_road_point(sim.road.at(station), lateral, v.truck.dimensions, reverse=role == "B")
    angle = truck.heading_rad + radians(yaw)
    truck = replace(truck, heading_rad=angle, speed_mps=speed / 3.6,
                    pitch_rad=atan(_road_grade(sim.road, station, angle)))
    if _road_boundary(sim.road, truck).gap_m <= 0:
        raise ValueError("Approach touches an obstacle before the first input")
    sim._vehicles[role] = replace(v, truck=truck, parking_brake=False)


def _pose(snapshot: dict, role: str) -> dict:
    pose = snapshot[role.lower()]
    return {k: pose[k] for k in ("s_m", "x_cm", "y_cm", "z_cm", "pitch_deg", "roll_deg", "yaw_deg", "speed_mps")}


def measure(role: str, speed: int, hz: int) -> dict:
    session = TianmenUESession(role)
    _place(session, speed)
    sim = session.simulation
    controls = dict(throttle=1.0, steer=0.0, brake=False, limit=speed)
    air = []
    contact = None
    for tick in range(1, 15 * hz + 1):
        session.advance(1 / hz, **controls)
        vehicle = sim.vehicle(role)
        if vehicle.fall:
            air.append(_pose(session.snapshot(), role))
            if vehicle.fall.grounded_s and contact is None:
                contact = len(air) - 1
            if vehicle.fall.landed != bool(session.result):
                raise ValueError("Terminal pose and settlement did not coincide")
        if session.result:
            break
    result, final = session.result, session.snapshot()
    if len(air) < 2 or not final["done"] or final["reason"] != "fall" or final["falling_truck"] != role:
        raise ValueError(f"Expected {role} to fall at {speed} km/h, {hz} Hz")
    first, last = air[0], air[-1]
    if contact is None or not any(abs(frame["roll_deg"]) > 1 for frame in air):
        raise ValueError("Missing terrain contact or roll")
    if any(b["z_cm"] > a["z_cm"] for a, b in zip(air[:contact], air[1:contact])):
        raise ValueError("Unexpected upward step during free fall")
    for _ in range(hz):
        session.advance(1 / hz, **controls)
    if session.result is not result or session.snapshot() != final:
        raise ValueError("Repeated input changed terminal state")
    truck = vehicle.truck
    ground = sim.road.terrain_height_at(truck.x_m, truck.y_m)
    if ground is None or abs(truck.z_m - ground) > 1e-5:
        raise ValueError("Settlement above or below terrain")
    touch = air[contact]
    return dict(role=role, kmh=speed, hz=hz, first=first, last=last, touch=touch,
                departure_s=(tick + 1 - len(air)) / hz, airborne_s=contact / hz,
                touch_drop_m=(first["z_cm"] - touch["z_cm"]) / 100,
                slide_xy_m=hypot(touch["x_cm"] - last["x_cm"], touch["y_cm"] - last["y_cm"]) / 100,
                max_roll_deg=max(abs(frame["roll_deg"]) for frame in air),
                grounded_s=vehicle.fall.grounded_s,
                drop_m=(first["z_cm"] - last["z_cm"]) / 100,
                travel_xy_m=hypot(first["x_cm"] - last["x_cm"], first["y_cm"] - last["y_cm"]) / 100,
                above_terrain_m=truck.z_m - ground,
                yaw_change_deg=last["yaw_deg"] - first["yaw_deg"],
                landed=vehicle.fall.landed, reason=result.failure_reason)


def packaged(game: Path, output: Path, expected: dict) -> dict:
    """Replace only the input source. Record whitelisted pose fields before UDP send."""
    role, speed = expected["role"], expected["kmh"]
    handle = DeliveryHost.handle
    poses = []

    class Approach(TianmenUESession):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            _place(self, speed)
            self.warmup = 60
            self.deadline = monotonic() + 90

        def advance(self, dt_s, **unused):
            if monotonic() > self.deadline or self.simulation.elapsed_s > 15:
                raise TimeoutError("Missed the opening")
            # Let the first shaders finish. A slow first frame can trigger the
            # production watchdog and park the test truck before it starts.
            if self.warmup:
                self.warmup -= 1
                if not self.warmup:
                    _place(self, speed)
                return
            super().advance(dt_s, throttle=1.0, steer=0.0, brake=False, limit=speed)

    def capture(host, *args):
        payload = handle(host, *args)
        if payload and host.session.simulation.vehicle(role).fall:
            state = json.loads(payload)
            poses.append(dict(t=state["elapsed_s"], done=state["done"], **_pose(state, role)))
        return payload

    logs = set(output.glob("delivery-*.log"))
    with patch("rover.core.tianmen_ue_session.TianmenUESession", Approach), patch.object(DeliveryHost, "handle", capture):
        result = run_ue_delivery(Event(), game=game, check="realtime", player=role, log_dir=output)
    if not result or result.failure_reason != "fall" or result.falling_truck != role:
        raise ValueError("UE did not acknowledge the expected fall")
    path = output / f"ue-{role}-{speed}.json"
    path.write_text(json.dumps(poses, indent=2), encoding="utf-8")
    unique_z = len({row["z_cm"] for row in poses})
    if unique_z < 3 or not poses[-1]["done"] or any(
        abs(poses[-1][key] - value) > 1e-5 for key, value in expected["last"].items()
    ):
        raise ValueError("Missing descent or wrong final pose")
    log, = set(output.glob("delivery-*.log")) - logs
    actual = re.findall(
        rf"TIANMEN_DELIVERY_FALL seq=\d+ role={role} pitch_deg=([-.\d]+) roll_deg=([-.\d]+) "
        r"base_error_cm=([-.\d]+) z_cm=([-.\d]+) done=([01])", log.read_text(encoding="utf-8", errors="replace"))
    if len(actual) < 3 or actual[-1][-1] != "1":
        raise ValueError("UE did not apply the fall poses")
    error = max(float(frame[2]) for frame in actual)
    if error > 0.01 or any(abs(float(actual[-1][i]) - expected["last"][key]) > 0.01
                           for i, key in ((0, "pitch_deg"), (1, "roll_deg"), (3, "z_cm"))):
        raise ValueError("Actual UE transform differs from the host")
    return dict(role=role, kmh=speed, distinct_heights_sent=unique_z, ack=result.failure_reason,
                ue_poses=len(actual), max_base_error_cm=error)


def check_mesh(directory: Path, traces: list[dict]) -> None:
    """Independently sample the exported Terrain triangles under this valley opening."""
    from tests.check_tianmen_road_contacts import _geometry, _terrain_sampler

    source = directory / "Tianmen_FullGraybox"
    manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
    x0, y0, z0 = manifest["origin_rover_m"]
    geometry, _ = _geometry(source.with_suffix(".glb"), (x0, y0, z0))
    ground = _terrain_sampler(geometry["Terrain"])
    for trace in traces:
        for key in ("touch", "last"):
            pose = trace[key]
            height = ground(x0 + pose["x_cm"] / 100, y0 - pose["y_cm"] / 100)
            error = z0 + pose["z_cm"] / 100 - height
            trace[key + "_above_mesh_m"] = error
            if abs(error) > 0.001:
                raise ValueError("Landing differs from the exported terrain", key, trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mesh", type=Path, help="Directory of the exported Tianmen_FullGraybox GLB and manifest")
    parser.add_argument("--game", type=Path, help="Run the Win64 delivery client offscreen at 2560x1600")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    traces = [measure(role, speed, hz) for role in "AB" for speed in (6, 14, 24) for hz in (50, 60, 120)]
    if args.mesh:
        check_mesh(args.mesh, traces)
    checks = []
    if args.game:
        for trace in traces:
            if trace["hz"] == 60 and trace["kmh"] in (14, 24):
                checks.append(packaged(args.game, args.output, trace))
    (args.output / "falls.json").write_text(json.dumps(dict(trace=traces, ue=checks), indent=2), encoding="utf-8")
    print(f"{len(traces)} simulated departures, UE confirmations {checks}")


if __name__ == "__main__":
    main()
