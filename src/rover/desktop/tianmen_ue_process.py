"""One local delivery, with a Python simulation and one UE client."""

import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
from threading import Event
from time import monotonic
from typing import TYPE_CHECKING

from rover.core.mountain_traffic import DeliveryResult

if TYPE_CHECKING:
    from rover.core.tianmen_ue_session import TianmenUESession


_PREFLIGHT = Path("F:/RoverUE5/TianmenGraybox/Preflight")
_DEFAULT_TRIAL = Path("D:/RoverUE5/Checks/Stage17")
_ENGINE_TRIAL = _PREFLIGHT / "Engine59/Twin"
_DAILY_TRIALS = (_DEFAULT_TRIAL, _DEFAULT_TRIAL.with_name("Stage141"), _DEFAULT_TRIAL.with_name("Stage14"),
                 _DEFAULT_TRIAL.with_name("Stage13"), _ENGINE_TRIAL)
_TRIALS = (*_DAILY_TRIALS, _PREFLIGHT / "CabLayout")
_BINARY = Path("Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe")
_TRIAL_ROOTS = {(root / _BINARY).resolve(): root for root in _TRIALS}
_KEYS = {"v", "kind", "token", "seq", "focused", "limit", "steer", "throttle", "brake",
         "action_id", "action", "finished_ack"}
_CONFIRMATIONS = {"player": ("B",), "route": ("medium", "long"), "difficulty": ("easy", "hard")}
_INPUT_KEYS = _KEYS | _CONFIRMATIONS.keys() | {"menu"}
_STEP = 1 / 60
_PAUSE = .35
_DISCONNECT = 5.0


def resolve_ue_game(game: Path | None = None, *, shared: bool = False) -> Path:
    override = os.environ.get("ROVER_TIANMEN_UE_GAME")
    if game is None and override:
        game = Path(override)
    if game is None:
        roots = (_DEFAULT_TRIAL,) if shared else _DAILY_TRIALS
        game = next((root / _BINARY for root in roots if (root / _BINARY).is_file()), None)
    if game is None or not game.is_file():
        if shared:
            raise RuntimeError("找不到 UE5 双人试驾包。请安装 1.7 版或设置 ROVER_TIANMEN_UE_GAME。")
        raise RuntimeError("找不到 UE5 试驾包，请检查安装位置或 ROVER_TIANMEN_UE_GAME。")
    result = game.resolve()
    if shared and result in _TRIAL_ROOTS and _TRIAL_ROOTS[result] != _DEFAULT_TRIAL:
        raise RuntimeError("当前入口固定了旧版试驾包。请从 Stage17 启动 1.7 双人版。")
    return result


def _read_controls(data: bytes, token: str, *, shared: bool = False, dual: bool = False) -> dict | None:
    if len(data) > 1024:
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(msg, dict):
        return None
    shared_flag = msg.pop("shared", None) if shared else None
    # The original v2 input denotes A on a short, normal run. Only non-defaults are sent.
    if not _KEYS <= msg.keys() <= _INPUT_KEYS:
        return None
    if any(key in msg and msg[key] not in choices for key, choices in _CONFIRMATIONS.items()):
        return None
    key = msg["token"]
    if not isinstance(key, str) or not key.isascii() or not secrets.compare_digest(key, token):
        return None
    if "menu" in msg and msg["menu"] is not True:
        return None
    restart = msg["action"] == "restart" and msg.get("menu") and (not shared or dual)
    if msg["kind"] != "input" or (not restart and msg["action"] not in ("", "park", "service")
                                  and not (shared and msg["action"] in ("reconnect", "recover"))):
        return None
    if any(type(msg[k]) is not bool for k in ("focused", "brake", "finished_ack")):
        return None
    if any(type(msg[k]) is not int for k in ("seq", "v", "limit", "action_id")):
        return None
    if msg["v"] != 2 or msg["limit"] not in (0, 6, 14, 24, 36, 48) or not 0 < msg["seq"] < 2**31:
        return None
    if any(type(msg[k]) not in (float, int) or not -1 <= msg[k] <= 1 for k in ("throttle", "steer")):
        return None
    if shared and shared_flag is not True:
        raise RuntimeError("当前 UE5 包未确认双人能力，请使用 1.7 或更新版试驾包。")
    return msg


_POSE_FIELDS = ("x_cm", "y_cm", "z_cm", "yaw_deg", "pitch_deg", "roll_deg")


