"""Bridge the Android UI to the shared account, room, and driving runtime."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
from queue import Empty, SimpleQueue
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic

from rover.core.mountain_impacts import Difficulty
from rover.core.mountain_simulation import MountainDriveInput, MountainGear, mountain_forward_speed_limit_mps
from rover.core.mountain_traffic import MountainTrafficSimulation
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.core.tianmen_scene import tianmen_scene
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost, DeliveryLanRoom
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite, resolve_invite_code
from rover.desktop.tianmen_account_client import login_tianmen_account, probe_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_menu_brake import MenuBrake
from rover.desktop.tianmen_profile_store import TianmenProfileStore
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, TianmenLoginExpired


_FILE_LIMIT = 16_384
_BRAKE = MountainDriveInput(0.0, 1.0, 0.0)
_UNREADABLE_STATE = "房间数据无法读取，请核对两端版本后重新加入。"
_HOST_PAUSED = "房主网络中断，房间已暂停。请等房主网络恢复后手动重连本局。"
_RESET_NEEDED = "本车已保护停车。确认安全后，请点「复位并重连」。"
_HISTORY_HINT = "可从主菜单进入「运输记录 → 我的联机记录」查看。"
_FEEDBACK = {
    "parked": "驻车制动已接合。",
    "released": "驻车制动已解除。",
    "moving": "请先踩制动，让本车停稳。",
    "collision": "碰撞中，暂时无法操作。",
    "outside_station": "请让整车驶入装卸区。",
    "parking_brake_required": "请先接合驻车制动。",
    "already_serviced": "本车已完成装卸。",
    "loaded": "装货完成。",
    "unloaded": "卸货完成。",
    "waiting_for_return": "请等待房间开始下一程。",
    "inactive": "当前阶段无法执行这项操作。",
    "control_inactive": "本车暂无有效控制，请检查连接。",
    "seat_left": "本车尚未交还驾驶权。",
    "操作正在处理，请稍后再试。": "操作正在处理，请稍后再试。",
}


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _ok(**fields: object) -> str:
    return _json({"ok": True, **fields})


def _error(message: str) -> str:
    return _json({"ok": False, "message": message})


def _route_map(sim: MountainTrafficSimulation) -> str:
    route = sim.delivery
    if route is None:
        raise ValueError("a delivery route is required")
    road = sim.road
    start, end = max(0.0, route.start_m - 35.0), min(road.length_m, route.end_m + 35.0)
    zone_start, _ = route.station_zone(worksite=False)
    samples = (road.at(start), *(point for point in road.samples if start < point.s_m < end), road.at(end))
    points = []
    for point in samples:
        right, left = road.bounds(point.s_m)
        points.append((point.x_m, point.y_m, point.width_m / 2.0, point.s_m,
                       *point.offset_xy(left), *point.offset_xy(right), point.z_m))
    scene = tianmen_scene(scaled_truck=True)
    terrain = scene.terrain
    return _json({
        "points": points, "start_m": route.start_m, "end_m": route.end_m,
        "rail_gaps": road.guardrail_gaps_m, "water": scene.watercourse,
        "terrain": {"x": terrain.x0_m, "y": terrain.y0_m, "step": terrain.spacing_m,
                    "heights": terrain.heights_m},
        "bay_start_m": road.bay_start_m, "bay_end_m": road.bay_end_m,
        "station_half_length_m": route.start_m - zone_start,
    })


def _android_certificate(store: Path, address: str) -> Path:
    from android_room_tls import ensure_android_room_certificate

    return ensure_android_room_certificate(store, address)


@dataclass
class _HostedRoom:
    room: DeliveryLanRoom
    config: DeliveryLanConfig
    options: DeliveryLanHost
    certificate_store: TemporaryDirectory
    closing: bool = False
    pending_code: SimpleQueue | None = field(default=None, repr=False)
    code: str = field(default="", repr=False)
    code_error: str = ""
    code_expires: float = 0

    def issue_code(self) -> None:
        # Keep account I/O off the worker which polls connection health and sends input.
        pending = self.pending_code = SimpleQueue()
        self.code = self.code_error = ""
        self.code_expires = monotonic() + 600

        def issue():
            try:
                pending.put((self.room.issue_invite_code(), ""))
            except (TianmenAccountError, ValueError) as exc:
                pending.put(("", str(exc)))
            except OSError:
                pending.put(("", "账号服务连接失败，请重试。"))

        Thread(target=issue, daemon=True, name="tianmen-invite").start()

    def code_state(self) -> dict:
        if self.pending_code is not None:
            try:
                self.code, self.code_error = self.pending_code.get_nowait()
                self.pending_code = None
            except Empty:
                pass
        if self.code and monotonic() >= self.code_expires:
            self.code, self.code_error = "", "口令已过期，请刷新。"
        return {"code_pending": self.pending_code is not None, "invite_code": self.code, "code_error": self.code_error}


class GuestSession:
    """Use on one UI worker. The shared connection owns sockets and control timing."""

    def __init__(self, private_cache: str | None = None, private_data: str | None = None, *,
                 certificate_provider: Callable[[Path, str], Path] = _android_certificate) -> None:
        self._private_cache = Path(private_cache) if private_cache is not None else None
        self._store = TianmenProfileStore(Path(private_data)) if private_data else None
        self._certificate_provider = certificate_provider
        self._profile = None
        self._login = None
        self._invite = None
        self._connection = None
        self._hosted: _HostedRoom | None = None
        self._simulation = None
        self._map = "null"
        self._view = None
        self._status = "idle"
        self._message = None
        self._departure_title = None
        self._archive_warning = None
        self._leaving = False
        self._lan_available = True
        self._reconnect_target = None
        self._reset_required = False
        self._control_established = False
        self._menu_brake: MenuBrake | None = None

    def _load(self, text: str, loader):
        if not isinstance(text, str) or len(text) > _FILE_LIMIT:
            raise ValueError("配置文件无效或过大。")
        data = text.encode("utf-8")
        if len(data) > _FILE_LIMIT:
            raise ValueError("配置文件过大。")
        with TemporaryDirectory(prefix="tianmen-import-", dir=self._private_cache) as directory:
            path = Path(directory) / "profile.json"
            path.write_bytes(data)
            return loader(path)

    def configure(self, text: str) -> str:
        if self._busy() or self._hosted_room() is not None:
            return _error("请先退出当前房间。")
        try:
            profile = self._load(text, TianmenAccountProfile.load)
            return self._use_profile(profile)
        except (ValueError, TianmenAccountError) as exc:
            return _error(str(exc))
        except OSError:
            return _error("无法在应用内读取账号配置。")

    def profiles(self) -> str:
        try:
            profiles = self._store.entries() if self._store else []
        except TianmenAccountError as exc:
            return _error(str(exc))
        if profiles and self._profile is None:
            self._profile = profiles[0]
        return _ok(servers=[f"{item.host}:{item.port}" for item in profiles])

    def select_profile(self, index: int) -> str:
        if self._busy() or self._hosted_room() is not None:
            return _error("请先退出当前房间。")
        try:
            profiles = self._store.entries() if self._store else []
            if type(index) is not int or not 0 <= index < len(profiles):
                return _error("请选择已保存的账号服务器。")
            return self._use_profile(profiles[index])
        except TianmenAccountError as exc:
            return _error(str(exc))

    def _use_profile(self, profile: TianmenAccountProfile) -> str:
        if self._store:
            self._store.remember(profile)
        changed = self._profile != profile
        if changed:
            self.logout()
            self._profile = profile
        return _ok(changed=changed, username=self._login.username if self._login else "")

    def check_server(self) -> str:
        if self._profile is None:
            return _error("请先导入 Windows 账号服务配置。")
        try:
            probe_tianmen_account(self._profile)
        except TianmenAccountError as exc:
            return _error(str(exc))
        return _ok()

    def history(self) -> str:
        if self._profile is None or self._login is None:
            return _error("请先登录联机账号。")
        try:
            return _ok(records=list_player_matches(self._profile, self._login))
        except TianmenLoginExpired as exc:
            self._login = None
            return _json({"ok": False, "login_expired": True, "message": str(exc)})
        except TianmenAccountError as exc:
            return _error(str(exc))

    def logout(self) -> str:
        if self._busy():
            return _error("请先退出当前房间。")
        self._login = self._invite = None
        if self._reconnect_target == "guest":
            self._reconnect_target = None
            self._reset_required = False
        return _ok()

    def register(self, username: str, password: str) -> str:
        if self._busy():
            return _error("请先退出当前房间。")
        if self._profile is None:
            return _error("请先导入 Windows 账号服务配置。")
        try:
            register_tianmen_account(self._profile, username, password)
        except TianmenAccountError as exc:
            return _error(str(exc))
        return _ok()

    def login(self, username: str, password: str) -> str:
        if self._busy():
            return _error("请先退出当前房间。")
        if self._profile is None:
            return _error("请先导入 Windows 账号服务配置。")
        try:
            self._login = login_tianmen_account(self._profile, username, password)
        except TianmenAccountError as exc:
            self._login = None
            return _error(str(exc))
        return _ok(username=self._login.username)

    def invite(self, text: str) -> str:
        if self._busy():
            return _error("请先退出当前房间。")
        try:
            invitation = self._load(text, DeliveryRoomInvite.load)
        except ValueError as exc:
            return _error(str(exc))
        except OSError:
            return _error("无法在应用内读取房间邀请。")
        return self._set_invite(invitation)

    def manual_invite(self, host: str, port: int, seat: str, credential: str, ca_pem: str) -> str:
        if self._busy():
            return _error("请先退出当前房间。")
        try:
            return self._set_invite(DeliveryRoomInvite(host, port, seat, credential, ca_pem))
        except ValueError as exc:
            return _error(str(exc))

    def _set_invite(self, invitation: DeliveryRoomInvite) -> str:
        if self._invite != invitation and self._reconnect_target == "guest":
            self._reconnect_target = None
            self._reset_required = False
        self._invite = invitation
        return _ok(seat=self._invite.seat, host=self._invite.host,
                   guest_reconnect=self._reconnect_target == "guest", reset_required=self._reset_required)

    def join_code(self, code: str) -> str:
        if self._busy() or self._hosted_room() is not None:
            return _error("请先退出当前房间。")
        if not self._lan_available:
            return _error("请先恢复本机局域网，再连接房间。")
        if self._login is None or self._profile is None:
            return _error("请先登录 Windows 账号服务。")
        try:
            invitation = resolve_invite_code(self._profile, self._login, code)
        except TianmenLoginExpired as exc:
            self._login = None
            return _json({"ok": False, "message": str(exc), "login_expired": True})
        except (TianmenAccountError, ValueError) as exc:
            return _error(str(exc))
        self._set_invite(invitation)
        return self.join()

    def _busy(self) -> bool:
        return self._connection is not None and not self._connection.done.is_set()

    def _hosted_room(self) -> _HostedRoom | None:
        hosted = self._hosted
        if hosted is not None and hosted.room.done.is_set():
            hosted.certificate_store.cleanup()
            self._hosted = None
            if self._reconnect_target == "host":
                self._reconnect_target = None
                self._reset_required = False
            self._archive_warning = hosted.room.archive_warning
            if hosted.closing and self._status == "closed":
                self._message = self._archive_warning or "已关闭自建房间。"
        return self._hosted

    def _start(self, connection: DeliveryLanConnection, message: str) -> str:
        self._cancel_menu()
        self._connection = connection
        self._status, self._message, self._leaving = "joining", message, False
        self._departure_title = None
        self._archive_warning = None
        self._view = self._simulation = None
        self._map = "null"
        self._reset_required = False
        self._control_established = False
        connection.start()
        return _ok()

    def reconnect(self, reset_fault: bool = False) -> str:
        """Retry only the interrupted seat. Reset consent lasts for this attempt only."""
        if self._reconnect_target == "host":
            return self.return_to_host(reset_fault)
        if self._reconnect_target == "guest":
            return self.join(reset_fault)
        return _error("没有待重连的驾驶位。")

    def _check_retry(self, target: str, reset_fault: bool) -> str | None:
        if type(reset_fault) is not bool or (reset_fault and self._reconnect_target != target):
            return _error("没有已确认的本车保护故障。")
        if reset_fault != self._reset_required:
            return _error(_RESET_NEEDED if self._reset_required else "请直接重连，无需复位。")
        return None

    def join(self, reset_fault: bool = False) -> str:
        if not self._lan_available:
            return _error("请先恢复本机局域网，再连接房间。")
        if self._busy():
            return _error("当前房间连接仍在运行或正在关闭。")
        if self._hosted_room() is not None:
            return _error("请先返回或关闭本机创建的房间。")
        if self._profile is None or self._login is None:
            return _error("请先登录 Windows 账号服务。")
        if self._invite is None:
            return _error("请先导入 Windows 导出的 .rover-room 邀请。")
        if error := self._check_retry("guest", reset_fault):
            return error
        config = replace(self._invite.connection_config(), reset_fault=reset_fault,
                         accounts=self._profile, login=self._login)
        return self._start(DeliveryLanConnection(config, periodic_udp=True), "正在连接房间。")

    def host(self, address: str, base_port: int, seat: str, route: str, difficulty: str) -> str:
        if not self._lan_available:
            return _error("请先恢复本机局域网，再创建房间。")
        if self._busy() or self._hosted_room() is not None:
            return _error("请先返回或关闭当前房间。")
        if self._profile is None or self._login is None:
            return _error("请先登录 Windows 账号服务。")
        if type(base_port) is not int or seat not in ("A", "B"):
            return _error("请核对驾驶座位和端口。")
        if route not in tuple(option.key for option in DELIVERY_ROUTES) or difficulty not in tuple(Difficulty):
            return _error("请选择有效的运输路线和难度。")
        try:
            config = DeliveryLanConfig(address, base_port, seat, None, token_urlsafe(18), accounts=self._profile,
                                       username=self._login.username, login=self._login)
        except ValueError as exc:
            return _error(str(exc))
        try:
            store = TemporaryDirectory(prefix="tianmen-host-", dir=self._private_cache)
        except OSError:
            return _error("无法在应用内准备房间证书目录。")
        options = DeliveryLanHost(route, difficulty, Path(store.name), token_urlsafe(18),
                                  certificate_provider=self._certificate_provider, bind_host="0.0.0.0")
        # Keep the room and its driver independent of the Wi-Fi address while
        # retaining that address as the verified identity in the invitation.
        connection = DeliveryLanConnection(config, options, periodic_udp=True, connection_host="127.0.0.1")
        assert connection.room is not None
        self._hosted = _HostedRoom(connection.room, connection.config, options, store)
        self._reconnect_target = None
        return self._start(connection, "正在创建房间并准备证书。")

    def host_invite(self) -> str:
        hosted = self._hosted_room()
        if (hosted is None or not self._is_room_owner(hosted) or not hosted.room.can_resume
                or not hosted.room.lan_available or hosted.room.ca_file is None):
            return _error("房间尚未就绪，暂不能导出邀请。")
        config = hosted.config
        guest_seat = "B" if config.seat == "A" else "A"
        try:
            invitation = DeliveryRoomInvite(config.host, config.base_port, guest_seat, hosted.options.guest_credential,
                                            hosted.room.ca_file.read_text(encoding="ascii"))
            with TemporaryDirectory(prefix="tianmen-export-", dir=self._private_cache) as directory:
                path = Path(directory) / "guest.rover-room"
                invitation.save(path)
                return _ok(invitation=path.read_text(encoding="utf-8"), seat=guest_seat, host=config.host)
        except (OSError, ValueError):
            return _error("无法读取自建房间的邀请。请重新创建房间。")

    def issue_code(self) -> str:
        hosted = self._hosted_room()
        if (hosted is None or not self._is_room_owner(hosted) or not hosted.room.can_resume
                or not self._lan_available or not hosted.room.lan_available or hosted.closing):
            return _error("房间尚未就绪，暂不能生成口令。")
        if not self._seat_available(hosted):
            return _error("请确认驾驶连接就绪且队友座位尚未绑定。")
        if hosted.pending_code is not None:
            return _error("正在生成口令，请稍候。")
        hosted.issue_code()
        return _ok()

    def _seat_available(self, hosted: _HostedRoom) -> bool:
        seat = "B" if hosted.config.seat == "A" else "A"
        return (self._status == "joined" and self._view is not None
                and self._view["state"].get("result") is None
                and not self._view["controls"][seat].get("driver_name"))

    def _is_room_owner(self, hosted: _HostedRoom) -> bool:
        return (self._profile == hosted.config.accounts and self._login is not None
                and self._login.username == hosted.config.username)

    def _sync_host_protection(self, hosted: _HostedRoom) -> None:
        # Wi-Fi loss closes the local driver's socket before a final snapshot can
        # arrive. The still-running room reports its own seat's actual lock.
        if (self._reconnect_target == "host" and self._status in ("closed", "failed")
                and self._is_room_owner(hosted) and hosted.room.host_reset_required is True):
            self._reset_required = True
            if self._lan_available and self._status == "closed":
                self._message = _RESET_NEEDED

    def return_to_host(self, reset_fault: bool = False) -> str:
        if not self._lan_available:
            return _error("请先恢复建房时的局域网地址，再返回房间。")
        if self._busy():
            return _error("当前房间连接仍在运行或正在关闭。")
        hosted = self._hosted_room()
        if hosted is None or not hosted.room.can_resume:
            return _error("该房间的运输已结束或房间已关闭。")
        if not hosted.room.lan_available:
            return _error("请先恢复建房时的局域网地址，再返回房间。")
        if not self._is_room_owner(hosted):
            return _error("请用创建房间时的账号和账号配置返回房间。")
        self._sync_host_protection(hosted)
        if error := self._check_retry("host", reset_fault):
            return error
        config = replace(hosted.config, ca_file=hosted.room.ca_file, reset_fault=reset_fault, login=self._login)
        return self._start(DeliveryLanConnection(config, periodic_udp=True, connection_host="127.0.0.1",
                                                returning_room=hosted.room),
                           "正在返回自建房间。")

    def set_lan_available(self, available: bool) -> str:
        if type(available) is not bool:
            return _error("本机局域网状态无效。")
        if available == self._lan_available:
            return _ok()
        self._lan_available = available
        hosted = self._hosted_room()
        if hosted is not None:
            hosted.room.set_lan_available(available)
        if not available and self._busy() and not self._leaving:
            self._disconnect_for_reconnect(
                "房主网络中断，房间已暂停。请恢复建房时使用的局域网地址。" if hosted is not None
                else "本机局域网中断，驾驶已停止。恢复网络后请手动重连本局。"
            )
        elif available and self._reconnect_target is not None:
            self._message = _RESET_NEEDED if self._reset_required else "本机网络已恢复，请手动重连本局。"
        return _ok()

    def _disconnect_for_reconnect(self, message: str) -> None:
        self._cancel_menu()
        connection = self._connection
        hosted = self._hosted_room()
        self._reconnect_target = "host" if hosted is not None else "guest"
        self._status, self._message, self._leaving = "closed", message, False
        self._view = None
        if connection is not None:
            connection.submit_input(_BRAKE)
            keep_room = hosted is not None and hosted.room.can_resume
            connection.close(keep_room=keep_room)

    def dismiss_recovery(self) -> str:
        """Leave only the interrupted view, retaining its invitation or local room."""
        if self._reconnect_target is None:
            return _error("驾驶状态已变化，请确认当前连接。")
        if self._busy() and self._status in ("joining", "joined"):
            self._disconnect_for_reconnect("已取消本次重连，可使用原房间信息重试。")
        return _ok()

    def _update_view(self, connection: DeliveryLanConnection, view: dict) -> None:
        state, controls = view["state"], view["controls"]
        for seat in ("A", "B"):
            control = controls[seat]
            if any(type(control.get(key)) is not bool for key in ("connected", "enabled", "receiving", "fault_latched", "ai", "left")):
                raise ValueError("expected room control flags")
        own_control = controls[connection.config.seat]
        # A newly connected driver can see the old latch before its requested reset is processed.
        if self._control_established and own_control["fault_latched"] and not self._leaving and state.get("result") is None:
            self._reset_required = True
            self._disconnect_for_reconnect(_RESET_NEEDED)
            return
        simulation = self._simulation
        if simulation is None:
            _, simulation = build_delivery(state["route"], state["difficulty"], ai_truck=None)
            apply_delivery_snapshot(simulation, state)
            self._map = _route_map(simulation)
            self._simulation = simulation
            connection.submit_input(_BRAKE)
            connection.activate_input()
        else:
            apply_delivery_snapshot(simulation, state)
        self._control_established = self._control_established or own_control["receiving"]
        self._view = view
        self._status = "joined"
        if own_control["receiving"] or state.get("result") is not None:
            self._reconnect_target = None
        # Parking toggles at the authority. Only count newly consumed snapshots.
        if self._menu_brake is not None:
            if simulation.delivery_result is not None:
                self._cancel_menu()
            elif (own_control["receiving"] and own_control["connected"] and own_control["enabled"]
                  and not (own_control["ai"] or own_control["left"] or own_control["fault_latched"])
                  and not view.get("pause_reason") and self._menu_brake.update(simulation.vehicle(connection.config.seat))):
                connection.request_action("park")
        self._message = ("正在退出房间。" if self._leaving else
                         "正在恢复本车驾驶权限。" if self._reconnect_target else None)

    def _confirmed_departure(self, connection: DeliveryLanConnection) -> tuple[str, str]:
        # The last driving frame may predate the other driver's exit. Only the
        # authenticated post-leave snapshot can confirm a takeover or settlement.
        unknown = "已退出驾驶位", "已确认退席，暂未收到本局结果。"
        view, seat = connection.leave_snapshot, connection.config.seat
        if self._simulation is None or not isinstance(view, dict) or view.get("seat") != seat:
            return unknown
        try:
            apply_delivery_snapshot(self._simulation, view["state"])
        except (KeyError, TypeError, ValueError):
            return unknown
        outcome = self._simulation.delivery_result
        if outcome is not None:
            title = "运输完成" if outcome.succeeded else "运输失败"
            reason = "双方均已退出驾驶位，本次运输失败。\n" if outcome.reason == "both_left" else ""
            return title, f"{reason}{outcome.route_label} · 本轮用时 {outcome.elapsed_s:.1f} 秒"
        controls = view.get("controls")
        own = controls.get(seat) if isinstance(controls, dict) else None
        if isinstance(own, dict) and own.get("left") is True and own.get("ai") is True:
            return "已退出驾驶位", f"AI 已接管 {seat} 车。房间开放时可以返回本局。"
        return unknown

    def _last_frame_latched(self, connection: DeliveryLanConnection, view: dict | None) -> bool:
        if not self._control_established or not isinstance(view, dict) or view.get("seat") != connection.config.seat:
            return False
        world, controls = view.get("state"), view.get("controls")
        own = controls.get(connection.config.seat) if isinstance(controls, dict) else None
        return (isinstance(world, dict) and world.get("result") is None
                and isinstance(own, dict) and own.get("fault_latched") is True)

    def state(self) -> str:
        connection = self._connection
        feedback = None
        if connection is not None:
            if self._menu_brake is not None and not connection.done.is_set():
                connection.submit_input(_BRAKE)
            view = connection.consume_snapshot()
            host_paused = isinstance(view, dict) and view.get("pause_reason") == "host_network_unavailable"
            if view is not None and self._status in ("joining", "joined") and not connection.done.is_set():
                try:
                    if self._hosted is None and host_paused and not self._leaving:
                        self._disconnect_for_reconnect(_HOST_PAUSED)
                    else:
                        self._update_view(connection, view)
                except (AttributeError, KeyError, TypeError, ValueError):
                    self._cancel_menu()
                    connection.submit_input(_BRAKE)
                    connection.close()
                    self._status, self._message = "failed", _UNREADABLE_STATE
            if connection.done.is_set():
                self._cancel_menu()
                self._connection = None
                hosted = self._hosted
                if hosted is not None:
                    started = self._simulation is not None and self._simulation.elapsed_s > 0.0
                    returning = connection.room is not hosted.room
                    reconnecting = self._reconnect_target == "host" and hosted.room.can_resume
                    if returning or connection.left_voluntarily.is_set() or started or reconnecting:
                        hosted.room.local_driver_left()
                    else:
                        hosted.room.close()
                if connection.login_expired:
                    self._login = None
                # The last frame or the authority rejection may arrive between UI polls.
                # An unclassified socket failure alone never authorizes a reset prompt.
                # A click cannot stand in for the room's leave ACK. A transport
                # failure in between still needs the original manual recovery.
                if (self._status in ("joining", "joined") and not connection.left_voluntarily.is_set()
                        and (self._simulation is None or self._simulation.delivery_result is None)):
                    self._leaving = False
                    if connection.reset_required is True or self._last_frame_latched(connection, view):
                        self._reset_required = True
                        self._status, self._message = "closed", _RESET_NEEDED
                    elif host_paused or connection.host_network_unavailable is True:
                        self._status, self._message = "closed", _HOST_PAUSED
                    if self._status == "closed":
                        self._view = None
                    if self._status in ("joined", "closed"):
                        self._reconnect_target = "host" if hosted is not None else "guest"
                if connection.error is not None and self._status != "closed":
                    self._status, self._message = "failed", connection.error
                elif self._status not in ("failed", "closed"):
                    self._status = "closed"
                    self._view = None
                    if connection.left_voluntarily.is_set():
                        self._departure_title, detail = self._confirmed_departure(connection)
                        self._message = f"{detail}\n\n{_HISTORY_HINT}"
                    else:
                        self._message = "已与房间断开。"
            try:
                feedback = _FEEDBACK.get(connection.feedback.get_nowait(), "房间拒绝了这项操作。")
            except Empty:
                pass
        hosted = self._hosted_room()
        host_ready = hosted is not None and hosted.room.can_resume and hosted.room.lan_available
        guest_reconnect = self._reconnect_target == "guest" and self._invite is not None
        host_reconnect = self._reconnect_target == "host" and hosted is not None
        if host_reconnect:
            self._sync_host_protection(hosted)
        recovery_active = guest_reconnect or host_reconnect
        recovery_ready = ((guest_reconnect or (host_reconnect and host_ready and self._is_room_owner(hosted)))
                          and self._lan_available and self._login is not None and self._connection is None)
        seat = hosted.config.seat if hosted is not None else self._invite.seat if self._invite is not None else None
        owner_ready = host_ready and self._is_room_owner(hosted)
        offer_code = owner_ready and self._seat_available(hosted)
        return _json({key: value for key, value in {
            "status": self._status, "message": self._message,
            "departure_title": self._departure_title,
            "username": self._login.username if self._login is not None else None,
            "seat": seat,
            "view": self._view, "feedback": feedback,
            "destinations": ({key: asdict(self._simulation.destination_status(key)) for key in ("A", "B")}
                             if self._simulation is not None and self._view is not None else None),
            "lan_available": self._lan_available,
            "reset_required": self._reset_required,
            "recovery_active": recovery_active,
            "recovery_ready": recovery_ready,
            "recovery_pending": recovery_active and self._status in ("joining", "joined"),
            "guest_reconnect": guest_reconnect,
            "guest_reconnect_ready": guest_reconnect and self._lan_available and not self._busy(),
            "host_active": hosted is not None,
            "host_closing": hosted is not None and hosted.closing,
            "host_invite_ready": owner_ready,
            "offer_code": offer_code,
            **(hosted.code_state() if offer_code else {}),
            "host_reconnect": host_reconnect,
            "host_returnable": owner_ready and self._lan_available and not self._busy(),
            "archive_warning": hosted.room.archive_warning if hosted is not None else self._archive_warning,
        }.items() if value is not None})

    def map_data(self) -> str:
        return self._map

    def _cancel_menu(self) -> None:
        if self._menu_brake is not None:
            self._menu_brake = None
            if self._connection is not None:
                self._connection.cancel_input()

    def menu(self, opened: bool) -> str:
        """Keep the room running and brake only the local seat while its menu is up."""
        if type(opened) is not bool:
            return _error("菜单状态无效。")
        if not opened:
            self._menu_brake = None
        elif self._menu_brake is None:
            connection = self._drive_connection()
            if connection is None:
                return _error("当前没有可驾驶的座位。")
            connection.cancel_input()
            self._menu_brake = MenuBrake()
        return _ok()

    def _drive_connection(self) -> DeliveryLanConnection | None:
        if (not self._lan_available or self._status != "joined" or self._leaving or self._menu_brake is not None
                or self._reconnect_target is not None or not self._busy()):
            return None
        if self._simulation is None or self._simulation.delivery_result is not None:
            return None
        return self._connection

    def input(self, throttle: float, brake: float, steering: float, reverse: bool, speed_limit_pct: int = 60,
              gear: str = "D") -> str:
        try:
            selected = MountainGear(gear)
            limit = mountain_forward_speed_limit_mps(speed_limit_pct, selected)
            controls = MountainDriveInput(throttle if speed_limit_pct else 0., brake, steering,
                                          reverse=reverse, gear=selected, forward_speed_limit_mps=limit)
        except ValueError:
            return _error("驾驶输入超出范围。")
        connection = self._drive_connection()
        if connection is None:
            return _error("当前没有可驾驶的座位。")
        connection.submit_input(controls)
        return _ok()

    def action(self, action: str) -> str:
        if action not in ("park", "cargo"):
            return _error("不支持这项房间操作。")
        connection = self._drive_connection()
        if connection is None:
            return _error("当前没有可驾驶的座位。")
        if not self._view["controls"][connection.config.seat]["receiving"]:
            return _error("请等待房主确认本车的驾驶指令。")
        connection.request_action(action)
        return _ok()

    def leave(self) -> str:
        self._cancel_menu()
        if self._reconnect_target is not None or self._status != "joined" or not self._busy():
            # A socket may have closed after the last UI poll. Do not tear down
            # the host room or discard its recovery state on this stale click.
            return _error("连接已变化，暂未确认退席。请检查连接状态。")
        if not self._leaving:
            self._leaving = True
            self._connection.submit_input(_BRAKE)
            self._connection.leave()
        return _ok()

    def close(self) -> str:
        self._cancel_menu()
        self._status, self._message, self._leaving = "closed", "已与房间断开。", False
        self._departure_title = None
        self._reconnect_target = None
        self._reset_required = False
        if self._busy():
            self._connection.submit_input(_BRAKE)
            self._connection.close()
        if self._hosted is not None:
            self._hosted.closing = True
            self._message = "正在关闭自建房间并同步联机记录。"
            self._hosted.room.close(wait=True)
            self._hosted_room()
        return _ok()
