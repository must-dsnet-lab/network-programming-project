"""Authenticated, two-driver server for the shared mountain-road prototype."""

from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
from functools import partial
import logging
from pathlib import Path
import socket
from threading import Event, Lock, Thread
from time import monotonic

from rover.core.driving import DriveInput
from rover.core.mountain_simulation import MAX_STEP_S, MountainDriveInput
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.core.vehicle_model import VehicleState
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.telemetry_codec import TelemetrySnapshot
from rover.transport.udp_transport import send_telemetry, try_receive_expert_control_command
from rover.vehicle.control_authority import ControlSession
from rover.vehicle.control_guard import ControlGuardState, update_expert_command_guard_with_reason
from rover.vehicle.expert_management_runtime import ExpertManagementRuntime, expert_management_listener


LOGGER = logging.getLogger(__name__)
TRUCKS: tuple[TruckId, TruckId] = ("A", "B")
STATIONARY_INPUT = DriveInput(0.0, 1.0, 0.0)
CONTROL_PACKETS_PER_TICK = 16
TELEMETRY_INTERVAL_S = 0.05

type Address = tuple[str, int]
type RoomStatusListener = Callable[[frozenset[TruckId], bool], None]
type VerifyAccountTicket = Callable[[TruckId, str, str], str | None]
type RoomEventListener = Callable[[str, dict[str, object]], None]


@dataclass(frozen=True)
class MountainEndpoint:
    management_address: Address
    control_address: Address


@dataclass
class _DeliveryNetworkState:
    pause_reason: str | None = None
    host_network_available: Callable[[], bool] | None = None

    def host_paused(self, simulation: MountainTrafficSimulation) -> bool:
        # A loss observed anywhere in this tick wins over the remainder of the
        # receive batch. Re-open only on the next tick, with fresh controls.
        if self.pause_reason == "host_network_unavailable":
            return True
        if (self.host_network_available is None or simulation.delivery_result is not None
                or self.host_network_available()):
            return False
        self.pause_reason = "host_network_unavailable"
        for seat in TRUCKS:
            simulation.halt_and_park(seat)
        return True

    def control_blocked(self, simulation: MountainTrafficSimulation, seat: TruckId) -> bool | str:
        if self.host_paused(simulation):
            return "host_network_unavailable"
        return simulation.seat_departed(seat)


@dataclass
class _TruckChannel:
    management: ExpertManagementRuntime
    control_socket: socket.socket
    telemetry_socket: socket.socket | None
    telemetry_address: Address | None
    guard: ControlGuardState = field(default_factory=ControlGuardState)
    telemetry_failed: bool = False
    departed_connection: str | None = None

    def receive_commands(self, *, allow_mountain: bool, departed: Callable[[], bool]) -> None:
        self.guard = self.management(self.guard)
        if departed():
            self.guard = self.management.revoke_active_control(self.guard)
            return
        input_type = MountainDriveInput if allow_mountain else DriveInput
        # Bound work per truck so traffic on either socket cannot delay the other
        # driver's controls or the watchdog for an entire receive backlog.
        for _ in range(CONTROL_PACKETS_PER_TICK):
            try:
                received = try_receive_expert_control_command(
                    self.control_socket, key=self.guard.control_key, allow_mountain=allow_mountain,
                )
            except ValueError:
                continue
            if received is None:
                break
            command, _ = received
            if not isinstance(command.target, input_type):
                continue
            now_s = monotonic()
            self.guard = self.management.advance_time(self.guard, now_s)
            self.guard, _ = update_expert_command_guard_with_reason(
                self.guard, now_s, command, authority=self.management.authority,
            )

    def send_state(self, state: VehicleState) -> None:
        if self.telemetry_socket is None or self.telemetry_address is None:
            return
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


