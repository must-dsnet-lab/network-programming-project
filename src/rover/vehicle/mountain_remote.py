"""Authenticated, two-driver server for the shared mountain-road prototype."""

from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import logging
from pathlib import Path
import socket
from threading import Event, Thread
from time import monotonic

from rover.core.driving import DriveInput
from rover.core.mountain_simulation import MAX_STEP_S
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.core.vehicle_model import VehicleState
from rover.protocol.telemetry_codec import TelemetrySnapshot
from rover.transport.udp_transport import send_telemetry, try_receive_expert_control_command
from rover.vehicle.control_guard import ControlGuardState, update_expert_command_guard_with_reason
from rover.vehicle.expert_management_runtime import ExpertManagementRuntime, expert_management_listener


LOGGER = logging.getLogger(__name__)
TRUCKS: tuple[TruckId, TruckId] = ("A", "B")
STATIONARY_INPUT = DriveInput(0.0, 1.0, 0.0)
CONTROL_PACKETS_PER_TICK = 16
TELEMETRY_INTERVAL_S = 0.05

type Address = tuple[str, int]


@dataclass(frozen=True)
class MountainEndpoint:
    management_address: Address
    control_address: Address


@dataclass
class _TruckChannel:
    management: ExpertManagementRuntime
    control_socket: socket.socket
    telemetry_socket: socket.socket
    telemetry_address: Address
    guard: ControlGuardState = field(default_factory=ControlGuardState)
    telemetry_failed: bool = False

    def receive_commands(self) -> None:
        self.guard = self.management(self.guard)
        # Bound work per truck so traffic on either socket cannot delay the other
        # driver's controls or the watchdog for an entire receive backlog.
        for _ in range(CONTROL_PACKETS_PER_TICK):
            try:
                received = try_receive_expert_control_command(self.control_socket, key=self.guard.control_key)
            except ValueError:
                continue
            if received is None:
                break
            command, _ = received
            if not isinstance(command.target, DriveInput):
                continue
            now_s = monotonic()
            self.guard = self.management.advance_time(self.guard, now_s)
            self.guard, _ = update_expert_command_guard_with_reason(
                self.guard, now_s, command, authority=self.management.authority,
            )

    def send_state(self, state: VehicleState) -> None:
        snapshot = TelemetrySnapshot(state, fault_latched=self.guard.fault_latched)
        try:
            send_telemetry(self.telemetry_socket, snapshot, self.telemetry_address)
        except OSError as exc:
            if not self.telemetry_failed:
                LOGGER.warning("Mountain telemetry unavailable for %s: %s", self.telemetry_address, exc)
            self.telemetry_failed = True
        else:
            self.telemetry_failed = False


def _vehicle_state(simulation: MountainTrafficSimulation, vehicle_id: TruckId) -> VehicleState:
    truck = simulation.vehicle(vehicle_id).truck
    return VehicleState(x_m=truck.x_m, y_m=truck.y_m, heading_rad=truck.heading_rad, speed_mps=truck.speed_mps)


def _accepted_input(guard: ControlGuardState) -> DriveInput | None:
    accepted = guard.last_accepted
    if not guard.enabled or guard.fault_latched or accepted is None:
        return None
    return accepted.target if isinstance(accepted.target, DriveInput) else None


def _run_traffic(channels: dict[TruckId, _TruckChannel], stop: Event) -> None:
    simulation = MountainTrafficSimulation()
    next_tick_s = next_telemetry_s = monotonic()
    while not stop.is_set():
        for channel in channels.values():
            channel.receive_commands()

        commands: dict[TruckId, DriveInput] = {}
        now_s = monotonic()
        for vehicle_id, channel in channels.items():
            channel.guard = channel.management.advance_time(channel.guard, now_s)
            accepted = _accepted_input(channel.guard)
            if accepted is None:
                simulation.halt(vehicle_id)
            commands[vehicle_id] = accepted if accepted is not None else STATIONARY_INPUT

        simulation.step(commands["A"], commands["B"], MAX_STEP_S)
        now_s = monotonic()
        for vehicle_id, channel in channels.items():
            state = _vehicle_state(simulation, vehicle_id)
            channel.guard = channel.management.observe_vehicle(channel.guard, state, now_s=now_s)
            if state.speed_mps > 0.0 and _accepted_input(channel.guard) is None:
                # A TLS close can arrive after receive_commands. Report the halt
                # on this frame, and let the authority observe the stopped pose.
                simulation.halt(vehicle_id)
                state = _vehicle_state(simulation, vehicle_id)
                channel.guard = channel.management.observe_vehicle(channel.guard, state, now_s=now_s)
            if now_s >= next_telemetry_s:
                channel.send_state(state)

        if now_s >= next_telemetry_s:
            next_telemetry_s = max(next_telemetry_s + TELEMETRY_INTERVAL_S, now_s)
        next_tick_s = max(next_tick_s + MAX_STEP_S, now_s)
        stop.wait(max(0.0, next_tick_s - monotonic()))


@contextmanager
def mountain_remote_server(
    cert_dir: Path,
    trusted_credentials: dict[TruckId, dict[str, bytes]],
    telemetry_addresses: dict[TruckId, Address],
    *,
    bind_host: str = "127.0.0.1",
    management_ports: tuple[int, int] = (0, 0),
    control_ports: tuple[int, int] = (0, 0),
) -> Iterator[dict[TruckId, MountainEndpoint]]:
    """Run two authenticated control channels on one shared simulation thread."""
    if set(trusted_credentials) != set(TRUCKS) or set(telemetry_addresses) != set(TRUCKS):
        raise ValueError("credentials and telemetry addresses must be provided for both A and B")

    with ExitStack() as resources:
        channels: dict[TruckId, _TruckChannel] = {}
        endpoints: dict[TruckId, MountainEndpoint] = {}
        for vehicle_id, management_port, control_port in zip(TRUCKS, management_ports, control_ports, strict=True):
            telemetry_host, telemetry_port = telemetry_addresses[vehicle_id]
            # Resolve destinations before starting the tick loop so sending
            # telemetry cannot incur a hostname lookup while driving.
            telemetry_address = (socket.gethostbyname(telemetry_host), telemetry_port)
            management = resources.enter_context(
                expert_management_listener(cert_dir, trusted_credentials[vehicle_id], (bind_host, management_port))
            )
            control_socket = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            control_socket.bind((bind_host, control_port))
            control_socket.setblocking(False)
            telemetry_socket = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            telemetry_socket.bind((bind_host, 0))
            telemetry_socket.setblocking(False)
            channels[vehicle_id] = _TruckChannel(
                management, control_socket, telemetry_socket, telemetry_address,
            )
            endpoints[vehicle_id] = MountainEndpoint(management.address, control_socket.getsockname())

        stop = Event()
        completion: Future[None] = Future()

        def run() -> None:
            try:
                _run_traffic(channels, stop)
            except BaseException as exc:
                completion.set_exception(exc)
            else:
                completion.set_result(None)

        worker = Thread(target=run, name="mountain-remote-simulation")
        worker.start()
        try:
            yield endpoints
        finally:
            stop.set()
            worker.join()
        completion.result()
