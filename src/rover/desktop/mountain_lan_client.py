"""Drive one authenticated seat against the authoritative Tianmen LAN host."""

from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
import errno
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
from queue import Empty, Full, Queue
from secrets import compare_digest, token_hex
from threading import Event, Lock, Thread
from time import monotonic, sleep
import socket
import ssl

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import TruckId
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.expert_management_client import ExpertManagementClient
from rover.desktop.secure_connection import AuthenticationRejected, connect_expert_management
from rover.desktop.tianmen_account_client import (
    AccountUnreachable, issue_login_seat_ticket, issue_seat_ticket, redeem_seat_ticket,
)
from rover.desktop.tianmen_room_archive_client import RoomArchivePublisher
from rover.protocol.control_codec import AuthorityGeneration, ControlCommand
from rover.protocol.tianmen_accounts import (
    TianmenAccountError, TianmenAccountProfile, TianmenLogin, TianmenLoginExpired, seat_ticket_scope,
)
from rover.transport.udp_transport import send_expert_control_command
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import mountain_remote_server


DEFAULT_LAN_PORT = 19477
_IDLE_INPUT = MountainDriveInput(0.0, 1.0, 0.0)
_FRAME_S = 0.05
_PERIODIC_SNAPSHOT_S = 0.10
_INPUT_STALE_S = 0.2
_AUTHORITY_ERRORS = {
    "authority_busy": "这个驾驶座位已有人使用，请核对邀请中的座位。",
    "fault_latched": "本车已保护停车。请确认车辆停稳，显式复位本车后恢复驾驶。",
    "vehicle_stopping": "本车仍在停车，请等车停稳后重新加入。",
    "lease_expired": "座位授权已过期，请检查局域网后重新加入。",
    "session_disabled": "本车控制已停用，请检查局域网后重新加入。",
    "seat_left": "该座位暂由 AI 驾驶，请通过新连接重新接还车辆。",
    "seat_not_left": "该座位已被另一名驾驶员接还。",
    "wrong_seat_session": "当前连接没有该驾驶座位的退出权限。",
    "host_network_unavailable": "房主网络已中断，房间已暂停。",
    "drivers_disconnected": "等待驾驶员重新连接。",
}


@dataclass(frozen=True)
class DeliveryLanConfig:
    host: str
    base_port: int
    seat: TruckId
    ca_file: Path | None
    credential: str = field(repr=False)
    reset_fault: bool = False
    ca_pem: str | None = field(default=None, repr=False)
    accounts: TianmenAccountProfile | None = None
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    login: TianmenLogin | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        try:
            address = IPv4Address(self.host)
        except ValueError as error:
            raise ValueError("请输入有效的房主 IPv4 地址。") from error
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
    certificate_provider: Callable[[Path, str], Path] | None = field(default=None, repr=False, compare=False)
    bind_host: str | None = None


class _LanError(ConnectionError):
    """A room error already described in user-facing language."""


class _ResetRequired(_LanError):
    """An authority grant failed because the seat must be explicitly reset."""


class _HostNetworkUnavailable(_LanError):
    """The room explicitly reported an outage of its hosting interface."""


def _room_error(error: Exception) -> str:
    if isinstance(error, TianmenAccountError):
        return str(error)
    if isinstance(error, ValueError) and str(error) == "account_seat_claimed":
        return "该座位已绑定其他账号，或当前账号已绑定另一辆车。"
    if isinstance(error, AuthenticationRejected):
        return "登录被拒绝。请按房主邀请核对驾驶座位和座位凭据。"
    if isinstance(error, _LanError):
        return str(error)
    if isinstance(error, ssl.SSLCertVerificationError):
        return "服务器证书校验失败。请核对房主 IPv4，重新导入房主提供的邀请或公开 CA。"
    if isinstance(error, ssl.SSLError):
        return "TLS 连接未建立。请核对公开 CA、房间端口以及双方程序版本。"
    if isinstance(error, FileNotFoundError):
        return "证书文件找不到，请重新选择房主的公开 CA。"
    if isinstance(error, TimeoutError):
        return "通信超时，请检查双方局域网和房间端口。"
    if isinstance(error, ConnectionRefusedError):
        return "房间未接受连接。请确认房主已经创建房间，再核对 IPv4 和基准端口。"
    if isinstance(error, ConnectionError):
        return "房间连接已中断。请确认房主仍在运行，并检查局域网连接。"
    if isinstance(error, OSError):
        codes = (error.errno, getattr(error, "winerror", None))
        if errno.EADDRINUSE in codes or 10048 in codes:
            return "房间端口已被占用。请关闭旧房间，或让房主选择另一组基准端口。"
        if errno.EADDRNOTAVAIL in codes or 10049 in codes:
            return "所选 IPv4 不在这台电脑上。请重新选择房主当前使用的局域网地址。"
        return "局域网连接失败。请检查房主地址、房间端口和网络连接。"
    if isinstance(error, ValueError) and any("一" <= char <= "龥" for char in str(error)):
        return str(error)
    return "房间启动或通信失败。请核对邀请信息、证书及双方程序版本。"


