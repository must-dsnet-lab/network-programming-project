"""Local-metre geometry for the upper Tianmen Mountain road scene."""

from dataclasses import dataclass, replace
from functools import cache
from math import atan2, ceil, cos, hypot, radians, remainder, sin, tau

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import MountainSimulation, TruckDimensions
from rover.core.tianmen_alignment import ROAD_SURVEY, WATERCOURSE_SURVEY
from rover.core.tianmen_curves import round_tianmen_curves, smooth_tianmen_hairpins
from rover.core.tianmen_elevation import ELEVATIONS_M, ORIGIN_LAT, ORIGIN_LON, STEP_LAT, STEP_LON


type Vec2 = tuple[float, float]
type Vec3 = tuple[float, float, float]

_START_LAT, _START_LON, _START_ELEVATION = ROAD_SURVEY[0]
_METRES_PER_DEGREE = 111_195.0
_METRES_PER_LON_DEGREE = _METRES_PER_DEGREE * cos(radians(_START_LAT))
# TwinTruck in TianmenDriveModel.h, converted from cm. The effective rear
# axle is the midpoint of the two fixed axles, measured from the body centre.
TIANMEN_TRUCK = TruckDimensions(8.557013511657715, 2.53940486907959)
TIANMEN_TRUCK_TURN_RADIUS_M = 7.4
TIANMEN_TRUCK_WHEELBASE_M = 4.83115
TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M = (218.435 - 17.282915115356445) / 100
TIANMEN_TRUCK_WHEEL_RADIUS_M = 0.55915
_ROAD_WIDTH_M = 6.8

# Golden Dragon XML6700 reference geometry and a 6.5 t loaded configuration.
# The rear-axle turn radius is a practice-mode calibration, not an OEM value.
TIANMEN_COACH = TruckDimensions(7.045, 2.05)
TIANMEN_COACH_FRONT_OVERHANG_M = 1.135
TIANMEN_COACH_REAR_OVERHANG_M = 1.975
TIANMEN_COACH_WHEELBASE_M = 3.935
_COACH_TURN_RADIUS_M = 5.6
_COACH_EMPTY_MASS_KG = 4500.0
_COACH_PAYLOAD_MASS_KG = 2000.0
_COACH_ROAD_WIDTH_M = 6.0

# The original survey fit defines the map, including every station and
# crossing. Changing a vehicle must never rescale this coordinate system.
TIANMEN_TRUCK_ALIGNMENT_SCALE = 5.275 / 3.935
_TIANMEN_ROAD_WIDTH_SCALE = 2.60 / 2.05


@dataclass(frozen=True)
class TianmenTerrain:
    x0_m: float
    y0_m: float
    spacing_m: float
    heights_m: tuple[tuple[float, ...], ...]
    perimeter_rings: tuple[tuple[Vec3, ...], ...] = ()


@dataclass(frozen=True)
class TianmenScene:
    road: MountainRoad
    terrain: TianmenTerrain
    watercourse: tuple[Vec3, ...]
    stream_crossings_m: tuple[float, ...]
    coach: bool = False

    def driving_simulation(
        self, *, loaded: bool = True, start_station_m: float | None = None, recoverable_road_contacts: bool = True,
    ) -> MountainSimulation:
        if self.coach:
            return MountainSimulation(
                self.road, small_truck=False, loaded=loaded, start_station_m=start_station_m,
                turn_radius_m=_COACH_TURN_RADIUS_M, wheelbase_m=TIANMEN_COACH_WHEELBASE_M,
                rear_axle_to_center_m=TIANMEN_COACH.length_m / 2 - TIANMEN_COACH_REAR_OVERHANG_M,
                automatic_low_range=True, recoverable_road_contacts=recoverable_road_contacts,
                dimensions=TIANMEN_COACH, empty_mass_kg=_COACH_EMPTY_MASS_KG, payload_mass_kg=_COACH_PAYLOAD_MASS_KG,
            )
        return MountainSimulation(
            self.road, small_truck=False, loaded=loaded, start_station_m=start_station_m,
            turn_radius_m=TIANMEN_TRUCK_TURN_RADIUS_M, wheelbase_m=TIANMEN_TRUCK_WHEELBASE_M,
            rear_axle_to_center_m=TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, automatic_low_range=True,
            recoverable_road_contacts=recoverable_road_contacts, dimensions=TIANMEN_TRUCK,
        )


