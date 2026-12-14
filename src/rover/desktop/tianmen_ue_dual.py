"""Two local UE windows drive one delivery. Only the host advances the clock."""

from pathlib import Path
from threading import Event
from time import monotonic

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import DeliveryResult, TruckId
from rover.core.tianmen_delivery import build_delivery
from rover.core.tianmen_ue_session import UEPedals, ue_snapshot
from rover.desktop.tianmen_ue_peer import UEPeer
from rover.desktop.tianmen_ue_process import _STEP, _display_pose


_SEATS = ("A", "B")
_STOPPED = MountainDriveInput(0.0, 1.0, 0.0)


class _DualDrive:
    def __init__(self, route: str, difficulty: str):
        _, self.sim = build_delivery(route, difficulty=difficulty, ai_truck=None)
        self._pedals = {seat: UEPedals() for seat in _SEATS}
        self._steer = {seat: 0.0 for seat in _SEATS}
        self._inputs: dict[TruckId, dict] = {}
        self._last: float | None = None
        self._debt = 0.0
        self._previous: dict | None = None

    def _controls(self, seat: TruckId) -> MountainDriveInput:
        msg = self._inputs.get(seat)
        if msg is None:
            return _STOPPED
        return self._pedals[seat].controls(
            self.sim.vehicle(seat), _STEP, throttle=msg["throttle"], steer=msg["steer"],
            brake=msg["brake"], limit=msg["limit"],
        )

    def manual(self, now: float, packets: dict[TruckId, dict], *, stale=()) -> None:
        # Handle each button once, including frames without a physics step. A
        # silent window keeps its axes only while its last packet is fresh.
        for seat in _SEATS:
            if self.sim.delivery_result is not None:
                return
            msg = packets.get(seat)
            if seat in stale or (msg is not None and not msg["focused"]):
                self.sim.halt_and_park(seat)
                self._inputs.pop(seat, None)
                self._pedals[seat].reset()
                self._steer[seat] = 0.0
            elif msg is not None:
                self._inputs[seat] = msg
                self._steer[seat] = msg["steer"]
                if msg["action"] == "park":
                    self.sim.toggle_parking_brake(seat)
                elif msg["action"] == "service":
                    self.sim.service_cargo(seat)
        if not self._inputs:
            self._debt = 0.0
            self._previous = self._last = None
            return
        if self._last is not None:
            self._debt += min(.1, now - self._last)
        self._last = now
        steps = int(self._debt / _STEP)
        self._debt -= steps * _STEP
        for i in range(steps):
            if self.sim.delivery_result is not None:
                break
            if i == steps - 1:
                self._previous = ue_snapshot(self.sim, self._steer)
            self.sim.step(self._controls("A"), self._controls("B"), _STEP)

    def replay(self) -> None:
        """Verification only. One pair of fresh inputs buys one 0.2 s batch."""
        for _ in range(12):
            if self.sim.delivery_result is not None:
                break
            a, b = self.sim.delivery_controls("A"), self.sim.delivery_controls("B")
            self._steer.update(A=-a.steering, B=-b.steering)
            self.sim.step(a, b, _STEP)

    def frame(self) -> dict:
        state = ue_snapshot(self.sim, self._steer)
        if self._previous and not state["done"]:
            for key in ("a", "b"):
                state[key] = _display_pose(self._previous[key], state[key], self._debt / _STEP)
        return state


def _run(stop: Event, drive: _DualDrive, peers: dict[TruckId, UEPeer], *, replay: bool) -> DeliveryResult | None:
    pending = set()
    while not stop.is_set():
        packets = {seat: msg for seat, peer in peers.items() if (msg := peer.poll()) is not None}
        result = drive.sim.delivery_result
        exited = {seat: code for seat, peer in peers.items() if (code := peer.exit_code) is not None}
        for seat, code in exited.items():
            if code or not peers[seat].started:
                raise RuntimeError(f"{seat} 车 UE5 异常退出（0x{code & 0xffffffff:08X}），请查看 {peers[seat].log.name}。")
            if result is not None and not peers[seat].acknowledged:
                raise RuntimeError(f"{seat} 车 UE5 未确认本局结算。")
        if exited and (result is None or len(exited) == 2):
            return result
        if not packets:
            stop.wait(.001)
            continue

        status = ""
        recipients = packets.keys()
        if result is None:
            stale = {seat for seat, peer in peers.items() if peer.stale}
            if not all(peer.started for peer in peers.values()) or (replay and stale):
                status = "waiting"
                pending.clear()
            elif replay:
                pending.update(packets)
                if len(pending) < 2:
                    continue
                pending.clear()
                drive.replay()
                recipients = peers.keys()
            else:
                drive.manual(monotonic(), packets, stale=stale)
        state = drive.frame()
        for seat in recipients:
            peers[seat].reply(state, status=status)
    return None


def run_ue_dual(
    stop: Event, *, route: str = "short", difficulty: str = "normal", game: Path | None = None,
    log_dir: Path | None = None, check: str | None = None,
) -> DeliveryResult | None:
    """Return one settlement only after both UE processes acknowledge it and exit normally."""
    if stop.is_set():
        return None
    if check not in (None, "route", "render"):
        raise ValueError("Unknown dual delivery check")
    drive = _DualDrive(route, difficulty)
    options = dict(route=route, difficulty=difficulty, game=game, log_dir=log_dir, check=check, dual=True)
    with UEPeer("A", **options) as a, UEPeer("B", **options) as b:
        return _run(stop, drive, {"A": a, "B": b}, replay=check is not None)
