"""Compare delivery contacts to the exported UE road, independently of strip clipping.

Run from the repository root with Python 3.12 and src on PYTHONPATH:
    python -m examples.export_tianmen_ue_graybox <directory>
    python -m tests.check_tianmen_road_contacts <directory>
The evidence describes the exported geometry and the Python simulation, not a UE play test.
"""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from math import atan, cos, isfinite, radians, remainder, sin, tau
from pathlib import Path
import struct

from rover.core.driving import DriveInput
from rover.core.mountain_impacts import _road_boundary
from rover.core.mountain_simulation import _at_road_point, _road_grade
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.core.tianmen_scene import TIANMEN_TRUCK, TIANMEN_TRUCK_WHEEL_RADIUS_M


# The GLB stores local (X, Z, -Y) in float32. A 0.1 mm band separates
# near-tangent rounding differences from contradictory contact decisions.
TOL_M = 0.0001


def _geometry(path, origin):
    binary = path.read_bytes()
    size, = struct.unpack_from("<I", binary, 12)
    gltf = json.loads(binary[20:20 + size])
    data = memoryview(binary)[28 + size:]
    x0, y0, z0 = origin
    vertices = {}
    for mesh in gltf["meshes"]:
        name = mesh["name"]
        if name not in ("Road", "Guardrails", "InboardShoulder", "Terrain"):
            continue
        primitive, = mesh["primitives"]
        accessor = gltf["accessors"][primitive["attributes"]["POSITION"]]
        view = gltf["bufferViews"][accessor["bufferView"]]
        if accessor["componentType"] != 5126 or accessor["type"] != "VEC3" or "byteStride" in view:
            raise ValueError("Expected contiguous float32 triples")
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        vertices[name] = [(x0 + x, y0 - y, z0 + z) for x, z, y in struct.iter_unpack(
            "<3f", data[start:start + 12 * accessor["count"]],
        )]
    return vertices, sha256(binary).hexdigest()


def _terrain_sampler(vertices):
    # The export uses a regular grid, two triangles per cell divided SW to NE.
    xs = sorted({x for x, _, _ in vertices})
    ys = sorted({y for _, y, _ in vertices})
    if len(vertices) != len(xs) * len(ys):
        raise ValueError("Expected a rectangular terrain")
    heights = {(x, y): z for x, y, z in vertices}

    def elevation(x, y):
        i, j = bisect_right(xs, x), bisect_right(ys, y)
        if not (0 < i < len(xs) and 0 < j < len(ys)):
            raise ValueError("Sample outside terrain")
        west, east = xs[i - 1], xs[i]
        south, north = ys[j - 1], ys[j]
        u = (x - west) / (east - west)
        v = (y - south) / (north - south)
        sw, ne = heights[west, south], heights[east, north]
        if u >= v:
            return sw * (1 - u) + ne * v + heights[east, south] * (u - v)
        return sw * (1 - v) + ne * u + heights[west, north] * (v - u)

    return elevation


def _bank_sampler(geometry, road):
    """Cast a vertical ray through the packed DEM and both fill triangles."""
    ground = _terrain_sampler(geometry["Terrain"])
    triangles = []
    for a, b, c, d in _quads(geometry["InboardShoulder"]):
        for tri in ((a, b, c), (a, c, d)):
            xs, ys, _ = zip(*tri)
            triangles.append((min(xs), max(xs), min(ys), max(ys), tri))

    def rise(hit):
        x, y = hit.contact_point
        z = ground(x, y)
        for x0, x1, y0, y1, (a, b, c) in triangles:
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            denominator = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(denominator) < 1e-12:
                continue
            u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / denominator
            v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / denominator
            if u >= 0 and v >= 0 and u + v <= 1:
                z = max(z, a[2] * u + b[2] * v + c[2] * (1 - u - v))
        return z - road.at(hit.station_m).z_m

    return rise


def _strips(geometry, stations):
    """Find raised faces by their actual GLB quads, including both rail ends."""
    road = geometry["Road"]
    if len(road) != (len(stations) - 1) * 4:
        raise ValueError("Export and simulation have different cross sections")
    # Index edges of the rail mesh in XY. Both endpoints of each raised
    # longitudinal edge must be present, not merely a nearby cap vertex.
    heights = defaultdict(list)
    for a, b, c, d in _quads(geometry["Guardrails"]):
        for u, v in ((a, b), (b, c), (c, d), (d, a)):
            heights[u[:2], v[:2]].append((u[2], v[2]))
            heights[v[:2], u[:2]].append((v[2], u[2]))
    shoulders = {(a, b) for a, b, _, _ in _quads(geometry["InboardShoulder"])}

    def raised(a, b):
        return any(z1 - a[2] > 0.5 and z2 - b[2] > 0.5 for z1, z2 in heights[a[:2], b[:2]])

    for a, b, c, d in _quads(road):
        yield (a, b, "rail" if raised(a, b) else "opening"), (
            d, c, "wall" if raised(d, c) else "shoulder" if (d, c) in shoulders else "bare",
        )


