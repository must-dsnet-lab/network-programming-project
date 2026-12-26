"""Local support of the four Twin axles. XY and steering stay with the driving model."""
from dataclasses import replace
from math import atan, cos, radians, sin

from rover.core.mountain_road import MountainRoad
from rover.core.mountain_simulation import TruckState, _footprint, _road_grade
from rover.core.tianmen_scene import TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M, TIANMEN_TRUCK_WHEELBASE_M


# Same measured wheel centres as TianmenDriveModel.h, in metres from the body centre.
_AXLES = tuple(ahead - TIANMEN_TRUCK_REAR_AXLE_TO_CENTER_M
               for ahead in (TIANMEN_TRUCK_WHEELBASE_M, 3.11275, 0.68715, -0.68715))
_TRACK_HALF = 1.0313
_DROOP_M = 0.38


def approach(old: float, target: float, step: float) -> float:
    return max(old - step, min(old + step, target))


def supported_pose(road: MountainRoad, before: TruckState, proposed: TruckState, dt_s: float) -> tuple[TruckState, bool]:
    """Tilt as wheels unload. Keep a recoverable overhang while the centre is still on the deck."""
    if road.pavement_boundary(_footprint(proposed), proposed.s_m, include_open=True).gap_m >= 0:
        if before.roll_rad:
            proposed = replace(proposed, roll_rad=approach(before.roll_rad, 0, radians(28) * dt_s))
        return proposed, True

    c, s = cos(proposed.heading_rad), sin(proposed.heading_rad)
    sides = ([], [])
    heights = []
    for forward in _AXLES:
        for i, across in enumerate((-_TRACK_HALF, _TRACK_HALF)):
            # Right in the truck's frame is (sin heading, -cos heading) in Rover XY.
            x = proposed.x_m + c * forward + s * across
            y = proposed.y_m + s * forward - c * across
            wheel = road.support_at(x, y, proposed.s_m)
            if wheel.z_m is None:
                heights.append(-_DROOP_M)
            else:
                sides[i].append(forward)
                # Measure suspension travel relative to the local deck, not the road gradient.
                offset = 0.0 if wheel.kind == "pavement" else wheel.z_m - road.at(wheel.station_m).z_m
                heights.append(max(-_DROOP_M, min(_DROOP_M, offset)))

    # The support polygon intersects the centreline at the midpoints of opposite wheel pairs.
    left, right = sides
    balanced = bool(left and right and min(left) + min(right) <= 0 <= max(left) + max(right))
    supported = balanced or road.support_at(proposed.x_m, proposed.y_m, proposed.s_m).supported
    roll = atan((sum(heights[::2]) - sum(heights[1::2])) / (8 * _TRACK_HALF))
    front = sum(heights[:4]) / 4
    rear = sum(heights[4:]) / 4
    # Parking and zero throttle can reuse the previous, already tilted pose.
    grade = atan(_road_grade(road, proposed.s_m, proposed.heading_rad))
    axle_separation = (_AXLES[0] + _AXLES[1] - _AXLES[2] - _AXLES[3]) / 2
    pitch = grade + atan((front - rear) / axle_separation)
    return replace(proposed,
                   pitch_rad=approach(before.pitch_rad, pitch, radians(28) * dt_s),
                   roll_rad=approach(before.roll_rad, roll, radians(28) * dt_s)), supported