def _delivery_snapshot(
    simulation: MountainTrafficSimulation, channels: dict[TruckId, _TruckChannel], vehicle_id: TruckId,
    read_driver_names: Callable[[], dict[TruckId, str]] | None,
    network: _DeliveryNetworkState,
    guard: ControlGuardState, _session: ControlSession, _message: dict[str, object], _now_s: float,
) -> tuple[ControlGuardState, tuple[str, dict[str, object]]]:
    driver_names = read_driver_names() if read_driver_names is not None else None
    controls = {}
    for seat, channel in channels.items():
        seat_guard = guard if seat == vehicle_id else channel.guard
        left = simulation.seat_departed(seat)
        available = not left and network.pause_reason != "host_network_unavailable"
        controls[seat] = {
            "connected": channel.management.has_open_session,
            "enabled": available and seat_guard.enabled,
            "receiving": available and _accepted_input(seat_guard) is not None,
            "fault_latched": not left and seat_guard.fault_latched,
            "ai": simulation.ai_truck == seat,
            "left": left,
        }
        if driver_names is not None:
            controls[seat]["driver_name"] = driver_names.get(seat)
    return guard, ("mountain_snapshot_result", {
        "seat": vehicle_id, "state": encode_delivery_snapshot(simulation), "controls": controls,
        "pause_reason": network.pause_reason,
    })


def _delivery_action(
    simulation: MountainTrafficSimulation, vehicle_id: TruckId, network: _DeliveryNetworkState,
    guard: ControlGuardState, session: ControlSession, message: dict[str, object], _now_s: float,
) -> tuple[ControlGuardState, tuple[str, dict[str, object]]]:
    action = message.get("action")
    if action not in ("park", "cargo"):
        reason, outcome = "invalid_action", None
    elif network.pause_reason is not None:
        reason, outcome = network.pause_reason, None
    elif simulation.seat_departed(vehicle_id):
        reason, outcome = "seat_left", None
    elif (session.role != "operator" or guard.session_id != session.session_id
          or _accepted_input(guard) is None):
        reason, outcome = "control_inactive", None
    else:
        result = (simulation.toggle_parking_brake(vehicle_id) if action == "park"
                  else simulation.service_cargo(vehicle_id))
        reason, outcome = None, result.value
    return guard, ("mountain_action_result", {"accepted": reason is None, "reason": reason, "outcome": outcome})


def _delivery_leave(
    simulation: MountainTrafficSimulation, channels: dict[TruckId, _TruckChannel], vehicle_id: TruckId,
    guard: ControlGuardState, session: ControlSession, _message: dict[str, object], now_s: float,
) -> tuple[ControlGuardState, tuple[str, dict[str, object]]]:
    channel = channels[vehicle_id]
    grant = channel.management.authority.grant
    if session.role != "operator" or (grant is not None and grant.session != session):
        return guard, ("mountain_leave_result", {"accepted": False, "reason": "wrong_seat_session"})
    if simulation.delivery_result is None and not simulation.seat_departed(vehicle_id):
        simulation.leave_delivery_seat(vehicle_id)
        channel.departed_connection = session.connection_id
        guard = channel.management.revoke_active_control(guard)
        guard = channel.management.observe_vehicle(guard, _vehicle_state(simulation, vehicle_id), now_s=now_s)
    return guard, ("mountain_leave_result", {"accepted": True, "reason": None})