def _quads(vertices):
    return zip(*[iter(vertices)] * 4, strict=True)


def _surface_probes(road, geometry):
    """Use packed triangle centroids as an independent support-height oracle."""
    stations = road.pavement_stations_m
    pavement = list(_quads(geometry["Road"]))
    shoulder = iter(_quads(geometry["InboardShoulder"]))
    benches = {}
    for bench in shoulder:
        benches[bench[:2]] = bench, next(shoulder)
    counts = Counter()
    errors = Counter()
    mismatches = []
    for i, quad in enumerate(pavement):
        station = (stations[i] + stations[i + 1]) / 2
        quads = [("pavement", quad)]
        pair = benches.pop((quad[3], quad[2]), None)
        if pair:
            quads.extend((("shoulder", pair[0]), ("fill", pair[1])))
        for kind, (a, b, c, d) in quads:
            for vertex in (b, d):
                x, y, z = ((u + v + w) / 3 for u, v, w in zip(a, vertex, c))
                counts[kind] += 1
                if kind == "fill":
                    # The toe is deliberately buried. A higher DEM is valid,
                    # but the landing mesh must never be below visible fill.
                    actual = road.terrain_height_at(x, y)
                    errors[kind] = max(errors[kind], z - actual)
                else:
                    sample = road.support_at(x, y, station)
                    if sample.kind != kind:
                        mismatches.append([station, kind, sample.kind])
                    else:
                        errors[kind] = max(errors[kind], abs(sample.z_m - z))
    if benches:
        raise ValueError("Unmatched GLB shoulders")
    return dict(triangles=counts, max_error_m=errors, mismatches=mismatches)


def _intersects(edge, truck, forward, tolerance=0.0):
    """Separating axes of a finite segment and an oriented truck rectangle."""
    a, b, _ = edge
    c, s = forward
    x, y = truck.x_m, truck.y_m
    length = truck.dimensions.length_m / 2 + tolerance
    width = truck.dimensions.width_m / 2 + tolerance
    u = (a[0] - x) * c + (a[1] - y) * s
    v = (a[1] - y) * c - (a[0] - x) * s
    p = (b[0] - x) * c + (b[1] - y) * s
    q = (b[1] - y) * c - (b[0] - x) * s
    if min(u, p) > length or max(u, p) < -length or min(v, q) > width or max(v, q) < -width:
        return False
    return abs(u * q - v * p) <= length * abs(q - v) + width * abs(p - u)


def _tags(road, manifest, s):
    if any(abs(s - p["station_m"]) <= 30 for p in manifest["stations"]):
        yield "station"
    if any(abs(s - b["center_m"]) <= 29 for b in manifest["bays"]):
        yield "bay"
    if any(abs(s - bridge) <= 10 for bridge in manifest["stream_crossings_m"]):
        yield "bridge"
    if any(abs(s - crossing[key]) <= 10 for crossing in manifest["qa"]["stacked_crossings"]
           for key in ("lower_station_m", "upper_station_m")):
        yield "stacked"
    if any(a - 5 <= s <= b + 5 for a, b in manifest["guardrail_gaps_m"]):
        yield "opening"
    if abs(_road_grade(road, s, road.at(s).heading_rad)) >= 0.10:
        yield "grade_10pct"
    if abs(remainder(road.at(s + 5).heading_rad - road.at(s - 5).heading_rad, tau)) >= radians(15):
        yield "turn_15deg_in_10m"


def _poses(road, s):
    point = road.at(s)
    right, left = road.bounds(s)
    yield "center", 0.0, 0
    for sign in (-1, 1):
        yield "angled_center", 0.0, sign * 8
        for margin in (0.25, -0.04):
            edge = right if sign < 0 else left
            lateral = edge - sign * (TIANMEN_TRUCK.width_m / 2 + margin)
            yield "near_edge", lateral, 0
            yield "angled_edge", lateral, sign * 8
    if right < -point.width_m / 2 - 2.6:
        yield "bay_lane", (right - point.width_m / 2) / 2, 0

