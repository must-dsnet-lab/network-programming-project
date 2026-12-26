"""Shared geometry used by the Tianmen deliveries and the UE road exporter.

Build the cut terrain, raised edges and shoulder triangles once per process.
Keep the result read-only: vehicle input, health and rail impacts live in each
simulation separately. All units are metres in the Rover coordinate system.
"""

from collections import defaultdict
from dataclasses import dataclass
from math import ceil, floor, hypot

from rover.core.mountain_road import MountainRoad, RoadBoundary, RoadPoint, RoadSupport
from rover.core.tianmen_scene import TIANMEN_TRUCK_WHEEL_RADIUS_M, TianmenScene, TianmenTerrain, Vec3


BRIDGE_HALF_SPAN_M = 5.0
RAIL_WIDTH_M = 0.16
WALL_FOOT_M = 0.30
_INDEX_CELL_M = 8.0
_TERRAIN_STEP_M = 4.0
_ROAD_CUT_M = 0.85
_RIVER_HALF_WIDTH_M = 1.75
_INBOARD_BENCH_M = 1.1
_INBOARD_FILL_M = 3.0
_INBOARD_TAPER_M = 5.0
_TERRAIN_EMBED_M = 0.12
type Quad = tuple[Vec3, Vec3, Vec3, Vec3]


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


def _normal(a: Vec3, b: Vec3, c: Vec3) -> Vec3:
    u_x, u_y, u_z = (b[i] - a[i] for i in range(3))
    v_x, v_y, v_z = (c[i] - a[i] for i in range(3))
    return u_y * v_z - u_z * v_y, u_z * v_x - u_x * v_z, u_x * v_y - u_y * v_x


def _section(road: MountainRoad, s_m: float) -> _CrossSection:
    return _CrossSection(road.at(s_m), *road.bounds(s_m))


def _river_edges(centerline: tuple[Vec3, ...]) -> list[tuple[Vec3, Vec3]]:
    edges = []
    for index, (x_m, y_m, z_m) in enumerate(centerline):
        first = centerline[max(0, index - 1)]
        last = centerline[min(index + 1, len(centerline) - 1)]
        dx, dy = last[0] - first[0], last[1] - first[1]
        scale = _RIVER_HALF_WIDTH_M / hypot(dx, dy)
        edges.append(((x_m + dy * scale, y_m - dx * scale, z_m), (x_m - dy * scale, y_m + dx * scale, z_m)))
    return edges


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


def _overlap_xy(first: tuple, second: tuple) -> bool:
    # Convex CCW polygons can share an edge without overlapping their interiors.
    for boundary, other in ((first, second), (second, first)):
        for a, b in zip(boundary, (*boundary[1:], boundary[0])):
            if all((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) <= 1e-8 for p in other):
                return False
    return True


class _PavementIndex:
    def __init__(self, pavement: list[Quad]) -> None:
        self.triangles = [triangle for a, b, c, d in pavement for triangle in ((a, b, c), (a, c, d))]
        self.bounds = []
        for triangle in self.triangles:
            xs, ys, _ = zip(*triangle)
            self.bounds.append((min(xs), max(xs), min(ys), max(ys)))
        self.cells: dict[tuple[int, int], list[int]] = defaultdict(list)
        for index, triangle in enumerate(self.triangles):
            for cell in self._cells(triangle):
                self.cells[cell].append(index)

    @staticmethod
    def _cells(points: tuple[Vec3, ...]):
        cell_size = _INDEX_CELL_M
        xs, ys, _ = zip(*points)
        for x in range(floor(min(xs) / cell_size), floor(max(xs) / cell_size) + 1):
            for y in range(floor(min(ys) / cell_size), floor(max(ys) / cell_size) + 1):
                yield x, y

    def overlaps(self, triangle: tuple[Vec3, ...]) -> bool:
        candidates = {index for cell in self._cells(triangle) for index in self.cells.get(cell, ())}
        xs, ys, _ = zip(*triangle)
        left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
        for index in candidates:
            x0, x1, y0, y1 = self.bounds[index]
            if x1 >= left and x0 <= right and y1 >= bottom and y0 <= top:
                if _overlap_xy(triangle, self.triangles[index]):
                    return True
        return False


def _inboard_shoulder(ground: _Ground, sections: list[_CrossSection], pavement: list[Quad],
                      crossings: tuple[float, ...]) -> tuple[list[tuple[Quad, Quad] | None], list[tuple[float, float]], float]:
    shoulder = [None] * (len(sections) - 1)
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
            shoulder[first + index] = inner, outer
            min_embed = min(min_embed, *(embed(a, b, t) for t in ground.edge_breakpoints(a, b)))

    return shoulder, intervals, min_embed


def _inboard_barriers(ground: _Ground, sections: list[_CrossSection], road: MountainRoad,
                      pads: list[tuple[float, float]]) -> list[tuple[int, int]]:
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
        intervals.append((first, last))
    return intervals


def _height(quad: Quad, x: float, y: float) -> float | None:
    """Interpolate the two actual mesh triangles, split along a-c."""
    a, b, c, d = quad
    dx, dy = x - a[0], y - a[1]
    cx, cy = c[0] - a[0], c[1] - a[1]
    cross = dx * cy - dy * cx
    other = b if cross >= 0 else d
    ux, uy = other[0] - a[0], other[1] - a[1]
    det = ux * cy - uy * cx
    along = (ux * dy - uy * dx) / det
    across = cross / det
    if along < -1e-7 or across < -1e-7 or along + across > 1.0000001:
        return None
    return a[2] + along * (c[2] - a[2]) + across * (other[2] - a[2])