def _delivery_resume(
    simulation: MountainTrafficSimulation, channels: dict[TruckId, _TruckChannel], vehicle_id: TruckId,
    network: _DeliveryNetworkState,
    guard: ControlGuardState, session: ControlSession, message: dict[str, object], now_s: float,
) -> tuple[ControlGuardState, tuple[str, dict[str, object]]]:
    channel = channels[vehicle_id]
    runtime = channel.management
    phase = runtime.authority.phase.value
    reset_fault = message.get("reset_fault")
    reason = None
    if session.role != "operator" or channel.departed_connection == session.connection_id:
        reason = "wrong_seat_session"
    elif network.pause_reason == "host_network_unavailable":
        reason = network.pause_reason
    elif simulation.delivery_result is not None:
        reason = "delivery_finished"
    elif not simulation.seat_departed(vehicle_id):
        reason = "seat_not_left"
    elif simulation.vehicle(vehicle_id).fall is not None:
        reason = "vehicle_not_stopped"
    elif type(reset_fault) is not bool:
        reason = "invalid_request"
    if reason is not None:
        return guard, ("mountain_resume_result", {"accepted": False, "reason": reason, "phase": phase})

    if guard.fault_latched and reset_fault:
        simulation.halt(vehicle_id)
        guard = runtime.observe_vehicle(guard, _vehicle_state(simulation, vehicle_id), now_s=now_s)
        guard, cleared = runtime.apply_seat_control(guard, session, "reset_control", now_s)
        if not cleared["accepted"]:
            return guard, ("mountain_resume_result", cleared)
    guard, grant = runtime.apply_seat_control(guard, session, "acquire_authority", now_s)
    if grant["accepted"]:
        simulation.reclaim_delivery_seat(vehicle_id)
    return guard, ("mountain_resume_result", grant)