def _require(reply: dict[str, object], label: str) -> dict[str, object]:
    if reply.get("accepted") is not True:
        reason = reply.get("reason")
        detail = _AUTHORITY_ERRORS.get(reason) if isinstance(reason, str) else None
        if reason == "fault_latched":
            raise _ResetRequired(detail)
        if reason == "host_network_unavailable":
            raise _HostNetworkUnavailable(detail)
        raise _LanError(detail or f"{label}。请确认房间仍在运行后重新加入。")
    return reply


class _Driver:
    def __init__(
        self, client: ExpertManagementClient, udp: socket.socket, address: tuple[str, int],
        *, session: str | None = None, reset_fault: bool = False, resume_grant: dict[str, object] | None = None,
    ) -> None:
        self.client = client
        self.udp = udp
        self.address = address
        self.session = client.open_session() if session is None else session
        if resume_grant is None:
            if reset_fault and client.query_authority(self.session).get("phase") == "fault_latched":
                _require(client.reset_control(self.session), "本车复位失败")
            resume_grant = _require(client.acquire_authority(self.session), "座位控制权申请失败")["generation"]
        self.grant = resume_grant
        enabled = _require(client.set_authority_enabled(self.session, self.grant, True), "本车使能失败")
        self.key = bytes.fromhex(enabled["control_key"])
        self.generation = AuthorityGeneration(self.grant["epoch"], self.grant["number"])
        self._last_renewed = monotonic()
        self._window_until = 0.0
        self._window: tuple[str, float] | None = None
        self._sequence = 0

    @property
    def _window_id(self) -> str:
        window = self._window
        return window[0] if window is not None else ""

    def refresh_window(self) -> None:
        """Make TLS requests only on the management thread."""
        now = monotonic()
        if now - self._last_renewed >= 1.0:
            _require(self.client.renew_authority(self.session, self.grant), "座位授权已失效")
            self._last_renewed = now
        if self._window is None or now >= self._window_until:
            # Requesting a new window invalidates the previous ID at the host.
            self._window = None
            requested_at = monotonic()
            window = _require(self.client.issue_control_window(self.session, self.grant), "控制窗口申请失败")
            lifetime = window["lifetime_s"]
            self._window_until = requested_at + lifetime * 0.5
            self._window = (window["window_id"], requested_at + lifetime)

    def stop_udp(self) -> None:
        self._window = None

    def send(self, target: MountainDriveInput) -> None:
        self.refresh_window()
        self._send_datagram(target, self._window_id)

    def send_current(self, target: MountainDriveInput) -> None:
        window = self._window
        if window is not None and monotonic() < window[1]:
            self._send_datagram(target, window[0])

    def _send_datagram(self, target: MountainDriveInput, window_id: str) -> None:
        command = ControlCommand(self.session, self._sequence, target, window_id=window_id,
                                 generation=self.generation)
        send_expert_control_command(self.udp, command, self.address, key=self.key)
        self._sequence += 1


