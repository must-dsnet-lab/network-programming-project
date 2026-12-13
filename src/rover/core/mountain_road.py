"""Centerline and lateral boundaries for the short mountain-road prototype.

Station measures horizontal distance from the lower apron. Road-local positive
lateral points left when facing uphill, toward the rock wall.
"""

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace


STRAIGHT_WIDTH_M = 4.90
NARROW_BEND_WIDTH_M = 5.18
PRACTICE_BEND_WIDTH_M = 6.20
_APRON_EXTENSION_M = 68
_APRON_TAPER_M = 14.0
_APRON_WIDTH_M = 36.0


@dataclass(frozen=True)
class RoadPoint:
    s_m: float
    x_m: float
    y_m: float
    z_m: float
    heading_rad: float
    width_m: float

    def offset_xy(self, lateral_m: float) -> tuple[float, float]:
        return (
            self.x_m - math.sin(self.heading_rad) * lateral_m,
            self.y_m + math.cos(self.heading_rad) * lateral_m,
        )


@dataclass(frozen=True)
class RoadProjection:
    point: RoadPoint
    lateral_m: float


@dataclass(frozen=True)
class MountainRoad:
    samples: tuple[RoadPoint, ...]
    bay_start_m: float
    bay_end_m: float
    _bay_taper_m: float = 4.0
    _bay_extra_width_m: float = 2.0
    apron_extension_m: float = 0.0
    apron_taper_m: float = 0.0
    guardrail_gaps_m: tuple[tuple[float, float], ...] = ()
    # Physical pullouts that are not the meeting point assigned to this trip.
    other_bays_m: tuple[tuple[float, float], ...] = ()
    _stations_m: tuple[float, ...] = field(init=False, repr=False)
    _projection_blocks: tuple[tuple[float, float, float, float, tuple[tuple[RoadPoint, RoadPoint], ...]], ...] = field(
        init=False, repr=False,
    )

    def __post_init__(self) -> None:
        stations = tuple(point.s_m for point in self.samples)
        object.__setattr__(self, "_stations_m", stations)
        projection_samples = self.samples
        if self.apron_extension_m:
            # Both apron extensions are straight. The sampled widening is
            # still used by at(), but projection only needs each segment once.
            lower = bisect_left(stations, self.apron_extension_m)
            upper = bisect_right(stations, self.length_m - self.apron_extension_m)
            projection_samples = (self.samples[0], *self.samples[lower:upper], self.samples[-1])
        blocks = []
        size = 24 if len(projection_samples) > 256 else len(projection_samples)
        for start in range(0, len(projection_samples) - 1, size):
            block = projection_samples[start:start + size + 1]
            xs, ys = zip(*((point.x_m, point.y_m) for point in block))
            blocks.append((min(xs), max(xs), min(ys), max(ys), tuple(zip(block, block[1:]))))
        object.__setattr__(self, "_projection_blocks", tuple(blocks))

    @property
    def length_m(self) -> float:
        return self.samples[-1].s_m

    def at(self, s_m: float) -> RoadPoint:
        """Return the centerline and the through width before any bay widening."""
        if s_m <= 0.0:
            return self.samples[0]
        if s_m >= self.length_m:
            return self.samples[-1]

        upper = bisect_right(self._stations_m, s_m)
        left, right = self.samples[upper - 1], self.samples[upper]
        ratio = (s_m - left.s_m) / (right.s_m - left.s_m)
        return RoadPoint(
            s_m=s_m,
            x_m=left.x_m + ratio * (right.x_m - left.x_m),
            y_m=left.y_m + ratio * (right.y_m - left.y_m),
            z_m=left.z_m + ratio * (right.z_m - left.z_m),
            heading_rad=left.heading_rad + ratio * math.remainder(
                right.heading_rad - left.heading_rad, math.tau
            ),
            width_m=left.width_m + ratio * (right.width_m - left.width_m),
        )

    def project(self, x_m: float, y_m: float, *, near_station_m: float | None = None) -> RoadProjection:
        """Find the nearest centerline segment, optionally on the current deck."""
        best_station_m = 0.0
        best_distance_squared = math.inf
        start_m, end_m = -math.inf, math.inf
        if near_station_m is not None:
            # A simulation step or a vehicle footprint corner cannot move
            # between the two station ranges of a vertically stacked road.
            start_m = near_station_m - 24.0
            end_m = near_station_m + 24.0
        for xmin, xmax, ymin, ymax, segments in self._projection_blocks:
            if segments[-1][1].s_m < start_m or segments[0][0].s_m > end_m:
                continue
            bound_x = max(xmin - x_m, x_m - xmax, 0.0)
            bound_y = max(ymin - y_m, y_m - ymax, 0.0)
            if bound_x * bound_x + bound_y * bound_y >= best_distance_squared:
                continue
            for start, end in segments:
                if end.s_m < start_m or start.s_m > end_m:
                    continue
                dx = end.x_m - start.x_m
                dy = end.y_m - start.y_m
                fraction = ((x_m - start.x_m) * dx + (y_m - start.y_m) * dy) / (dx * dx + dy * dy)
                fraction = min(1.0, max(0.0, fraction))
                difference_x = x_m - (start.x_m + fraction * dx)
                difference_y = y_m - (start.y_m + fraction * dy)
                distance_squared = difference_x * difference_x + difference_y * difference_y
                if distance_squared < best_distance_squared:
                    best_distance_squared = distance_squared
                    best_station_m = start.s_m + fraction * (end.s_m - start.s_m)

        point = self.at(best_station_m)
        lateral_m = (
            (y_m - point.y_m) * math.cos(point.heading_rad)
            - (x_m - point.x_m) * math.sin(point.heading_rad)
        )
        return RoadProjection(point, lateral_m)

    def bounds(self, s_m: float) -> tuple[float, float]:
        """Return signed right and left road edges, including all outer bays."""
        point = self.at(s_m)
        half_width_m = point.width_m / 2.0
        start, end = self.bay_start_m, self.bay_end_m
        for other_start, other_end in self.other_bays_m:
            if other_start - self._bay_taper_m < point.s_m < other_end + self._bay_taper_m:
                start, end = other_start, other_end
                break
        widening = _ramp(point.s_m, start - self._bay_taper_m, start)
        widening -= _ramp(point.s_m, end, end + self._bay_taper_m)
        return -half_width_m - self._bay_extra_width_m * widening, half_width_m

    def has_guardrail(self, s_m: float) -> bool:
        """Return whether the valley-side edge is protected at this station."""
        return not any(start <= s_m <= end for start, end in self.guardrail_gaps_m)