def _run_traffic(
    channels: dict[TruckId, _TruckChannel], stop: Event, simulation: MountainTrafficSimulation,
    on_status: RoomStatusListener | None,
    on_event: RoomEventListener | None,
    read_driver_names: Callable[[], dict[TruckId, str]],
    network: _DeliveryNetworkState,
    host_network_available: Callable[[], bool] | None,
    *,
    host_seat: TruckId | None = None,
    on_host_fault: Callable[[bool], None] | None = None,
) -> None:
    is_delivery = simulation.delivery is not None
    network.host_network_available = host_network_available if is_delivery else None
    departed = {seat: partial(simulation.seat_departed, seat) for seat in channels}
    driving_started = not is_delivery
    archived_start = archived_result = False
    published_host_fault = False
    last_seats: dict[TruckId, dict[str, object]] = {}
    next_tick_s = next_telemetry_s = monotonic()
    while not stop.is_set():
        if network.pause_reason == "host_network_unavailable":
            network.pause_reason = "drivers_disconnected" if driving_started else None
        room_live = is_delivery and simulation.delivery_result is None
        park_disconnected = room_live and driving_started
        commands: dict[TruckId, DriveInput] = {}
        all_drivers_active = True
        any_human_active = False
        for vehicle_id, channel in channels.items():
            if network.host_paused(simulation):
                channel.guard = channel.management.revoke_active_control(channel.guard)
            channel.receive_commands(allow_mountain=is_delivery, departed=departed[vehicle_id])
            if network.host_paused(simulation):
                channel.guard = channel.management.revoke_active_control(channel.guard)
            if simulation.seat_departed(vehicle_id):
                commands[vehicle_id] = STATIONARY_INPUT
                continue
            channel.guard = channel.management.advance_time(channel.guard, monotonic())
            accepted = _accepted_input(channel.guard)
            if accepted is None:
                if park_disconnected:
                    simulation.halt_and_park(vehicle_id)
                else:
                    simulation.halt(vehicle_id)
                all_drivers_active = False
            else:
                any_human_active = True
            commands[vehicle_id] = accepted if accepted is not None else STATIONARY_INPUT

        # Once underway, a connected driver can continue alone. A vacant AI seat
        # can still be reclaimed while waiting for the first human input to return.
        host_online = not network.host_paused(simulation)
        if not host_online:
            # The second seat may have reported the loss after the first was
            # polled. Neither seat may retain a control window across a pause.
            for seat, channel in channels.items():
                channel.guard = channel.management.revoke_active_control(channel.guard)
                # The owner's local TLS connection may already have closed. The
                # hosting device confirms its own outage independently of UDP.
                if (seat == host_seat and driving_started and simulation.delivery_result is None
                        and not simulation.seat_departed(seat)):
                    channel.guard = channel.management.latch_control_loss(channel.guard)
        driving_started = driving_started or (host_online and all_drivers_active)
        room_live = is_delivery and simulation.delivery_result is None
        if not room_live:
            network.pause_reason = None
        elif host_online:
            network.pause_reason = "drivers_disconnected" if driving_started and not any_human_active else None

        if network.pause_reason == "drivers_disconnected":
            for seat in channels:
                simulation.halt_and_park(seat)
        elif network.pause_reason is None and driving_started:
            simulation.step(commands["A"], commands["B"], MAX_STEP_S)
        now_s = monotonic()
        for vehicle_id, channel in channels.items():
            state = _vehicle_state(simulation, vehicle_id)
            channel.guard = channel.management.observe_vehicle(channel.guard, state, now_s=now_s)
            if not simulation.seat_departed(vehicle_id) and _accepted_input(channel.guard) is None:
                # A TLS close can arrive after receive_commands. Report the halt
                # on this frame, and let the authority observe the stopped pose.
                if is_delivery and driving_started and simulation.delivery_result is None:
                    simulation.halt_and_park(vehicle_id)
                elif state.speed_mps > 0.0:
                    simulation.halt(vehicle_id)
                if state.speed_mps > 0.0:
                    state = _vehicle_state(simulation, vehicle_id)
                    channel.guard = channel.management.observe_vehicle(channel.guard, state, now_s=now_s)
            if now_s >= next_telemetry_s:
                channel.send_state(state)

        if host_seat is not None and on_host_fault is not None:
            required = (simulation.delivery_result is None and not simulation.seat_departed(host_seat)
                        and channels[host_seat].guard.fault_latched)
            if published_host_fault != required:
                published_host_fault = required
                on_host_fault(required)

        if on_event is not None and not archived_result:
            for seat, username in read_driver_names().items():
                channel = channels[seat]
                left = simulation.seat_departed(seat)
                status = {
                    "seat": seat, "username": username, "connected": channel.management.has_open_session,
                    "ai": simulation.ai_truck == seat, "left": left,
                    "fault_latched": not left and channel.guard.fault_latched,
                }
                if last_seats.get(seat) != status:
                    last_seats[seat] = status
                    on_event("seat_state", status)
            if driving_started and not archived_start:
                archived_start = True
                on_event("started", {})
            if (result := simulation.delivery_result) is not None:
                archived_result = True
                on_event("finished", asdict(result))
        if on_status is not None:
            on_status(
                frozenset(seat for seat, channel in channels.items() if channel.management.has_open_session),
                simulation.delivery_result is not None,
            )
        if now_s >= next_telemetry_s:
            next_telemetry_s = max(next_telemetry_s + TELEMETRY_INTERVAL_S, now_s)
        next_tick_s = max(next_tick_s + MAX_STEP_S, now_s)
        stop.wait(max(0.0, next_tick_s - monotonic()))


