"""Bridge one UE window to an existing authoritative Tianmen LAN seat."""

from collections import deque
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep

from rover.core.mountain_traffic import MountainTrafficSimulation, TrafficVehicle, TruckId
from rover.core.tianmen_ue_session import UEPedals, estimate_steer, ue_snapshot
from rover.desktop.mountain_lan_client import DeliveryLanConnection
from rover.desktop.tianmen_menu_brake import MenuBrake
from rover.desktop.tianmen_ue_peer import ROOM_KEYS, UEPeer
from rover.desktop.tianmen_ue_process import _PAUSE, _blend_pose, _pose_delta


class _LanMotion:
    """One chassis' playback clock. A correction on one seat must not jerk the other."""

    def __init__(self) -> None:
        self.steps: deque[tuple[float, float, dict, tuple[float, ...]]] = deque(maxlen=12)
        self.cursor = self.last = self.interval = 0.0
        self.rate = 1.0

    def _advance(self, now: float) -> None:
        # Never predict beyond the last received pose, even through a packet gap.
        self.cursor = min(self.steps[-1][1], self.cursor + max(0, now - self.last) * self.rate)
        self.last = now
        while len(self.steps) > 1 and self.steps[0][1] <= self.cursor:
            self.steps.popleft()

    def push(self, before: dict, current: dict, start: float, end: float, now: float) -> None:
        dt = end - start
        delta = _pose_delta(before, current, dt)
        if dt == 0 and delta is not None and not any(delta):
            return
        if delta is None or not 0 < dt <= _PAUSE:
            self.steps.clear()
            return
        if not self.steps:
            self.cursor, self.last, self.interval, self.rate = start, now, dt, 1.0
        else:
            self._advance(now)
            # The 20 ms host clock and 50 ms polls alternate 40/60 ms steps.
            # Keep one typical interval plus a small jitter reserve. Correct drift
            # gradually instead of restarting interpolation at every receipt.
            self.interval += .1 * (dt - self.interval)
            error = end - self.cursor - (self.interval + .03)
            target = 1 + max(-.08, min(.08, 2 * error))
            self.rate += .2 * (target - self.rate)
        self.steps.append((start, end, before, delta))

    def sample(self, live: dict, now: float) -> dict:
        if not self.steps:
            return live
        self._advance(now)
        if self.cursor >= self.steps[-1][1]:
            return live
        start, end, before, delta = self.steps[0]
        fraction = max(0, (self.cursor - start) / (end - start))
        return _blend_pose(before, delta, fraction, live)