_BEND = (20.0, 28.0, 64.0, 72.0)
# Allow for front and rear overhang at the entrances to the bend.
_BEND_WIDTH = (14.0, 24.0, 68.0, 72.0)
_CLIMB = (8.0, 20.0, 60.0, 72.0)
_DESCENT = (98.0, 104.0, 113.0, 120.0)


def _ramp_fraction(s_m: float, start_m: float, end_m: float) -> float:
    return min(1.0, max(0.0, (s_m - start_m) / (end_m - start_m)))


def _ramp(s_m: float, start_m: float, end_m: float) -> float:
    fraction = _ramp_fraction(s_m, start_m, end_m)
    return fraction * fraction * (3.0 - 2.0 * fraction)


def _integrated_ramp(s_m: float, start_m: float, end_m: float) -> float:
    fraction = _ramp_fraction(s_m, start_m, end_m)
    area = fraction ** 3 * (1.0 - 0.5 * fraction) * (end_m - start_m)
    return area + max(0.0, s_m - end_m)


def _integrated_profile(s_m: float, profile: tuple[float, float, float, float]) -> float:
    start_m, full_start_m, full_end_m, end_m = profile
    return _integrated_ramp(s_m, start_m, full_start_m) - _integrated_ramp(s_m, full_end_m, end_m)


def _heading(s_m: float) -> float:
    return _integrated_profile(s_m, _BEND) / 42.0


def _apron_point(join: RoadPoint, depth_m: int) -> RoadPoint:
    widening = _ramp(abs(depth_m), 0.0, _APRON_TAPER_M)
    return RoadPoint(
        join.s_m + depth_m,
        join.x_m + depth_m * math.cos(join.heading_rad),
        join.y_m + depth_m * math.sin(join.heading_rad),
        join.z_m,
        join.heading_rad,
        join.width_m + (_APRON_WIDTH_M - join.width_m) * widening,
    )


def prototype_road(*, narrow: bool = False, turnaround_aprons: bool = False) -> MountainRoad:
    """Build the 134 m road with one left bend and a level outer passing bay.

    The first 8 m are flat. The grade rises smoothly to 7% at 20 m and
    returns smoothly to level at 72 m. The bay occupies 76–94 m at full
    width, with tapers to 72 m and 98 m. A short descent follows from
    98–120 m, leading to the upper apron. The narrow option restores the
    original bend width for comparison. Round trips can add flat turnaround
    aprons before and after the hill while retaining its plan and profile.
    """
    points = [RoadPoint(0.0, 0.0, 0.0, 0.0, 0.0, STRAIGHT_WIDTH_M)]
    bend_width_m = NARROW_BEND_WIDTH_M if narrow else PRACTICE_BEND_WIDTH_M
    widen_start_m, full_width_start_m, full_width_end_m, widen_end_m = _BEND_WIDTH
    for station in range(1, 135):
        s_m = float(station)
        previous = points[-1]
        heading_rad = _heading(s_m)
        middle_heading = _heading(s_m - 0.5)
        # Simpson's rule integrates the unit tangent over this one-metre step.
        x_m = previous.x_m + (
            math.cos(previous.heading_rad) + 4.0 * math.cos(middle_heading) + math.cos(heading_rad)
        ) / 6.0
        y_m = previous.y_m + (
            math.sin(previous.heading_rad) + 4.0 * math.sin(middle_heading) + math.sin(heading_rad)
        ) / 6.0
        z_m = 0.07 * _integrated_profile(s_m, _CLIMB) - 0.035 * _integrated_profile(s_m, _DESCENT)
        widening = _ramp(s_m, widen_start_m, full_width_start_m)
        widening -= _ramp(s_m, full_width_end_m, widen_end_m)
        width_m = STRAIGHT_WIDTH_M + (bend_width_m - STRAIGHT_WIDTH_M) * widening
        points.append(RoadPoint(s_m, x_m, y_m, z_m, heading_rad, width_m))

    extension = _APRON_EXTENSION_M if turnaround_aprons else 0
    if extension:
        hill = [replace(point, s_m=point.s_m + extension) for point in points]
        lower = [_apron_point(hill[0], depth) for depth in range(-extension, 0)]
        upper = [_apron_point(hill[-1], depth) for depth in range(1, extension + 1)]
        points = lower + hill + upper
    return MountainRoad(
        tuple(points), bay_start_m=76.0 + extension, bay_end_m=94.0 + extension,
        _bay_extra_width_m=2.80, apron_extension_m=float(extension),
        apron_taper_m=_APRON_TAPER_M if extension else 0.0,
    )
