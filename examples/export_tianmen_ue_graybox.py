"""Export the full Tianmen truck road as separate static meshes for Unreal."""

import argparse
from array import array
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import product
import json
from math import ceil, degrees, floor, hypot, pi, remainder, sqrt
from pathlib import Path
import struct
from sys import byteorder

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import PLAYER_LATERAL_M, _at_road_point, _footprint, _road_contact, _vehicle_clearance
from rover.core.tianmen_delivery import (
    BRIDGE_HALF_SPAN_M, DELIVERY_ROUTES, HAIRPIN_SWEEP_STATIONS_M, MARKING_WIDTH_M, build_delivery,
)
from rover.core.tianmen_scene import (
    TIANMEN_TRUCK, TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, TIANMEN_TRUCK_TURN_RADIUS_M,
    TIANMEN_TRUCK_WHEELBASE_M, TIANMEN_TRUCK_WHEEL_RADIUS_M, TianmenTerrain, Vec3, _crossing_fraction,
)


_STEM = "Tianmen_FullGraybox"
_TERRAIN_STEP_M = 4.0
_ROAD_CUT_M = 0.85
_RIVER_HALF_WIDTH_M = 1.75
_INBOARD_BENCH_M = 1.1
_INBOARD_FILL_M = 3.0
_INBOARD_TAPER_M = 5.0
_TERRAIN_EMBED_M = 0.12
_BAY_TEST_RANGE_M = (5624.0, 5645.0, 5666.0)
_BAY_PASS_LATERAL_M = -PLAYER_LATERAL_M


@dataclass(frozen=True)
class _CrossSection:
    point: RoadPoint
    right_m: float
    left_m: float

    def position(self, lateral_m: float = 0.0, height_m: float = 0.0) -> Vec3:
        return (*self.point.offset_xy(lateral_m), self.point.z_m + height_m)

    def edges(self) -> tuple[Vec3, Vec3]:
        return self.position(self.right_m), self.position(self.left_m)


@dataclass
class _Mesh:
    name: str
    color: Vec3
    collision: bool
    vertices: list[Vec3] = field(default_factory=list)
    triangles: list[tuple[int, int, int]] = field(default_factory=list)

    def quad(self, a: Vec3, b: Vec3, c: Vec3, d: Vec3) -> None:
        index = len(self.vertices)
        self.vertices.extend((a, b, c, d))
        self.triangles.extend(((index, index + 1, index + 2), (index, index + 2, index + 3)))

    def ground_triangle(self, a: Vec3, b: Vec3, c: Vec3) -> None:
        index = len(self.vertices)
        self.vertices.extend((a, b, c))
        self.triangles.append((index, index + 1, index + 2) if _normal(a, b, c)[2] > 0 else
                              (index, index + 2, index + 1))


