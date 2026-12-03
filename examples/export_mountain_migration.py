"""Export the short Tianmen delivery as an engine-independent reference."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.core.tianmen_delivery import build_delivery
from rover.core.tianmen_scene import TianmenScene


_TRUCKS: tuple[TruckId, TruckId] = ("A", "B")
_STEP_S = 0.016
_SAMPLE_EVERY = 10


def _scene_data(scene: TianmenScene, sim: MountainTrafficSimulation) -> dict:
    route = sim.delivery
    assert route is not None
    road = scene.road
    stations = {point.s_m for point in road.samples}
    stations.update((route.start_m, route.end_m, road.bay_start_m, route.bay_center_m, road.bay_end_m))
    edges = []
    for station_m in sorted(stations):
        point = road.at(station_m)
        right_m, left_m = road.bounds(station_m)
        edges.append({
            "s_m": station_m,
            "center_m": (point.x_m, point.y_m, point.z_m),
            "right_m": (*point.offset_xy(right_m), point.z_m),
            "left_m": (*point.offset_xy(left_m), point.z_m),
        })
    return {
        "schema_version": 1,
        "route": asdict(route),
        "bay_zone_m": (road.bay_start_m, road.bay_end_m),
        "destination_zones_m": {side: sim.destination_zone(side) for side in _TRUCKS},
        "road": edges,
        "terrain": asdict(scene.terrain),
        "watercourse_m": scene.watercourse,
        "stream_crossings_m": scene.stream_crossings_m,
    }


def _frame(sim: MountainTrafficSimulation, tick: int) -> dict:
    vehicles = {}
    for side in _TRUCKS:
        vehicle = sim.vehicle(side)
        impact = vehicle.impact
        assert impact is not None
        vehicles[side] = {
            **asdict(vehicle.truck),
            "parking_brake": vehicle.parking_brake,
            "loaded": vehicle.loaded,
            "cargo_serviced": vehicle.cargo_serviced,
            "finished": vehicle.finished,
            "health": impact.health,
            "contact": impact.contact,
            "rebound_mps": (impact.rebound_x_mps, impact.rebound_y_mps),
        }
    return {
        "tick": tick,
        "passing_phase": sim.passing_phase,
        "yielding_truck": sim.yielding_truck,
        "transport_complete": sim.transport_complete,
        "vehicles": vehicles,
    }


def _events(sim: MountainTrafficSimulation) -> tuple:
    trucks = (sim.vehicle(side) for side in _TRUCKS)
    return (
        sim.passing_phase, sim.yielding_truck,
        tuple((truck.parking_brake, truck.cargo_serviced, truck.health, truck.impact.contact) for truck in trucks),
    )


def _delivery_frames(sim: MountainTrafficSimulation) -> list[dict]:
    frames = [_frame(sim, 0)]
    previous = _events(sim)
    for tick in range(1, round(360 / _STEP_S) + 1):
        sim.step(sim.delivery_controls("A"), sim.delivery_controls("B"), _STEP_S)
        events = _events(sim)
        if tick % _SAMPLE_EVERY == 0 or events != previous or sim.transport_complete:
            frames.append(_frame(sim, tick))
        if sim.transport_complete:
            return frames
        previous = events
    raise RuntimeError("The short delivery reference did not complete")


def _guardrail_frames(sim: MountainTrafficSimulation) -> list[dict]:
    frames = [_frame(sim, 0)]
    previous = _events(sim)
    sim.toggle_parking_brake("A")
    forward = MountainDriveInput(1.0, 0.0, 0.0)
    turn_right = MountainDriveInput(1.0, 0.0, -1.0)
    coast = MountainDriveInput(0.0, 0.0, 0.0)
    hold = MountainDriveInput(0.0, 1.0, 0.0)
    hit_tick = None
    for tick in range(1, round(12 / _STEP_S) + 1):
        driver = forward if tick <= round(6 / _STEP_S) else turn_right
        sim.step(driver if hit_tick is None else coast, hold, _STEP_S)
        if hit_tick is None and sim.vehicle("A").impact.contact == "guardrail":
            hit_tick = tick
        settling_complete = hit_tick is not None and tick - hit_tick >= round(1 / _STEP_S)
        events = _events(sim)
        if tick % _SAMPLE_EVERY == 0 or events != previous or settling_complete:
            frames.append(_frame(sim, tick))
        if settling_complete:
            return frames
        previous = events
    raise RuntimeError("The guardrail reference did not record a collision and rebound")


def _trace(frames: list[dict]) -> dict:
    return {"schema_version": 1, "step_s": _STEP_S, "sample_every_ticks": _SAMPLE_EVERY, "frames": frames}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="directory for the scene and two reference traces")
    output_dir = parser.parse_args(argv).output_dir

    scene, sim = build_delivery("short", ai_truck=None)
    data = _scene_data(scene, sim)
    delivery = _trace(_delivery_frames(sim))
    sim.reset()
    guardrail = _trace(_guardrail_frames(sim))

    output_dir.mkdir(parents=True, exist_ok=True)
    for name, document in (("scene", data), ("delivery", delivery), ("guardrail", guardrail)):
        target = output_dir / f"{name}.json"
        with target.open("w", encoding="utf-8", newline="\n") as file:
            json.dump(document, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            file.write("\n")
        print(f"Exported {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
