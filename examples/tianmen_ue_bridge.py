"""Run a read-only, one-session UDP probe against the packaged Tianmen Win64 game.

The launcher owns a fresh short delivery and never ticks it or touches a live room.
Only the child process gets the loopback port and per-run token. Repeated probes
are safe because the same initial snapshot can be returned without side effects.
"""

import argparse
import json
from math import degrees, isfinite, remainder, tau
import os
from pathlib import Path
import secrets
import socket
import subprocess
from time import monotonic
from uuid import uuid4

from examples.export_tianmen_ue_graybox import _relative, _to_unreal
from rover.core.tianmen_delivery import build_delivery


_LOOPBACK = "127.0.0.1"
_MAX_PROBE = 1024
_LEVEL = "/Game/Tianmen/Maps/Lvl_TianmenGraybox"


def short_snapshot() -> dict:
    """Use the level exporter's exact origin, handedness and centimetre conversion."""
    scene, simulation = build_delivery("short")
    first = scene.road.samples[0]
    origin = first.x_m, first.y_m, first.z_m
    snapshot = {"v": 1, "kind": "snapshot", "route": simulation.delivery.key}
    for role in ("A", "B"):
        vehicle = simulation.vehicle(role)
        truck = vehicle.truck
        xyz = truck.x_m, truck.y_m, truck.z_m
        x, y, z = _to_unreal(_relative(xyz, origin))
        snapshot[role.lower()] = {
            "x_cm": x, "y_cm": y, "z_cm": z,
            "yaw_deg": degrees(remainder(-truck.heading_rad, tau)),
            "s_m": truck.s_m, "speed_mps": truck.speed_mps,
            "length_m": truck.dimensions.length_m, "width_m": truck.dimensions.width_m,
            "loaded": vehicle.loaded, "parking_brake": vehicle.parking_brake,
            "task": "unload" if vehicle.loaded else "load",
        }
    return snapshot


def probe_sequence(packet: bytes, token: str) -> int | None:
    """Silently drop unexpected datagrams, including all command-like extensions."""
    if len(packet) > _MAX_PROBE:
        return None
    try:
        message = json.loads(packet.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict) or message.keys() != {"v", "kind", "token", "seq"}:
        return None
    if type(message["v"]) is not int or message["v"] != 1 or message["kind"] != "probe":
        return None
    received = message["token"]
    if not isinstance(received, str) or not received.isascii() or not secrets.compare_digest(received, token):
        return None
    seq = message["seq"]
    return seq if type(seq) is int and 0 < seq < 2**31 else None


def _run(game: Path, log: Path, timeout: float) -> dict:
    snapshot = short_snapshot()
    token = secrets.token_hex(16)
    command = [
        str(game), _LEVEL, "-TianmenBridgeProbe", "-NullRHI", "-Unattended",
        "-NoSound", "-NoPause", "-NoSplash", f"-ABSLOG={log}",
    ]
    replies = 0
    last_seq = None
    timed_out = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((_LOOPBACK, 0))
        env = dict(os.environ, ROVER_UE_BRIDGE_PORT=str(sock.getsockname()[1]), ROVER_UE_BRIDGE_TOKEN=token)
        started = monotonic()
        with subprocess.Popen(
            command, cwd=game.parent, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as child:
            try:
                while child.poll() is None:
                    remaining = started + timeout - monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    sock.settimeout(min(0.05, remaining))
                    try:
                        packet, peer = sock.recvfrom(65535)
                    except (TimeoutError, ConnectionResetError):
                        continue
                    if peer[0] != _LOOPBACK:
                        continue
                    seq = probe_sequence(packet, token)
                    if seq is None:
                        continue
                    reply = dict(snapshot, seq=seq, token=token)
                    sock.sendto(json.dumps(reply, allow_nan=False).encode("utf-8"), peer)
                    replies += 1
                    last_seq = seq
            finally:
                if child.poll() is None:
                    child.kill()

    confirmed = log.is_file() and b"TIANMEN_BRIDGE_OK" in log.read_bytes()
    return {
        "ok": not timed_out and child.returncode == 0 and replies > 0 and confirmed,
        "game": str(game), "log": str(log), "exit_code": child.returncode,
        "timed_out": timed_out, "elapsed_s": round(monotonic() - started, 3),
        "ue_confirmed": confirmed, "replies": replies, "last_seq": last_seq, "snapshot": snapshot,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True, help="packaged Binaries/Win64/TianmenGraybox.exe")
    parser.add_argument("--report", type=Path, required=True, help="output JSON file beside a fresh UE log")
    parser.add_argument("--timeout", type=float, default=60.0, help="startup and exchange deadline in seconds")
    options = parser.parse_args(argv)
    game, report = options.game.resolve(), options.report.resolve()
    if not game.is_file():
        parser.error(f"packaged executable missing: {game}")
    if report.suffix.lower() != ".json" or report == game:
        parser.error("--report must be a separate .json file")
    if not isfinite(options.timeout) or options.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    report.parent.mkdir(parents=True, exist_ok=True)
    # A previous successful log must never satisfy a new run.
    log = report.with_name(f"{report.stem}-{uuid4().hex[:10]}.log")
    try:
        data = _run(game, log, options.timeout)
    except OSError as exc:
        data = {"ok": False, "error": str(exc), "game": str(game), "log": str(log)}
    report.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Tianmen UE bridge {'OK' if data['ok'] else 'FAILED'}: {report}")
    return 0 if data["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
