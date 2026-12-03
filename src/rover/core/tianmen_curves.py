"""Circular arcs and gradual hairpin transitions fitted to the Tianmen survey."""

from dataclasses import dataclass, replace
from math import atan2, ceil, cos, hypot, pi, remainder, sin, sqrt, tau

from rover.core.mountain_road import MountainRoad, RoadPoint


# Each row gives the entry and exit stations on the survey spline, the
# local lateral offset of both tangent points, and the relative allocation
# of tangent length to the second arc. These are scene design measurements.
_CURVES = (
    (232, 262, -3.0, 4.0),
    (365, 416, 1.5, 0.24),
    (625, 674, -1.5, 0.45),
    (732, 761, 4.5, 0.24),
    (879, 942, -6.0, 0.24),
    (1008, 1038, 1.5, 4.0),
    (1308, 1351, 0.0, 0.7),
    (1531, 1560, -3.0, 0.24),
    (2055, 2091, 0.0, 4.0),
    # Separate these contour roads where their surveyed edges met in plan.
    (2128, 2165, 3.8, 1.0),
    (2545, 2569, -3.0, 0.24),
    (2646, 2674, 6.0, 4.0),
    (3083, 3136, -4.5, 4.0),
    (3151, 3169, 0.0, 0.7),
    (3233, 3272, 3.0, 0.24),
    (3285, 3311, 6.0, 4.0),
    (3708, 3738, 3.0, 0.24),
    (3927, 3950, -4.5, 0.24),
)
_TANGENT_TRANSITION_M = 18.0
_ARC_SAMPLE_M = 1.8
# Stations are measured on the original rounded alignment. The endpoints
# anchor the transitions to the surrounding approaches and the central arcs.
_HAIRPIN_TRANSITIONS = (
    (1525.2, 1533.6), (1533.6, 1551.5), (1564.0, 1586.0),
    (3248.5, 3269.5), (3283.6, 3300.3), (3300.3, 3311.0),
)


@dataclass(frozen=True)
class _Arc:
    x_m: float
    y_m: float
    heading_rad: float
    curvature_per_m: float
    length_m: float

    def at(self, distance_m: float) -> tuple[float, float, float]:
        half_turn = self.curvature_per_m * distance_m / 2
        chord = distance_m * (sin(half_turn) / half_turn if half_turn else 1.0)
        bearing = self.heading_rad + half_turn
        return self.x_m + chord * cos(bearing), self.y_m + chord * sin(bearing), bearing + half_turn


def _arc_to(start: RoadPoint, target_x: float, target_y: float, heading: float) -> _Arc:
    dx, dy = target_x - start.x_m, target_y - start.y_m
    distance = hypot(dx, dy)
    cross = cos(heading) * dy - sin(heading) * dx
    dot = cos(heading) * dx + sin(heading) * dy
    curvature = 2 * cross / (distance * distance)
    length = 2 * atan2(cross, dot) / curvature if abs(curvature) > 1e-9 else distance
    return _Arc(start.x_m, start.y_m, heading, curvature, length)


def _biarc(start: RoadPoint, end: RoadPoint, ratio: float) -> tuple[_Arc, _Arc]:
    """Join two oriented points using two arcs with a shared tangent."""
    u_x, u_y = cos(start.heading_rad), sin(start.heading_rad)
    v_x, v_y = cos(end.heading_rad), sin(end.heading_rad)
    dx, dy = end.x_m - start.x_m, end.y_m - start.y_m
    chord_squared = dx * dx + dy * dy
    along = dx * (u_x + ratio * v_x) + dy * (u_y + ratio * v_y)
    across = max(0.0, 2 * ratio * (1 - u_x * v_x - u_y * v_y))
    first_length = chord_squared / (sqrt(along * along + across * chord_squared) + along)
    second_length = ratio * first_length
    total = first_length + second_length
    join_x = (second_length * (start.x_m + first_length * u_x)
              + first_length * (end.x_m - second_length * v_x)) / total
    join_y = (second_length * (start.y_m + first_length * u_y)
              + first_length * (end.y_m - second_length * v_y)) / total
    return _arc_to(start, join_x, join_y, start.heading_rad), _arc_to(end, join_x, join_y, end.heading_rad + pi)


def _arc_samples(road: MountainRoad, start: RoadPoint, end: RoadPoint, ratio: float) -> list[RoadPoint]:
    first, second = _biarc(start, end, ratio)
    route = []
    length = first.length_m + second.length_m
    for arc, leading_m, backwards in ((first, 0.0, False), (second, first.length_m, True)):
        count = ceil(arc.length_m / _ARC_SAMPLE_M)
        for index in range(1, count + 1):
            distance = arc.length_m * index / count
            x, y, heading = arc.at(arc.length_m - distance if backwards else distance)
            # Keep the reported survey height for the equivalent point along
            # the replaced span. Horizontal distance is re-measured below.
            survey_s = start.s_m + (end.s_m - start.s_m) * (leading_m + distance) / length
            route.append(replace(road.at(survey_s), x_m=x, y_m=y, heading_rad=heading + (pi if backwards else 0)))
    route[-1] = end
    return route