def _pose_delta(before: dict, current: dict, dt_s: float) -> tuple[float, ...] | None:
    """Return a continuous step, or None for an immediate authoritative correction."""
    if (current["parked"] or before["parked"] or before["reversing"] != current["reversing"]
            or before.get("off_road") != current.get("off_road")):
        return None
    if current.get("off_road"):
        # Clip the buffer at touchdown or out-of-bounds. During the fall use
        # the 3D speed and allow for a larger change between LAN samples.
        if "fall_speed_mps" not in current or "fall_speed_mps" not in before:
            return None
        speed = max(before["fall_speed_mps"], current["fall_speed_mps"])
        angle_limit = max(5.0, 180.0 * dt_s)
    else:
        if current["speed_mps"] == 0:
            return None
        speed = max(before["speed_mps"], current["speed_mps"])
        angle_limit = 5.0
    delta = [current[key] - before[key] for key in _POSE_FIELDS[:3]]
    yaw = math.remainder(current["yaw_deg"] - before["yaw_deg"], 360)
    pitch = current["pitch_deg"] - before["pitch_deg"]
    roll = current.get("roll_deg", 0.0) - before.get("roll_deg", 0.0)
    # Allow for slope and turning about the rear axle, but snap to corrections and teleports.
    travel_cm = 100 * dt_s * speed
    if math.hypot(*delta) > max(1.0, 2 * travel_cm) or max(abs(yaw), abs(pitch), abs(roll)) > angle_limit:
        return None
    return (*delta, yaw, pitch, roll)


def _blend_pose(before: dict, delta: tuple[float, ...], fraction: float, live: dict) -> dict:
    """Interpolate only the visible chassis, never the speed, controls or mission state."""
    pose = live.copy()
    for key, movement in zip(_POSE_FIELDS, delta):
        pose[key] = before.get(key, 0.0) + fraction * movement
    pose["yaw_deg"] = math.remainder(pose["yaw_deg"], 360)
    return pose


def _display_pose(before: dict, current: dict, fraction: float, dt_s: float = _STEP) -> dict:
    delta = _pose_delta(before, current, dt_s)
    return current if delta is None else _blend_pose(before, delta, fraction, current)


