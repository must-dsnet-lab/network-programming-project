"""Run an isolated account service and a bounded UDP echo for Android preflight."""

import argparse
from ipaddress import IPv4Address
from pathlib import Path
import re
import socket
from time import monotonic

from rover.protocol.tianmen_accounts import DEFAULT_ACCOUNT_PORT, TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import _save_profile, tianmen_account_listener


DEFAULT_UDP_PORT = 19474
PROBE = re.compile(rb"rover-tianmen-preflight-v1:[0-9a-f]{32}")


def valid_probe(packet: bytes) -> bool:
    return PROBE.fullmatch(packet) is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--client", type=IPv4Address, required=True)
    parser.add_argument("--data-dir", type=Path, required=True, help="New directory for the test CA and database")
    parser.add_argument("--account-port", type=int, default=DEFAULT_ACCOUNT_PORT)
    parser.add_argument("--udp-port", type=int, default=DEFAULT_UDP_PORT)
    parser.add_argument("--duration", type=int, default=900, help="Maximum running time in seconds")
    options = parser.parse_args()
    if not 1 <= options.duration <= 1800 or not all(
        1 <= port <= 65535 for port in (options.account_port, options.udp_port)
    ):
        parser.error("invalid duration or port")

    bind, client = str(options.bind), str(options.client)
    data_dir = options.data_dir.resolve()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind((bind, options.udp_port))
            udp.settimeout(0.25)
            data_dir.mkdir(parents=True, exist_ok=False)
            certificate = ensure_vehicle_certificate(data_dir / "certificates", bind)
            profile = TianmenAccountProfile(bind, options.account_port, (certificate / "ca.pem").read_text("ascii"))
            with tianmen_account_listener(certificate, (bind, profile.port), data_dir / "accounts.sqlite3"):
                profile_path = data_dir / "tianmen-accounts.json"
                _save_profile(profile_path, profile)
                print(f"READY TCP={profile.port} UDP={options.udp_port} profile={profile_path}", flush=True)
                deadline = monotonic() + options.duration
                while monotonic() < deadline:
                    try:
                        packet, address = udp.recvfrom(256)
                    except TimeoutError:
                        continue
                    if address[0] == client and valid_probe(packet):
                        udp.sendto(packet, address)
                        print("UDP_ECHO", flush=True)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f"Preflight listener failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
