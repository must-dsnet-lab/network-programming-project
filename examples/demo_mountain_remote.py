"""Verify two independent TLS and UDP drivers on one local mountain road."""

import argparse
import socket
from collections.abc import Callable
from contextlib import ExitStack
from math import cos, sin
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from rover.core.driving import DriveInput
from rover.desktop.expert_management_client import ExpertManagementClient
from rover.desktop.secure_connection import AuthenticationRejected, connect_expert_management
from rover.protocol.control_codec import AuthorityGeneration, ControlCommand
from rover.protocol.telemetry_codec import MAX_TELEMETRY_MESSAGE_BYTES, TelemetrySnapshot, decode_telemetry
from rover.transport.udp_transport import send_expert_control_command
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import mountain_remote_server


_HOST = "127.0.0.1"
_DRIVE = DriveInput(0.55, 0.0, 0.0)
_BRAKE = DriveInput(0.0, 1.0, 0.0)


def _require_result(reply: dict[str, object], action: str, *, reason: str | None = None) -> None:
    if reply.get("accepted") is not (reason is None) or reply.get("reason") != reason:
        raise ValueError(f"{action}: unexpected management result ({reply.get('reason')})")


class _Driver:
    def __init__(self, client: ExpertManagementClient, udp: socket.socket, address: tuple[str, int]):
        self.client = client
        self.session = client.open_session()
        self.udp = udp
        self.address = address
        self.generation: dict[str, object] = {}
        self.key = b""
        self.seq = 0
        self.renewed_at_s = 0.0
        self.last_sent_at_s = 0.0

    def acquire(self) -> None:
        granted = self.client.acquire_authority(self.session)
        _require_result(granted, "acquire authority")
        self.generation = granted["generation"]
        self.renewed_at_s = monotonic()

    def enable(self) -> None:
        enabled = self.client.set_authority_enabled(self.session, self.generation, True)
        _require_result(enabled, "enable authority")
        self.key = bytes.fromhex(enabled["control_key"])
        self.seq = 0

    def send(self, target: DriveInput, *, copy_to: tuple[str, int] | None = None) -> None:
        if monotonic() - self.renewed_at_s >= 1.0:
            renewed = self.client.renew_authority(self.session, self.generation)
            _require_result(renewed, "renew authority")
            self.renewed_at_s = monotonic()
        window = self.client.issue_control_window(self.session, self.generation)
        _require_result(window, "issue control window")
        command = ControlCommand(
            self.session, self.seq, target, window_id=window["window_id"],
            generation=AuthorityGeneration(self.generation["epoch"], self.generation["number"]),
        )
        send_expert_control_command(self.udp, command, self.address, key=self.key)
        self.last_sent_at_s = monotonic()
        if copy_to is not None:
            send_expert_control_command(self.udp, command, copy_to, key=self.key)
        self.seq += 1


class _Telemetry:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.latest: TelemetrySnapshot | None = None

    def update(self) -> None:
        while True:
            try:
                packet = self.sock.recv(MAX_TELEMETRY_MESSAGE_BYTES + 1)
            except BlockingIOError:
                break
            self.latest = decode_telemetry(packet)

    @property
    def current(self) -> TelemetrySnapshot:
        if self.latest is None:
            raise RuntimeError("vehicle has not published telemetry")
        return self.latest


def _progress_m(start: TelemetrySnapshot, current: TelemetrySnapshot) -> float:
    origin, position = start.state, current.state
    return (
        (position.x_m - origin.x_m) * cos(origin.heading_rad)
        + (position.y_m - origin.y_m) * sin(origin.heading_rad)
    )


def _wait_for(label: str, advance: Callable[[], None], ready: Callable[[], bool]) -> None:
    deadline = monotonic() + 4.0
    while monotonic() < deadline:
        advance()
        if ready():
            return
        sleep(0.035)
    raise TimeoutError(f"timed out waiting for {label}")