def _local_xy(lat: float, lon: float) -> Vec2:
    return (lon - _START_LON) * _METRES_PER_LON_DEGREE, (lat - _START_LAT) * _METRES_PER_DEGREE


def _road(width_m: float) -> MountainRoad:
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
        # Road-edge survey is pending. Use a consistent road width and a
        # wider apron at the plaza.
        apron = max(0.0, min(1.0, (station - stations[-1] + 100.0) / 65.0))
        width = width_m + (26.0 - width_m) * apron * apron * (3.0 - 2.0 * apron)
        points.append(RoadPoint(station, *vertex, heading, width))
    road = MountainRoad(tuple(points), 0.0, 0.0, _bay_extra_width_m=0.0)
    surveyed_profile = replace(road, samples=_smooth_overpass_approach(road, road.samples))
    return replace(road, samples=round_tianmen_curves(surveyed_profile))


def _smooth_overpass_approach(road: MountainRoad, points: tuple[RoadPoint, ...]) -> tuple[RoadPoint, ...]:
    # Spread the sampled grade spike across the approach between the two decks.
    # Match the survey elevations and slopes at either end of the adjustment.
    start, end = road.at(3258), road.at(3352)
    span = end.s_m - start.s_m
    start_grade = road.at(start.s_m + 0.5).z_m - road.at(start.s_m - 0.5).z_m
    end_grade = road.at(end.s_m + 0.5).z_m - road.at(end.s_m - 0.5).z_m
    blend_m = 8.0
    rise_m = end.z_m - start.z_m
    grade = (rise_m - (start_grade + end_grade) * blend_m / 2) / (span - blend_m)

    def blended_distance(distance: float) -> float:
        length = min(distance, blend_m)
        return length * (1.0 - length / (2 * blend_m))

    result = []
    for point in points:
        if start.s_m < point.s_m < end.s_m:
            distance = point.s_m - start.s_m
            rise = grade * distance
            rise += (start_grade - grade) * blended_distance(distance)
            rise += (end_grade - grade) * (blend_m / 2 - blended_distance(span - distance))
            point = replace(point, z_m=start.z_m + rise)
        result.append(point)
    return tuple(result)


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
    heights = tuple(grid)
    return TianmenTerrain(x0, y0, spacing, heights, _terrain_perimeter(x0, y0, spacing, heights))


def _terrain_perimeter(
    x0: float, y0: float, spacing: float, heights: tuple[tuple[float, ...], ...],
) -> tuple[tuple[Vec3, ...], ...]:
    rows, columns = len(heights) - 1, len(heights[0]) - 1
    outline = (
        *((0, column) for column in range(columns)),
        *((row, columns) for row in range(rows)),
        *((rows, column) for column in range(columns, 0, -1)),
        *((row, 0) for row in range(rows, 0, -1)),
    )
    boundary = tuple((x0 + col * spacing, y0 + row * spacing, heights[row][col]) for row, col in outline)
    center_x, center_y = x0 + columns * spacing / 2, y0 + rows * spacing / 2
    rays = []
    for x, y, _ in boundary:
        angle = atan2(y - center_y, x - center_x)
        reach = 1.0 + 0.10 * sin(3 * angle + 0.9) + 0.06 * cos(5 * angle - 0.4)
        rays.append((x, y, reach * cos(angle), reach * sin(angle)))

    # Keep measured terrain around the route. Beyond the DEM, carry its edge
    # slope into a broad, synthetic mountain horizon with progressively larger cells.
    rings = [boundary]
    for index, distance in enumerate((68.0, 148.0, 240.0, 395.0, 660.0, 1_100.0, 1_900.0, 3_250.0, 5_500.0)):
        if index in (1, 3, 5, 7):
            rays = rays[::2]
        ring = []
        for x, y, dx, dy in rays:
            outside_x, outside_y = x + distance * dx, y + distance * dy
            ring.append((outside_x, outside_y, _outer_terrain_height(outside_x, outside_y)))
        rings.append(tuple(ring))
    return tuple(rings)


