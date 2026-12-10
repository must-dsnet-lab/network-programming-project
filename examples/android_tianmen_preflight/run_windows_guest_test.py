"""Run an isolated Windows room with a parked driver for Android guest acceptance."""

import argparse
from dataclasses import dataclass, field
from ipaddress import IPv4Address
import json
from math import hypot
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, sleep

from rover.desktop.mountain_lan_client import DEFAULT_LAN_PORT, DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.protocol.tianmen_accounts import DEFAULT_ACCOUNT_PORT, TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener


_GUEST = "android-test-driver"
_HOST = "windows-test-driver"


def _report(event: str, **fields: object) -> None:
    print(f"{event} {json.dumps(fields, ensure_ascii=False)}", flush=True)


@dataclass
class GuestEvidence:
    origin: tuple[float, float] | None = None
    initial_load: bool | None = None
    recorded: set[str] = field(default_factory=set)

    def _once(self, event: str, **fields: object) -> None:
        if event not in self.recorded:
            self.recorded.add(event)
            _report(event, **fields)

    def observe(self, snapshot: dict) -> None:
        control = snapshot["controls"]["B"]
        vehicle = snapshot["state"]["vehicles"]["B"]
        truck = vehicle["truck"]
        position = truck["x_m"], truck["y_m"]
        if self.origin is None:
            self.origin = position
            self.initial_load = vehicle["loaded"]
        if control.get("driver_name") != _GUEST:
            return
        if control["connected"]:
            self._once("GUEST_BOUND", seat="B")
        if control["receiving"]:
            self._once("SIGNED_UDP", seat="B")
            distance = hypot(position[0] - self.origin[0], position[1] - self.origin[1])
            if distance >= 0.05 and abs(truck["speed_mps"]) >= 0.01:
                self._once("GUEST_MOVING", distance_m=round(distance, 3), speed_mps=round(truck["speed_mps"], 3))
            if "GUEST_MOVING" in self.recorded and vehicle["parking_brake"] and abs(truck["speed_mps"]) < 0.01:
                self._once("GUEST_PARKED", seat="B")
            if vehicle["loaded"] != self.initial_load:
                self._once("GUEST_CARGO", loaded=vehicle["loaded"])
        if control["left"]:
            self._once("GUEST_LEFT", seat="B")


def _wait_for_host(host: DeliveryLanConnection) -> dict:
    deadline = monotonic() + 12
    while not host.done.is_set() and monotonic() < deadline:
        snapshot = host.consume_snapshot()
        if snapshot is not None and snapshot["controls"]["A"].get("driver_name") == _HOST:
            return snapshot
        sleep(0.05)
    raise RuntimeError(host.error or "The Windows test driver could not join its room.")


def run(bind: str, account_port: int, base_port: int, data_dir: Path, duration: int) -> None:
    data_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
    account_certs = ensure_vehicle_certificate(data_dir / "account-certificates", bind)
    with tianmen_account_listener(account_certs, (bind, account_port), data_dir / "accounts.sqlite3") as endpoint:
        profile = TianmenAccountProfile(*endpoint, (account_certs / "ca.pem").read_text(encoding="ascii"))
        host_password, guest_password = token_urlsafe(24), token_urlsafe(24)
        register_tianmen_account(profile, _HOST, host_password)
        register_tianmen_account(profile, _GUEST, guest_password)
        host_login = login_tianmen_account(profile, _HOST, host_password)
        guest_credential = token_urlsafe(24)
        host = DeliveryLanConnection(
            DeliveryLanConfig(bind, base_port, "A", None, token_urlsafe(24), accounts=profile, login=host_login),
            DeliveryLanHost("short", "normal", data_dir / "room-certificates", guest_credential),
        )
        evidence = GuestEvidence()
        host.start()
        try:
            evidence.observe(_wait_for_host(host))
            host.activate_input()
            assert host.ca_file is not None
            (data_dir / "tianmen-accounts.json").write_text(profile.to_json(), encoding="utf-8")
            DeliveryRoomInvite(bind, base_port, "B", guest_credential,
                               host.ca_file.read_text(encoding="ascii")).save(data_dir / "guest.rover-room")
            (data_dir / "guest-account.json").write_text(
                json.dumps({"username": _GUEST, "password": guest_password}), encoding="utf-8",
            )
            _report("READY", account_tcp=profile.port, room_tcp=base_port + 1, room_udp=base_port + 3)
            deadline = monotonic() + duration
            while not host.done.is_set() and monotonic() < deadline:
                snapshot = host.consume_snapshot()
                if snapshot is not None:
                    evidence.observe(snapshot)
                sleep(0.05)
            if host.error:
                raise RuntimeError(host.error)
        except KeyboardInterrupt:
            pass
        finally:
            host.close(wait=True)
        matches = list_player_matches(profile, host_login)
        if matches:
            latest = matches[0]
            _report("ARCHIVE", status=latest["status"], guest_bound=latest["members"].get("B") == _GUEST,
                    settled=latest["result"] is not None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--account-port", type=int, default=DEFAULT_ACCOUNT_PORT)
    parser.add_argument("--base-port", type=int, default=DEFAULT_LAN_PORT)
    parser.add_argument("--data-dir", type=Path, required=True, help="New private directory for the isolated fixture")
    parser.add_argument("--duration", type=int, default=420, help="Maximum room time in seconds")
    options = parser.parse_args()
    if not 1 <= options.duration <= 1800 or not 1 <= options.account_port <= 65535:
        parser.error("invalid duration or account port")
    if not 1024 <= options.base_port <= 65532 or options.account_port in (options.base_port, options.base_port + 1):
        parser.error("invalid or overlapping room ports")
    try:
        run(str(options.bind), options.account_port, options.base_port, options.data_dir.resolve(), options.duration)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Windows guest fixture failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
