"""Offline Tianmen rounds for the Android activity's serial Python worker."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from io import StringIO
from pathlib import Path
import sqlite3
from time import monotonic_ns
from uuid import uuid4

from guest import _error, _FEEDBACK, _ok, _route_map
from rover.core.mountain_simulation import MountainDriveInput, MountainGear, mountain_forward_speed_limit_mps
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId, TransportAction
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.tianmen_history_store import read_deliveries, save_delivery, write_csv
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot


# Same fixed step and suspension policy as the PySide6 mountain_view._FrameTimer.
_STEP_NS = 16_000_000
_STEP_S = _STEP_NS / 1_000_000_000
_MAX_STEPS = 5
_BACKLOG_NS = 250_000_000
_SEATS: tuple[TruckId, TruckId] = ("A", "B")
_IDLE = MountainDriveInput(0, 0, 0)
_ACCEPTED = (TransportAction.PARKED, TransportAction.RELEASED, TransportAction.LOADED, TransportAction.UNLOADED)


@dataclass
class _Pedals:
    requested: MountainDriveInput = _IDLE
    throttle: float = 0.0
    reverse: bool = False

    def for_step(self, sim: MountainTrafficSimulation, seat: TruckId) -> MountainDriveInput:
        vehicle = sim.vehicle(seat)
        intent = self.requested
        speed = vehicle.truck.speed_mps
        changing = intent.throttle > 0 and speed > 0 and vehicle.truck.reversing != intent.reverse
        brake = 1.0 if changing else intent.brake
        if self.reverse != intent.reverse or vehicle.parking_brake or brake or not intent.throttle:
            self.throttle = 0
        self.reverse = intent.reverse
        if not brake and not vehicle.parking_brake:
            self.throttle = min(intent.throttle, self.throttle + 1.4 * _STEP_S)
        # Match the desktop's speed-dependent steering damping for raw touch input.
        steering = intent.steering * max(.32, 4.0 / max(4.0, speed))
        return MountainDriveInput(self.throttle, brake, steering, self.reverse, intent.gear,
                                  intent.forward_speed_limit_mps)


class LocalDelivery:
    """One authoritative world per round. Only state() consumes simulation time."""

    def __init__(self, private_data: str, *, clock_ns: Callable[[], int] = monotonic_ns):
        self._clock = clock_ns
        self._history = Path(private_data) / "local-history.sqlite3"
        self._simulation: MountainTrafficSimulation | None = None
        self._map = "{}"
        self._seat: TruckId = "A"
        self._paused = False
        self._saved = False
        self._feedback = ""

    def start(self, route: str, difficulty: str, seat: TruckId, dual: bool) -> str:
        if self._simulation is not None:
            return _error("请先结束当前运输。")
        if seat not in _SEATS or type(dual) is not bool:
            return _error("请选择有效的驾驶位和运输模式。")
        try:
            _, sim = build_delivery(route, difficulty, None if dual else ("B" if seat == "A" else "A"))
        except ValueError:
            return _error("请选择有效的路线和难度。")
        self._map = _route_map(sim)
        self._seat = seat
        self._simulation = sim
        self._begin()
        return _ok()

    def _begin(self) -> None:
        self._match_id = uuid4().hex
        self._saved = False
        self._next_retry = 0
        self._feedback = ""
        self._reset_clock(False)

    def _reset_clock(self, paused: bool) -> None:
        self._paused = paused
        self._pedals = {seat: _Pedals() for seat in _SEATS}
        self._pending = 0
        self._last_tick = self._clock()

    def pause(self, paused: bool) -> str:
        if self._simulation is None or type(paused) is not bool:
            return _error("当前没有可暂停的运输。")
        if paused != self._paused:
            self._reset_clock(paused)
        return _ok()

    def restart(self) -> str:
        if self._simulation is None:
            return _error("请先选择运输路线。")
        self._save_if_finished(force=True)
        self._simulation.reset()
        self._begin()
        return _ok()

    def leave(self) -> str:
        if self._simulation is not None:
            self._save_if_finished(force=True)
        self._simulation = None
        self._map = "{}"
        return _ok()

    def map_data(self) -> str:
        return self._map

    def _available(self, seat: TruckId) -> bool:
        sim = self._simulation
        return (sim is not None and seat in _SEATS and sim.ai_truck != seat and not self._paused
                and sim.delivery_result is None and not sim.vehicle(seat).finished)

    def input(self, seat: TruckId, throttle: float, brake: float, steering: float, reverse: bool,
              speed_limit_pct: int = 60, gear: str = "D") -> str:
        if not self._available(seat):
            return _error("当前没有可驾驶的座位。")
        try:
            selected = MountainGear(gear)
            cap = mountain_forward_speed_limit_mps(speed_limit_pct, selected)
            controls = MountainDriveInput(throttle, brake, steering, reverse, selected, cap)
        except ValueError:
            return _error("驾驶输入超出范围。")
        # The zero speed band on the desktop also disables reverse throttle.
        self._pedals[seat].requested = controls if speed_limit_pct else replace(controls, throttle=0)
        return _ok()

    def action(self, seat: TruckId, action: str) -> str:
        if not self._available(seat):
            return _error("当前没有可操作的座位。")
        sim = self._simulation
        if action == "park":
            result = sim.toggle_parking_brake(seat)
        elif action == "cargo":
            result = sim.service_cargo(seat)
        else:
            return _error("不支持这项操作。")
        message = _FEEDBACK[result.value]
        self._feedback = f"{seat} 车 · {message}"
        if result not in _ACCEPTED:
            return _error(message)
        self._save_if_finished()
        return _ok(message=message)

    def _advance(self, sim: MountainTrafficSimulation) -> None:
        now = self._clock()
        elapsed = max(0, now - self._last_tick)
        self._last_tick = now
        if elapsed > _BACKLOG_NS:
            elapsed = _MAX_STEPS * _STEP_NS
        self._pending = min(self._pending + elapsed, _BACKLOG_NS)
        count = min(self._pending // _STEP_NS, _MAX_STEPS)
        self._pending -= count * _STEP_NS
        for _ in range(count):
            sim.step(self._pedals["A"].for_step(sim, "A"), self._pedals["B"].for_step(sim, "B"), _STEP_S)
            if sim.delivery_result is not None:
                break

    def _save_if_finished(self, *, force: bool = False) -> None:
        sim = self._simulation
        if sim is None or sim.delivery_result is None or self._saved:
            return
        if not force and self._clock() < self._next_retry:
            return
        try:
            save_delivery(self._history, self._match_id, sim.delivery.key, sim.difficulty.value,
                          sim.ai_truck, sim.delivery_result)
        except (OSError, sqlite3.Error):
            self._next_retry = self._clock() + 1_000_000_000
            self._feedback = "本机记录保存失败，请检查存储空间。"
        else:
            self._saved = True

    def state(self) -> str:
        sim = self._simulation
        if sim is None:
            return _ok(status="closed")
        if not self._paused and sim.delivery_result is None:
            self._advance(sim)
        self._save_if_finished()
        controls = {}
        for seat in _SEATS:
            ai = sim.ai_truck == seat
            active = self._available(seat)
            controls[seat] = {
                "connected": not ai, "enabled": active, "receiving": active, "fault_latched": False,
                "ai": ai, "left": False, "driver_name": "AI" if ai else "玩家",
            }
        feedback, self._feedback = self._feedback, ""
        return _ok(
            status="joined", seat=self._seat, dual=sim.ai_truck is None, paused=self._paused,
            feedback=feedback, history_saved=self._saved,
            destinations={seat: asdict(sim.destination_status(seat)) for seat in _SEATS},
            view={"seat": self._seat, "state": encode_delivery_snapshot(sim), "controls": controls,
                  "pause_reason": "local_menu" if self._paused else ""},
        )

    def history(self) -> str:
        try:
            records = [dict(row) for row in read_deliveries(self._history)]
        except (OSError, sqlite3.Error):
            return _error("无法读取本机记录，请检查存储空间。")
        for row in records:
            row.update(a_serviced=bool(row["a_cargo"]), b_serviced=bool(row["b_cargo"]),
                       succeeded=bool(row["succeeded"]))
        return _ok(records=records)

    def csv_export(self) -> str:
        try:
            rows = read_deliveries(self._history)
            if not rows:
                return _error("暂无可导出的本机记录。")
            with StringIO(newline="") as stream:
                write_csv(stream, rows)
                return _ok(csv="\ufeff" + stream.getvalue())
        except (OSError, sqlite3.Error, ValueError):
            return _error("无法导出记录，请检查存储空间。")
