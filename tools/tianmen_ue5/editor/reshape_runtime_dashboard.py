"""Fit the tilted three-part upper deck to the original Twin windscreen."""

import argparse
import json
from pathlib import Path
import struct

import numpy as np

from build_adjusted_twin_mirrors import read_accessor, read_glb


PANEL_ORDER = ("RebuiltWindshieldSeal", "RebuiltWindshieldCowl", "RebuiltUpperDeck",
               "RebuiltControlSlope", "RebuiltLowerFascia")
TILT_DEG = 20.0
NAV_DROP_CM = 9.1
NAV_SCREEN_HEIGHT_SCALE = 1.09
ARC_CROWN_Y = -54.25
ARC_RADIUS_CM = 93.0
CROWN_LIFT_CM = 2.58
LEFT_TANGENT_SLOPE = 0.205
RIGHT_TANGENT_SLOPE = -0.194
RIGHT_TANGENT_RUN_X = -0.18
TASK_END_Y = 51.85
PASSENGER_START_Y = 53.35
TRAY_WIDEN_RANGE_Y = (49.1, 56.1)
BASE_TRIM_CM = 0.35
REVIEW_ORIGIN_CM = np.array((392.0, 0.0, 0.0))
TASK_LOCATION_CM = np.array((-4.62, 14.28, -0.72))
TASK_ROTATION_DEG = (5.05, -29.74, 8.85)
TASK_SCALE = np.array((1.0, 1.08, 1.38))


