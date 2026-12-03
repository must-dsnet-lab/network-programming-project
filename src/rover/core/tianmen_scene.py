"""Local-metre geometry for the upper Tianmen Mountain road scene."""

from dataclasses import dataclass
from functools import cache
from math import atan2, ceil, cos, hypot, radians, remainder, tau

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.tianmen_alignment import ROAD_SURVEY, WATERCOURSE_SURVEY
from rover.core.tianmen_elevation import ELEVATIONS_M, ORIGIN_LAT, ORIGIN_LON, STEP_LAT, STEP_LON


type Vec2 = tuple[float, float]
type Vec3 = tuple[float, float, float]

_START_LAT, _START_LON, _START_ELEVATION = ROAD_SURVEY[0]
_METRES_PER_DEGREE = 111_195.0
_METRES_PER_LON_DEGREE = _METRES_PER_DEGREE * cos(radians(_START_LAT))


@dataclass(frozen=True)
class TianmenTerrain:
    x0_m: float
    y0_m: float
    spacing_m: float
    heights_m: tuple[tuple[float, ...], ...]


@dataclass(frozen=True)
class TianmenScene:
    road: MountainRoad
    terrain: TianmenTerrain
    watercourse: tuple[Vec3, ...]
    stream_crossings_m: tuple[float, ...]


def _local_xy(lat: float, lon: float) -> Vec2:
    return (lon - _START_LON) * _METRES_PER_LON_DEGREE, (lat - _START_LAT) * _METRES_PER_DEGREE


def _road() -> MountainRoad:
    survey = [(*_local_xy(lat, lon), elevation - _START_ELEVATION) for lat, lon, elevation in ROAD_SURVEY]
    lengths = [hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(survey, survey[1:])]
    directions = [((b[0] - a[0]) / length, (b[1] - a[1]) / length)
                  for a, b, length in zip(survey, survey[1:], lengths)]
    tangents = [directions[0]]
    for incoming, outgoing in zip(directions, directions[1:]):
        tangents.append(tuple((a + b) / 2 for a, b in zip(incoming, outgoing)))
    tangents.append(directions[-1])

    # Interpolate the measured alignment with shared tangents. Near a tight
    # reversal the averaged tangent is short, keeping the curve close to the survey.
    vertices = [survey[0]]
    for index, (a, b, length) in enumerate(zip(survey, survey[1:], lengths)):
        count = ceil(length / 3.0)
        for step in range(1, count + 1):
            t = step / count
            xy = tuple(
                a[k] + (b[k] - a[k]) * t * t * (3.0 - 2.0 * t)
                + length * t * (1.0 - t) * ((1.0 - t) * tangents[index][k] - t * tangents[index + 1][k])
                for k in (0, 1)
            )
            vertices.append((*xy, a[2] + (b[2] - a[2]) * t))

    stations = [0.0]
    for first, second in zip(vertices, vertices[1:]):
        stations.append(stations[-1] + hypot(second[0] - first[0], second[1] - first[1]))
    headings = [atan2(b[1] - a[1], b[0] - a[0]) for a, b in zip(vertices, vertices[1:])]
    points = []
    for index, (station, vertex) in enumerate(zip(stations, vertices)):
        before = headings[max(0, index - 1)]
        after = headings[min(index, len(headings) - 1)]
        turn = remainder(after - before, tau)
        heading = before + turn / 2.0
        # Road-edge survey is pending. Reserve modest bend room and widen
        # the flat apron at the plaza for the preview truck.
        width = 6.5 + min(1.5, abs(turn) * 5.0)
        apron = max(0.0, min(1.0, (station - stations[-1] + 100.0) / 65.0))
        width += (26.0 - width) * apron * apron * (3.0 - 2.0 * apron)
        points.append(RoadPoint(station, *vertex, heading, width))
    return MountainRoad(tuple(points), 0.0, 0.0, _bay_extra_width_m=0.0)


def _dem_height(x_m: float, y_m: float) -> float:
    lon = _START_LON + x_m / _METRES_PER_LON_DEGREE
    lat = _START_LAT + y_m / _METRES_PER_DEGREE
    x = min(len(ELEVATIONS_M[0]) - 1, max(0.0, (lon - ORIGIN_LON) / STEP_LON))
    y = min(len(ELEVATIONS_M) - 1, max(0.0, (lat - ORIGIN_LAT) / STEP_LAT))
    ix, iy = min(int(x), len(ELEVATIONS_M[0]) - 2), min(int(y), len(ELEVATIONS_M) - 2)
    tx, ty = x - ix, y - iy
    low, high = ELEVATIONS_M[iy:iy + 2]
    bottom = low[ix] * (1.0 - tx) + low[ix + 1] * tx
    top = high[ix] * (1.0 - tx) + high[ix + 1] * tx
    return bottom * (1.0 - ty) + top * ty - _START_ELEVATION


