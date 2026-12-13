"""Build Twin exterior and cab meshes with matching mirror assembly offsets."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import struct

import numpy as np


PLACEMENT = (Path(__file__).resolve().parents[1]
             / "Source/TianmenGraybox/Private/TianmenTwinMirrorPlacement.inl")
DASH = 503
NATIVE_ORIGIN_CM = np.array([17.282915, 2.197081, -188.541176])
# Rigid shells include the OEM reflective parts and the two outboard ball joints.
ASSEMBLIES = (
    ("Left", -1, (493, 495, 501, 504, 510), ((497, 111.4, 129.0), (508, 113.7, 130.0))),
    ("Right", 1, (494, 496, 502, 505, 511), ((500, 111.4, 129.0), (509, 113.7, 130.0))),
)
TYPES = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_glb(path):
    raw = path.read_bytes()
    magic, version, size, json_size, kind = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, size, kind) != (b"glTF", 2, len(raw), b"JSON"):
        raise ValueError("Unexpected Twin source GLB header")
    return json.loads(raw[20:20 + json_size]), memoryview(raw)[28 + json_size:]


def read_accessor(document, binary, index):
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    if "sparse" in accessor or "byteStride" in view:
        raise ValueError("The Twin source topology no longer uses separated attribute buffers")
    begin = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    fields = WIDTHS[accessor["type"]]
    return np.frombuffer(binary, TYPES[accessor["componentType"]],
                         count=accessor["count"] * fields, offset=begin).reshape(-1, fields)


def load_offsets():
    placement = PLACEMENT.read_text(encoding="utf-8")
    return {side: np.fromstring(re.search(fr"{side}OffsetCm\(([^)]+)\)", placement)[1], sep=",")
            for side in ("Left", "Right")}


def transformed_mirror_attributes(position, normal, tangent, index, components, offsets):
    if not np.any(np.isin(components, (493, 494, 495, 496, 497, 500, 501, 502,
                                      504, 505, 508, 509, 510, 511))):
        return {}
    points = position.copy()
    normals = normal.copy()
    tangents = tangent.copy()

    for name, sign, shells, arms in ASSEMBLIES:
        x, y, z = offsets[name]
        translation = np.array([-y, z, x]) / 100.0
        rigid = np.unique(index[np.isin(components, shells)])
        points[rigid] = position[rigid] + translation
        for arm, start, end in arms:
            affected = np.unique(index[components == arm])
            if not len(affected):
                continue
            # Original supports join a stationary inner foot and a rigid outer ball.
            outward = -100 * sign * position[affected, 0].astype(float)
            t = np.clip((outward - start) / (end - start), 0, 1)
            weight = t * t * (3 - 2 * t)
            points[affected] = position[affected] + weight[:, None] * translation

            # For the stretched arm, transform the tangent frame by its local Jacobian.
            slope = -100 * sign * 6 * t * (1 - t) / (end - start)
            active = slope != 0
            ids = affected[active]
            slope = slope[active]
            n = normal[ids].astype(float)
            tx = tangent[ids, :3].astype(float)
            det = 1 + translation[0] * slope
            if np.any(det <= 0):
                raise ValueError(f"{name} mirror adjustment folds support component {arm}")
            n[:, 0] -= slope * (n @ translation) / det
            n /= np.linalg.norm(n, axis=1)[:, None]
            tx += (slope * tx[:, 0])[:, None] * translation
            tx -= np.einsum("ij,ij->i", tx, n)[:, None] * n
            tx /= np.linalg.norm(tx, axis=1)[:, None]
            normals[ids] = n
            tangents[ids, :3] = tx

    if not np.isfinite(points).all() or not np.isfinite(normals).all() or not np.isfinite(tangents).all():
        raise ValueError("A mirror arm produced invalid vertex data")
    return {"POSITION": points, "NORMAL": normals, "TANGENT": tangents}


def body_parts(document, binary, component_path):
    node = next(node for node in document["nodes"] if node["name"] == "Body")
    if any(node.get("translation", (0, 0, 0))) or any(key in node for key in ("rotation", "scale", "matrix")):
        raise ValueError("The Twin Body node no longer uses its original frame")
    mesh = document["meshes"][node["mesh"]]
    offsets = load_offsets()
    with np.load(component_path) as source:
        vertices, faces, components, slots = (source[key] for key in ("v", "t", "comp", "slots"))
    if np.count_nonzero(components == DASH) != 305:
        raise ValueError("Original dashboard selection does not match the approved donor")
    for primitive in mesh["primitives"]:
        slot = primitive["material"]
        selection = slots == slot
        read = lambda index: read_accessor(document, binary, index)
        position, normal, tangent = (read(primitive["attributes"][name])
                                     for name in ("POSITION", "NORMAL", "TANGENT"))
        index = read(primitive["indices"]).reshape(-1, 3)
        xyz = position[:, [2, 0, 1]].astype(float) * [100, -100, 100] + NATIVE_ORIGIN_CM
        np.testing.assert_array_equal(xyz[index], vertices[faces[selection]])
        component = components[selection]
        changed = transformed_mirror_attributes(position, normal, tangent, index, component, offsets)
        yield primitive, changed, index[component != DASH].ravel() if DASH in component else None


def export_body(document, native_binary, parts, folder, name, hide_dashboard):
    output = {"asset": deepcopy(document["asset"]), "scene": 0, "scenes": [{"nodes": [0]}],
              "nodes": [{"name": name, "mesh": 0}], "meshes": [{"name": name, "primitives": []}],
              "materials": deepcopy(document["materials"]), "buffers": [],
              "bufferViews": [], "accessors": []}
    binary = bytearray()

    def append_accessor(index, replacement=None):
        accessor = deepcopy(document["accessors"][index])
        view = deepcopy(document["bufferViews"][accessor["bufferView"]])
        start = view.get("byteOffset", 0)
        payload = native_binary[start:start + view["byteLength"]]
        if replacement is not None:
            accessor.pop("byteOffset", None)
            payload = replacement.tobytes()
            accessor["count"] = len(replacement)
            if "min" in accessor:
                data = replacement.reshape(len(replacement), -1)
                accessor.update(min=data.min(axis=0).tolist(), max=data.max(axis=0).tolist())
        binary.extend(b"\0" * (-len(binary) % 4))
        view.update(byteOffset=len(binary), byteLength=len(payload))
        binary.extend(payload)
        accessor["bufferView"] = len(output["bufferViews"])
        output["bufferViews"].append(view)
        output["accessors"].append(accessor)
        return len(output["accessors"]) - 1

    count = 0
    # Both camera modes use the same body vertices. Only the cab drops the stock dashboard faces.
    for primitive, attributes, omit_dash_indices in parts:
        copied = dict(primitive, attributes={key: append_accessor(index, attributes.get(key))
                                            for key, index in primitive["attributes"].items()})
        copied["indices"] = append_accessor(primitive["indices"], omit_dash_indices if hide_dashboard else None)
        count += output["accessors"][copied["indices"]]["count"] // 3
        output["meshes"][0]["primitives"].append(copied)
    output["buffers"] = [{"byteLength": len(binary)}]
    binary.extend(b"\0" * (-len(binary) % 4))
    header_json = json.dumps(output, separators=(",", ":")).encode("utf-8")
    header_json += b" " * (-len(header_json) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header_json) + len(binary), len(header_json), b"JSON")
    destination = folder / (name + ".glb")
    destination.write_bytes(header + header_json + struct.pack("<I4s", len(binary), b"BIN\0") + binary)
    print(f"{destination} ({count} triangles)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native_glb", type=Path, help="Original locally held TwinTruck-visual.glb")
    parser.add_argument("review", type=Path, help="Dashboard review directory containing components.npz")
    args = parser.parse_args()
    document, binary = read_glb(args.native_glb)
    parts = list(body_parts(document, binary, args.review / "components.npz"))
    source_count = sum(document["accessors"][part[0]["indices"]]["count"] // 3 for part in parts)
    adjusted_count = sum(len(part[2]) // 3 if part[2] is not None
                         else document["accessors"][part[0]["indices"]]["count"] // 3 for part in parts)
    if source_count - adjusted_count != 305:
        raise ValueError("Only the 305 original dash faces may be removed from the interior variant")
    export_body(document, binary, parts, args.review, "RuntimeBodyWithoutDash", hide_dashboard=True)
    export_body(document, binary, parts, args.review, "RuntimeBodyWithAdjustedMirrors", hide_dashboard=False)


if __name__ == "__main__":
    main()
