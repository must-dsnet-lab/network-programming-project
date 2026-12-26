"""One private loopback link to a UE seat. The host owns time, motion and settlement."""

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
from time import monotonic

from rover.desktop.tianmen_dual_windows import place_game_window, primary_windows
from rover.desktop.tianmen_ue_process import (
    _DISCONNECT, _PAUSE, _TRIAL_ROOTS, _read_controls, resolve_ue_game,
)


ROOM_KEYS = {"reconnecting": "reconnect", "host_retry": "reconnect", "reset_required": "recover"}


class UEPeer:
    def __init__(self, player: str, *, route: str, difficulty: str, game: Path | None = None,
                 log_dir: Path | None = None, check: str | None = None, dual: bool = False):
        if player not in ("A", "B") or route not in ("short", "medium", "long"):
            raise ValueError("Invalid UE seat or route")
        if difficulty not in ("easy", "normal", "hard") or check not in (None, "route", "render", "input"):
            raise ValueError("Invalid UE difficulty or probe")
        self.player = player
        self._dual = dual
        self._trip = player, route, difficulty
        self._game = resolve_ue_game(game, shared=True)
        folder = (log_dir or _TRIAL_ROOTS.get(self._game, self._game.parent) / "Logs").resolve()
        self.log = folder / f"shared-{player}-{secrets.token_hex(5)}.log"
        self.screenshot = self.log.with_suffix(".png")
        self._args = [str(self._game), "/Game/Tianmen/Maps/Lvl_TianmenGraybox", "-TianmenDelivery",
                      "-TianmenShared", "-NoSplash", "-NoPause", f"-ABSLOG={self.log}",
                      f"-TianmenRoute={route}", f"-TianmenDifficulty={difficulty}"]
        if player == "B":
            self._args.append("-TianmenPlayerB")
        self._initial_frame = None
        if dual:
            self._args += ["-TianmenDual", "-Windowed"]
            if check:
                # Preserve the resolution of the reproducible offscreen performance probe.
                self._args += ["-ResX=1280", "-ResY=800"]
            else:
                plan = primary_windows()[0 if player == "A" else 1]
                self._initial_frame = plan.outer
                x, y, width, height = plan.client
                settings = "[/Script/EngineSettings.GeneralProjectSettings]"
                self._args += [
                    "-ini:Engine:[/Script/Engine.UserInterfaceSettings]:bAllowHighDPIInGameMode=True",
                    f"-ini:Game:{settings}:MinWindowWidth={min(width, 640)},"
                    f"{settings}:MinWindowHeight={min(height, 480)}",
                    f"-ResX={width}", f"-ResY={height}", f"-WinX={x}", f"-WinY={y}",
                ]
        else:
            self._args += ["-ResX=2560", "-ResY=1600", "-WindowedFullscreen"]
        if check:
            self._args += ["-Unattended", "-NoSound", "-TianmenDeliveryCheck"]
            if check == "render":
                self._args += ["-RenderOffscreen", "-ForceRes", f"-TianmenDeliveryScreenshot={self.screenshot.as_posix()}"]
            else:
                self._args.append("-NullRHI")
                if check == "input":
                    self._args.append("-TianmenDeliveryInputCheck")
        self._token = secrets.token_hex(16)
        self._address: tuple[str, int] | None = None
        self._last: float | None = None
        self._seq = self._ack = 0
        self._blocked = False
        self._status = ""
        self._last_event = None
        self._focused = False
        self._room_key = ""
        self._terminal_at: float | None = None
        self.acknowledged = False

    def __enter__(self):
        self.log.parent.mkdir(parents=True, exist_ok=True)
        temp = self.log.parent.parent / "Temp" / self.player
        temp.mkdir(parents=True, exist_ok=True)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.bind(("127.0.0.1", 0))
            self._sock.setblocking(False)
            env = dict(os.environ, TEMP=str(temp), TMP=str(temp), ROVER_UE_BRIDGE_TOKEN=self._token,
                       ROVER_UE_BRIDGE_PORT=str(self._sock.getsockname()[1]))
            # Separate per-seat game settings; an old fullscreen preference cannot resize both views.
            self._child = subprocess.Popen([*self._args, f"-UserDir={temp.as_posix()}"],
                                           cwd=self._game.parent, env=env,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._spawned = monotonic()
            return self
        except BaseException:
            self._sock.close()
            raise

    def __exit__(self, *exc):
        self._sock.close()
        if self._child.poll() is None:
            self._child.terminate()
            try:
                self._child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._child.kill()
                self._child.wait(timeout=3)

    @property
    def exit_code(self) -> int | None:
        return self._child.poll()

    @property
    def started(self) -> bool:
        return self._last is not None

    @property
    def stale(self) -> bool:
        return self._last is None or monotonic() - self._last > _PAUSE

    def poll(self) -> dict | None:
        """Drain a bounded batch and keep a single unacknowledged button edge."""
        if self.exit_code is not None:
            return None
        now = monotonic()
        if self._last is None and now - self._spawned > 90:
            raise RuntimeError(f"{self.player} 车 UE5 启动超时，请检查 {self.log.name}。")
        if self._last is not None and now - self._last > _DISCONNECT:
            raise RuntimeError(f"{self.player} 车与 UE5 连接中断，请检查 {self.log.name}。")
        if self._terminal_at is not None and now - self._terminal_at > 6:
            raise RuntimeError(f"{self.player} 车 UE5 结算确认超时。")
        latest = None
        action = ""
        lost_focus = self.started and self.stale
        for _ in range(32):
            try:
                data, address = self._sock.recvfrom(65535)
            except (BlockingIOError, ConnectionResetError):
                break
            if address[0] != "127.0.0.1" or self._address not in (None, address):
                continue
            msg = _read_controls(data, self._token, shared=True, dual=self._dual)
            if msg is None or msg["seq"] <= self._seq:
                continue
            if (msg.get("player", "A"), msg.get("route", "short"), msg.get("difficulty", "normal")) != self._trip:
                continue
            if msg["finished_ack"] and self._terminal_at is None:
                continue
            event = msg["action_id"]
            if event != self._ack:
                if event != self._ack + 1 or not msg["action"] or action:
                    continue
                action = msg["action"]
                self._ack = event
            lost_focus |= not msg["focused"]
            self._address, self._seq, self._last = address, msg["seq"], now
            self.acknowledged |= msg["finished_ack"]
            latest = msg
        if latest:
            if self._initial_frame is not None:
                place_game_window(self._child.pid, self._initial_frame)
                self._initial_frame = None
            # Preserve a blur edge even when focus returns in the same socket batch.
            latest["focused"] = not lost_focus
            if self._blocked or lost_focus:
                latest.update(throttle=0.0, steer=0.0, brake=True)
            if lost_focus or (self._blocked and action != ROOM_KEYS.get(self._status)):
                action = ""
            elif not self._blocked and action in ROOM_KEYS.values():
                action = ""
            latest["action"] = action
            self._focused = latest["focused"]
            self._room_key = action if action in ROOM_KEYS.values() else ""
        return latest

    def _record_transition(self, state: dict, status: str) -> None:
        """Only allowlisted codes. Keep raw frames, identities and credentials out of diagnostics."""
        peer = state.get("peer")
        peer = peer if peer in ("waiting", "offline", "protected", "left", "ai") else "-"
        event = ("finished" if state["done"] else status or "driving", peer, self._focused)
        if event == self._last_event and not self._room_key:
            return
        self._last_event = event
        key, self._room_key = self._room_key, ""
        try:
            with self.log.with_suffix(".room.log").open("a", encoding="utf-8") as timeline:
                timeline.write(f"{monotonic()-self._spawned:.3f} status={event[0]} peer={peer} "
                               f"focused={int(self._focused)} key={key or '-'}\n")
        except OSError:
            pass  # Driving remains available when optional diagnostics cannot be written.

    def reply(self, state: dict, *, status: str = "") -> None:
        if self._address is None:
            return
        if status not in ("", "ready", "waiting", "paused", "reconnecting", "reset_required",
                          "retrying", "offline", "login_required", "host_offline", "host_retry", "both_offline"):
            raise ValueError("Invalid seat status")
        if "peer" in state:
            self._record_transition(state, status)
        self._status = status
        self._blocked = status not in ("", "ready")
        payload = dict(state, v=2, kind="state", token=self._token, seq=self._seq,
                       status=status, action_ack=self._ack)
        try:
            self._sock.sendto(json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(), self._address)
        except (BlockingIOError, ConnectionResetError):
            return
        if state["done"] and self._terminal_at is None:
            self._terminal_at = monotonic()