class DeliveryHost:
    """The first authenticated UE port owns the seat until this process exits."""

    def __init__(self, session: "TianmenUESession", token: str, *, replay: bool = False, autopilot: bool = False):
        self.session = session
        self._token = token
        self._replay = replay
        self._autopilot = replay or autopilot
        self._peer = None
        self._seq = self._ack = 0
        self._debt = 0.0
        self._previous: dict | None = None
        self._active = False
        self._menu = False
        self.last_input: float | None = None
        self.acknowledged = False
        self.sent_result = False

    def _pause(self) -> None:
        if self._active:
            self.session.halt()
        self._active = False
        self._debt = 0.0
        self._previous = None

    def watchdog(self, now: float) -> None:
        if self.last_input is None:
            return
        gap = now - self.last_input
        if gap > _PAUSE:
            self._pause()
        if gap > _DISCONNECT:
            raise RuntimeError("UE5 试驾连接已中断，车辆已停止。请重新开始。")

    def handle(self, data: bytes, peer: tuple[str, int], now: float) -> bytes | None:
        if peer[0] != "127.0.0.1" or self._peer not in (None, peer):
            return None
        msg = _read_controls(data, self._token)
        if msg is None or msg["seq"] <= self._seq:
            return None
        # Only the launcher selects the seat and trip. Never downgrade on an old client.
        if self._peer is None:
            if (("route" not in msg and self.session.route != "short")
                    or ("difficulty" not in msg and self.session.difficulty != "normal")):
                raise RuntimeError("当前试驾包未确认所选路线或难度，请使用 1.4 版试驾包或选择 A 车短途普通难度。")
            if "player" not in msg and self.session.player == "B":
                raise RuntimeError("当前试驾包不支持 B 车，请使用 1.3 或更新版试驾包或选择 A 车。")
        if (msg.get("player", "A") != self.session.player or msg.get("route", "short") != self.session.route
                or msg.get("difficulty", "normal") != self.session.difficulty):
            return None
        event = msg["action_id"]
        if event not in (self._ack, self._ack + 1) or (event > self._ack and not msg["action"]):
            return None
        if msg["finished_ack"] and not self.sent_result:
            return None
        self.watchdog(now)
        self._peer = peer
        self._seq = msg["seq"]
        if self.session.result is None:
            if not self._active and self.last_input is not None:
                # A retried button may predate a watchdog stop or focus loss.
                self._ack = event
            if not msg["focused"]:
                self._pause()
                self._ack = event  # never replay a button from before focus loss
            elif msg.get("menu"):
                # Heartbeats continue. Freeze both the physics and its one-step
                # interpolation, including the fractional time at menu entry.
                if event > self._ack and msg["action"] == "restart":
                    self.session.simulation.reset()
                    self.session.halt()
                    self._previous = None
                    self._debt = 0.0
                self._ack = event
                self._menu = True
                self._active = True
            else:
                if self._active and not self._menu and self.last_input is not None:
                    self._debt += min(.1, now - self.last_input)
                self._menu = False
                self._active = True
                # Only the parent selects the pilot and clock. Real-time checks
                # share the player's fixed-step accumulator and interpolation.
                steps = 12 if self._replay else math.floor(self._debt / _STEP)
                if not self._replay:
                    self._debt -= steps * _STEP
                for step in range(steps):
                    if not self._replay and step == steps - 1:
                        # Use adjacent physics steps, even when one UE frame spans several steps.
                        self._previous = self.session.snapshot()
                    self.session.advance(
                        _STEP, throttle=msg["throttle"], steer=msg["steer"], brake=msg["brake"],
                        limit=msg["limit"], action=msg["action"] if event > self._ack else "",
                        autopilot=self._autopilot,
                    )
                    self._ack = event
                    if self.session.result is not None:
                        break
        self.last_input = now
        state = self.session.snapshot()
        self.sent_result = state["done"]
        if self._previous is not None and not self.sent_result:
            # One fixed step of visual latency handles zero-step frames without extrapolation.
            fraction = self._debt / _STEP
            state = dict(state, a=_display_pose(self._previous["a"], state["a"], fraction),
                         b=_display_pose(self._previous["b"], state["b"], fraction))
        self.acknowledged |= msg["finished_ack"]
        payload = dict(state, v=2, kind="state", token=self._token, seq=self._seq, action_ack=self._ack)
        return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def run_ue_delivery(
    stop: Event, *, game: Path | None = None, check: str | None = None, log_dir: Path | None = None,
    player: str = "A", route: str = "short", difficulty: str = "normal",
) -> DeliveryResult | None:
    """Run in the lobby worker. Only a UE-confirmed final state can be recorded."""
    if stop.is_set():
        return None
    if check not in (None, "route", "input", "render", "realtime", "menu"):
        raise ValueError("Unknown delivery check")
    if player not in ("A", "B"):
        raise ValueError("Expected player A or B")
    game = resolve_ue_game(game)
    from rover.core.tianmen_ue_session import TianmenUESession

    session = TianmenUESession(player, route=route, difficulty=difficulty)
    folder = (log_dir or _TRIAL_ROOTS.get(game, game.parent) / "Logs").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder.parent / "Temp"
    temp.mkdir(parents=True, exist_ok=True)
    log = folder / f"delivery-{secrets.token_hex(5)}.log"
    args = [str(game), "/Game/Tianmen/Maps/Lvl_TianmenGraybox", "-TianmenDelivery",
            "-NoSplash", "-NoPause", f"-ABSLOG={log}"]
    if player == "B":
        args.append("-TianmenPlayerB")
    if session.route != "short":
        args.append(f"-TianmenRoute={session.route}")
    if session.difficulty != "normal":
        args.append(f"-TianmenDifficulty={session.difficulty}")
    if check:
        args += ["-Unattended", "-NoSound", "-TianmenDeliveryCheck"]
        if check == "input":
            args.append("-TianmenDeliveryInputCheck")
        if check in ("render", "realtime", "menu"):
            args += ["-RenderOffscreen", "-ForceRes", "-ResX=2560", "-ResY=1600"]
            # The screenshot flag also turns the cab camera toward the dashboard.
            if check == "menu":
                args.append("-TianmenPauseCheck")
            if check in ("render", "menu"):
                args.append(f"-TianmenDeliveryScreenshot={log.with_suffix('.png').as_posix()}")
            else:
                args.append("-TianmenDeliveryRealtime")
        else:
            args.append("-NullRHI")
    else:
        args += ["-fullscreen", "-ResX=2560", "-ResY=1600"]

    token = secrets.token_hex(16)
    host = DeliveryHost(session, token, replay=check in ("route", "render", "menu"), autopilot=check == "realtime")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(.02)
        env = dict(os.environ, TEMP=str(temp), TMP=str(temp), ROVER_UE_BRIDGE_TOKEN=token,
                   ROVER_UE_BRIDGE_PORT=str(sock.getsockname()[1]))
        with subprocess.Popen(args, cwd=game.parent, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            started = monotonic()
            end_at = None
            try:
                while child.poll() is None:
                    if stop.is_set():
                        return None
                    now = monotonic()
                    if host.last_input is None and now - started > 60:
                        raise RuntimeError("UE5 未响应。请检查试驾包是否支持此次运输任务。")
                    if end_at is not None and now > end_at:
                        raise RuntimeError("UE5 未按时确认结算，已结束本局。")
                    host.watchdog(now)
                    try:
                        packet, peer = sock.recvfrom(65535)
                        reply = host.handle(packet, peer, monotonic())
                        if reply is not None:
                            sock.sendto(reply, peer)
                            if host.sent_result and end_at is None:
                                end_at = monotonic() + 6
                    except (TimeoutError, ConnectionResetError):
                        continue
            finally:
                if host.session.result is None:
                    host.session.halt()
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.kill()
            if stop.is_set():
                return None
            if child.returncode:
                state = "已确认结算" if host.acknowledged else "未确认结算"
                code = child.returncode & 0xffffffff
                raise RuntimeError(f"UE5 试驾异常退出（0x{code:08X}，{state}），请查看 {log.name}。")
            if host.last_input is None:
                raise RuntimeError(f"UE5 试驾退出前未连接大厅，请查看 {log.name}。")
            if host.sent_result and not host.acknowledged:
                raise RuntimeError("UE5 未确认本局结算，请重新开始。")
            return host.session.result if host.acknowledged else None