def _sweep(road, manifest, strips, bank_rise):
    stations = road.pavement_stations_m
    by_scene, by_pose = defaultdict(Counter), defaultdict(Counter)
    examples = defaultdict(list)
    tangent = Counter()
    center_min = (float("inf"), None)
    # Avoid clipping through a longitudinal end of the road. Include the
    # old station/bay regressions and both exact stacked-crossing stations.
    samples = set(range(5, int(road.length_m) - 4))
    samples.update((5191.25, 5195.75, 5351.25))
    samples.update(c[key] for c in manifest["qa"]["stacked_crossings"]
                   for key in ("lower_station_m", "upper_station_m"))
    for s in sorted(samples):
        tags = ["all", *(_tags(road, manifest, s))]
        start = max(0, bisect_left(stations, s - 16) - 1)
        stop = bisect_right(stations, s + 16)
        edges = [edge for pair in strips[start:stop] for edge in pair]
        point = road.at(s)
        for mode, lateral, yaw in _poses(road, s):
            truck = _at_road_point(point, lateral, TIANMEN_TRUCK)
            if yaw:
                truck = replace(truck, heading_rad=truck.heading_rad + radians(yaw))
            hit = _road_boundary(road, truck)
            if mode == "center":
                center_min = min(center_min, (hit.gap_m, s))
            # The center remains on this deck for all static poses. A fully
            # inside rectangle therefore cannot cross any pavement edge.
            forward = cos(truck.heading_rad), sin(truck.heading_rad)
            near = [e for e in edges if _intersects(e, truck, forward, TOL_M)]
            crossed = {e[2] for e in near if _intersects(e, truck, forward)}
            if near and not any(_intersects(e, truck, forward, -TOL_M) for e in near):
                tangent["touching" if crossed else "clear"] += 1
            if hit.gap_m < -1e-6:
                if not near:
                    finding = "blocked_inside"
                elif "rail" in crossed or "wall" in crossed:
                    finding = "blocked_at_barrier"
                elif crossed & {"bare", "shoulder"}:
                    finding = ("blocked_at_raised_bank" if bank_rise(hit) >= TIANMEN_TRUCK_WHEEL_RADIUS_M - 0.001
                               else "blocked_at_unwalled_left")
                elif not crossed:
                    finding = "near_tangent"
                else:
                    finding = "blocked_opening_only"
            elif crossed & {"rail", "wall"}:
                finding = "missed_barrier"
            elif crossed & {"bare", "shoulder"}:
                finding = "crossed_unwalled_left"
            elif crossed:
                finding = "overhang_in_opening"
            else:
                finding = "clear"
            for key in tags:
                by_scene[key][finding] += 1
            by_pose[mode][finding] += 1
            if len(examples[finding]) < 3:
                gap = hit.gap_m if isfinite(hit.gap_m) else None
                examples[finding].append(dict(s_m=s, lateral_m=lateral, yaw_deg=yaw, gap_m=gap,
                                              contact_m=hit.station_m, crossed=sorted(crossed)))
    return dict(by_scene=by_scene, by_pose=by_pose, examples=examples, samples=len(samples),
                near_tangent_band_m=TOL_M, near_tangent_exact_test=tangent,
                poses=by_scene["all"].total(), min_center_gap_m=center_min[0], min_center_at_m=center_min[1])


def _drive(s, yaw, strips, ground, bank_rise):
    _, sim = build_delivery("long", ai_truck=None)
    road = sim.road
    a = sim.vehicle("A")
    truck = _at_road_point(road.at(s), 0.0, TIANMEN_TRUCK)
    angle = truck.heading_rad + radians(yaw)
    truck = replace(truck, heading_rad=angle, speed_mps=5.0, pitch_rad=atan(_road_grade(road, s, angle)))
    sim._vehicles["A"] = replace(a, truck=truck, parking_brake=False)
    gap = _road_boundary(road, truck).gap_m
    case = dict(start_m=s, yaw_deg=yaw, initial_gap_m=gap if isfinite(gap) else None)
    if gap <= 0:
        raise ValueError("Invalid drive start", case)
    for tick in range(1, 251):
        sim.step(DriveInput(1, 0, 0), DriveInput(0, 0, 0), 0.02)
        vehicle = sim.vehicle("A")
        if vehicle.impact.contact is None and vehicle.fall is None:
            continue
        truck = vehicle.truck
        case.update(elapsed_s=tick * 0.02, s_m=truck.s_m, lateral_m=truck.lateral_m,
                    contact=vehicle.impact.contact, collisions=vehicle.impact.collision_count,
                    health=vehicle.health)
        if vehicle.fall:
            sample = road.support_at(truck.x_m, truck.y_m, truck.s_m)
            case.update(contact="fall", center_support=sample.kind)
        else:
            hit = _road_boundary(road, truck)
            stations = road.pavement_stations_m
            i = min(len(strips) - 1, bisect_right(stations, hit.station_m) - 1)
            a, b, face = strips[i][int(hit.kind == "rock_wall")]
            t = (hit.station_m - stations[i]) / (stations[i + 1] - stations[i])
            x, y, z = (p + t * (q - p) for p, q in zip(a, b))
            case.update(edge_station_m=hit.station_m, mesh_edge=face,
                        corrected_gap_m=hit.gap_m if isfinite(hit.gap_m) else None,
                        terrain_below_edge_m=z - ground(x, y))
            if face in ("shoulder", "bare"):
                rise = bank_rise(hit)
                case.update(bank_above_road_m=rise, offset_from_pavement_m=(
                    (hit.contact_point[0] - x) ** 2 + (hit.contact_point[1] - y) ** 2) ** 0.5)
                if rise >= TIANMEN_TRUCK_WHEEL_RADIUS_M - 0.01:
                    case.update(mesh_edge="raised_bank")
        return case
    return dict(case, elapsed_s=5.0, contact=None, s_m=vehicle.truck.s_m, health=vehicle.health)