def smoothstep(value):
    t = np.clip(value, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def deck_seam(pivot, tilt):
    """Construct the circular elevation and its two straight 3D tangents."""
    y = pivot[:, 1]
    peak_z = np.interp(ARC_CROWN_Y, y, pivot[:, 2]) - BASE_TRIM_CM * np.sin(tilt) + CROWN_LIFT_CM
    slopes = np.array([LEFT_TANGENT_SLOPE, RIGHT_TANGENT_SLOPE])
    reach = ARC_RADIUS_CM / np.hypot(1.0, slopes)
    left, right = ARC_CROWN_Y - reach * slopes
    left_z, right_z = peak_z - ARC_RADIUS_CM + reach
    offset = np.clip(y, left, right) - ARC_CROWN_Y
    arc_z = peak_z - ARC_RADIUS_CM + np.sqrt(ARC_RADIUS_CM ** 2 - offset ** 2)
    left_line = left_z + LEFT_TANGENT_SLOPE * (y - left)

    # Stop the right tangent at the far side of the task area. Ease to
    # horizontal only on the passenger side, outside both display mounts.
    curve_width = PASSENGER_START_Y - TASK_END_Y
    passenger = np.clip(y - TASK_END_Y, 0.0, curve_width)
    task_run = np.minimum(y, TASK_END_Y) - right
    task_run += passenger * (1.0 - passenger / (2.0 * curve_width))
    right_line = right_z + RIGHT_TANGENT_SLOPE * task_run
    seam_z = np.where(y < left, left_line, np.where(y > right, right_line, arc_z))

    # The cut also advances in plan through the arc. Each tangent stays
    # straight in X, Y and Z, so it stays straight under perspective.
    arc_run = np.clip(y - left, 0.0, right - left)
    seam_x = np.interp(ARC_CROWN_Y, y, pivot[:, 0]) + BASE_TRIM_CM * np.cos(tilt)
    seam_x = seam_x + RIGHT_TANGENT_RUN_X * (arc_run ** 2 / (2.0 * (right - left)) + np.maximum(task_run, 0.0))
    return np.stack((seam_x, y, seam_z), axis=-1), (float(left), float(right))


def frame_basis(frame):
    roll, pitch, yaw = np.radians(frame["rotation"])
    cp, sp, cy, sy = np.cos(pitch), np.sin(pitch), np.cos(yaw), np.sin(yaw)
    cr, sr = np.cos(roll), np.sin(roll)
    yaw_pitch = np.array(((cy * cp, -sy, -cy * sp), (sy * cp, cy, -sy * sp), (sp, 0, cp)))
    return yaw_pitch @ np.array(((1, 0, 0), (0, cr, sr), (0, -sr, cr)))


def normalize(vectors):
    length = np.linalg.norm(vectors, axis=-1, keepdims=True)
    if np.any(length < 1e-9):
        raise ValueError("Dashboard surface contains a collapsed patch")
    return vectors / length


def stock_windshield(component_file):
    """Return the first stock glass/frame hit from the driver's side along +X."""
    with np.load(component_file) as donor:
        selected = np.isin(donor["comp"], (512, 515))
        faces = donor["v"][donor["t"][selected]] - REVIEW_ORIGIN_CM
    start = faces[:, 0]
    first, second = faces[:, 1] - start, faces[:, 2] - start
    determinant = first[:, 1] * second[:, 2] - first[:, 2] * second[:, 1]
    valid = np.abs(determinant) > 1e-7
    origin, first, second = start[valid], first[valid], second[valid]
    inverse = 1.0 / determinant[valid]

    def hit(y, z):
        flat = np.stack(np.broadcast_arrays(y, z), axis=-1)
        samples = flat.reshape(-1, 2)
        result = np.empty(len(samples))
        for index in range(0, len(samples), 256):
            batch = slice(index, index + 256)
            delta = samples[batch, None, :] - origin[None, :, 1:]
            dy, dz = delta[..., 0], delta[..., 1]
            u = (dy * second[:, 2] - dz * second[:, 1]) * inverse
            v = (dz * first[:, 1] - dy * first[:, 2]) * inverse
            inside = (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7)
            x = origin[:, 0] + u * first[:, 0] + v * second[:, 0]
            result[batch] = np.min(np.where(inside, x, np.inf), axis=1)
        return np.where(np.isfinite(result), result, np.nan).reshape(flat.shape[:-1])

    return hit


def read_grids(document, binary, manifest):
    grids = {}
    rows = manifest["grid_rows"]
    for mesh in document["meshes"]:
        name = mesh["name"]
        record = manifest["meshes"][name]
        frame = record["review_transform"]
        columns = record["grid_columns"]
        primitive, = mesh["primitives"]
        points = read_accessor(document, binary, primitive["attributes"]["POSITION"])
        review = points[:rows * columns, [0, 2, 1]].astype(float) * 100.0
        grids[name] = ((review * frame["scale"]) @ frame_basis(frame).T
                       + frame["location"]).reshape(rows, columns, 3)
    return grids


def task_opening_projection(panel):
    basis = frame_basis({"rotation": TASK_ROTATION_DEG})
    normal = basis[:, 0]
    relative = panel - TASK_LOCATION_CM
    plane = panel.copy()
    plane[..., 0] -= (relative @ normal) / normal[0]
    local = ((plane - TASK_LOCATION_CM) @ basis)[..., 1:] / TASK_SCALE[1:]
    radius = 2.8
    corner = np.abs(local) - (np.array((24.0, 9.6)) - radius)
    distance = (np.linalg.norm(np.maximum(corner, 0.0), axis=-1)
                + np.minimum(np.max(corner, axis=-1), 0.0) - radius)
    return plane[..., 0], normal[0], distance


def seat_task_screen(panel, rim):
    """Fit the rounded screen opening into the finished control face."""
    y, z = panel[..., 1], panel[..., 2]
    plane_x, normal_x, distance = task_opening_projection(panel)
    depth = 0.20 + 1.55 * (1.0 - smoothstep((distance + 1.4) / 1.85))
    cut_height = np.interp(y, rim[:, 1], rim[:, 2])
    fit = smoothstep((7.5 - distance) / 6.5) * smoothstep((cut_height - z) / 2.1)
    panel[..., 0] += fit * (plane_x + depth / normal_x - panel[..., 0])


def fair_task_brow(panel, rim):
    """Join the completed upper seam directly to the top of the screen collar."""
    basis = frame_basis({"rotation": TASK_ROTATION_DEG})
    corners = np.array(((0.0, -24.0, 9.6), (0.0, 24.0, 9.6))) * TASK_SCALE
    corners = corners @ basis.T + TASK_LOCATION_CM
    y, z = panel[..., 1], panel[..., 2]
    top = np.interp(y, corners[:, 1], corners[:, 2])
    collar_z = top + 0.82
    collar = np.stack((np.zeros_like(y), y, collar_z), axis=-1)
    collar_x, normal_x, _ = task_opening_projection(collar)
    collar_x += 0.20 / normal_x
    rim_x, rim_z = (np.interp(y, rim[:, 1], rim[:, axis]) for axis in (0, 2))
    blend = np.clip((z - collar_z) / np.maximum(0.8, rim_z - collar_z), 0.0, 1.0)
    straight = collar_x + blend * (rim_x - collar_x)
    band = (smoothstep((y + 4.0) / 9.0) * smoothstep((45.0 - y) / 8.0)
            * smoothstep((z - top) / 0.82))
    panel[..., 0] += band * (straight - panel[..., 0])


def fair_task_left(slope, lower):
    """Replace the folded shoulder beside the task bezel with its mounting plane."""
    # Use the monotonic neighboring section to remove the old folded rows.
    height = slope[np.argmin(np.abs(slope[:, 0, 1] + 23.0)), :, 2]
    y = slope[..., 1]
    strip = smoothstep((y + 26.0) / 6.0) * smoothstep((-5.0 - y) / 3.0)
    strip *= smoothstep((7.5 - height) / 3.0)
    slope[..., 2] += strip * (height - slope[..., 2])

    # Carry the same plane below the seam. Recess the skin only underneath
    # the bezel, and blend the new shoulder into the surrounding trim.
    for panel in (slope, lower):
        y, z = panel[..., 1], panel[..., 2]
        plane_x, normal_x, distance = task_opening_projection(panel)
        depth = 0.20 + 1.55 * (1.0 - smoothstep((distance + 1.75) / 1.48))
        side = smoothstep((y + 26.0) / 6.0) * smoothstep((-5.0 - y) / 3.0)
        height_blend = smoothstep((7.5 - z) / 3.0) * smoothstep((z + 13.0) / 6.0)
        panel[..., 0] += side * height_blend * (plane_x + depth / normal_x - panel[..., 0])


def reshape(grids, front_hit):
    seal, cowl, upper, slope, lower = (grids[name].copy() for name in PANEL_ORDER)
    original_upper = upper.copy()
    pivot = upper[:, -1].copy()
    y = pivot[:, 1]
    angle = np.radians(TILT_DEG)
    thickness = upper[:, 0, 2] - pivot[:, 2]
    # The original nose is flat; the small rounded seam is at its rear edge.
    # Rotate each longitudinal section about that continuous lower edge.
    distance = upper[:, 0, 0] - pivot[:, 0]
    run = distance * np.cos(angle) + thickness * np.sin(angle)
    rear, (left_tangent, right_tangent) = deck_seam(pivot, angle)
    # Parallel cuts through the whole marked area. Restore the wider
    # passenger tray only after the straight task cut is complete.
    stock_width = run - (0.42 + 1.20 * BASE_TRIM_CM) * np.cos(angle)
    steering_width = np.interp(ARC_CROWN_Y, y, stock_width)
    tray_start, tray_end = TRAY_WIDEN_RANGE_Y
    passenger_weight = smoothstep((y - tray_start) / (tray_end - tray_start))
    passenger_width = pivot[:, 0] + BASE_TRIM_CM * np.cos(angle) + stock_width - rear[:, 0]
    width = steering_width + passenger_weight * (passenger_width - steering_width)
    if np.any(width < 3.2):
        raise ValueError("Deck cut leaves insufficient panel depth")
    relative = ((upper[..., 0] - pivot[:, None, 0]) / distance[:, None]).clip(0.0, 1.0)
    section = relative * width[:, None]
    upper[..., 0] = rear[:, None, 0] + section
    front_x = upper[:, 0, 0]

    # Establish the finished cut before fitting any display into the face.
    seam_delta = rear - slope[:, 0]
    # Rescale the trim above the actual fittings. A linear height map can
    # compress the high section without folding rows over the task recess.
    anchor = 17.0 + 3.7 * smoothstep((-y - 25.0) / 14.0) * smoothstep((y + 85.0) / 13.0)
    anchor = np.minimum(anchor, rear[:, 2] - 1.2)
    top_blend = np.clip((slope[..., 2] - anchor[:, None]) /
                        (slope[:, :1, 2] - anchor[:, None]), 0.0, 1.0)
    slope += seam_delta[:, None, :] * top_blend[..., None]
    slope[:, 0] = rear
    slope[:, -1] = lower[:, 0]
    seat_task_screen(slope, rear)
    seat_task_screen(lower, rear)
    fair_task_brow(slope, rear)
    fair_task_left(slope, lower)
    slope[:, 0] = rear
    slope[:, -1] = lower[:, 0]

    # Fit the deck and cowl to one shared section. Level the passenger shelf
    # before it widens, so the glass-side seam cannot form a trough.
    shelf_weight = smoothstep((y - 34.0) / (PASSENGER_START_Y - 34.0))
    grade = -(1.0 - shelf_weight) * np.tan(angle)
    sill_clearance_z = 9.0
    contact_z = np.maximum(sill_clearance_z, rear[:, 2] + section[:, 0] * grade)
    for _ in range(8):
        contact_x = front_hit(y, contact_z)
        if not np.isfinite(contact_x).all():
            raise ValueError("Dashboard surface would leave the original glass opening")
        contact_z = np.maximum(sill_clearance_z, rear[:, 2] + (contact_x - 0.55 - rear[:, 0]) * grade)
    contact_x = front_hit(y, contact_z) - 0.55
    cowl_contact = np.stack((contact_x, y, contact_z), axis=-1)
    if np.any(contact_x - front_x < 1.5):
        raise ValueError("Deck cut leaves insufficient depth for the cowl")
    final_grade = (contact_z - rear[:, 2]) / (contact_x - rear[:, 0])
    upper[..., 2] = rear[:, None, 2] + section * final_grade[:, None]
    upper[:, -1] = rear
    front = upper[:, 0]
    cowl = np.linspace(cowl_contact, front, cowl.shape[1], axis=1)
    seal_start_z = contact_z - 0.15
    seal_start = np.stack((front_hit(front[:, 1], seal_start_z) - 0.19,
                           front[:, 1], seal_start_z), axis=-1)
    seal = np.linspace(seal_start, cowl_contact, seal.shape[1], axis=1)
    seal[:, 1:-1, 2] += (0.025, 0.05, 0.025)

    cowl[:, -1] = upper[:, 0]
    cowl[:, 0] = seal[:, -1]
    slope[:, 0] = upper[:, -1]
    results = dict(zip(PANEL_ORDER, (seal, cowl, upper, slope, lower)))

    for first, second in zip(PANEL_ORDER, PANEL_ORDER[1:]):
        np.testing.assert_array_equal(results[first][:, -1], results[second][:, 0])
    actual_gap = front_hit(seal[..., 1], seal[..., 2]) - seal[..., 0]
    if not np.isfinite(actual_gap).all() or np.min(actual_gap) < 0.11:
        raise ValueError("Reshaped windscreen seal enters the original glass")
    heights = []
    for target in (-60.0, -20.0, 8.0, 38.0, 70.0, 90.0):
        index = int(np.argmin(np.abs(y - target)))
        heights.append({"y_cm": target,
                        "glass_side_drop_cm": round(float(original_upper[index, 0, 2] - upper[index, 0, 2]), 3),
                        "rear_edge_drop_cm": round(float(original_upper[index, -1, 2] - upper[index, -1, 2]), 3)})
    return results, {"tilt_deg": TILT_DEG, "steering_arc_radius_cm": ARC_RADIUS_CM,
                     "steering_arc_range_y_cm": [left_tangent, right_tangent],
                     "steering_crown_y_cm": ARC_CROWN_Y,
                     "left_tangent_range_y_cm": [float(y[0]), left_tangent],
                     "right_tangent_range_y_cm": [right_tangent, TASK_END_Y],
                     "min_seal_gap_cm": float(np.min(actual_gap)),
                     "minimum_deck_depth_cm": float(np.min(width)),
                     "cross_sections": heights}


def surface_attributes(name, grid, normals, frame):
    rows, columns, _ = grid.shape
    p = grid.reshape(-1, 3)
    n = normals.reshape(-1, 3)
    thickness = 1.45
    if name in ("RebuiltControlSlope", "RebuiltLowerFascia"):
        # Keep the backing clear behind the new rounded bezel opening.
        y, z = p[:, 1], p[:, 2]
        brow = (smoothstep((y + 24.0) / 8.0) * smoothstep((54.0 - y) / 9.0)
                * smoothstep((z + 20.0) / 3.0) * smoothstep((21.0 - z) / 3.0))
        thickness = (thickness - 1.21 * brow)[:, None]
    q = p - n * thickness
    vertices, directions = [*p, *q], [*n, *(-n)]

    def add_cap(first, second):
        cap_normal = normalize(np.cross(p[second] - p[first], q[first] - p[first]))
        vertices.extend((p[first], p[second], q[first], q[second]))
        directions.extend((cap_normal,) * 4)

    for i in range(columns - 1):
        add_cap(i + 1, i)
        edge = (rows - 1) * columns + i
        add_cap(edge, edge + 1)
    if name == PANEL_ORDER[0]:
        for i in range(rows - 1):
            add_cap(i * columns, (i + 1) * columns)
    if name == PANEL_ORDER[-1]:
        for i in range(rows - 1):
            add_cap((i + 2) * columns - 1, (i + 1) * columns - 1)
    basis = frame_basis(frame)
    local = (np.array(vertices) - frame["location"]) @ basis / frame["scale"]
    local_normals = normalize(np.array(directions) @ basis * frame["scale"])
    return (local[:, [0, 2, 1]] / 100.0, local_normals[:, [0, 2, 1]])


def write_panels(path, document, binary, grids, manifest):
    joined = np.concatenate((grids[PANEL_ORDER[0]], *(grids[name][:, 1:] for name in PANEL_ORDER[1:])), axis=1)
    normals = normalize(np.cross(np.gradient(joined, axis=0), np.gradient(joined, axis=1)))
    payload = bytearray(binary)
    start = 0
    meshes = {mesh["name"]: mesh for mesh in document["meshes"]}
    for name in PANEL_ORDER:
        grid = grids[name]
        end = start + grid.shape[1]
        frame = manifest["meshes"][name]["review_transform"]
        points, normal = surface_attributes(name, grid, normals[:, start:end], frame)
        primitive, = meshes[name]["primitives"]
        for attr, values in (("POSITION", points), ("NORMAL", normal)):
            write_attribute(document, payload, primitive["attributes"][attr], values)
        start = end - 1
    write_glb(path, document, payload)


def write_attribute(document, payload, index, values):
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    begin = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    data = values.astype("<f4").tobytes()
    if len(values) != accessor["count"] or len(data) != view["byteLength"]:
        raise ValueError("Dashboard attribute topology changed")
    payload[begin:begin + len(data)] = data
    accessor.update(min=values.min(axis=0).tolist(), max=values.max(axis=0).tolist())


def write_glb(path, document, payload):
    content = json.dumps(document, separators=(",", ":")).encode("utf-8")
    content += b" " * (-len(content) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(content) + len(payload), len(content), b"JSON")
    path.write_bytes(header + content + struct.pack("<I4s", len(payload), b"BIN\0") + payload)


def write_navigation_mount(source, output, grids, mount):
    """Remove the platform and land the two original hinge feet on the deck."""
    document, binary = read_glb(source)
    payload = bytearray(binary)
    mesh = next(part for part in document["meshes"] if part["name"] == "RuntimeNavigationCassette")
    if len(mesh["primitives"]) != 6:
        raise ValueError("Use the original six-part navigation mount as the display source")
    mesh["primitives"] = mesh["primitives"][2:]
    rear = grids["RebuiltUpperDeck"][:, -1]
    sill = grids["RebuiltWindshieldCowl"][:, 0]
    angle = mount["ue_rotation_deg"]
    basis = frame_basis({"rotation": (angle["roll"], angle["pitch"], angle["yaw"])})
    origin = np.array(mount["review_location_cm"])
    for foot in mesh["primitives"][2:]:
        attributes = foot["attributes"]
        local = read_accessor(document, binary, attributes["POSITION"])[:, [0, 2, 1]].astype(float) * 100
        bottom, top = np.min(local[:, 2]), np.max(local[:, 2])
        fraction = (top - local[:, 2]) / (top - bottom)
        # Keep the upper end under the hinge axle and trim the far overhang at the foot.
        local[:, 0] *= 1.0 - 0.35 * fraction
        world = local @ basis.T + origin
        x, y = world[:, 0], world[:, 1]
        rear_x, rear_z = (np.interp(y, rear[:, 1], rear[:, axis]) for axis in (0, 2))
        sill_x, sill_z = (np.interp(y, sill[:, 1], sill[:, axis]) for axis in (0, 2))
        floor = rear_z + (x - rear_x) * (sill_z - rear_z) / (sill_x - rear_x)
        local[:, 2] = top + fraction * (floor - origin[2] - 0.18 - top)
        positions = local[:, [0, 2, 1]] / 100.0
        first, second, third = positions.reshape(-1, 3, 3).transpose(1, 0, 2)
        normals = normalize(np.cross(second - first, third - first))
        original = read_accessor(document, binary, attributes["NORMAL"]).reshape(-1, 3, 3).mean(axis=1)
        alignment = np.sum(normals * original, axis=1)
        normals *= np.where(alignment >= 0.0, 1.0, -1.0)[:, None]
        write_attribute(document, payload, attributes["POSITION"], positions)
        write_attribute(document, payload, attributes["NORMAL"], np.repeat(normals, 3, axis=0))
    write_glb(output, document, payload)


def install(donor, source, output, display_source=None):
    panels = "RuntimeDashboardPanels"
    display = "RuntimeDashboardDisplays.json"
    document, binary = read_glb(source / f"{panels}.glb")
    manifest = json.loads((source / f"{panels}.json").read_text(encoding="utf-8"))
    if "reshape" in manifest:
        raise ValueError("Use the approved pre-cut dashboard as input")
    grids, report = reshape(read_grids(document, binary, manifest), stock_windshield(donor / "components.npz"))
    output.mkdir(parents=True, exist_ok=True)
    write_panels(output / f"{panels}.glb", document, binary, grids, manifest)
    manifest["reshape"] = report
    (output / f"{panels}.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    mounts = json.loads((source / display).read_text(encoding="utf-8"))
    task = mounts["actors"]["TaskScreen"]
    task["review_location_cm"] = TASK_LOCATION_CM.tolist()
    task["chassis_location_cm"] = (TASK_LOCATION_CM + REVIEW_ORIGIN_CM).tolist()
    task["ue_rotation_deg"] = dict(zip(("roll", "pitch", "yaw"), TASK_ROTATION_DEG))
    task["scale"] = TASK_SCALE.tolist()
    for name, drop in (("MapScreen", NAV_DROP_CM), ("NavigationHinge", NAV_DROP_CM)):
        actor = mounts["actors"][name]
        for transform in ("review_location_cm", "chassis_location_cm"):
            actor[transform][2] -= drop
        actor["vertical_fit_cm"] = -drop
    mounts["actors"]["MapScreen"]["scale"][2] = NAV_SCREEN_HEIGHT_SCALE
    (output / display).write_text(json.dumps(mounts, indent=2) + "\n", encoding="utf-8")
    display_model = "RuntimeDashboardDisplays.glb"
    original_display = source / display_model
    if not original_display.is_file():
        original_display = donor / display_model
    write_navigation_mount(display_source or original_display, output / display_model, grids,
                           mounts["actors"]["NavigationHinge"])
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("donor", "source", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--display-source", type=Path, help="original GLB with the untrimmed navigation mount")
    options = parser.parse_args()
    install(options.donor, options.source, options.output, options.display_source)