class DeliveryLanRoom:
    """Own the authoritative room independently of the host's driver window."""

    def __init__(self, config: DeliveryLanConfig, host: DeliveryLanHost) -> None:
        self._config = replace(config, login=None, password=None)
        self._login = config.login
        self._host = host
        self._guest: TruckId = "B" if config.seat == "A" else "A"
        self.ca_file: Path | None = None
        self.error: str | None = None
        self.archive_warning: str | None = None
        self.login_expired = False
        self.ready = Event()
        self.done = Event()
        self._stop = Event()
        self._terminal = Event()
        self._detached = Event()
        self._lan_offline = Event()
        self._host_fault = Event()
        self._lifecycle_lock = Lock()
        self._owner_name = config.login.username if config.login is not None else None
        self._publisher: RoomArchivePublisher | None = None
        self._owner_session: tuple[str, bytes, float] | None = None
        self._return_ticket: tuple[str, float] | None = None
        self._thread = Thread(target=self._run, name="tianmen-lan-room", daemon=True)

    def start(self) -> None:
        with self._lifecycle_lock:
            if not self._stop.is_set():
                self._thread.start()

    def close(self, *, wait: bool = False) -> None:
        with self._lifecycle_lock:
            self._stop.set()
            started = self._thread.ident is not None
            if not started:
                self._login = None
                self.ready.set()
                self.done.set()
        if wait and started:
            self._thread.join(timeout=3.0)

    def local_driver_left(self) -> None:
        self._detached.set()

    def issue_invite_code(self) -> str:
        publisher, ca = self._publisher, self.ca_file
        if not self.can_resume or not self.lan_available or publisher is None or ca is None:
            raise TianmenAccountError("请在联网且房间就绪后生成邀请口令。")
        try:
            pem = ca.read_text(encoding="ascii")
        except (OSError, UnicodeError) as exc:
            raise TianmenAccountError("无法读取房间公开 CA。") from exc
        return publisher.issue_invite_code(self._config.host, self._config.base_port, pem)

    def _redeem_invite(self, grant: str) -> str | None:
        publisher = self._publisher
        if not self.can_resume or not self.lan_available or publisher is None:
            return None
        try:
            if publisher.redeem_invite(grant) and self.can_resume and self.lan_available:
                return self._host.guest_credential
        except TianmenAccountError:
            pass
        return None

    def _matches_owner(self, config: DeliveryLanConfig, login: TianmenLogin, address: str) -> bool:
        return (self.can_resume and self.lan_available and login.username == self._owner_name
                and address in ("127.0.0.1", self._config.host)
                and config.management_address == self._config.management_address
                and config.ca_file == self.ca_file and config.ca_pem is None
                and config.accounts == self._config.accounts and config.seat == self._config.seat
                and config.credential == self._config.credential)

    def _remember_owner(self, config: DeliveryLanConfig, login: TianmenLogin, address: str) -> None:
        # Refresh only after centrally authenticated entry, never on a local retry.
        with self._lifecycle_lock:
            if self._matches_owner(config, login, address):
                self._owner_session = (login.username, sha256(login.token.encode()).digest(), login.local_deadline)
                self._return_ticket = None

    def _expire_owner(self, login: TianmenLogin) -> None:
        with self._lifecycle_lock:
            if self._owner_session and compare_digest(self._owner_session[1], sha256(login.token.encode()).digest()):
                self._owner_session = self._return_ticket = None

    def _local_return_ticket(self, config: DeliveryLanConfig, login: TianmenLogin, address: str) -> str | None:
        """The Windows guest may also be running the account service. Keep an
        already authenticated host's seat available on this device during that outage.
        """
        with self._lifecycle_lock:
            if self._owner_session is None or not self._matches_owner(config, login, address):
                return None
            name, digest, expiry = self._owner_session
            now = monotonic()
            if (login.username != name or not compare_digest(sha256(login.token.encode()).digest(), digest)
                    or now >= expiry):
                return None
            ticket = token_hex(32)
            self._return_ticket = (ticket, min(expiry, now + 10.0))
            return ticket

    def _redeem_local_return(self, seat: TruckId, credential: str, ticket: str) -> str | None:
        with self._lifecycle_lock:
            if (self._return_ticket is None or self._owner_session is None or seat != self._config.seat
                    or credential != self._config.credential or not compare_digest(self._return_ticket[0], ticket)):
                return None
            _, deadline = self._return_ticket
            self._return_ticket = None
            if self.can_resume and self.lan_available and monotonic() < deadline:
                return self._owner_session[0]
            return None

    def set_lan_available(self, available: bool) -> None:
        if available:
            self._lan_offline.clear()
        else:
            self._lan_offline.set()

    @property
    def lan_available(self) -> bool:
        return not self._lan_offline.is_set()

    @property
    def host_reset_required(self) -> bool:
        """The simulation owns this flag even while the local driver socket is closed."""
        return self.can_resume and self._host_fault.is_set()

    def _observe_host_fault(self, required: bool) -> None:
        if required:
            self._host_fault.set()
        else:
            self._host_fault.clear()

    @property
    def can_resume(self) -> bool:
        return (self.ca_file is not None and not self._stop.is_set()
                and not self.done.is_set() and not self._terminal.is_set())

    def _observe(self, connected: frozenset[TruckId], terminal: bool) -> None:
        if terminal:
            self._terminal.set()
        if self._detached.is_set() and terminal and not connected:
            self._stop.set()

    def _run(self) -> None:
        login, self._login = self._login, None
        archive = None
        opened = False
        try:
            if self._stop.is_set():
                return
            config, host = self._config, self._host
            provision_certificate = host.certificate_provider or ensure_vehicle_certificate
            directory = provision_certificate(host.certificate_store, config.host)
            if self._stop.is_set():
                return
            _, simulation = build_delivery(host.route, host.difficulty, ai_truck=None)
            trusted = {
                config.seat: {config.seat: config.credential.encode()},
                self._guest: {self._guest: host.guest_credential.encode()},
            }
            accounts = config.accounts
            if accounts is not None and login is not None:
                archive = RoomArchivePublisher(accounts)

            def verify_ticket(seat: TruckId, credential: str, ticket: str) -> str | None:
                assert accounts is not None
                owner = self._redeem_local_return(seat, credential, ticket)
                if owner is not None:
                    return owner
                try:
                    scope = seat_ticket_scope(seat, credential)
                    return (archive.redeem(seat, ticket, scope) if archive is not None
                            else redeem_seat_ticket(accounts, ticket, scope))
                except TianmenAccountError:
                    return None

            with mountain_remote_server(
                directory, trusted, bind_host=host.bind_host or config.host, simulation=simulation,
                management_ports=(config.base_port, config.base_port + 1),
                control_ports=(config.base_port + 2, config.base_port + 3), on_status=self._observe,
                verify_account_ticket=verify_ticket if accounts is not None else None,
                redeem_guest_invite=self._redeem_invite if archive is not None else None,
                on_event=archive.enqueue if archive is not None else None,
                host_network_available=lambda: self.lan_available, host_seat=config.seat,
                on_host_fault=self._observe_host_fault,
            ):
                if archive is not None:
                    assert login is not None
                    archive.open(login, host.route, host.difficulty, config.seat, {
                        config.seat: seat_ticket_scope(config.seat, config.credential),
                        self._guest: seat_ticket_scope(self._guest, host.guest_credential),
                    })
                    opened = True
                    self._publisher = archive
                del login
                self.ca_file = directory / "ca.pem"
                self.ready.set()
                if archive is None:
                    self._stop.wait()
                else:
                    while not self._stop.is_set():
                        try:
                            if archive.flush_one(wait_s=0.2):
                                self.archive_warning = None
                        except TianmenAccountError as exc:
                            self.archive_warning = f"联机记录待同步。{exc}"
                            self._stop.wait(0.8)
        except (OSError, RuntimeError, ValueError) as error:
            self.login_expired = isinstance(error, TianmenLoginExpired)
            self.error = _room_error(error)
        finally:
            self._publisher = None
            with self._lifecycle_lock:
                self._owner_session = self._return_ticket = None
            if opened and archive is not None:
                archive.enqueue("closed", {})
                deadline = monotonic() + 3.0
                while monotonic() < deadline and archive.has_pending_events:
                    try:
                        archive.flush_one(wait_s=0.0)
                    except TianmenAccountError:
                        sleep(0.2)
                self.archive_warning = (
                    "联机记录未全部同步，开发端没有确认收到所有事件。" if archive.has_pending_events else None
                )
            self.ready.set()
            self.done.set()