@contextmanager
def mountain_remote_server(
    cert_dir: Path,
    trusted_credentials: dict[TruckId, dict[str, bytes]],
    telemetry_addresses: dict[TruckId, Address] | None = None,
    *,
    simulation: MountainTrafficSimulation | None = None,
    bind_host: str = "127.0.0.1",
    management_ports: tuple[int, int] = (0, 0),
    control_ports: tuple[int, int] = (0, 0),
    on_status: RoomStatusListener | None = None,
    verify_account_ticket: VerifyAccountTicket | None = None,
    redeem_guest_invite: Callable[[str], str | None] | None = None,
    on_event: RoomEventListener | None = None,
    host_network_available: Callable[[], bool] | None = None,
    host_seat: TruckId | None = None,
    on_host_fault: Callable[[bool], None] | None = None,
) -> Iterator[dict[TruckId, MountainEndpoint]]:
    """Run two authenticated control channels on one shared simulation thread."""
    if set(trusted_credentials) != set(TRUCKS):
        raise ValueError("credentials must be provided for both A and B")
    if telemetry_addresses is not None and set(telemetry_addresses) != set(TRUCKS):
        raise ValueError("telemetry addresses must be provided for both A and B")
    if simulation is None:
        simulation = MountainTrafficSimulation()
    is_delivery = simulation.delivery is not None
    if is_delivery and simulation.ai_truck is not None:
        raise ValueError("a two-driver delivery requires manual A and B seats")
    if not is_delivery and telemetry_addresses is None:
        raise ValueError("prototype telemetry requires addresses for both A and B")
    if not is_delivery and (verify_account_ticket is not None or on_event is not None):
        raise ValueError("account tickets require a delivery room")
    if host_seat is not None and (not is_delivery or host_seat not in TRUCKS):
        raise ValueError("the host must own a valid delivery seat")

    driver_names: dict[TruckId, str] = {}
    driver_lock = Lock()

    def read_driver_names() -> dict[TruckId, str]:
        with driver_lock:
            return driver_names.copy()

    def account_can_claim(seat: TruckId, driver: str) -> bool:
        assigned = driver_names.get(seat)
        return driver == assigned if assigned is not None else driver not in driver_names.values()

    def authenticate_driver(seat: TruckId, credential: str, ticket: str) -> str | None:
        assert verify_account_ticket is not None
        driver = verify_account_ticket(seat, credential, ticket)
        if driver is None:
            return None
        with driver_lock:
            return driver if account_can_claim(seat, driver) else None

    def claim_driver(seat: TruckId, driver: str) -> bool:
        with driver_lock:
            if not account_can_claim(seat, driver):
                return False
            driver_names[seat] = driver
            return True

    with ExitStack() as resources:
        network = _DeliveryNetworkState()
        channels: dict[TruckId, _TruckChannel] = {}
        endpoints: dict[TruckId, MountainEndpoint] = {}
        for vehicle_id, management_port, control_port in zip(TRUCKS, management_ports, control_ports, strict=True):
            handlers = {
                "mountain_snapshot": partial(
                    _delivery_snapshot, simulation, channels, vehicle_id,
                    read_driver_names if verify_account_ticket is not None else None,
                    network,
                ),
                "mountain_action": partial(_delivery_action, simulation, vehicle_id, network),
                "mountain_leave": partial(_delivery_leave, simulation, channels, vehicle_id),
                "mountain_resume": partial(_delivery_resume, simulation, channels, vehicle_id, network),
            } if is_delivery else None
            management = resources.enter_context(expert_management_listener(
                cert_dir, trusted_credentials[vehicle_id], (bind_host, management_port), session_handlers=handlers,
                control_blocked=partial(network.control_blocked, simulation, vehicle_id) if is_delivery else None,
                authenticate_account_ticket=(
                    partial(authenticate_driver, vehicle_id) if verify_account_ticket is not None else None
                ),
                claim_account_seat=partial(claim_driver, vehicle_id) if verify_account_ticket is not None else None,
                redeem_guest_invite=(
                    redeem_guest_invite
                    if verify_account_ticket is not None and host_seat is not None and vehicle_id != host_seat
                    else None
                ),
                reuse_address=True,
            ))
            control_socket = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            control_socket.bind((bind_host, control_port))
            control_socket.setblocking(False)
            telemetry_socket = None
            telemetry_address = None
            if telemetry_addresses is not None:
                telemetry_host, telemetry_port = telemetry_addresses[vehicle_id]
                # Resolve destinations before starting the tick loop.
                telemetry_address = (socket.gethostbyname(telemetry_host), telemetry_port)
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
                _run_traffic(channels, stop, simulation, on_status, on_event, read_driver_names,
                             network, host_network_available, host_seat=host_seat, on_host_fault=on_host_fault)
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