def _outer_terrain_height(x: float, y: float) -> float:
    west, south = _local_xy(ORIGIN_LAT, ORIGIN_LON)
    east, north = _local_xy(ORIGIN_LAT + (len(ELEVATIONS_M) - 1) * STEP_LAT,
                            ORIGIN_LON + (len(ELEVATIONS_M[0]) - 1) * STEP_LON)
    edge_x = max(west, min(east, x))
    edge_y = max(south, min(north, y))
    edge_z = _dem_height(edge_x, edge_y)
    distance = hypot(x - edge_x, y - edge_y)
    if distance == 0.0:
        return edge_z
    inward_x, inward_y = (edge_x - x) / distance, (edge_y - y) / distance
    grade = (edge_z - _dem_height(edge_x + 30.0 * inward_x, edge_y + 30.0 * inward_y)) / 30.0
    grade = max(-0.7, min(0.7, grade))
    continuation = edge_z + grade * distance / (1.0 + distance / 150.0)
    hills = (125.0 + 195.0 * sin(x / 580.0 + y / 850.0 + 1.2)
             + 92.0 * sin(x / 325.0 - y / 720.0) + 44.0 * sin(x / 250.0 + y / 255.0 + 0.7))
    blend = min(1.0, distance / 690.0)
    blend *= blend * (3.0 - 2.0 * blend)
    return continuation + (hills - continuation) * blend


def _scaled_truck_scene(reference: TianmenScene) -> TianmenScene:
    scale = TIANMEN_TRUCK_ALIGNMENT_SCALE

    def scale_position(point: Vec3) -> Vec3:
        x, y, z = point
        return x * scale, y * scale, z * scale

    # Scaling all three axes keeps the grade and the road/terrain intersections.
    samples = tuple(
        replace(point, s_m=point.s_m * scale, x_m=point.x_m * scale, y_m=point.y_m * scale,
                z_m=point.z_m * scale, width_m=point.width_m * _TIANMEN_ROAD_WIDTH_SCALE)
        for point in reference.road.samples
    )
    terrain = reference.terrain
    return TianmenScene(
        road=replace(reference.road, samples=samples),
        terrain=TianmenTerrain(
            x0_m=terrain.x0_m * scale, y0_m=terrain.y0_m * scale, spacing_m=terrain.spacing_m * scale,
            heights_m=tuple(tuple(height * scale for height in row) for row in terrain.heights_m),
            perimeter_rings=tuple(tuple(scale_position(point) for point in ring) for ring in terrain.perimeter_rings),
        ),
        watercourse=tuple(scale_position(point) for point in reference.watercourse),
        stream_crossings_m=tuple(station * scale for station in reference.stream_crossings_m),
    )


@cache
def tianmen_scene(*, coach: bool = False, scaled_truck: bool = False) -> TianmenScene:
    if scaled_truck:
        if coach:
            raise ValueError("The coach and scaled truck are separate Tianmen scene modes.")
        return _scaled_truck_scene(tianmen_scene(coach=True))
    road = _road(_COACH_ROAD_WIDTH_M if coach else _ROAD_WIDTH_M)
    if coach:
        road = smooth_tianmen_hairpins(road)
    watercourse, crossings = _stream(road)
    return TianmenScene(road, _terrain(road, watercourse), watercourse, crossings, coach=coach)
