"""Tianmen UE driver controls, read-only views and a local single-player simulation."""

from math import atan, degrees, hypot, remainder, tau

from rover.core.mountain_simulation import MAX_STEP_S, MountainDriveInput, TruckState
from rover.core.mountain_traffic import BayPassingPhase, DeliveryResult, MountainTrafficSimulation, TrafficVehicle, TruckId
from rover.core.tianmen_delivery import build_delivery
from rover.core.tianmen_scene import TIANMEN_TRUCK_TURN_RADIUS_M, TIANMEN_TRUCK_WHEELBASE_M


_PEDAL_PRESS_PER_S = 1.4
_SPEED_BANDS_KMH = (0, 6, 14, 24, 36, 48)
_HOLD = MountainDriveInput(0.0, 1.0, 0.0)
_MAX_ANGLE = atan(TIANMEN_TRUCK_WHEELBASE_M / TIANMEN_TRUCK_TURN_RADIUS_M)


def estimate_steer(before: TruckState, after: TruckState, dt_s: float) -> float:
    """Infer an AI or remote wheel angle from two poses without running its pilot."""
    distance = (before.speed_mps + after.speed_mps) * dt_s / 2
    if distance < 1e-6 or after.speed_mps == 0:
        return 0.0
    if after.reversing:
        distance = -distance
    delta = remainder(before.heading_rad - after.heading_rad, tau)
    angle = atan(delta * TIANMEN_TRUCK_WHEELBASE_M / distance)
    return max(-1.0, min(1.0, angle / _MAX_ANGLE))