class DeliveryLanUE:
    """Qt owns the authenticated connection, readiness, leave, reconnect and settlement.

    The worker receives only immutable vehicle records and detached UE frame data.
    It never advances the simulation or passes room credentials to the game.
    """

    def __init__(self, player: TruckId, *, route: str, difficulty: str, game: Path | None = None,
                 log_dir: Path | None = None, check: str | None = None) -> None:
        self._player = player
        self._other: TruckId = "B" if player == "A" else "A"
        self._route, self._difficulty = route, difficulty
        self._options = dict(game=game, log_dir=log_dir, check=check)
        self.ready = False
        self.done = Event()
        self.error: str | None = None
        self.acknowledged = False
        self.log: Path | None = None
        self.screenshot: Path | None = None
        self._stop = Event()
        self._lock = Lock()
        self._worker = Thread(target=self._run, name=f"tianmen-ue-lan-{player}", daemon=True)
        self._connection: DeliveryLanConnection | None = None
        self._status = "waiting"
        self._peer_state = ""
        self._room_action: str | None = None
        self._drain_pending = False
        self._frame: dict | None = None
        self._motion = {key: _LanMotion() for key in ("a", "b")}
        self._received_at = 0.0
        self._vehicle: TrafficVehicle | None = None
        self._teammate: TrafficVehicle | None = None
        self._pedals = UEPedals()
        self._menu = False
        self._menu_brake = MenuBrake()
        self._control_at: float | None = None
        self._steer = 0.0

    def start(self) -> None:
        self._worker.start()

    def close(self, *, wait: bool = False) -> None:
        self._stop.set()
        self.pause()
        if wait and self._worker.ident is not None:
            self._worker.join(timeout=4)

    def _brake(self) -> None:
        # The menu has no live axes, but it can still have a queued parking
        # toggle. Do not let that edge survive a lost focus or connection.
        if (self._control_at is not None or self._menu) and self._connection is not None:
            self._connection.cancel_input()
        self._menu = False
        self._menu_brake.reset()
        self._control_at = None
        self._steer = 0.0
        self._pedals.reset()

    def _suspend(self, status: str = "retrying") -> None:
        # A quick disconnect and resume can both fit between two UE polls.
        # Consume the pending packet even if UE never saw the paused status.
        self._drain_pending |= not self._status
        if status != self._status:
            self._room_action = None
        self._brake()
        self._status = status
        for motion in self._motion.values():
            motion.steps.clear()
        self._connection = None

    def set_peer_state(self, state: str) -> None:
        with self._lock:
            self._peer_state = state

    def set_room_prompt(self, status: str) -> None:
        with self._lock:
            if self._status != status and not (self._frame and self._frame["done"]):
                self._suspend(status)

    def take_room_action(self) -> str | None:
        with self._lock:
            action, self._room_action = self._room_action, None
            return action

    def pause(self) -> None:
        """Hold the last authoritative pose until Qt supplies a fresh frame."""
        with self._lock:
            self._suspend()

    def update(self, simulation: MountainTrafficSimulation, connection: DeliveryLanConnection,
               *, status: str = "", fresh: bool = True) -> None:
        """Called by Qt after applying the validated room snapshot to its simulation."""
        with self._lock:
            if self._stop.is_set() or self.done.is_set() or (self._frame and self._frame["done"]):
                return
            if self._connection is not connection:
                self._suspend()
            if (connection.config.seat != self._player or simulation.delivery is None
                    or simulation.delivery.key != self._route or simulation.difficulty.value != self._difficulty):
                self._suspend()
                raise ValueError("UE5 试驾座位、路线或难度与当前房间不一致。")
            if status:
                self._suspend(status)
            if not fresh:
                return

            now = monotonic()
            teammate = simulation.vehicle(self._other)
            other_steer = 0.0
            terminal = simulation.delivery_result is not None
            if terminal:
                self._brake()
            previous = self._frame
            if terminal or status or self._status or now - self._received_at > _PAUSE:
                previous = None
            if previous and self._teammate:
                dt = simulation.elapsed_s - previous["elapsed_s"]
                if 0 < dt <= _PAUSE:
                    other_steer = estimate_steer(self._teammate.truck, teammate.truck, dt)

            self._connection = connection
            if terminal or not status:
                self._room_action = None
            self._status = "" if terminal else status
            self._received_at = now
            self._vehicle = simulation.vehicle(self._player)
            if self._menu and not connection.done.is_set() and self._menu_brake.update(self._vehicle):
                connection.request_action("park")
            self._teammate = teammate
            self._frame = ue_snapshot(simulation, {self._player: self._steer, self._other: other_steer})
            for key, motion in self._motion.items():
                if previous is None:
                    motion.steps.clear()
                else:
                    motion.push(previous[key], self._frame[key], previous["elapsed_s"], self._frame["elapsed_s"], now)

    def _display(self, now: float) -> dict:
        assert self._frame is not None
        current = self._frame.copy()
        for key, motion in self._motion.items():
            current[key] = motion.sample(current[key], now)
        role = self._player.lower()
        current[role] = dict(current[role], steer=self._steer)
        current["peer"] = self._peer_state if not current["done"] else ""
        return current

    def _exchange(self, msg: dict | None, *, stale: bool = False) -> tuple[dict, str] | None:
        """UEPeer validates the packet and consumes each action id exactly once."""
        now = monotonic()
        link = self._connection
        if self._frame is None:
            return None
        terminal = self._frame["done"]
        if not terminal and link is not None and (link.done.is_set() or now - self._received_at > _PAUSE):
            self._suspend()
        if stale or self._drain_pending or (msg is not None and not msg["focused"]):
            self._room_action = None
            self._brake()
        elif msg is not None and msg["action"] in ROOM_KEYS.values():
            if not terminal and not msg.get("menu") and msg["action"] == ROOM_KEYS.get(self._status):
                self._room_action = msg["action"]
        elif msg is not None and not self._status and not terminal and link is not None:
            assert self._vehicle is not None
            if msg.get("menu"):
                # Keep receiving the real room's clock, seat and link state.
                # Cancel old controls once, so later polls cannot discard
                # the stationary parking request generated by update().
                if not self._menu:
                    link.cancel_input()
                    self._control_at = None
                    self._steer = 0.0
                    self._pedals.reset()
                    self._menu = True
                return self._display(now), ""
            if self._menu:
                self._menu_brake.reset()
                self._menu = False
            dt = 1 / 60 if self._control_at is None else min(.1, now - self._control_at)
            self._control_at = now
            self._steer = msg["steer"]
            link.submit_input(self._pedals.controls(
                self._vehicle, dt, throttle=msg["throttle"], steer=self._steer,
                brake=msg["brake"], limit=msg["limit"],
            ))
            if msg["action"] in ("service", "park"):
                link.request_action("cargo" if msg["action"] == "service" else "park")
        if msg is None:
            return None
        self._drain_pending = False
        return self._display(now), "" if terminal else self._status

    def _run(self) -> None:
        try:
            with UEPeer(self._player, route=self._route, difficulty=self._difficulty, **self._options) as peer:
                self.log, self.screenshot = peer.log, peer.screenshot
                while not self._stop.is_set():
                    code = peer.exit_code
                    if code is not None:
                        if code or not self.ready:
                            self.error = f"UE5 试驾窗口异常退出（{code}），可重新打开试驾。"
                        return
                    with self._lock:
                        msg = peer.poll()
                        if msg is not None:
                            self.ready = True
                            self.acknowledged = peer.acknowledged
                        response = self._exchange(msg, stale=peer.stale)
                    if response is not None:
                        state, status = response
                        peer.reply(state, status=status)
                    else:
                        sleep(.001)
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc)
        finally:
            self.pause()
            self.done.set()