def evaluate(directory):
    manifest = json.loads((directory / "Tianmen_FullGraybox.json").read_text(encoding="utf-8"))
    geometry, digest = _geometry(directory / "Tianmen_FullGraybox.glb", manifest["origin_rover_m"])
    _, sim = build_delivery("long", ai_truck=None)
    road = sim.road
    stations = road.pavement_stations_m
    if tuple(p["s_m"] for p in manifest["road_samples"]) != stations:
        raise ValueError("Different stations in export")
    for route in DELIVERY_ROUTES:
        other = build_delivery(route.key, ai_truck=None)[1].road
        if road._pavement_sections != other._pavement_sections or road._pavement_edges != other._pavement_edges:
            raise ValueError(f"Different collision strips for {route.key}")
    strips = list(_strips(geometry, stations))
    ground = _terrain_sampler(geometry["Terrain"])
    bank_rise = _bank_sampler(geometry, road)
    lengths = Counter()
    mismatches = []
    for start, end, (right, left) in zip(stations, stations[1:], strips):
        lengths[right[2]] += end - start
        lengths[left[2]] += end - start
        if road.has_guardrail((start + end) / 2) != (right[2] == "rail"):
            mismatches.append([start, end, "rail"])
        if road.surface.left_wall[bisect_left(stations, start)] != (left[2] == "wall"):
            mismatches.append([start, end, "wall"])
    drives = [_drive(s, yaw, strips, ground, bank_rise) for s, yaw in [
        (100, 20), (500, 20), (1773, 0), (3050, 20), (4075, 30), (4395, 0), (4560, 0),
        (4800, 0), (5175, 30), (5230, 20), (5348, 0), (5380, -20), (5405, -25),
        (5410, 20), (5500, 20), (5645, 0),
    ]]
    return dict(glb_sha256=digest, cross_sections=len(stations), length_m=road.length_m,
                routes=[r.key for r in DELIVERY_ROUTES], edge_lengths_m=lengths,
                boundary_policy="Raised walls, rails and axle-high banks block the body. Wheel support is separate.",
                barrier_mismatches=mismatches, support=_surface_probes(road, geometry),
                sweep=_sweep(road, manifest, strips, bank_rise),
                drive_input="Long route, A loaded, center, 5 m/s, full throttle, no steering or brake, dt=0.02 s",
                drives=drives)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    report = evaluate(directory)
    (directory / "contacts.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(report["edge_lengths_m"], report["sweep"]["by_scene"]["all"])
    for case in report["drives"]:
        print(case["start_m"], case["contact"], case.get("mesh_edge"))
    support = report["support"]
    print(support["triangles"], support["max_error_m"])
    # Float32 error is amplified on almost-vertical fill faces. The inner
    # bench and pavement must match to a tenth of a millimetre.
    if support["mismatches"] or any(error > (0.01 if kind == "fill" else TOL_M)
                                    for kind, error in support["max_error_m"].items()):
        return 1
    if any(case.get("mesh_edge") in ("bare", "shoulder", "opening") for case in report["drives"]):
        return 1
    return int(bool(report["barrier_mismatches"] or report["sweep"]["min_center_gap_m"] < 0 or any(
        report["sweep"]["by_scene"]["all"][key] for key in
        ("blocked_inside", "missed_barrier", "blocked_opening_only", "blocked_at_unwalled_left")
    )))


if __name__ == "__main__":
    raise SystemExit(main())
