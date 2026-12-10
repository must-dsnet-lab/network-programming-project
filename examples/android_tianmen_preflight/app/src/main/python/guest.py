"""Bridge an Android guest UI to the desktop account and signed driving clients."""

from dataclasses import replace
import json
from pathlib import Path
from queue import Empty
from tempfile import TemporaryDirectory

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import MountainTrafficSimulation
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_lan_client import DeliveryLanConnection
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile


_FILE_LIMIT = 16_384
_BRAKE = MountainDriveInput(0.0, 1.0, 0.0)
_UNREADABLE_STATE = "房间数据无法读取，请核对两端版本后重新加入。"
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
    return _json({
        "points": points, "start_m": route.start_m, "end_m": route.end_m,
        "bay_start_m": road.bay_start_m, "bay_end_m": road.bay_end_m,
        "station_half_length_m": route.start_m - zone_start,
    })


class GuestSession:
    """Use on one UI worker. The shared connection owns sockets and control timing."""

    def __init__(self, private_cache: str | None = None) -> None:
        self._private_cache = Path(private_cache) if private_cache is not None else None
        self._profile = None
        self._login = None
        self._invite = None
        self._connection = None
        self._simulation = None
        self._map = "null"
        self._view = None
        self._status = "idle"
        self._message = None
        self._leaving = False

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
        if self._busy():
            return _error("请先退出当前房间。")
        try:
            profile = self._load(text, TianmenAccountProfile.load)
        except (ValueError, TianmenAccountError) as exc:
            return _error(str(exc))
        except OSError:
            return _error("无法在应用内读取账号配置。")
        if self._profile != profile:
            self._profile, self._login = profile, None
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
            self._invite = self._load(text, DeliveryRoomInvite.load)
        except ValueError as exc:
            return _error(str(exc))
        except OSError:
            return _error("无法在应用内读取房间邀请。")
        return _ok(seat=self._invite.seat, host=self._invite.host)

    def _busy(self) -> bool:
        return self._connection is not None and not self._connection.done.is_set()

    def join(self, reset_fault: bool = False) -> str:
        if self._busy():
            return _error("当前房间连接仍在运行或正在关闭。")
        if self._profile is None or self._login is None:
            return _error("请先登录 Windows 账号服务。")
        if self._invite is None:
            return _error("请先导入 Windows 导出的 .rover-room 邀请。")
        if type(reset_fault) is not bool:
            return _error("故障复位选项无效。")
        config = replace(self._invite.connection_config(reset_fault=reset_fault), accounts=self._profile, login=self._login)
        self._connection = DeliveryLanConnection(config, periodic_udp=True)
        self._status, self._message, self._leaving = "joining", "正在连接 Windows 房间。", False
        self._view = self._simulation = None
        self._map = "null"
        self._connection.start()
        return _ok()

    def _update_view(self, connection: DeliveryLanConnection, view: dict) -> None:
        state, controls = view["state"], view["controls"]
        for seat in ("A", "B"):
            control = controls[seat]
            if any(type(control.get(key)) is not bool for key in ("connected", "enabled", "receiving", "fault_latched", "ai", "left")):
                raise ValueError("expected room control flags")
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
        self._view = view
        self._status = "joined"
        self._message = "正在退出房间。" if self._leaving else None

    def state(self) -> str:
        connection = self._connection
        feedback = None
        if connection is not None:
            view = connection.consume_snapshot()
            if view is not None and self._status in ("joining", "joined") and not connection.done.is_set():
                try:
                    self._update_view(connection, view)
                except (AttributeError, KeyError, TypeError, ValueError):
                    connection.submit_input(_BRAKE)
                    connection.close()
                    self._status, self._message = "failed", _UNREADABLE_STATE
            if connection.done.is_set():
                self._connection = None
                if connection.login_expired:
                    self._login = None
                if connection.error is not None and self._status != "closed":
                    self._status, self._message = "failed", connection.error
                elif self._status != "failed":
                    self._status = "closed"
                    self._message = "已退出房间。" if connection.left_voluntarily.is_set() else "已与房间断开。"
            try:
                feedback = _FEEDBACK.get(connection.feedback.get_nowait(), "房间拒绝了这项操作。")
            except Empty:
                pass
        return _json({key: value for key, value in {
            "status": self._status, "message": self._message,
            "username": self._login.username if self._login is not None else None,
            "seat": self._invite.seat if self._invite is not None else None,
            "view": self._view, "feedback": feedback,
        }.items() if value is not None})

    def map_data(self) -> str:
        return self._map

    def _drive_connection(self) -> DeliveryLanConnection | None:
        if self._status != "joined" or self._leaving or not self._busy():
            return None
        if self._simulation is None or self._simulation.delivery_result is not None:
            return None
        return self._connection

    def input(self, throttle: float, brake: float, steering: float, reverse: bool) -> str:
        try:
            controls = MountainDriveInput(throttle, brake, steering, reverse=reverse)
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
        if self._status != "joined" or not self._busy():
            return self.close()
        if not self._leaving:
            self._leaving = True
            self._connection.submit_input(_BRAKE)
            self._connection.leave()
        return _ok()

    def close(self) -> str:
        if self._busy():
            self._connection.submit_input(_BRAKE)
            self._connection.close()
        self._status, self._message, self._leaving = "closed", "已与房间断开。", False
        return _ok()