@dataclass(frozen=True)
class TianmenSurface:
    ground: _Ground
    sections: list[_CrossSection]
    pavement: list[Quad]
    barrier_spans: list[tuple[int, int]]
    left_wall: tuple[bool, ...]
    shoulders: list[tuple[Quad, Quad] | None]
    shoulder_intervals: list[tuple[float, float]]
    shoulder_embed: float
    _fill_cells: dict[tuple[int, int], list[Quad]]

    @classmethod
    def build(cls, scene: TianmenScene, pads: list[tuple[float, float]]) -> "TianmenSurface":
        road = scene.road
        ground = _Ground.from_dem(scene.terrain)
        sections = [_section(road, s) for s in road.pavement_stations_m]
        pavement = []
        for start, end in zip(sections, sections[1:]):
            a, b = start.edges()
            d, c = end.edges()
            pavement.append((a, d, c, b))
            ground.cap_under((a, d, c, b), min(a[2], d[2]) - _ROAD_CUT_M)
        river = _river_edges(scene.watercourse)
        for (a, b), (d, c) in zip(river, river[1:]):
            ground.cap_under((a, d, c, b), min(a[2], d[2]) - 0.45)
        barriers = _inboard_barriers(ground, sections, road, pads)
        left_wall = [False] * len(pavement)
        for first, last in barriers:
            left_wall[first:last] = [True] * (last - first)
        shoulders, intervals, embed = _inboard_shoulder(ground, sections, pavement, scene.stream_crossings_m)
        # An airborne vehicle may no longer project to the strip it left.
        # The export specifically excludes fill over a lower deck.
        cells = defaultdict(list)
        for strip in shoulders:
            if strip:
                for quad in strip:
                    for cell in _PavementIndex._cells(quad):
                        cells[cell].append(quad)
        return cls(ground, sections, pavement, barriers, tuple(left_wall), shoulders,
                   intervals, embed, dict(cells))

    def terrain_height_at(self, x: float, y: float) -> float | None:
        try:
            height = self.ground.elevation(x, y)
        except ValueError:
            return None
        for quad in self._fill_cells.get((floor(x / _INDEX_CELL_M), floor(y / _INDEX_CELL_M)), ()):
            z = _height(quad, x, y)
            if z is not None and z > height:
                height = z
        return height

    def touches_barrier(self, i: int, footprint: tuple, *, left: bool) -> bool:
        """Reject a nose passing the outside of a short wall or rail end."""
        start, end = self.sections[i], self.sections[i + 1]
        a, b, c, d = self.pavement[i]
        if left:
            obstacle = (d, c, end.position(end.left_m + WALL_FOOT_M), start.position(start.left_m + WALL_FOOT_M))
        else:
            obstacle = (start.position(start.right_m - RAIL_WIDTH_M), end.position(end.right_m - RAIL_WIDTH_M), b, a)
        return _overlap_xy(obstacle, footprint)

    def hillside(self, i: int, xy: tuple[float, float], inward: tuple[float, float]) -> RoadBoundary | None:
        """An exposed bank must rise to axle height to block the body.

        Test the truck's clipped perimeter, not the pavement limit. Only
        sample the local contact normal when the vehicle is near a bank.
        """
        x, y = xy
        pair = self.shoulders[i]
        if pair and _height(pair[0], x, y) is not None:
            return None
        height = self.terrain_height_at(x, y)
        if height is None:
            return None
        start, end = self.sections[i].point, self.sections[i + 1].point
        _, _, b, a = self.pavement[i]
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = min(1.0, max(0.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
        above = start.z_m + t * (end.z_m - start.z_m) + TIANMEN_TRUCK_WHEEL_RADIUS_M - height
        if above > 0.25:
            return None
        eps = 0.01
        probes = (self.terrain_height_at(x - eps, y), self.terrain_height_at(x + eps, y),
                  self.terrain_height_at(x, y - eps), self.terrain_height_at(x, y + eps))
        if None not in probes:
            nx, ny = probes[0] - probes[1], probes[2] - probes[3]
            length = hypot(nx, ny)
            if length > 1e-6:
                inward = nx / length, ny / length
                above *= 2 * eps / length
        return RoadBoundary(above, inward, "rock_wall", xy, start.s_m + t * (end.s_m - start.s_m))

    def support_at(self, i: int, x: float, y: float, station: float) -> RoadSupport:
        height = _height(self.pavement[i], x, y)
        if height is not None:
            return RoadSupport("pavement", height, station)
        strip = self.shoulders[i]
        if strip is not None:
            bench, slope = strip
            # The inner bench is load-bearing. The outer earthwork drops
            # towards the DEM, and is only driveable on gentle grades.
            height = _height(bench, x, y)
            if height is not None:
                return RoadSupport("shoulder", height, station)
            height = _height(slope, x, y)
            if height is not None:
                a, b, c, d = slope
                # A 1:2 embankment or gentler can carry the wheel. Beyond
                # this it is a landing surface, not an invisible hard stop.
                other = b if (x - a[0]) * (c[1] - a[1]) >= (y - a[1]) * (c[0] - a[0]) else d
                nx, ny, nz = _normal(a, other, c)
                if hypot(nx, ny) <= 0.5 * abs(nz):
                    return RoadSupport("terrain", height, station)
        return RoadSupport("open", None, station)