def _crossing_fraction(a: Vec2, b: Vec2, c: Vec2, d: Vec2) -> float | None:
    ab_x, ab_y = b[0] - a[0], b[1] - a[1]
    cd_x, cd_y = d[0] - c[0], d[1] - c[1]
    determinant = ab_x * cd_y - ab_y * cd_x
    if abs(determinant) < 1e-8:
        return None
    dx, dy = c[0] - a[0], c[1] - a[1]
    road_fraction = (dx * cd_y - dy * cd_x) / determinant
    stream_fraction = (dx * ab_y - dy * ab_x) / determinant
    if 0.0 <= road_fraction <= 1.0 and 0.0 <= stream_fraction <= 1.0:
        return road_fraction
    return None


def _stream(road: MountainRoad) -> tuple[tuple[Vec3, ...], tuple[float, ...]]:
    bank = [_local_xy(lat, lon) for lat, lon in WATERCOURSE_SURVEY]
    crossings = []
    for a, b in zip(road.samples, road.samples[1:]):
        for c, d in zip(bank, bank[1:]):
            fraction = _crossing_fraction((a.x_m, a.y_m), (b.x_m, b.y_m), c, d)
            if fraction is not None:
                station = a.s_m + fraction * (b.s_m - a.s_m)
                if not crossings or station - crossings[-1] > 6.0:
                    crossings.append(station)
    decks = [road.at(station) for station in crossings]

    xy = [bank[0]]
    for (ax, ay), (bx, by) in zip(bank, bank[1:]):
        count = ceil(hypot(bx - ax, by - ay) / 5.0)
        for index in range(1, count + 1):
            xy.append((ax + (bx - ax) * index / count, ay + (by - ay) * index / count))
    heights = []
    for x, y in xy:
        elevation = _dem_height(x, y) - 1.0
        for deck in decks:
            distance = hypot(x - deck.x_m, y - deck.y_m)
            if distance < 35.0:
                elevation = min(elevation, deck.z_m - 4.0 + 0.25 * distance)
        heights.append(elevation)

    # The watercourse runs from the plaza side down toward the north edge.
    for index in range(len(heights) - 2, -1, -1):
        heights[index] = min(heights[index], heights[index + 1])
    # Feather bridge cuts into the coarse DEM along the channel, avoiding
    # artificial vertical faces at the edge of the constrained samples.
    for index, (low, high) in enumerate(zip(xy, xy[1:]), start=1):
        distance = hypot(high[0] - low[0], high[1] - low[1])
        heights[index] = min(heights[index], heights[index - 1] + 1.25 * distance)
    return tuple((*point, z) for point, z in zip(xy, heights)), tuple(crossings)


def _terrain(road: MountainRoad, stream: tuple[Vec3, ...]) -> TianmenTerrain:
    footprint = [(p.x_m, p.y_m) for p in road.samples] + [(x, y) for x, y, _ in stream]
    xs, ys = zip(*footprint)
    spacing = 20.0
    margin = 105.0
    x0, y0 = min(xs) - margin, min(ys) - margin
    columns, rows = (ceil((max(axis) - min(axis) + 2 * margin) / spacing) + 1 for axis in (xs, ys))
    grid = []
    for row in range(rows):
        line = []
        for column in range(columns):
            x, y = x0 + column * spacing, y0 + row * spacing
            elevation = _dem_height(x, y)
            center = road.project(x, y).point
            distance = hypot(x - center.x_m, y - center.y_m)
            road_influence = max(0.0, min(1.0, (27.0 - distance) / 18.0))
            elevation += (center.z_m - 1.5 - elevation) * road_influence

            stream_z = 0.0
            shortest = 24.0
            for river_x, river_y, river_z in stream:
                distance = hypot(x - river_x, y - river_y)
                if distance < shortest:
                    shortest, stream_z = distance, river_z
            if shortest < 24.0:
                elevation = min(elevation, stream_z - 0.7 + shortest * 0.72)
            line.append(elevation)
        grid.append(tuple(line))
    return TianmenTerrain(x0, y0, spacing, tuple(grid))


@cache
def tianmen_scene() -> TianmenScene:
    road = _road()
    watercourse, crossings = _stream(road)
    return TianmenScene(road, _terrain(road, watercourse), watercourse, crossings)