class UEPedals:
    """Per-seat pedal ramp, independent from simulation ownership and elapsed time."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._pedal = 0.0
        self._reverse_requested = False

    def controls(
        self, vehicle: TrafficVehicle, dt_s: float, *, throttle: float, steer: float, brake: bool, limit: int,
    ) -> MountainDriveInput:
        truck = vehicle.truck
        reverse = throttle < 0 and limit != 0
        if throttle and truck.speed_mps > 0 and reverse != truck.reversing:
            brake = True

        # Preserve the desktop's physical pedal position when changing speed
        # bands. Normalize within the selected range to keep full hill torque.
        band = _SPEED_BANDS_KMH.index(limit) / (len(_SPEED_BANDS_KMH) - 1)
        if reverse != self._reverse_requested:
            self._pedal = 0.0
        self._reverse_requested = reverse
        if brake or vehicle.parking_brake:
            self._pedal = 0.0
        else:
            self._pedal = min(abs(throttle) * band, self._pedal + _PEDAL_PRESS_PER_S * band * dt_s)

        # UE's right turn is positive. The simulation uses left-positive
        # steering and the same speed-dependent response as the desktop.
        factor = max(0.32, 4.0 / max(4.0, truck.speed_mps))
        return MountainDriveInput(
            self._pedal / band if band else 0.0, float(brake), -steer * factor, reverse=reverse,
            forward_speed_limit_mps=limit / 3.6,
        )


def _vehicle_state(sim: MountainTrafficSimulation, role: TruckId, steer: float) -> dict:
    vehicle = sim.vehicle(role)
    truck = vehicle.truck
    origin = sim.road.samples[0]
    pose = {
        "x_cm": (truck.x_m - origin.x_m) * 100,
        "y_cm": (origin.y_m - truck.y_m) * 100,
        "z_cm": (truck.z_m - origin.z_m) * 100,
        "yaw_deg": degrees(remainder(-truck.heading_rad, tau)),
        "pitch_deg": degrees(truck.pitch_rad),
        "roll_deg": degrees(truck.roll_rad),  # Right side down is positive in both frames.
        "s_m": truck.s_m,
        "speed_mps": truck.speed_mps,
        "steer": steer,
        "health": vehicle.health,
        "collisions": vehicle.impact.collision_count,
        "reversing": truck.reversing,
        "parked": vehicle.parking_brake,
        "loaded": vehicle.loaded,
        "serviced": vehicle.cargo_serviced,
        "in_zone": sim.in_destination(role),
    }
    fall = vehicle.fall
    if fall is not None:
        pose["off_road"] = True
        if not fall.landed and not fall.out_of_bounds:
            # The speedometer can read zero as the chassis drops or slides.
            pose["fall_speed_mps"] = hypot(*fall.horizontal_velocity, fall.downward_speed_mps)
    return pose


def ue_snapshot(sim: MountainTrafficSimulation, steering: dict[TruckId, float]) -> dict:
    """Convert an authoritative simulation into a UE frame without advancing it."""
    result = sim.delivery_result
    route = sim.delivery
    assert route is not None
    # An early delivery can disable bay instructions without ending the round.
    phase = sim.passing_phase or BayPassingPhase.COMPLETE
    return {
        "route": route.key,
        "difficulty": sim.difficulty.value,
        "start_m": route.start_m,
        "end_m": route.end_m,
        "bay_center_m": route.bay_center_m,
        "elapsed_s": sim.elapsed_s,
        "phase": phase.value,
        "yielding_truck": sim.yielding_truck or "",
        "done": result is not None,
        "success": result is not None and result.succeeded,
        "reason": result.failure_reason if result else "",
        "falling_truck": (result.falling_truck or "") if result else "",
        "a": _vehicle_state(sim, "A", steering["A"]),
        "b": _vehicle_state(sim, "B", steering["B"]),
    }


class TianmenUESession:
    """One delivery with a fixed player seat and an AI teammate."""

    def __init__(self, player: TruckId = "A", *, route: str = "short", difficulty: str = "normal") -> None:
        if player not in ("A", "B"):
            raise ValueError("player must be A or B")
        self._player = player
        self._ai: TruckId = "B" if player == "A" else "A"
        _, self.simulation = build_delivery(route, difficulty=difficulty, ai_truck=self._ai)
        self._pedals = UEPedals()
        self._steer = {"A": 0.0, "B": 0.0}

    @property
    def player(self) -> TruckId:
        return self._player

    @property
    def route(self) -> str:
        assert self.simulation.delivery is not None
        return self.simulation.delivery.key

    @property
    def difficulty(self) -> str:
        return self.simulation.difficulty.value

    @property
    def result(self) -> DeliveryResult | None:
        return self.simulation.delivery_result

    def halt(self) -> None:
        if self.result is None:
            self.simulation.halt_and_park(self.player)
            self._pedals.reset()
            self._steer[self.player] = 0.0

    def advance(
        self, dt_s: float, *, throttle: float, steer: float, brake: bool, limit: int,
        action: str = "", autopilot: bool = False,
    ) -> None:
        """Apply one input frame, normally 1/60 s. Autopilot is for headless verification."""
        if self.result is not None:
            return
        if type(dt_s) not in (float, int) or not 0 < dt_s <= MAX_STEP_S:
            raise ValueError("expected one positive simulation step")
        if any(type(x) not in (int, float) or not -1 <= x <= 1 for x in (throttle, steer)):
            raise ValueError("throttle and steer must be in [-1, 1]")
        if type(limit) is not int or limit not in _SPEED_BANDS_KMH:
            raise ValueError("unknown speed band")
        if type(brake) is not bool or type(autopilot) is not bool or action not in ("", "park", "service"):
            raise ValueError("invalid control or action")

        sim = self.simulation
        if action == "park":
            sim.toggle_parking_brake(self.player)
        elif action == "service":
            sim.service_cargo(self.player)
            if self.result is not None:
                return

        if autopilot:
            controls = sim.delivery_controls(self.player)
            self._pedals.reset()
            self._steer[self.player] = -controls.steering
        else:
            controls = self._pedals.controls(sim.vehicle(self.player), dt_s, throttle=throttle,
                                             steer=steer, brake=brake, limit=limit)
            self._steer[self.player] = steer

        before = sim.vehicle(self._ai).truck
        if self.player == "A":
            sim.step(controls, _HOLD, dt_s)
        else:
            sim.step(_HOLD, controls, dt_s)
        self._steer[self._ai] = estimate_steer(before, sim.vehicle(self._ai).truck, dt_s)

    def snapshot(self) -> dict:
        return ue_snapshot(self.simulation, self._steer)
