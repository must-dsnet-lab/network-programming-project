"""One local short haul, with a Python simulation and one UE client."""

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


_DEFAULT_TRIAL = Path("F:/RoverUE5/TianmenGraybox/Preflight/CabLayout")
_BINARY = Path("Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe")
_KEYS = {"v", "kind", "token", "seq", "focused", "limit", "steer", "throttle", "brake",
         "action_id", "action", "finished_ack"}
_STEP = 1 / 60
_PAUSE = .35
_DISCONNECT = 5.0


def _read_controls(data: bytes, token: str) -> dict | None:
    if len(data) > 1024:
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(msg, dict) or msg.keys() != _KEYS:
        return None
    key = msg["token"]
    if not isinstance(key, str) or not key.isascii() or not secrets.compare_digest(key, token):
        return None
    if msg["kind"] != "input" or msg["action"] not in ("", "park", "service"):
        return None
    if any(type(msg[k]) is not bool for k in ("focused", "brake", "finished_ack")):
        return None
    if any(type(msg[k]) is not int for k in ("seq", "v", "limit", "action_id")):
        return None
    if msg["v"] != 2 or msg["limit"] not in (0, 6, 14, 24, 36, 48) or not 0 < msg["seq"] < 2**31:
        return None
    if any(type(msg[k]) not in (float, int) or not -1 <= msg[k] <= 1 for k in ("throttle", "steer")):
        return None
    return msg


class DeliveryHost:
    """The first authenticated UE port owns the seat until this process exits."""

    def __init__(self, session: "TianmenUESession", token: str, *, replay: bool = False):
        self.session = session
        self._token = token
        self._replay = replay
        self._peer = None
        self._seq = self._ack = 0
        self._debt = 0.0
        self._active = False
        self.last_input: float | None = None
        self.acknowledged = False
        self.sent_result = False

    def _pause(self) -> None:
        if self._active:
            self.session.halt()
        self._active = False
        self._debt = 0.0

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
            else:
                if self._active and self.last_input is not None:
                    self._debt += min(.1, now - self.last_input)
                self._active = True
                # Replay advances the same physics in fixed steps and is only
                # selected by the parent test harness, never by an input packet.
                steps = 12 if self._replay else math.floor(self._debt / _STEP)
                if not self._replay:
                    self._debt -= steps * _STEP
                for _ in range(steps):
                    self.session.advance(
                        _STEP, throttle=msg["throttle"], steer=msg["steer"], brake=msg["brake"],
                        limit=msg["limit"], action=msg["action"] if event > self._ack else "",
                        autopilot=self._replay,
                    )
                    self._ack = event
                    if self.session.result is not None:
                        break
        self.last_input = now
        state = self.session.snapshot()
        self.sent_result = state["done"]
        self.acknowledged |= msg["finished_ack"]
        payload = dict(state, v=2, kind="state", token=self._token, seq=self._seq, action_ack=self._ack)
        return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def run_ue_delivery(
    stop: Event, *, game: Path | None = None, check: str | None = None, log_dir: Path | None = None,
) -> DeliveryResult | None:
    """Run in the lobby worker. Only a UE-confirmed final state can be recorded."""
    if stop.is_set():
        return None
    if check not in (None, "route", "input", "render"):
        raise ValueError("Unknown delivery check")
    if game is None:
        game = Path(os.environ.get("ROVER_TIANMEN_UE_GAME") or _DEFAULT_TRIAL / _BINARY)
    if not game.is_file():
        raise RuntimeError("找不到 UE5 试驾包，请检查安装位置或 ROVER_TIANMEN_UE_GAME。")
    from rover.core.tianmen_ue_session import TianmenUESession

    game = game.resolve()
    folder = log_dir or (game.parents[5] / "Logs" if game.is_relative_to(_DEFAULT_TRIAL) else game.parent / "Logs")
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder.parent / "Temp"
    temp.mkdir(parents=True, exist_ok=True)
    log = folder / f"delivery-{secrets.token_hex(5)}.log"
    args = [str(game), "/Game/Tianmen/Maps/Lvl_TianmenGraybox", "-TianmenDelivery",
            "-NoSplash", "-NoPause", f"-ABSLOG={log}"]
    if check:
        args += ["-Unattended", "-NoSound", "-TianmenDeliveryCheck"]
        if check == "input":
            args.append("-TianmenDeliveryInputCheck")
        if check == "render":
            args += ["-RenderOffscreen", "-ForceRes", "-ResX=2560", "-ResY=1600",
                     f"-TianmenDeliveryScreenshot={log.with_suffix('.png').as_posix()}"]
        else:
            args.append("-NullRHI")
    else:
        args += ["-fullscreen", "-ResX=2560", "-ResY=1600"]

    token = secrets.token_hex(16)
    host = DeliveryHost(TianmenUESession(), token, replay=check in ("route", "render"))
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
                        raise RuntimeError("UE5 未响应。请检查试驾包是否支持短途运输。")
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
            if child.returncode or host.last_input is None:
                raise RuntimeError(f"UE5 试驾未正常连接或退出，请查看 {log.name}。")
            if host.sent_result and not host.acknowledged:
                raise RuntimeError("UE5 未确认本局结算，请重新开始。")
            return host.session.result if host.acknowledged else None
