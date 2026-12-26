"""Damped planar collision response for the Tianmen delivery simulation."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from math import atan, ceil, copysign, cos, exp, hypot, radians, remainder, sin, sqrt, tau

from rover.core.mountain_road import MountainRoad, RoadBoundary
from rover.core.mountain_simulation import LARGE_EMPTY_MASS_KG, Point, TruckState, _edges, _footprint, _road_grade
from rover.core.tianmen_support import approach, supported_pose


class Difficulty(StrEnum):
    EASY = "easy"
    NORMAL = "normal"
    HARD = "hard"


_DAMAGE_MULTIPLIER = {Difficulty.EASY: 0.45, Difficulty.NORMAL: 1.0, Difficulty.HARD: 2.40}
_WALL_RESTITUTION = 0.55
_WALL_SLIP_DECAY_PER_S = 3.0
_SLIP_DECAY_PER_S = 5.0
_VEHICLE_RESTITUTION = 0.25
_RELEASE_GAP_M = 0.12
_TRUCK_HEIGHT_M = 3.25
_GRAVITY_MPS2 = 9.81
_SLIDE_SECONDS = 1.2
_SLIDE_BRAKE_SECONDS = 0.65
_LOST_SURFACE_SECONDS = 8.0

type FallFloor = Callable[[float, float], float | None]
type GuardrailImpact = Callable[[float, float, float], None]


@dataclass(frozen=True)
class FallState:
    start_z_m: float
    horizontal_velocity: Point
    downward_speed_mps: float = 0.0
    landed: bool = False
    elapsed_s: float = 0.0
    grounded_s: float = 0.0
    out_of_bounds: bool = False


@dataclass(frozen=True)
class ImpactState:
    health: float = 100.0
    rebound_x_mps: float = 0.0
    rebound_y_mps: float = 0.0
    contact: str | None = None
    _notice_s: float = 0.0
    _active_edge: str | None = None
    _active_vehicle: bool = False
    collision_count: int = 0
    last_collision_speed_mps: float = 0.0
    last_collision_normal: Point = (0.0, 0.0)
    fall: FallState | None = None


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _road_boundary(road: MountainRoad, truck: TruckState) -> RoadBoundary:
    if road.pavement_stations_m:
        return road.pavement_boundary(_footprint(truck), truck.s_m)
    best: RoadBoundary | None = None
    for start, end in _edges(_footprint(truck)):
        dx, dy = end[0] - start[0], end[1] - start[1]
        count = ceil(hypot(dx, dy))
        for index in range(count):
            xy = (start[0] + dx * index / count, start[1] + dy * index / count)
            projection = road.project(*xy, near_station_m=truck.s_m)
            right, left = road.bounds(projection.point.s_m)
            right_gap, left_gap = projection.lateral_m - right, left - projection.lateral_m
            heading = projection.point.heading_rad
            if right_gap < left_gap and (not road.guardrail_gaps_m or road.has_guardrail(projection.point.s_m)):
                sample = RoadBoundary(right_gap, (-sin(heading), cos(heading)), "guardrail", xy, projection.point.s_m)
            else:
                sample = RoadBoundary(left_gap, (sin(heading), -cos(heading)), "rock_wall", xy, projection.point.s_m)
            if best is None or sample.gap_m < best.gap_m:
                best = sample
    assert best is not None
    return best


def _centre_off_valley_edge(road: MountainRoad, truck: TruckState) -> bool:
    if not road.guardrail_gaps_m or road.has_guardrail(truck.s_m):
        return False
    if not road.pavement_stations_m:
        return truck.lateral_m < road.bounds(truck.s_m)[0]
    centre = road.pavement_boundary(((truck.x_m, truck.y_m),), truck.s_m, include_open=True)
    return centre.kind == "guardrail" and centre.gap_m < -1e-6 and not road.has_guardrail(centre.station_m)


def _pair_separation(a: TruckState, b: TruckState) -> tuple[float, Point]:
    """Return the separating-axis gap and a contact normal pointing away from B."""
    pitch_reach = sum(abs(sin(truck.pitch_rad)) * truck.dimensions.length_m / 2 for truck in (a, b))
    if abs(a.z_m - b.z_m) > _TRUCK_HEIGHT_M + pitch_reach:
        return float("inf"), (0.0, 0.0)
    a_corners, b_corners = _footprint(a), _footprint(b)
    centers = (a.x_m - b.x_m, a.y_m - b.y_m)
    gaps = []
    for heading in (a.heading_rad, b.heading_rad):
        for axis in ((cos(heading), sin(heading)), (-sin(heading), cos(heading))):
            a_span = [_dot(p, axis) for p in a_corners]
            b_span = [_dot(p, axis) for p in b_corners]
            gap = max(min(a_span) - max(b_span), min(b_span) - max(a_span))
            normal = axis if _dot(centers, axis) >= 0.0 else (-axis[0], -axis[1])
            gaps.append((gap, normal))
    return max(gaps, key=lambda entry: entry[0])


def _relocate(road: MountainRoad, truck: TruckState, x: float, y: float, heading: float) -> TruckState:
    projection = road.project(x, y, near_station_m=truck.s_m)
    return replace(truck, x_m=x, y_m=y, heading_rad=heading, z_m=projection.point.z_m,
                   s_m=projection.point.s_m, lateral_m=projection.lateral_m,
                   pitch_rad=atan(_road_grade(road, projection.point.s_m, heading)))


def _between(road: MountainRoad, start: TruckState, end: TruckState, fraction: float) -> TruckState:
    if fraction == 0.0:
        return start
    if fraction == 1.0:
        return end
    turn = remainder(end.heading_rad - start.heading_rad, tau)
    return _relocate(road, start, start.x_m + fraction * (end.x_m - start.x_m),
                     start.y_m + fraction * (end.y_m - start.y_m), start.heading_rad + fraction * turn)


def _safe_fraction(intersects: Callable[[float], bool]) -> float:
    # At current speed and step limits eight passes place contact within a few millimetres.
    safe, blocked = 0.0, 1.0
    for _ in range(8):
        middle = (safe + blocked) / 2
        if intersects(middle):
            blocked = middle
        else:
            safe = middle
    return safe


def _with_velocity(truck: TruckState, state: ImpactState, velocity: Point) -> tuple[TruckState, ImpactState]:
    if not state.health:
        return replace(truck, speed_mps=0.0), replace(state, rebound_x_mps=0.0, rebound_y_mps=0.0)
    forward = (cos(truck.heading_rad), sin(truck.heading_rad))
    speed = _dot(velocity, forward)
    return (replace(truck, speed_mps=abs(speed), reversing=speed < 0 if speed else truck.reversing),
            replace(state, rebound_x_mps=velocity[0] - speed * forward[0],
                    rebound_y_mps=velocity[1] - speed * forward[1]))


def _impact(
    state: ImpactState, kind: str, closing_speed: float, normal: Point, mass_kg: float,
    difficulty: Difficulty, *, repeated: bool,
) -> ImpactState:
    # Normal kinetic energy drives the scale. A sideways scrape does less
    # damage than a square hit at the same vehicle speed.
    damage = 0.56 * closing_speed**2 * sqrt(mass_kg / LARGE_EMPTY_MASS_KG) * _DAMAGE_MULTIPLIER[difficulty]
    health = state.health if repeated else max(0.0, state.health - damage)
    if health < state.health:
        state = replace(state, collision_count=state.collision_count + 1,
                        last_collision_speed_mps=closing_speed, last_collision_normal=normal)
    return replace(state, contact=kind, _notice_s=0.50, health=health)


def _ground_gradient(floor_at: FallFloor, x: float, y: float, z: float) -> Point:
    # A tyre-sized baseline suppresses triangle-edge noise. Never extrapolate outside the grid.
    def grade(dx: float, dy: float) -> float:
        ahead = floor_at(x + dx, y + dy)
        behind = floor_at(x - dx, y - dy)
        return (z if ahead is None else ahead) - (z if behind is None else behind)

    return grade(0.5, 0.0), grade(0.0, 0.5)


def _advance_fall(
    truck: TruckState, state: ImpactState, dt_s: float, floor_at: FallFloor | None,
) -> tuple[TruckState, ImpactState, Point]:
    fall = state.fall
    assert fall is not None
    if fall.landed or fall.out_of_bounds:
        return truck, state, (0.0, 0.0)
    vx, vy = fall.horizontal_velocity
    x, y = truck.x_m + vx * dt_s, truck.y_m + vy * dt_s
    terrain = floor_at(x, y) if floor_at is not None else None
    elapsed = fall.elapsed_s + dt_s
    downward = fall.downward_speed_mps + _GRAVITY_MPS2 * dt_s
    z = truck.z_m - (fall.downward_speed_mps + downward) * dt_s / 2
    c, s = cos(truck.heading_rad), sin(truck.heading_rad)
    grounded = 0.0
    if terrain is not None and (z <= terrain or (fall.grounded_s and terrain >= z - 0.12)):
        z = terrain
        grounded = fall.grounded_s + dt_s
        gx, gy = _ground_gradient(floor_at, x, y, z)
        # Inelastic first contact, followed by gravity along the slope and sliding friction.
        # Using horizontal coordinates on z=f(x,y) keeps the base on the actual terrain.
        normal_sq = 1 + gx * gx + gy * gy
        # Reproject on a change of grade too. Gravity is already included in downward.
        projected = max(0.0, downward + gx * vx + gy * vy) / normal_sq
        vx, vy = vx - projected * gx, vy - projected * gy
        if not fall.grounded_s:
            # Scrub some tangential speed at first impact, even on level ground.
            vx *= 0.8
            vy *= 0.8
        tangent_speed = hypot(vx, vy, gx * vx + gy * vy)
        friction = 0.45 * _GRAVITY_MPS2 / sqrt(normal_sq)
        retention = max(0.0, 1 - friction * dt_s / max(1e-8, tangent_speed))
        # Dissipate the remaining energy progressively before the failure screen.
        remaining = max(0.0, _SLIDE_SECONDS - grounded)
        if remaining < _SLIDE_BRAKE_SECONDS:
            retention *= (remaining / min(_SLIDE_BRAKE_SECONDS, remaining + dt_s)) ** 2
        vx *= retention
        vy *= retention
        downward = max(0.0, -gx * vx - gy * vy)
        pitch = approach(truck.pitch_rad, atan(gx * c + gy * s), radians(65) * dt_s)
        roll = approach(truck.roll_rad, atan((gy * c - gx * s) * cos(pitch)), radians(65) * dt_s)
    else:
        # Carry the tilt acquired as the wheels unloaded. Do not steer in mid-air.
        direction = 1.0 if truck.reversing else -1.0
        pitch = truck.pitch_rad + direction * radians(28) * dt_s
        side = truck.roll_rad if abs(truck.roll_rad) > 1e-6 else vx * s - vy * c
        roll = truck.roll_rad + (copysign(radians(26), side) * dt_s if side else 0.0)

    # A short slide is part of delivery failure. Only stop on real contact, never at a drop height.
    landed = grounded > 0 and (hypot(vx, vy, downward) < 0.25 or grounded >= _SLIDE_SECONDS)
    lost = terrain is None and elapsed >= _LOST_SURFACE_SECONDS
    health = state.health
    if landed or lost:
        health = 0.0 if lost else max(0.0, health - max(25.0, 8.0 * (fall.start_z_m - z)))
        vx = vy = downward = 0.0
    next_truck = replace(truck, x_m=x, y_m=y, z_m=z, speed_mps=hypot(vx, vy),
                         pitch_rad=max(-radians(65), min(radians(65), pitch)),
                         roll_rad=max(-radians(70), min(radians(70), roll)))
    fall = replace(fall, horizontal_velocity=(vx, vy), downward_speed_mps=downward, landed=landed,
                   elapsed_s=elapsed, grounded_s=grounded, out_of_bounds=lost)
    return next_truck, replace(state, health=health, fall=fall), (0.0, 0.0)


def _resolve_boundary(
    road: MountainRoad, before: TruckState, proposal: TruckState, state: ImpactState,
    dt_s: float, mass_kg: float, difficulty: Difficulty,
    on_guardrail_impact: GuardrailImpact | None, fall_floor_at: FallFloor | None,
) -> tuple[TruckState, ImpactState, Point]:
    if state.fall is not None:
        return _advance_fall(before, state, dt_s, fall_floor_at)
    notice = max(0.0, state._notice_s - dt_s)
    wall_recoil = notice > 0.0 and state.contact in ("guardrail", "rock_wall")
    decay = exp(-(_WALL_SLIP_DECAY_PER_S if wall_recoil else _SLIP_DECAY_PER_S) * dt_s)
    slip = (state.rebound_x_mps * decay, state.rebound_y_mps * decay)
    slip = (0.0, 0.0) if hypot(*slip) < 0.02 else slip
    state = replace(state, rebound_x_mps=slip[0], rebound_y_mps=slip[1],
                    contact=state.contact if notice else None, _notice_s=notice)
    if not state.health:
        return replace(before, speed_mps=0), state, (0.0, 0.0)
    if slip != (0.0, 0.0):
        proposal = _relocate(road, proposal, proposal.x_m + slip[0] * dt_s,
                             proposal.y_m + slip[1] * dt_s, proposal.heading_rad)
    velocity = ((proposal.x_m - before.x_m) / dt_s, (proposal.y_m - before.y_m) / dt_s)
    boundary = _road_boundary(road, proposal)
    if boundary.gap_m >= -1e-6:
        if road.has_surface_model:
            proposal, supported = supported_pose(road, before, proposal, dt_s)
        else:
            supported = not _centre_off_valley_edge(road, proposal)
        if not supported:
            state = replace(state, fall=FallState(proposal.z_m, velocity), contact="fall",
                            rebound_x_mps=0.0, rebound_y_mps=0.0, _active_edge=None, _notice_s=0.0)
            return proposal, state, velocity
        if boundary.gap_m > _RELEASE_GAP_M:
            state = replace(state, _active_edge=None)
        return proposal, state, velocity

    turn_rate = remainder(proposal.heading_rad - before.heading_rad, tau) / dt_s
    px, py = boundary.contact_point
    edge_velocity = (velocity[0] - turn_rate * (py - proposal.y_m),
                     velocity[1] + turn_rate * (px - proposal.x_m))
    closing = max(0.0, -_dot(edge_velocity, boundary.normal))
    repeated = state._active_edge == boundary.kind
    if not repeated and boundary.kind == "guardrail" and on_guardrail_impact is not None:
        on_guardrail_impact(boundary.station_m, closing, mass_kg)
    state = _impact(state, boundary.kind, closing, boundary.normal, mass_kg, difficulty,
                    repeated=repeated)
    state = replace(state, _active_edge=boundary.kind)
    fraction = _safe_fraction(lambda t: _road_boundary(road, _between(road, before, proposal, t)).gap_m < 0.0)
    corrected = _between(road, before, proposal, fraction)
    # Hard hits scrub more speed along the wall. A shallow scrape can keep rolling.
    tangent_retention = 0.94 - 0.28 * min(closing / 6.0, 1.0)
    normal_speed = _dot(velocity, boundary.normal)
    rebound_speed = max(0.0, normal_speed + (1.0 + _WALL_RESTITUTION) * closing)
    normal_correction = rebound_speed - tangent_retention * normal_speed
    reflected = (tangent_retention * velocity[0] + normal_correction * boundary.normal[0],
                 tangent_retention * velocity[1] + normal_correction * boundary.normal[1])
    # Rotation can push the nose into the wall. Limit the energy assigned
    # to the linear model by that corner's actual approach velocity.
    limit = max(hypot(*velocity), hypot(*edge_velocity))
    if hypot(*reflected) > limit:
        ratio = limit / hypot(*reflected)
        reflected = (reflected[0] * ratio, reflected[1] * ratio)
    corrected, state = _with_velocity(corrected, state, reflected)
    return corrected, state, reflected if state.health else (0.0, 0.0)


def resolve_impacts(
    road: MountainRoad, previous: tuple[TruckState, TruckState], proposals: tuple[TruckState, TruckState],
    state: tuple[ImpactState, ImpactState], dt_s: float, *, difficulty: Difficulty, masses_kg: tuple[float, float],
    on_guardrail_impact: GuardrailImpact | None = None, fall_floor_at: FallFloor | None = None,
) -> tuple[tuple[TruckState, TruckState], tuple[ImpactState, ImpactState]]:
    """Resolve road boundaries then exchange a normal impulse on same-deck contact."""
    a, state_a, va = _resolve_boundary(road, previous[0], proposals[0], state[0], dt_s, masses_kg[0], difficulty,
                                       on_guardrail_impact, fall_floor_at)
    b, state_b, vb = _resolve_boundary(road, previous[1], proposals[1], state[1], dt_s, masses_kg[1], difficulty,
                                       on_guardrail_impact, fall_floor_at)
    if state_a.fall is not None or state_b.fall is not None:
        return (a, b), (state_a, state_b)
    gap, normal = _pair_separation(a, b)
    if gap > 0.0:
        if gap > _RELEASE_GAP_M:
            state_a = replace(state_a, _active_vehicle=False)
            state_b = replace(state_b, _active_vehicle=False)
        return (a, b), (state_a, state_b)

    def overlap(fraction: float) -> bool:
        return _pair_separation(_between(road, previous[0], a, fraction),
                                _between(road, previous[1], b, fraction))[0] <= 0.0

    fraction = _safe_fraction(overlap)
    a = _between(road, previous[0], a, fraction)
    b = _between(road, previous[1], b, fraction)
    closing = max(0.0, -_dot((va[0] - vb[0], va[1] - vb[1]), normal))
    inv_a = 1.0 / masses_kg[0] if state_a.health else 0.0
    inv_b = 1.0 / masses_kg[1] if state_b.health else 0.0
    if inv_a + inv_b > 0.0:
        impulse = (1.0 + _VEHICLE_RESTITUTION) * closing / (inv_a + inv_b)
        a_delta, b_delta = impulse * inv_a, impulse * inv_b
        state_a = _impact(state_a, "oncoming", a_delta, normal, masses_kg[0], difficulty,
                          repeated=state_a._active_vehicle)
        state_b = _impact(state_b, "oncoming", b_delta, (-normal[0], -normal[1]), masses_kg[1], difficulty,
                          repeated=state_b._active_vehicle)
        a, state_a = _with_velocity(a, state_a, (va[0] + a_delta * normal[0], va[1] + a_delta * normal[1]))
        b, state_b = _with_velocity(b, state_b, (vb[0] - b_delta * normal[0], vb[1] - b_delta * normal[1]))
    return (a, b), (replace(state_a, _active_vehicle=True), replace(state_b, _active_vehicle=True))