class DeliveryLanConnection:
    """Share fresh input and read-only snapshots with a desktop or mobile UI."""

    def __init__(self, config: DeliveryLanConfig, host: DeliveryLanHost | None = None,
                 *, periodic_udp: bool = False, connection_host: str | None = None,
                 returning_room: DeliveryLanRoom | None = None) -> None:
        if host is None and config.ca_file is None and config.ca_pem is None:
            raise ValueError("请选择房主发来的 CA 证书。")
        if config.accounts is not None and config.login is None and (not config.username or not config.password):
            raise ValueError("请输入统一账号的用户名和密码。")
        if config.login is not None and config.accounts is None:
            raise ValueError("请选择统一账号服务。")
        self._password = config.password
        self._login = config.login
        self.config = replace(config, password=None, login=None)
        self._connection_host = connection_host or config.host
        self._returning_room = returning_room
        self.host = host
        self._periodic_udp = periodic_udp
        self.room = DeliveryLanRoom(config, host) if host is not None else None
        self.ca_file = config.ca_file
        self.error: str | None = None
        self.reset_required = False
        self.host_network_unavailable = False
        self.login_expired = False
        self.done = Event()
        self.left_voluntarily = Event()
        self.leave_snapshot: dict[str, object] | None = None
        self._stop = Event()
        self._leave_requested = Event()
        self._keep_room = False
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

    def close(self, *, wait: bool = False, keep_room: bool = False) -> None:
        with self._lock:
            first_close = not self._stop.is_set()
            if first_close:
                self._keep_room = keep_room
                self._stop.set()
            retain = self._keep_room
            detach_here = first_close and retain and self.done.is_set()
        if self.room is not None and not retain:
            self.room.close()
        elif self.room is not None and detach_here:
            self.room.local_driver_left()
        if wait and self._worker.ident is not None:
            self._worker.join(timeout=3.0)
        if wait and self.room is not None and not retain:
            self.room.close(wait=True)

    def activate_input(self) -> None:
        self._drive_ready.set()

    def leave(self) -> None:
        """Request intentional departure without treating a broken link as consent."""
        self._leave_requested.set()

    def submit_input(self, controls: MountainDriveInput) -> None:
        with self._lock:
            self._input, self._input_at = controls, monotonic()

    def cancel_input(self) -> None:
        """Brake and discard actions not yet picked up by the management thread."""
        self.submit_input(_IDLE_INPUT)
        while True:
            try:
                self._actions.get_nowait()
            except Empty:
                return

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
        driver.send(self._current_input())
        self._send_action(driver, action_ready=action_ready)

    def _current_input(self) -> MountainDriveInput:
        with self._lock:
            return self._input if monotonic() - self._input_at <= _INPUT_STALE_S else _IDLE_INPUT

    def _send_action(self, driver: _Driver, *, action_ready: bool) -> None:
        if not action_ready:
            return
        try:
            action = self._actions.get_nowait()
        except Empty:
            return
        reply = driver.client.request_delivery_action(driver.session, action)
        self.feedback.put(reply["outcome"] if reply["accepted"] else reply["reason"])

    @contextmanager
    def _periodic_sender(self, driver: _Driver):
        """Send only UDP while the owner of the TLS socket awaits management replies."""
        stop = Event()
        errors: list[Exception] = []

        def run() -> None:
            try:
                while not (stop.is_set() or self._stop.is_set() or self._leave_requested.is_set()):
                    started = monotonic()
                    driver.send_current(self._current_input())
                    stop.wait(max(0.0, _FRAME_S - (monotonic() - started)))
            except (OSError, RuntimeError, ValueError) as exc:
                errors.append(exc)

        worker = Thread(target=run, name="tianmen-lan-control-udp", daemon=True)
        worker.start()
        try:
            yield errors
        finally:
            stop.set()
            worker.join()

    def _run(self) -> None:
        password, self._password = self._password, None
        login, self._login = self._login, None
        opened_session = False
        try:
            with ExitStack() as resources:
                config = self.config
                management_address = self._connection_host, config.management_address[1]
                control_address = self._connection_host, config.control_address[1]
                if self._stop.is_set():
                    return
                ca_pem = config.ca_pem
                if self.room is not None:
                    self.room.start()
                    while not self.room.ready.wait(0.05):
                        if self._stop.is_set():
                            return
                    if self._stop.is_set():
                        return
                    if self.room.ca_file is None:
                        self.login_expired = self.room.login_expired
                        raise _LanError(self.room.error or "房间未能启动。")
                    self.ca_file = self.room.ca_file
                    ca_pem = None
                account_ticket = None
                verified_room = self.room or self._returning_room
                if config.accounts is not None:
                    scope = seat_ticket_scope(config.seat, config.credential)
                    if login is not None:
                        try:
                            account_ticket = issue_login_seat_ticket(config.accounts, login, scope)
                        except TianmenLoginExpired:
                            if self._returning_room is not None:
                                self._returning_room._expire_owner(login)
                            raise
                        except AccountUnreachable:
                            if self._returning_room is None:
                                raise
                            verified_room = None
                            account_ticket = self._returning_room._local_return_ticket(config, login, self._connection_host)
                            if account_ticket is None:
                                raise
                    else:
                        assert config.username is not None and password is not None
                        account_ticket = issue_seat_ticket(config.accounts, config.username, password, scope)
                del password
                if self._stop.is_set():
                    return
                client = resources.enter_context(connect_expert_management(
                    management_address, ca_file=self.ca_file if ca_pem is None else None,
                    server_hostname=config.host, client_id=config.seat, credential=config.credential,
                    timeout_s=1.0, ca_pem=ca_pem, account_ticket=account_ticket,
                    authentication_timeout_s=8.0 if account_ticket is not None else None,
                ))
                del account_ticket
                udp = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                if self._periodic_udp:
                    udp.setblocking(False)
                session = client.open_session()
                opened_session = True
                if verified_room is not None and login is not None:
                    verified_room._remember_owner(replace(config, ca_file=self.ca_file), login, self._connection_host)
                del login
                driver = None
                receiving = False
                seat_controls = None
                settled = False
                next_snapshot_at = 0.0
                udp_errors: list[Exception] = []
                while not self._stop.is_set():
                    if self._leave_requested.is_set():
                        _require(client.request_delivery_leave(session), "退出房间失败")
                        # The ACK only confirms departure. Read the result on this same
                        # authenticated seat before closing, never reuse a pre-leave frame.
                        try:
                            view = client.request_delivery_snapshot(session)
                            if view.get("seat") == config.seat:
                                self.leave_snapshot = view
                        except (OSError, RuntimeError, ValueError):
                            pass  # A lost final frame cannot undo a confirmed departure.
                        self.left_voluntarily.set()
                        return
                    now = monotonic()
                    if driver is None and seat_controls is not None and not settled and self._drive_ready.is_set():
                        resume_grant = None
                        if seat_controls.get("left") is True:
                            resumed = client.request_delivery_resume(session, reset_fault=config.reset_fault)
                            settled = not resumed["accepted"] and resumed["reason"] == "delivery_finished"
                            if not settled:
                                resume_grant = _require(resumed, "本车交还失败")["generation"]
                        if not settled:
                            driver = _Driver(client, udp, control_address, session=session,
                                             reset_fault=config.reset_fault, resume_grant=resume_grant)
                            if self._periodic_udp:
                                udp_errors = resources.enter_context(self._periodic_sender(driver))
                    if driver is not None:
                        if self._periodic_udp:
                            if udp_errors:
                                raise udp_errors[0]
                            if not settled:
                                driver.refresh_window()
                                self._send_action(driver, action_ready=receiving)
                        else:
                            self._send_input(driver, action_ready=receiving)
                    if not self._periodic_udp or now >= next_snapshot_at:
                        view = client.request_delivery_snapshot(session)
                        if view.get("seat") != config.seat:
                            raise ValueError("服务器返回了其他驾驶座位。")
                        seat_controls = view["controls"].get(config.seat)
                        if not isinstance(seat_controls, dict) or type(seat_controls.get("receiving")) is not bool:
                            raise ValueError("服务器返回的驾驶控制状态无效。")
                        receiving = seat_controls["receiving"]
                        state = view.get("state")
                        settled = isinstance(state, dict) and state.get("result") is not None
                        if self._periodic_udp and settled and driver is not None:
                            driver.stop_udp()
                        with self._lock:
                            self._latest = view
                        next_snapshot_at = now + _PERIODIC_SNAPSHOT_S
                    self._stop.wait(max(0.0, _FRAME_S - (monotonic() - now)))
        except (OSError, RuntimeError, ValueError) as exc:
            if not self._stop.is_set():
                self.reset_required |= isinstance(exc, _ResetRequired)
                self.host_network_unavailable = isinstance(exc, _HostNetworkUnavailable)
                self.login_expired |= isinstance(exc, TianmenLoginExpired)
                self.error = (
                    "统一账号未能绑定这个座位。请核对邀请、账号及房主的账号服务配置。"
                    if self.config.accounts is not None and isinstance(exc, AuthenticationRejected)
                    else _room_error(exc)
                )
        finally:
            with self._lock:
                if self.room is not None:
                    if self._keep_room or self.left_voluntarily.is_set():
                        self.room.local_driver_left()
                    elif self._stop.is_set() or not opened_session:
                        self.room.close()
                self.done.set()