def round_tianmen_curves(road: MountainRoad) -> tuple[RoadPoint, ...]:
    def shifted(station: float, lateral: float) -> RoadPoint:
        point = road.at(station)
        x, y = point.offset_xy(lateral)
        return replace(point, x_m=x, y_m=y)

    survey = [road.samples[0]]
    last_station = 0.0
    transition_pending = False
    for index, (entry, exit_station, lateral, ratio) in enumerate(_CURVES):
        before = entry - _TANGENT_TRANSITION_M if lateral else entry
        enter = shifted(entry, lateral)
        leave = shifted(exit_station, lateral)
        if transition_pending:
            # Closely spaced bends share one tangent connection.
            survey.extend(_arc_samples(road, survey[-1], enter, 1.0))
        else:
            survey.extend(point for point in road.samples if last_station < point.s_m < before)
            survey.append(road.at(before))
            if lateral:
                survey.extend(_arc_samples(road, survey[-1], enter, 1.0))
        survey.extend(_arc_samples(road, enter, leave, ratio))
        last_station = exit_station
        if lateral and index + 1 < len(_CURVES):
            next_entry, _, next_lateral, _ = _CURVES[index + 1]
            next_before = next_entry - _TANGENT_TRANSITION_M if next_lateral else next_entry
        else:
            next_before = road.length_m
        after = exit_station + _TANGENT_TRANSITION_M
        if lateral and after <= next_before:
            survey.extend(_arc_samples(road, leave, road.at(after), 1.0))
            last_station = after
        transition_pending = bool(lateral and after > next_before)

    survey.extend(point for point in road.samples if last_station < point.s_m)
    return _measure_stations(survey)


def _measure_stations(points: list[RoadPoint]) -> tuple[RoadPoint, ...]:
    route = [points[0]]
    for point in points[1:]:
        previous = route[-1]
        distance = hypot(point.x_m - previous.x_m, point.y_m - previous.y_m)
        if distance > 1e-8:
            route.append(replace(point, s_m=previous.s_m + distance))
    return tuple(route)


def _curvature(start: RoadPoint, end: RoadPoint) -> float:
    return remainder(end.heading_rad - start.heading_rad, tau) / (end.s_m - start.s_m)


def _transition_coefficients(
    start: float, end: float, start_velocity: float, end_velocity: float,
    start_acceleration: float, end_acceleration: float,
) -> tuple[float, ...]:
    """Quintic matching position, tangent, and curvature at both ends."""
    displacement = end - start
    return (
        start, start_velocity, start_acceleration / 2,
        10 * displacement - 6 * start_velocity - 4 * end_velocity - 1.5 * start_acceleration + 0.5 * end_acceleration,
        -15 * displacement + 8 * start_velocity + 7 * end_velocity + 1.5 * start_acceleration - end_acceleration,
        6 * displacement - 3 * (start_velocity + end_velocity) + (end_acceleration - start_acceleration) / 2,
    )


def _evaluate_transition(coefficients: tuple[float, ...], t: float) -> tuple[float, float]:
    a, b, c, d, e, f = coefficients
    return (a + t * (b + t * (c + t * (d + t * (e + t * f)))),
            b + t * (2 * c + t * (3 * d + t * (4 * e + t * 5 * f))))


def smooth_tianmen_hairpins(road: MountainRoad) -> MountainRoad:
    """Blend the two reference hairpins into their approaches and exits."""
    samples = road.samples
    points: list[RoadPoint] = []
    previous_end = 0
    for first_station, last_station in _HAIRPIN_TRANSITIONS:
        first_index, last_index = (
            min(range(1, len(samples) - 1), key=lambda i: abs(samples[i].s_m - station))
            for station in (first_station, last_station)
        )
        start, end = samples[first_index], samples[last_index]
        span = end.s_m - start.s_m
        start_curvature = _curvature(samples[first_index - 1], start)
        end_curvature = _curvature(end, samples[last_index + 1])
        x = _transition_coefficients(
            start.x_m, end.x_m, span * cos(start.heading_rad), span * cos(end.heading_rad),
            -span**2 * start_curvature * sin(start.heading_rad), -span**2 * end_curvature * sin(end.heading_rad),
        )
        y = _transition_coefficients(
            start.y_m, end.y_m, span * sin(start.heading_rad), span * sin(end.heading_rad),
            span**2 * start_curvature * cos(start.heading_rad), span**2 * end_curvature * cos(end.heading_rad),
        )
        points.extend(samples[previous_end:first_index + 1])
        count = ceil(span / 0.75)
        for index in range(1, count):
            t = index / count
            px, dx = _evaluate_transition(x, t)
            py, dy = _evaluate_transition(y, t)
            profile = road.at(start.s_m + span * t)
            points.append(replace(profile, x_m=px, y_m=py, heading_rad=atan2(dy, dx)))
        previous_end = last_index
    points.extend(samples[previous_end:])
    return replace(road, samples=_measure_stations(points))