def _check_clients(
    a: _Driver, b: _Driver, a_view: _Telemetry, b_view: _Telemetry, close_a: Callable[[], None],
) -> None:
    def sample() -> None:
        a_view.update()
        b_view.update()

    def drive(a_target: DriveInput | None, b_target: DriveInput) -> None:
        if a_target is not None:
            a.send(a_target)
        b.send(b_target)
        sample()

    _wait_for("initial telemetry", sample, lambda: a_view.latest is not None and b_view.latest is not None)
    initial_a, initial_b = a_view.current, b_view.current
    for driver in (a, b):
        driver.acquire()
        driver.enable()
        driver.send(_BRAKE)

    # B has an enabled session, but only receives A's authenticated packets
    # during this short interval. A's own endpoint receives the same commands.
    for _ in range(3):
        a.send(_DRIVE, copy_to=b.address)
        sleep(0.055)
        b_view.update()
        if b_view.current != initial_b:
            raise ValueError("B reacted to an A command on B's UDP socket")
    print("Wrong-truck UDP commands rejected")

    _wait_for("A moving on its own", lambda: drive(_DRIVE, _BRAKE), lambda: a_view.current.state.speed_mps > 0.6)
    if _progress_m(initial_a, a_view.current) <= 0.0 or b_view.current != initial_b:
        raise ValueError("A and B failed to respond independently to their drivers")
    print("A advanced while B held the brake")

    _wait_for(
        "both trucks moving", lambda: drive(_DRIVE, _DRIVE),
        lambda: b_view.current.state.speed_mps > 0.6 and _progress_m(initial_b, b_view.current) > 0.1,
    )
    if a_view.current.state.speed_mps <= 0.0 or a_view.current.fault_latched or b_view.current.fault_latched:
        raise ValueError("both trucks must advance together without a fault")
    print(f"Both trucks moving: A {a_view.current.state.speed_mps:.2f}, B {b_view.current.state.speed_mps:.2f} m/s")

    before_starvation_b = b_view.current
    _wait_for(
        "A watchdog and zero speed", lambda: drive(None, _DRIVE),
        lambda: a_view.current.fault_latched and a_view.current.state.speed_mps == 0.0,
    )
    continued_m = _progress_m(before_starvation_b, b_view.current)
    if continued_m <= 0.3 or b_view.current.state.speed_mps <= 0.0 or b_view.current.fault_latched:
        raise ValueError("B stopped or faulted during A's UDP watchdog stop")
    print(f"A UDP watchdog latched and speed reached zero in {monotonic() - a.last_sent_at_s:.2f} s")
    print(f"B continued while A was stopped: {continued_m:.2f} m during A's stop")

    old_generation = a.generation
    _require_result(a.client.reset_control(a.session), "reset A after zero speed")
    a.acquire()
    if a.generation == old_generation:
        raise ValueError("A reused the revoked authority generation")
    _require_result(
        a.client.issue_control_window(a.session, a.generation), "A window before enable", reason="session_disabled",
    )
    a.enable()
    _wait_for(
        "A moving after new explicit enable", lambda: drive(_DRIVE, _DRIVE),
        lambda: a_view.current.state.speed_mps > 0.35 and not a_view.current.fault_latched,
    )
    print("A re-enabled with a new generation")

    b_before_close = b_view.current
    close_a()
    _wait_for("A stopping after TLS close", lambda: drive(None, _DRIVE), lambda: a_view.current.state.speed_mps == 0.0)
    if a_view.current.fault_latched or b_view.current.fault_latched or _progress_m(b_before_close, b_view.current) <= 0.0:
        raise ValueError("A's TLS close caused a watchdog fault or interrupted B")
    print("A TLS close stopped A while B continued")


def _check(cert_dir: Path) -> None:
    operator_ids = {"A": "mountain-a", "B": "mountain-b"}
    passwords = {truck: token_urlsafe(24) for truck in operator_ids}
    trusted = {truck: {operator_ids[truck]: passwords[truck].encode("ascii")} for truck in operator_ids}
    with ExitStack() as stack:
        car_sockets = {truck: stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for truck in trusted}
        for udp in car_sockets.values():
            udp.bind((_HOST, 0))
            udp.setblocking(False)
        addresses = {truck: udp.getsockname() for truck, udp in car_sockets.items()}
        endpoints = stack.enter_context(mountain_remote_server(cert_dir, trusted, addresses))

        def connect(truck: str, operator: str):
            return connect_expert_management(
                endpoints[truck].management_address, ca_file=cert_dir / "ca.pem", server_hostname=_HOST,
                client_id=operator_ids[operator], credential=passwords[operator],
            )

        for truck, operator in (("A", "B"), ("B", "A")):
            try:
                with connect(truck, operator):
                    raise ValueError(f"TLS accepted {operator}'s credentials on truck {truck}")
            except AuthenticationRejected:
                continue
        print("Wrong-truck TLS credentials rejected")

        a_connection = stack.enter_context(ExitStack())
        a = _Driver(a_connection.enter_context(connect("A", "A")), car_sockets["A"], endpoints["A"].control_address)
        b = _Driver(stack.enter_context(connect("B", "B")), car_sockets["B"], endpoints["B"].control_address)
        _check_clients(a, b, _Telemetry(car_sockets["A"]), _Telemetry(car_sockets["B"]), a_connection.close)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify independent mountain driving over loopback TLS and UDP.")
    parser.add_argument("--check", action="store_true", required=True, help="run the two-client headless check")
    parser.add_argument("--cert-dir", type=Path, help="loopback certificate directory with its CA and server pair")
    args = parser.parse_args(argv)
    try:
        if args.cert_dir is None:
            with TemporaryDirectory(prefix="rover-mountain-remote-") as directory:
                _check(ensure_vehicle_certificate(Path(directory), _HOST))
        else:
            _check(args.cert_dir)
    except (EOFError, OSError, RuntimeError, ValueError) as error:
        print(f"Mountain remote loopback: failed ({error})")
        return 1
    print("Mountain remote loopback: passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
