"""Drive one authenticated seat against the authoritative Tianmen LAN host."""

from contextlib import ExitStack
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic
import socket

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import TruckId
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.expert_management_client import ExpertManagementClient
from rover.desktop.secure_connection import connect_expert_management
from rover.protocol.control_codec import AuthorityGeneration, ControlCommand
from rover.transport.udp_transport import send_expert_control_command
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import mountain_remote_server


DEFAULT_LAN_PORT = 19477
_IDLE_INPUT = MountainDriveInput(0.0, 1.0, 0.0)
_FRAME_S = 0.05
_INPUT_STALE_S = 0.2


@dataclass(frozen=True)
class DeliveryLanConfig:
    host: str
    base_port: int
    seat: TruckId
    ca_file: Path | None
    credential: str = field(repr=False)
    reset_fault: bool = False

    def __post_init__(self) -> None:
        address = IPv4Address(self.host)
        if address.is_unspecified or address.is_multicast or address.is_reserved or address.is_link_local:
            raise ValueError("请选择可用的 IPv4 地址。")
        if self.seat not in ("A", "B") or not 1024 <= self.base_port <= 65532:
            raise ValueError("请核对驾驶座位和端口。")
        if not self.credential:
            raise ValueError("请输入房间为该座位提供的凭据。")

    @property
    def management_address(self) -> tuple[str, int]:
        return self.host, self.base_port + (self.seat == "B")

    @property
    def control_address(self) -> tuple[str, int]:
        return self.host, self.base_port + 2 + (self.seat == "B")


@dataclass(frozen=True)
class DeliveryLanHost:
    route: str
    difficulty: str
    certificate_store: Path
    guest_credential: str = field(repr=False)


def _require(reply: dict[str, object], label: str) -> dict[str, object]:
    if reply.get("accepted") is not True:
        raise ConnectionError(f"{label} · {reply.get('reason', 'rejected')}")
    return reply


class _Driver:
    def __init__(
        self, client: ExpertManagementClient, udp: socket.socket, address: tuple[str, int],
        *, session: str | None = None, reset_fault: bool = False,
    ) -> None:
        self.client = client
        self.udp = udp
        self.address = address
        self.session = client.open_session() if session is None else session
        if reset_fault and client.query_authority(self.session).get("phase") == "fault_latched":
            _require(client.reset_control(self.session), "本车复位失败")
        self.grant = _require(client.acquire_authority(self.session), "座位控制权申请失败")["generation"]
        enabled = _require(client.set_authority_enabled(self.session, self.grant, True), "本车使能失败")
        self.key = bytes.fromhex(enabled["control_key"])
        self.generation = AuthorityGeneration(self.grant["epoch"], self.grant["number"])
        self._last_renewed = monotonic()
        self._window_until = 0.0
        self._window_id = ""
        self._sequence = 0

    def send(self, target: MountainDriveInput) -> None:
        now = monotonic()
        if now - self._last_renewed >= 1.0:
            _require(self.client.renew_authority(self.session, self.grant), "座位授权已失效")
            self._last_renewed = now
        if now >= self._window_until:
            window = _require(self.client.issue_control_window(self.session, self.grant), "控制窗口申请失败")
            self._window_id = window["window_id"]
            self._window_until = now + window["lifetime_s"] * 0.5
        command = ControlCommand(self.session, self._sequence, target, window_id=self._window_id,
                                 generation=self.generation)
        send_expert_control_command(self.udp, command, self.address, key=self.key)
        self._sequence += 1


class DeliveryLanConnection:
    """Keep sockets on one worker and share only fresh input and read-only snapshots with Qt."""

    def __init__(self, config: DeliveryLanConfig, host: DeliveryLanHost | None = None) -> None:
        if host is None and config.ca_file is None:
            raise ValueError("请选择房主发来的 CA 证书。")
        self.config = config
        self.host = host
        self.ca_file = config.ca_file
        self.error: str | None = None
        self.done = Event()
        self._stop = Event()
        self._drive_ready = Event()
        self._lock = Lock()
        self._input = _IDLE_INPUT
        self._input_at = 0.0
        self._latest = None
        self._actions: Queue[str] = Queue(maxsize=8)
        self.feedback: Queue[str] = Queue()
        self._worker = Thread(target=self._run, name="tianmen-lan-driver", daemon=True)

    def start(self) -> None:
        self._worker.start()

    def close(self, *, wait: bool = False) -> None:
        self._stop.set()
        if wait:
            self._worker.join(timeout=3.0)

    def activate_input(self) -> None:
        self._drive_ready.set()

    def submit_input(self, controls: MountainDriveInput) -> None:
        with self._lock:
            self._input, self._input_at = controls, monotonic()

    def request_action(self, action: str) -> None:
        try:
            self._actions.put_nowait(action)
        except Full:
            self.feedback.put("操作正在处理，请稍后再试。")

    def consume_snapshot(self) -> dict[str, object] | None:
        with self._lock:
            snapshot, self._latest = self._latest, None
            return snapshot

    def _send_input(self, driver: _Driver, *, action_ready: bool) -> None:
        with self._lock:
            controls = self._input if monotonic() - self._input_at <= _INPUT_STALE_S else _IDLE_INPUT
        driver.send(controls)
        if not action_ready:
            return
        try:
            action = self._actions.get_nowait()
        except Empty:
            return
        reply = driver.client.request_delivery_action(driver.session, action)
        self.feedback.put(reply["outcome"] if reply["accepted"] else reply["reason"])

    def _run(self) -> None:
        try:
            with ExitStack() as resources:
                config = self.config
                if self.host is not None:
                    directory = ensure_vehicle_certificate(self.host.certificate_store, config.host)
                    if self._stop.is_set():
                        return
                    self.ca_file = directory / "ca.pem"
                    _, sim = build_delivery(self.host.route, self.host.difficulty, ai_truck=None)
                    guest = "B" if config.seat == "A" else "A"
                    trusted = {
                        config.seat: {config.seat: config.credential.encode()},
                        guest: {guest: self.host.guest_credential.encode()},
                    }
                    resources.enter_context(mountain_remote_server(
                        directory, trusted, None, bind_host=config.host,
                        management_ports=(config.base_port, config.base_port + 1),
                        control_ports=(config.base_port + 2, config.base_port + 3), simulation=sim,
                    ))
                if self._stop.is_set():
                    return
                client = resources.enter_context(connect_expert_management(
                    config.management_address, ca_file=self.ca_file, server_hostname=config.host,
                    client_id=config.seat, credential=config.credential, timeout_s=1.0,
                ))
                udp = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                session = client.open_session()
                driver = None
                receiving = False
                while not self._stop.is_set():
                    now = monotonic()
                    if driver is None and self._drive_ready.is_set():
                        driver = _Driver(client, udp, config.control_address, session=session,
                                         reset_fault=config.reset_fault)
                    if driver is not None:
                        self._send_input(driver, action_ready=receiving)
                    view = client.request_delivery_snapshot(session)
                    if view.get("seat") != config.seat:
                        raise ValueError("服务器返回了其他驾驶座位。")
                    seat_controls = view["controls"].get(config.seat)
                    if not isinstance(seat_controls, dict) or type(seat_controls.get("receiving")) is not bool:
                        raise ValueError("服务器返回的驾驶控制状态无效。")
                    receiving = seat_controls["receiving"]
                    with self._lock:
                        self._latest = view
                    self._stop.wait(max(0.0, _FRAME_S - (monotonic() - now)))
        except (ConnectionError, OSError, ValueError) as exc:
            if not self._stop.is_set():
                self.error = str(exc)
        finally:
            self.done.set()