@dataclass
class _Ground:
    source: TianmenTerrain
    spacing_m: float
    heights: list[list[float]]

    @classmethod
    def from_dem(cls, source: TianmenTerrain) -> "_Ground":
        subdivisions = ceil(source.spacing_m / _TERRAIN_STEP_M)
        rows = (len(source.heights_m) - 1) * subdivisions
        columns = (len(source.heights_m[0]) - 1) * subdivisions
        heights = []
        for j in range(rows + 1):
            row = min(j // subdivisions, len(source.heights_m) - 2)
            lower, upper = source.heights_m[row:row + 2]
            fy = j / subdivisions - row
            line = []
            for i in range(columns + 1):
                col = min(i // subdivisions, len(lower) - 2)
                fx = i / subdivisions - col
                south = lower[col] + fx * (lower[col + 1] - lower[col])
                north = upper[col] + fx * (upper[col + 1] - upper[col])
                line.append(south + fy * (north - south))
            heights.append(line)
        return cls(source, source.spacing_m / subdivisions, heights)

    def cap_under(self, footprint: tuple[Vec3, ...], ceiling_m: float) -> None:
        """Cap every vertex of cells touching the strip's bounds, including shared edges."""
        xs, ys, _ = zip(*footprint)
        first_col = max(0, floor((min(xs) - self.source.x0_m) / self.spacing_m))
        last_col = min(len(self.heights[0]) - 1, floor((max(xs) - self.source.x0_m) / self.spacing_m) + 1)
        first_row = max(0, floor((min(ys) - self.source.y0_m) / self.spacing_m))
        last_row = min(len(self.heights) - 1, floor((max(ys) - self.source.y0_m) / self.spacing_m) + 1)
        for row in self.heights[first_row:last_row + 1]:
            for col in range(first_col, last_col + 1):
                row[col] = min(row[col], ceiling_m)

    def elevation(self, x_m: float, y_m: float) -> float:
        x = (x_m - self.source.x0_m) / self.spacing_m
        y = (y_m - self.source.y0_m) / self.spacing_m
        col, row = floor(x), floor(y)
        if not (0 <= row < len(self.heights) - 1 and 0 <= col < len(self.heights[0]) - 1):
            raise ValueError("Graybox feature lies outside the terrain grid")
        fx, fy = x - col, y - row
        sw, se = self.heights[row][col:col + 2]
        nw, ne = self.heights[row + 1][col:col + 2]
        # Interpolate the actual mesh triangles along the SW–NE diagonal.
        if fy <= fx:
            return sw + fx * (se - sw) + fy * (ne - se)
        return sw + fx * (ne - nw) + fy * (nw - sw)

    def edge_breakpoints(self, a: Vec3, b: Vec3) -> set[float]:
        """Where a straight edge meets the actual terrain triangle boundaries."""
        x0 = (a[0] - self.source.x0_m) / self.spacing_m
        y0 = (a[1] - self.source.y0_m) / self.spacing_m
        x1 = (b[0] - self.source.x0_m) / self.spacing_m
        y1 = (b[1] - self.source.y0_m) / self.spacing_m
        fractions = {0.0, 1.0}
        for start, end in ((x0, x1), (y0, y1), (x0 - y0, x1 - y1)):
            lower, upper = sorted((start, end))
            fractions.update((line - start) / (end - start) for line in range(floor(lower) + 1, ceil(upper)))
        return fractions

    def mesh(self) -> _Mesh:
        mesh = _Mesh("Terrain", (0.29, 0.34, 0.26), True)
        columns = len(self.heights[0])
        mesh.vertices.extend(
            (self.source.x0_m + i * self.spacing_m, self.source.y0_m + j * self.spacing_m, z_m)
            for j, line in enumerate(self.heights) for i, z_m in enumerate(line)
        )
        for row in range(len(self.heights) - 1):
            for col in range(columns - 1):
                sw = row * columns + col
                se, nw = sw + 1, sw + columns
                ne = nw + 1
                mesh.triangles.extend(((sw, se, ne), (sw, ne, nw)))
        return mesh


def _normal(a: Vec3, b: Vec3, c: Vec3) -> Vec3:
    u_x, u_y, u_z = (b[i] - a[i] for i in range(3))
    v_x, v_y, v_z = (c[i] - a[i] for i in range(3))
    return u_y * v_z - u_z * v_y, u_z * v_x - u_x * v_z, u_x * v_y - u_y * v_x


def _section(road: MountainRoad, s_m: float) -> _CrossSection:
    return _CrossSection(road.at(s_m), *road.bounds(s_m))


def _strip(mesh: _Mesh, start: _CrossSection, end: _CrossSection,
           start_offsets: tuple[float, float], end_offsets: tuple[float, float], height_m: float = 0.0) -> None:
    a, b = (start.position(offset, height_m) for offset in start_offsets)
    d, c = (end.position(offset, height_m) for offset in end_offsets)
    mesh.quad(a, d, c, b)


def _river_edges(centerline: tuple[Vec3, ...]) -> list[tuple[Vec3, Vec3]]:
    edges = []
    for index, (x_m, y_m, z_m) in enumerate(centerline):
        first = centerline[max(0, index - 1)]
        last = centerline[min(index + 1, len(centerline) - 1)]
        dx, dy = last[0] - first[0], last[1] - first[1]
        scale = _RIVER_HALF_WIDTH_M / hypot(dx, dy)
        edges.append(((x_m + dy * scale, y_m - dx * scale, z_m), (x_m - dy * scale, y_m + dx * scale, z_m)))
    return edges


def _river_mesh(ground: _Ground, centerline: tuple[Vec3, ...]) -> _Mesh:
    mesh = _Mesh("River", (0.12, 0.32, 0.39), False)
    edges = _river_edges(centerline)
    for (right, left), (next_right, next_left) in zip(edges, edges[1:]):
        corners = right, next_right, next_left, left
        ground.cap_under(corners, min(right[2], next_right[2]) - 0.45)
        mesh.quad(*corners)
    return mesh


class _RoadFootprints:
    """Index the road envelope so an upper retaining wall cannot reach a lower deck."""

    _CELL_M = 8.0

    def __init__(self, sections: list[_CrossSection]) -> None:
        self._cells: dict[tuple[int, int], list[_CrossSection]] = defaultdict(list)
        for section in sections:
            point = section.point
            radius = max(abs(section.right_m), section.left_m) + 1.6
            for x in range(self._cell(point.x_m - radius), self._cell(point.x_m + radius) + 1):
                for y in range(self._cell(point.y_m - radius), self._cell(point.y_m + radius) + 1):
                    self._cells[x, y].append(section)

    def _cell(self, coordinate_m: float) -> int:
        return floor(coordinate_m / self._CELL_M)

    def above_lower_road(self, vertex: Vec3, station_m: float) -> bool:
        x_m, y_m, z_m = vertex
        for section in self._cells.get((self._cell(x_m), self._cell(y_m)), ()):
            point = section.point
            if abs(point.s_m - station_m) > 24.0 and z_m - point.z_m > 0.8:
                if hypot(point.x_m - x_m, point.y_m - y_m) < max(abs(section.right_m), section.left_m) + 1.6:
                    return True
        return False


def _walls(ground: _Ground, sections: list[_CrossSection], road: MountainRoad, crossings: tuple[float, ...]) -> _Mesh:
    walls = _Mesh("RoadsideWalls", (0.34, 0.32, 0.29), True)
    footprints = _RoadFootprints(sections)
    for start, end in zip(sections, sections[1:]):
        bridge = any(crossing - BRIDGE_HALF_SPAN_M <= start.point.s_m
                     and end.point.s_m <= crossing + BRIDGE_HALF_SPAN_M for crossing in crossings)
        valley_edge_open = not road.has_guardrail((start.point.s_m + end.point.s_m) / 2.0)
        for side, (top_a, top_b) in enumerate(zip(start.edges(), end.edges())):
            if side == 0 and valley_edge_open:
                continue
            floats = bridge or footprints.above_lower_road(top_a, start.point.s_m) or footprints.above_lower_road(
                top_b, end.point.s_m,
            )
            bottom_a, bottom_b = (
                (x, y, z - 0.65 if floats else min(z - 0.2, ground.elevation(x, y) - 0.06))
                for x, y, z in (top_a, top_b)
            )
            if side == 0:
                walls.quad(top_a, bottom_a, bottom_b, top_b)
            else:
                walls.quad(top_b, bottom_b, bottom_a, top_a)
    return walls


def _triangles_overlap_xy(first: tuple[Vec3, ...], second: tuple[Vec3, ...]) -> bool:
    # CCW triangles can share an edge or vertex without overlapping their interiors.
    for boundary, other in ((first, second), (second, first)):
        for a, b in zip(boundary, (*boundary[1:], boundary[0])):
            if all((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) <= 1e-8 for p in other):
                return False
    return True


class _PavementIndex:
    def __init__(self, pavement: _Mesh) -> None:
        self.triangles = [tuple(pavement.vertices[index] for index in triangle) for triangle in pavement.triangles]
        self.cells: dict[tuple[int, int], list[int]] = defaultdict(list)
        for index, triangle in enumerate(self.triangles):
            for cell in self._cells(triangle):
                self.cells[cell].append(index)

    @staticmethod
    def _cells(points: tuple[Vec3, ...]):
        cell_size = 8.0
        xs, ys, _ = zip(*points)
        for x in range(floor(min(xs) / cell_size), floor(max(xs) / cell_size) + 1):
            for y in range(floor(min(ys) / cell_size), floor(max(ys) / cell_size) + 1):
                yield x, y

    def overlaps(self, triangle: tuple[Vec3, ...]) -> bool:
        candidates = {index for cell in self._cells(triangle) for index in self.cells.get(cell, ())}
        return any(_triangles_overlap_xy(triangle, self.triangles[index]) for index in candidates)


def _inboard_shoulder(ground: _Ground, sections: list[_CrossSection], pavement: _Mesh,
                      crossings: tuple[float, ...]) -> tuple[_Mesh, list[tuple[float, float]], float]:
    shoulder = _Mesh("InboardShoulder", (0.33, 0.30, 0.23), True)
    road_index = _PavementIndex(pavement)
    road_levels = _RoadFootprints(sections)
    stations = [section.point.s_m for section in sections]

    def planned_quad(start: _CrossSection, end: _CrossSection, widths: tuple[float, float]):
        first, second = start.position(start.left_m), end.position(end.left_m)
        outer_start = start.position(start.left_m + widths[0])
        outer_end = end.position(end.left_m + widths[1])
        return first, second, outer_end, outer_start

    def clear_of_road(corners: tuple[Vec3, ...]) -> bool:
        a, b, c, d = corners
        triangles = (a, b, c), (a, c, d)
        return all(_normal(*triangle)[2] > 1e-8 and not road_index.overlaps(triangle) for triangle in triangles)

    over_lower_road = [any(road_levels.above_lower_road(section.position(section.left_m + offset), s_m)
                           for offset in (0.0, _INBOARD_BENCH_M, _INBOARD_FILL_M))
                       for section, s_m in zip(sections, stations)]
    spans = []
    for index, (start, end) in enumerate(zip(sections, sections[1:])):
        a, b = stations[index:index + 2]
        if (over_lower_road[index] or over_lower_road[index + 1]
                or any(a < crossing + BRIDGE_HALF_SPAN_M and b > crossing - BRIDGE_HALF_SPAN_M for crossing in crossings)
                or not clear_of_road(planned_quad(start, end, (_INBOARD_FILL_M, _INBOARD_FILL_M)))):
            continue
        if spans and spans[-1][1] == index:
            spans[-1] = spans[-1][0], index + 1
        else:
            spans.append((index, index + 1))

    # A short narrow end shoulders the road into bridges/overpasses without expanding those structures.
    intervals = []
    min_embed = float("inf")
    for first, last in spans:
        if stations[last] - stations[first] < _INBOARD_TAPER_M:
            continue
        bench, toe, road_edges = [], [], []
        for index in range(first, last + 1):
            section = sections[index]
            taper = min(1.0, (stations[index] - stations[first]) / _INBOARD_TAPER_M,
                        (stations[last] - stations[index]) / _INBOARD_TAPER_M)
            width = 0.16 + (_INBOARD_FILL_M - 0.16) * taper
            x_m, y_m, _ = section.position(section.left_m + width)
            toe.append((x_m, y_m, ground.elevation(x_m, y_m) - _TERRAIN_EMBED_M))
            bench.append(section.position(section.left_m + width * _INBOARD_BENCH_M / _INBOARD_FILL_M,
                                          -0.10 * width / _INBOARD_FILL_M))
            road_edges.append(section.position(section.left_m))

        # Drop the edge under all intersected terrain triangles, including between samples.
        def embed(a, b, fraction):
            x, y, z = (v + (w - v) * fraction for v, w in zip(a, b))
            return ground.elevation(x, y) - z

        sinks = [0.0] * len(toe)
        for index, (a, b) in enumerate(zip(toe, toe[1:])):
            sink = max(0.0, _TERRAIN_EMBED_M - min(embed(a, b, t) for t in ground.edge_breakpoints(a, b)))
            sinks[index] = max(sinks[index], sink)
            sinks[index + 1] = max(sinks[index + 1], sink)
        toe = [(x, y, z - sink) for (x, y, z), sink in zip(toe, sinks)]

        intervals.append((stations[first], stations[last]))
        for index, (a, b) in enumerate(zip(toe, toe[1:])):
            bench_a, bench_b = bench[index:index + 2]
            edge_a, edge_b = road_edges[index:index + 2]
            inner, outer = (edge_a, edge_b, bench_b, bench_a), (bench_a, bench_b, b, a)
            if not clear_of_road(inner) or not clear_of_road(outer):
                raise ValueError(f"Inboard fill crossed pavement at {stations[first + index]:.3f} m")
            shoulder.quad(*inner)
            shoulder.quad(*outer)
            min_embed = min(min_embed, *(embed(a, b, t) for t in ground.edge_breakpoints(a, b)))

    return shoulder, intervals, min_embed


def _guardrail(mesh: _Mesh, start: _CrossSection, end: _CrossSection) -> None:
    # The inside face is a continuous barrier. The top gives its position a clear silhouette.
    for offset, outside in ((-0.16, True), (0.0, False)):
        low_a = start.position(start.right_m + offset, 0.12)
        low_b = end.position(end.right_m + offset, 0.12)
        high_a = start.position(start.right_m + offset, 0.82)
        high_b = end.position(end.right_m + offset, 0.82)
        if outside:
            mesh.quad(low_a, high_a, high_b, low_b)
        else:
            mesh.quad(low_b, high_b, high_a, low_a)
    _strip(mesh, start, end, (start.right_m - 0.16, start.right_m),
           (end.right_m - 0.16, end.right_m), 0.82)


def _inboard_barriers(mesh: _Mesh, ground: _Ground, sections: list[_CrossSection], road: MountainRoad,
                      pads: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Mark the protected left edge where the generated terrain drops away instead of rising."""
    spans = []
    for index, (start, end) in enumerate(zip(sections, sections[1:])):
        station = (start.point.s_m + end.point.s_m) / 2
        if any(lower <= station <= upper for lower, upper in pads):
            continue
        point = road.at(station)
        _, left = road.bounds(station)
        # Match the PySide6 cliff test against the actual UE terrain after road and river cuts.
        if (ground.elevation(*point.offset_xy(left + 0.4)) < point.z_m - 2.0
                and ground.elevation(*point.offset_xy(left + 3.0)) < point.z_m - 4.0):
            if spans and spans[-1][1] == index:
                spans[-1] = spans[-1][0], index + 1
            else:
                spans.append((index, index + 1))

    intervals = []
    for first, last in spans:
        lower, upper = sections[first].point.s_m, sections[last].point.s_m
        if upper - lower < 8.0:
            continue
        intervals.append((lower, upper))
        profile = ((0.0, 0.0), (0.0, 0.74), (0.22, 0.74), (0.30, -0.10))
        rows = [tuple(section.position(section.left_m + offset, height) for offset, height in profile)
                for section in sections[first:last + 1]]
        mesh.quad(*rows[0])
        mesh.quad(*reversed(rows[-1]))
        for a, b in zip(rows, rows[1:]):
            for i in range(3):
                mesh.quad(a[i], b[i], b[i + 1], a[i + 1])
    return intervals


def _distant_terrain(terrain: TianmenTerrain) -> _Mesh:
    mesh = _Mesh("DistantTerrain", (0.28, 0.36, 0.34), False)
    for inner, outer in zip(terrain.perimeter_rings, terrain.perimeter_rings[1:]):
        stride = 1 if len(inner) == len(outer) else 2
        for column, (c, d) in enumerate(zip(outer, outer[1:] + outer[:1])):
            start, end = column * stride, min((column + 1) * stride, len(inner))
            a, b = inner[start], inner[end % len(inner)]
            mesh.ground_triangle(a, d, c)
            if end - start == 2:
                middle = inner[start + 1]
                mesh.ground_triangle(a, middle, d)
                mesh.ground_triangle(middle, b, d)
            else:
                mesh.ground_triangle(a, b, d)
    return mesh


def _road_meshes(ground: _Ground, sections: list[_CrossSection], road: MountainRoad,
                 marked_zones: set[float]) -> tuple[_Mesh, _Mesh, _Mesh, list[tuple[float, float]]]:
    pavement = _Mesh("Road", (0.20, 0.22, 0.23), True)
    rails = _Mesh("Guardrails", (0.55, 0.59, 0.61), True)
    markings = _Mesh("Markings", (0.74, 0.66, 0.42), False)
    protected = []
    for start, end in zip(sections, sections[1:]):
        a, b = start.edges()
        d, c = end.edges()
        if min(_normal(a, d, c)[2], _normal(a, c, b)[2]) <= 0:
            raise ValueError(f"Road edges cross at {start.point.s_m:.3f} m")
        pavement.quad(a, d, c, b)
        ground.cap_under((a, d, c, b), min(a[2], d[2]) - _ROAD_CUT_M)
        s_start, s_end = start.point.s_m, end.point.s_m
        if road.has_guardrail((s_start + s_end) / 2):
            _guardrail(rails, start, end)
            if protected and protected[-1][1] == s_start:
                protected[-1] = protected[-1][0], s_end
            else:
                protected.append((s_start, s_end))
        for near, far in ((start.right_m + 0.33, end.right_m + 0.33), (start.left_m - 0.33, end.left_m - 0.33)):
            _strip(markings, start, end, (near - 0.04, near + 0.04), (far - 0.04, far + 0.04), 0.025)
        if int(s_start / 3.0) % 2 == 0:
            _strip(markings, start, end, (-0.06, 0.06), (-0.06, 0.06), 0.025)
        if any(lower <= s_start < lower + MARKING_WIDTH_M for lower in marked_zones):
            _strip(markings, start, end, (start.right_m + 0.48, start.left_m - 0.48),
                   (end.right_m + 0.48, end.left_m - 0.48), 0.029)
    return pavement, rails, markings, protected


def _to_gltf(point: Vec3) -> Vec3:
    x, y, z = point
    return x, z, -y


def _to_unreal(point: Vec3) -> Vec3:
    x, y, z = point
    return 100.0 * x, -100.0 * y, 100.0 * z


def _overview_points(pavement: _Mesh, river: _Mesh, origin: Vec3) -> list[Vec3]:
    """Sample the support of both actual meshes for the runtime camera frustum."""
    vertices = (*pavement.vertices, *river.vertices)
    support = dict.fromkeys(
        max(vertices, key=lambda p: p[0] * x + p[1] * y + p[2] * z)
        for x, y, z in product(range(-2, 3), repeat=3)
        if max(abs(x), abs(y), abs(z)) == 2
    )
    return [_to_unreal(_relative(vertex, origin)) for vertex in support]


def _relative(point: Vec3, origin: Vec3) -> Vec3:
    x, y, z = point
    return x - origin[0], y - origin[1], z - origin[2]


def _glb(path: Path, meshes: tuple[_Mesh, ...], origin: Vec3) -> None:
    vertices_target, indices_target = 34962, 34963
    binary = bytearray()
    accessors, views, parts, nodes, materials = [], [], [], [], []

    def accessor(values: array, count: int, component: int, kind: str, target: int, **bounds) -> int:
        if values.itemsize != 4:
            raise RuntimeError("GLB requires 32-bit floats and indices")
        if byteorder != "little":
            values.byteswap()
        start = len(binary)
        binary.extend(values.tobytes())
        views.append({"buffer": 0, "byteOffset": start, "byteLength": len(binary) - start, "target": target})
        accessors.append({"bufferView": len(views) - 1, "componentType": component,
                          "type": kind, "count": count, **bounds})
        return len(accessors) - 1

    for index, mesh in enumerate(meshes):
        if not mesh.vertices or not mesh.triangles:
            raise ValueError(f"No triangles in {mesh.name}")
        points = [_to_gltf(_relative(vertex, origin)) for vertex in mesh.vertices]
        normals = [[0.0, 0.0, 0.0] for _ in mesh.vertices]
        indices = array("I")
        for triangle in mesh.triangles:
            normal = _normal(*(points[vertex] for vertex in triangle))
            if max(map(abs, normal)) < 1e-9:
                raise ValueError(f"Degenerate triangle in {mesh.name}")
            indices.extend(triangle)
            for vertex in triangle:
                for axis, value in enumerate(normal):
                    normals[vertex][axis] += value
        packed_normals = array("f")
        for x, y, z in normals:
            length = sqrt(x * x + y * y + z * z)
            packed_normals.extend((x / length, y / length, z / length))
        positions = array("f", (value for point in points for value in point))
        coordinates = (positions[axis::3] for axis in range(3))
        minimum, maximum = zip(*((min(axis), max(axis)) for axis in coordinates))
        position = accessor(positions, len(points), 5126, "VEC3", vertices_target, min=minimum, max=maximum)
        normal = accessor(packed_normals, len(points), 5126, "VEC3", vertices_target)
        triangles = accessor(indices, len(indices), 5125, "SCALAR", indices_target)
        primitive = {"attributes": {"POSITION": position, "NORMAL": normal}, "indices": triangles, "material": index}
        parts.append({"name": mesh.name, "primitives": [primitive]})
        nodes.append({"name": mesh.name, "mesh": index})
        materials.append({"name": mesh.name, "doubleSided": True,
                          "pbrMetallicRoughness": {"baseColorFactor": [*mesh.color, 1.0],
                                                  "metallicFactor": 0.0, "roughnessFactor": 0.88}})

    header = {"asset": {"version": "2.0", "generator": "Rover Tianmen Graybox"}, "scene": 0,
              "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": parts,
              "materials": materials, "buffers": [{"byteLength": len(binary)}],
              "bufferViews": views, "accessors": accessors}
    text = json.dumps(header, separators=(",", ":"), allow_nan=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    with path.open("wb") as output:
        output.write(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(binary), len(text), b"JSON"))
        output.write(text)
        output.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        output.write(binary)


def _nearest_water_z(point: RoadPoint, watercourse: tuple[Vec3, ...]) -> float:
    nearest = float("inf"), 0.0
    for a, b in zip(watercourse, watercourse[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        fraction = min(1.0, max(0.0, ((point.x_m - a[0]) * dx + (point.y_m - a[1]) * dy) / (dx * dx + dy * dy)))
        distance = hypot(point.x_m - a[0] - dx * fraction, point.y_m - a[1] - dy * fraction)
        if distance < nearest[0]:
            nearest = distance, a[2] + (b[2] - a[2]) * fraction
    return nearest[1]


def _stacked_crossings(road: MountainRoad) -> list[dict[str, float]]:
    segments = [(a, b, min(a.x_m, b.x_m), max(a.x_m, b.x_m), min(a.y_m, b.y_m), max(a.y_m, b.y_m))
                for a, b in zip(road.samples, road.samples[1:])]
    crossings = []
    for index, (a, b, xmin, xmax, ymin, ymax) in enumerate(segments):
        for c, d, x_low, x_high, y_low, y_high in segments[index + 1:]:
            if c.s_m - a.s_m <= 24.0 or xmax < x_low or xmin > x_high or ymax < y_low or ymin > y_high:
                continue
            first, second = ((a.x_m, a.y_m), (b.x_m, b.y_m)), ((c.x_m, c.y_m), (d.x_m, d.y_m))
            along_first = _crossing_fraction(*first, *second)
            if along_first is None:
                continue
            along_second = _crossing_fraction(*second, *first)
            if along_second is None:
                continue
            first_z = a.z_m + along_first * (b.z_m - a.z_m)
            second_z = c.z_m + along_second * (d.z_m - c.z_m)
            first_s = a.s_m + along_first * (b.s_m - a.s_m)
            second_s = c.s_m + along_second * (d.s_m - c.s_m)
            lower, upper = (first_s, second_s) if first_z <= second_z else (second_s, first_s)
            crossings.append({"lower_station_m": lower, "upper_station_m": upper,
                              "centerline_clearance_m": abs(second_z - first_z)})
    return crossings


def _bay_clearances(road: MountainRoad, parked_lateral_m: float) -> dict:
    entry, center, exit_station = _BAY_TEST_RANGE_M
    parked = _at_road_point(road.at(center), parked_lateral_m, TIANMEN_TRUCK, reverse=True)
    parked_body = _footprint(parked)
    distance, edge_margin = float("inf"), float("inf")
    spacing = 0.5
    for index in range(round((exit_station - entry) / spacing) + 1):
        s_m = entry + index * spacing
        passing = _at_road_point(road.at(s_m), _BAY_PASS_LATERAL_M, TIANMEN_TRUCK)
        passing_body = _footprint(passing)
        for truck, body in ((parked, parked_body), (passing, passing_body)):
            if _road_contact(road, body, near_station_m=truck.s_m) is not None:
                raise ValueError("A graybox bay test truck straddles a paved edge")
            for x_m, y_m in body:
                projection = road.project(x_m, y_m, near_station_m=truck.s_m)
                right, left = road.bounds(projection.point.s_m)
                edge_margin = min(edge_margin, projection.lateral_m - right, left - projection.lateral_m)
        distance = min(distance, _vehicle_clearance(parked_body, passing_body))
    if distance < 0.5:
        raise ValueError("Graybox bay does not allow two truck envelopes to pass")
    return {"bay_min_truck_clearance_m": distance, "bay_min_road_edge_margin_m": edge_margin,
            "bay_clearance_sample_spacing_m": spacing, "bay_parked_lateral_m": parked_lateral_m,
            "bay_passing_lateral_m": _BAY_PASS_LATERAL_M, "truck_length_m": TIANMEN_TRUCK.length_m,
            "truck_width_m": TIANMEN_TRUCK.width_m, "truck_wheelbase_m": TIANMEN_TRUCK_WHEELBASE_M,
            "truck_rear_axle_to_center_m": TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M,
            "truck_turn_radius_m": TIANMEN_TRUCK_TURN_RADIUS_M, "truck_wheel_radius_m": TIANMEN_TRUCK_WHEEL_RADIUS_M}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="directory for the GLB and import manifest")
    output_dir = parser.parse_args(argv).output_dir

    scene, short_run = build_delivery("short", ai_truck=None)
    road = scene.road
    first_point = road.samples[0]
    origin = first_point.x_m, first_point.y_m, first_point.z_m
    bays = [{"route": route.key, "center_m": route.bay_center_m,
             "zone_m": route.bay_zone} for route in DELIVERY_ROUTES]
    pads = [{"id": route.key, "name": route.start_label, "station_m": route.start_m,
             "zone_m": route.station_zone(worksite=False)} for route in DELIVERY_ROUTES]
    summit = DELIVERY_ROUTES[0].end_m
    pads.append({"id": "worksite", "name": "山顶工程站", "station_m": summit, "zone_m": short_run.destination_zone("A")})

    bay_entry, bay_center, bay_exit = _BAY_TEST_RANGE_M
    bay_right, _ = road.bounds(bay_center)
    bay_seam = -road.at(bay_center).width_m / 2
    parked_lateral_m = (bay_right + bay_seam) / 2
    start_points = (
        ("Start", pads[2]["station_m"], PLAYER_LATERAL_M, False),
        ("Middle", pads[1]["station_m"], PLAYER_LATERAL_M, False),
        ("Short", pads[0]["station_m"], PLAYER_LATERAL_M, False),
        ("Hairpin", 5348.0, PLAYER_LATERAL_M, False),
        ("BayTest", 5610.0, _BAY_PASS_LATERAL_M, False),
        ("BayParked", bay_center, parked_lateral_m, True),
        ("BayEntry", bay_entry, _BAY_PASS_LATERAL_M, False),
        ("BayPass", bay_center, _BAY_PASS_LATERAL_M, False),
        ("BayExit", bay_exit, _BAY_PASS_LATERAL_M, False),
        ("Summit", summit, -PLAYER_LATERAL_M, True),
        ("GuardrailTest", 5380.0, PLAYER_LATERAL_M, False),
        ("ValleyEdgeTest", 5406.0, PLAYER_LATERAL_M, False),
        *((f"HairpinSweep{index:02d}", s_m, PLAYER_LATERAL_M, False)
          for index, s_m in enumerate(HAIRPIN_SWEEP_STATIONS_M, 1)),
    )
    marked_zones = {s_m for feature in (*bays, *pads) for s_m in feature["zone_m"]}
    sections = [_section(road, s_m) for s_m in road.pavement_stations_m]
    spawns = []
    edge_approaches = {"GuardrailTest", "ValleyEdgeTest"}
    for tag, s_m, lateral_m, downhill in start_points:
        section = _section(road, s_m)
        heading = section.point.heading_rad + (pi if downhill else 0.0)
        yaw_deg = degrees(remainder(-heading, 2 * pi))
        if tag in edge_approaches:
            yaw_deg = remainder(yaw_deg + 20.0, 360.0)
        spawns.append({"tag": tag, "station_m": s_m, "lateral_m": lateral_m,
                       "position_cm": _to_unreal(_relative(section.position(lateral_m), origin)),
                       "yaw_deg": yaw_deg})

    ground = _Ground.from_dem(scene.terrain)
    pavement, rails, markings, protected = _road_meshes(ground, sections, road, marked_zones)
    river = _river_mesh(ground, scene.watercourse)
    barriers = _inboard_barriers(rails, ground, sections, road, [pad["zone_m"] for pad in pads])
    wall = _walls(ground, sections, road, scene.stream_crossings_m)
    shoulder, shoulder_intervals, shoulder_embed = _inboard_shoulder(ground, sections, pavement, scene.stream_crossings_m)
    meshes = pavement, ground.mesh(), rails, wall, shoulder, river, markings, _distant_terrain(scene.terrain)
    # Sample at road center and both outer edges against the generated terrain triangles.
    clearance = min(z_m - ground.elevation(x_m, y_m) for section in sections
                    for x_m, y_m, z_m in (*section.edges(), section.position()))
    bridge_clearance = min(road.at(s_m).z_m - _nearest_water_z(road.at(s_m), scene.watercourse)
                           for s_m in scene.stream_crossings_m)
    stacked = _stacked_crossings(road)
    if clearance < 0.25 or bridge_clearance < 2.0:
        raise ValueError("Terrain or water did not stay clear of the graybox road")
    if not stacked or min(crossing["centerline_clearance_m"] for crossing in stacked) < 6.0:
        raise ValueError("The Tianmen stacked road crossing lacks vertical clearance")
    manifest = {
        "schema_version": 1, "origin_rover_m": origin, "length_m": road.length_m,
        "coordinate_system": {"road_samples": "absolute Rover XYZ Z-up metres",
                              "glb": "local glTF X/Z/-Y metres", "spawns": "local Unreal X/-Y/Z centimetres"},
        "meshes": [{"name": mesh.name, "collision": mesh.collision, "triangles": len(mesh.triangles)} for mesh in meshes],
        "road_samples": [{"s_m": section.point.s_m, "center_m": section.position(),
                          "right_m": section.edges()[0], "left_m": section.edges()[1]} for section in sections],
        "overview_points_cm": _overview_points(pavement, river, origin),
        "stations": pads, "bays": bays, "spawns": spawns, "stream_crossings_m": scene.stream_crossings_m,
        "guardrail_gaps_m": road.guardrail_gaps_m, "guardrail_intervals_m": protected,
        "inboard_barrier_intervals_m": barriers,
        "inboard_shoulder_intervals_m": shoulder_intervals,
        "qa": {"terrain_grid_step_m": ground.spacing_m, "min_road_terrain_clearance_m": clearance,
               "min_bridge_water_clearance_m": bridge_clearance, "stacked_crossings": stacked,
               "inboard_shoulder_min_terrain_embed_m": shoulder_embed, "inboard_shoulder_pavement_overlaps": 0,
               **_bay_clearances(road, parked_lateral_m)},
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    _glb(output_dir / f"{_STEM}.glb", meshes, origin)
    (output_dir / f"{_STEM}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8",
    )
    print(f"Exported {road.length_m:.2f} m Tianmen graybox to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
