"""Host or join an authoritative Tianmen delivery room in a local network."""

from concurrent.futures import Future
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from ipaddress import IPv4Address
from os import environ
from pathlib import Path
from queue import Empty
from secrets import token_urlsafe
from shutil import copyfile
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, QSettings, QSignalBlocker, QStandardPaths, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import TransportAction
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.appearance import desktop_font
from rover.desktop.local_network import local_ipv4_addresses
from rover.desktop.mountain_cargo import cargo_name
from rover.desktop.mountain_delivery_launch import _DIFFICULTIES, _STYLE
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import (
    DEFAULT_LAN_PORT, DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost, DeliveryLanRoom,
)
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite, resolve_invite_code
from rover.desktop.mountain_view import DeliveryLinks, MountainWindow, RenderBackend
from rover.desktop.tianmen_account_client import (
    AccountUnreachable, login_tianmen_account, probe_tianmen_account, register_tianmen_account,
)
from rover.desktop.tianmen_focus import install_menu_focus
from rover.desktop.tianmen_lan_style import add_lan_header, add_lan_panel, style_invite_field, style_lan_label
from rover.desktop.tianmen_local_history import HISTORY_STYLE
from rover.desktop.tianmen_ue_style import TransportSheet
from rover.desktop.tianmen_profile_store import TianmenProfileStore
from rover.desktop.tianmen_menu_brake import MenuBrake
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.desktop.tianmen_ue_peer import ROOM_KEYS
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot, decode_delivery_result
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, TianmenLogin, TianmenLoginExpired


_ROOM_IDLE = MountainDriveInput(0.0, 1.0, 0.0)
_LEAVE_TIMEOUT_S = 2.5
_ROOM_LIST_POLL_MS = 250
_DRIVE_POLL_MS = 16
# Allow the host to announce an interface loss before the 500 ms control timeout.
_HOST_LAN_POLL_S = 0.1
_ACCOUNT_PROFILE_PATH = "network/accountProfilePath"
_HISTORY_STATUS = {"waiting": "等待开局", "running": "进行中", "finished": "已结算", "aborted": "提前中止 · 未结算"}
_HISTORY_HINT = "请打开「局域网联机 → 我的联机记录」。\n联机对局不写入本机记录。"
_FIELD_STYLE = """
QLineEdit, QSpinBox { background: #203235; color: #edf1e7; padding: 5px;
    border: 1px solid #526660; border-radius: 5px; }
QLineEdit:focus, QSpinBox:focus { border-color: #d6aa66; }
QComboBox QLineEdit { border: 0; padding: 0; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled, QLineEdit:disabled {
    color: #89a09b; background: #1c2b2e; border-color: #384e4c; }
"""
_MENU_STYLE = """
QDialog#lanPage { background: transparent; }
QDialog#lanPage QPushButton, QDialog#lanPage QLineEdit, QDialog#lanPage QComboBox {
    min-height: 25px; padding: 6px 10px; border-radius: 6px; }
QDialog#lanPage QPushButton:checked { color: #ffcd79; background: #4b4031; border-color: #ffbd53; }
QDialog#lanPage QPushButton#primary:enabled { color: #17242a; background: #ffc264; border-color: #ffc264; }
QDialog#lanPage QPushButton#primary:hover { background: #ffd595; }
QDialog#lanPage QPushButton#secondary { color: #ffca78; }
QDialog#lanPage QLabel#lanHeading { color: #f5f7f2; font-weight: 700; font-size: 24px; }
QDialog#lanPage QLabel#subheading { font-size: 18px; font-weight: 600; }
"""


def _menu_edition(parent) -> str | None:
    edition = getattr(parent, "edition", None)
    return edition if edition in ("ue5", "pyside6") else None


def _page_header(dialog, layout: QVBoxLayout, title: str, back: str = "返回主菜单", *, tag: str) -> None:
    """Build shared navigation for the launcher's embedded pages."""
    dialog.setObjectName("lanPage")
    dialog.back_button = QPushButton("←  " + back)
    dialog.back_button.setAutoDefault(False)
    dialog.back_button.clicked.connect(dialog.reject)
    dialog.heading = QLabel(title, objectName="lanHeading")
    if _menu_edition(dialog.parentWidget()) == "ue5":
        add_lan_header(dialog, layout, dialog.back_button, dialog.heading, tag)
        return
    dialog.setStyleSheet(_STYLE + _FIELD_STYLE + _MENU_STYLE)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.setSpacing(12)
    layout.addWidget(dialog.back_button, alignment=Qt.AlignmentFlag.AlignLeft)
    layout.addWidget(dialog.heading)


def _segments(selector: QComboBox, labels: dict[str, str]) -> tuple[QWidget, dict[str, QPushButton]]:
    """Expose the existing typed choices as directly clickable buttons."""
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    group = QButtonGroup(row)
    choices = {}
    for key, label in labels.items():
        button = QPushButton(label, checkable=True)
        button.setAutoDefault(False)
        layout.addWidget(button, 1)
        group.addButton(button, selector.findData(key))
        choices[key] = button
    group.idClicked.connect(selector.setCurrentIndex)
    selector.currentIndexChanged.connect(lambda index: group.button(index).setChecked(True))
    group.button(selector.currentIndex()).setChecked(True)
    return row, choices


class _AccountDialog(QDialog):
    def __init__(self, parent, profile: TianmenAccountProfile, login: TianmenLogin):
        super().__init__(parent)
        self.setWindowTitle("联机账号")
        self.setFont(desktop_font(15))
        layout = QVBoxLayout(self)
        _page_header(self, layout, "联机账号", tag="ACCOUNT")
        identity = QLabel(f"当前账号　{login.username}\n账号服务　{profile.host}:{profile.port}", objectName="details")
        identity.setTextFormat(Qt.TextFormat.PlainText)
        self.switch_account_button = QPushButton("切换账号")
        self.logout_button = QPushButton("退出登录")
        if self.property("ueLan"):
            identity.setWordWrap(True)
            add_lan_panel(layout).addWidget(identity)
            self.switch_account_button.setObjectName("primary")
        else:
            layout.addWidget(identity)
        layout.addWidget(self.switch_account_button)
        layout.addWidget(self.logout_button)
        layout.addWidget(QLabel("退出后保留已验证的服务器配置。", objectName="modeDescription"))
        layout.addStretch()


def _host_addresses() -> set[str] | None:
    try:
        return {str(entry.address) for entry in local_ipv4_addresses()}
    except (OSError, RuntimeError):
        return None  # An enumeration error does not establish a network outage.


def _probe_host_addresses(result: Future) -> None:
    # No references to a session or widget survive on a pool thread.
    result.set_result(_host_addresses())


def _run_request(operation, result: Future) -> None:
    try:
        result.set_result(operation())
    except Exception as exc:
        result.set_exception(exc)


def _account_request(parent: QWidget, operation, finished) -> None:
    """Keep blocking TLS calls off the GUI thread. Closing the form drops its callback."""
    result = Future()
    timer = QTimer(parent)

    def poll() -> None:
        if result.done():
            timer.stop()
            timer.deleteLater()
            finished(result)

    timer.timeout.connect(poll)
    timer.start(25)
    QThreadPool.globalInstance().start(partial(_run_request, operation, result))


class _LoginDialog(QDialog):
    request_finished = Signal(object, str, bool)

    def __init__(self, parent, profile: TianmenAccountProfile | None, username: str = "", message: str = "",
                 *, servers=(), launcher_profile: TianmenAccountProfile | None = None, reconnecting: bool = False,
                 target: str = "room", switching: bool = False) -> None:
        super().__init__(parent)
        self.profile = profile
        self.login = None
        self.setWindowTitle("局域网联机登录")
        self._menu = bool(_menu_edition(parent)) and not reconnecting
        self._registering = False
        self._switching = switching
        self._login_title = "切换账号" if switching else "局域网登录"
        self._login_back = "返回主菜单" if not switching else ("返回联机账号" if target == "account" else "返回局域网联机")
        self._submit_text = {"room": "登录并进入联机", "account": "登录", "history": "登录并查看记录"}[target]
        self.setMinimumWidth(360 if self._menu else 420)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + _FIELD_STYLE)
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setStyleSheet("color: #ffc77f")
        fields = QFormLayout()
        fields.addRow("用户名", self.username)
        fields.addRow("密码", self.password)
        self.fields = fields
        self.confirm_password = QLineEdit()
        self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        fields.addRow("确认密码", self.confirm_password)
        fields.setRowVisible(self.confirm_password, False)

        self._reconnecting = reconnecting
        self._launcher_profile = launcher_profile
        self._probe_id = 0
        self._busy = False
        self._checking = False
        self.servers = QComboBox()
        self.servers.setPlaceholderText("选择已保存的服务器" if servers else "暂无已保存的服务器")
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setAutoDefault(False)
        self.refresh_button.clicked.connect(self._probe)
        self.endpoint = QLabel(wordWrap=True)
        self.endpoint.setTextFormat(Qt.TextFormat.PlainText)
        self.profile_button = QPushButton("导入账号配置…")
        self.profile_button.setAutoDefault(False)
        service = QHBoxLayout()
        service.addWidget(self.servers, 1)
        service.addWidget(self.refresh_button)
        service.addWidget(self.profile_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.login_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.login_button.setText("登录")
        self.login_button.setObjectName("primary")
        self.login_button.setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回模式选择")
        self.register_button = buttons.addButton("注册账号", QDialogButtonBox.ButtonRole.ActionRole)
        self.register_button.setAutoDefault(False)
        self.register_button.clicked.connect(self._register)
        buttons.accepted.connect(lambda: self._submit(register=self._registering))
        buttons.rejected.connect(self.reject)
        self.request_finished.connect(self._finish_request, Qt.ConnectionType.QueuedConnection)
        self.username.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(
            lambda: self.confirm_password.setFocus() if self._registering else self.login_button.click()
        )
        self.confirm_password.returnPressed.connect(self.login_button.click)

        layout = QVBoxLayout(self)
        if self._menu:
            _page_header(self, layout, self._login_title, self._login_back, tag="SIGN IN")
            buttons.button(QDialogButtonBox.StandardButton.Cancel).hide()
            self.login_button.setText(self._submit_text)
            self.login_button.setMinimumWidth(162)
            self.profile_button.setText("导入配置")
        elif reconnecting:
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回本局")
            self.register_button.hide()
        immersive = bool(self.property("ueLan"))
        server_layout = add_lan_panel(layout) if immersive else layout
        server_layout.addWidget(QLabel("账号服务器", objectName="subheading" if immersive else "details"))
        server_layout.addLayout(service)
        server_layout.addWidget(self.endpoint)
        layout.addLayout(fields)
        layout.addWidget(self.status)
        if immersive:
            buttons.removeButton(self.login_button)
            buttons.removeButton(self.register_button)
            self.login_button.clicked.connect(lambda: self._submit(register=self._registering))
            self.register_button.setObjectName("lanLink")
            self.status.setObjectName("modeDescription")
            self.endpoint.setObjectName("modeDescription")
            layout.addWidget(self.login_button)
            layout.addWidget(self.register_button)
        else:
            layout.addWidget(buttons)
        layout.addStretch()
        self.set_profile(profile, message, servers=servers)
        self.username.setText(username)
        self.username.setReadOnly(reconnecting and bool(username))
        if username and profile is not None:
            self.password.setFocus()

    def _register(self) -> None:
        if self._menu:
            self._registration_mode(True)
        else:
            self._submit(register=True)

    def _registration_mode(self, registering: bool) -> None:
        self._registering = registering
        self.heading.setText("注册联机账号" if registering else self._login_title)
        self.back_button.setText("←  " + ("返回登录" if registering else self._login_back))
        self.password.setPlaceholderText("至少 12 个字符" if registering else "")
        self.fields.setRowVisible(self.confirm_password, registering)
        self.register_button.setVisible(not registering)
        self.login_button.setText("注册并返回登录" if registering else self._submit_text)
        self.password.clear()
        self.confirm_password.clear()
        self.status.clear()
        self.username.setFocus()

    def reject(self) -> None:
        if self._registering and not self._busy:
            self._registration_mode(False)
            return
        super().reject()

    def set_profile(self, profile: TianmenAccountProfile | None, message: str = "", *, servers=()) -> None:
        self.profile = profile
        self.username.clear()
        self.password.clear()
        self.confirm_password.clear()
        with QSignalBlocker(self.servers):
            self.servers.clear()
            # A saved CA and a launcher CA can differ for one endpoint. Never switch trust on probe failure.
            choices = dict.fromkeys(p for p in (profile, *servers, self._launcher_profile) if p is not None)
            for entry in choices:
                text = f"{entry.host}:{entry.port}"
                if any(p != entry and (p.host, p.port) == (entry.host, entry.port) for p in choices):
                    text += " · 启动器" if entry == self._launcher_profile else " · 已保存"
                self.servers.addItem(text, entry)
            self.servers.setCurrentIndex(-1 if profile is None else 0)
        self._set_busy(False, message or ("" if profile is not None else "请选择开发端提供的 tianmen-accounts.json。"))
        self._probe()
        (self.username if profile is not None else self.profile_button).setFocus()

    def _probe(self) -> None:
        self._probe_id += 1
        self._checking = self.profile is not None
        self.refresh_button.setEnabled(False)
        if self.profile is None:
            self.endpoint.setText("账号服务未配置")
            return
        self.endpoint.setText("正在检查账号服务…")
        self.endpoint.setStyleSheet("color: #bbcdc4")
        _account_request(self, partial(probe_tianmen_account, self.profile),
                         partial(self._probe_finished, self._probe_id))

    def _probe_finished(self, probe_id: int, result: Future) -> None:
        if probe_id != self._probe_id:
            return
        self._checking = False
        self.refresh_button.setEnabled(not self._busy)
        try:
            result.result()
        except AccountUnreachable:
            self.endpoint.setText("服务器离线 · 检查同一局域网和账号服务后刷新。")
        except TianmenAccountError as exc:
            self.endpoint.setText(f"账号服务异常 · {exc}")
        else:
            self.endpoint.setStyleSheet("color: #8fd1b5")
            self.endpoint.setText("可连接 · 账号服务已验证")
            return
        self.endpoint.setStyleSheet("color: #ffc77f")

    def _submit(self, *, register: bool) -> None:
        profile = self.profile
        if profile is None or not self.login_button.isEnabled():
            return
        username, password = self.username.text().strip(), self.password.text()
        if not username or not password:
            self.status.setText("请输入用户名和密码。")
            return
        if self._registering and password != self.confirm_password.text():
            self.status.setText("两次输入的密码不一致。")
            self.confirm_password.setFocus()
            return
        self.password.clear()
        self.confirm_password.clear()
        self._set_busy(True, "正在注册账号…" if register else "正在验证账号…")
        report = self.request_finished

        def request() -> None:
            login, message, registered = None, "", False
            try:
                if register:
                    register_tianmen_account(profile, username, password)
                    message = "注册成功。请输入密码并登录。"
                    registered = True
                else:
                    login = login_tianmen_account(profile, username, password)
            except TianmenAccountError as exc:
                message = str(exc)
            try:
                report.emit(login, message, registered)
            except RuntimeError:
                pass  # The dialog may have been closed before the request finished.

        Thread(target=request, name="tianmen-account-auth", daemon=True).start()

    def _set_busy(self, busy: bool, message: str) -> None:
        self._busy = busy
        for field in (self.username, self.password, self.confirm_password, self.login_button, self.register_button):
            field.setEnabled(not busy and self.profile is not None)
        self.servers.setEnabled(not busy and not self._reconnecting and self.servers.count() > 0)
        self.profile_button.setEnabled(not busy and not self._reconnecting)
        self.refresh_button.setEnabled(not busy and self.profile is not None and not self._checking)
        self.status.setText(message)

    def _finish_request(self, login: TianmenLogin | None, message: str, registered: bool) -> None:
        if login is None:
            if self._registering and registered:
                self._registration_mode(False)
            self._set_busy(False, message)
            self.password.setFocus()
            return
        self.login = login
        self.accept()


class _PlayerHistoryDialog(TransportSheet):
    request_finished = Signal(object, str, bool)
    login_expired = Signal(str)

    def __init__(self, parent, profile: TianmenAccountProfile, login: TianmenLogin) -> None:
        super().__init__(parent)
        self.setWindowTitle("我的联机记录")
        self.setFont(desktop_font(14))
        self.setStyleSheet(HISTORY_STYLE)
        self.resize(910, 490)
        self._results = []
        headers = ("时间", "路线", "难度", "状态", "用时", "A 车", "B 车")
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in (0, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.hide()
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        tabs = QHBoxLayout()
        title = QLabel("运输记录")
        title.setFont(desktop_font(22, bold=True))
        tabs.addWidget(title)
        tabs.addStretch(1)
        self.local_button = QPushButton("本机记录", self)
        self.local_button.setVisible(hasattr(parent, "history_button") and bool(_menu_edition(parent))
                                     and not isinstance(parent, _RoomDialog))
        tabs.addWidget(self.local_button)
        active = QPushButton("我的联机记录", objectName="current")
        active.setEnabled(False)
        tabs.addWidget(active)
        layout.addLayout(tabs)
        layout.addWidget(self.status)
        layout.addWidget(self.table, 1)
        note = QLabel(f"{login.username} 参与的联机房间。双击已结算的记录查看详情。若刚退出房间，请稍后刷新。",
                      objectName="modeDescription", wordWrap=True)
        note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        back = QPushButton("←  返回局域网联机" if isinstance(parent, _RoomDialog) else "←  返回主菜单")
        back.clicked.connect(self.reject)
        buttons.addWidget(back)
        buttons.addStretch(1)
        self.refresh_button = QPushButton("刷新记录")
        buttons.addWidget(self.refresh_button)
        self.detail_button = QPushButton("查看详情", objectName="primary")
        self.detail_button.setDefault(True)
        self.detail_button.clicked.connect(self._open_detail)
        self.table.cellDoubleClicked.connect(self._open_detail)
        self.table.currentCellChanged.connect(self._select_record)
        buttons.addWidget(self.detail_button)
        layout.addLayout(buttons)
        self.finish_sheet(title, self.table)
        self.request_finished.connect(self._show_records, Qt.ConnectionType.QueuedConnection)
        report = self.request_finished

        def fetch() -> None:
            rows, message, expired = [], "", False
            try:
                rows = list_player_matches(profile, login)
            except TianmenAccountError as exc:
                message = str(exc)
                expired = isinstance(exc, TianmenLoginExpired)
            try:
                report.emit(rows, message, expired)
            except RuntimeError:
                pass

        def refresh() -> None:
            self.refresh_button.setEnabled(False)
            self.detail_button.setEnabled(False)
            self._results.clear()
            self.table.setRowCount(0)
            self.table.hide()
            self.status.setText("正在读取联机记录…")
            self.status.show()
            Thread(target=fetch, name="tianmen-account-history", daemon=True).start()

        self.refresh_button.clicked.connect(refresh)
        refresh()

    def _selected_result(self):
        index = self.table.currentRow()
        return self._results[index] if 0 <= index < len(self._results) else None

    def _select_record(self) -> None:
        self.detail_button.setEnabled(self._selected_result() is not None)

    def _open_detail(self) -> None:
        result = self._selected_result()
        if result is None:
            return
        index = self.table.currentRow()
        detail = DeliveryResultDialog(result, self)
        detail.setWindowTitle("联机运输详情")
        detail.title.setText(f"{detail.title.text()}　·　{self.table.item(index, 0).text()}")
        detail.mode.setText(f"{result.route_label} · {self.table.item(index, 2).text()}　/　"
                            f"A 车 {self.table.item(index, 5).text()}　·　B 车 {self.table.item(index, 6).text()}")
        if result.reason == "both_left":
            detail.layout().insertWidget(2, QLabel("双方均已退出房间"))
        detail.lobby_button.setText("返回记录")
        detail.retry_button.hide()
        detail.lobby_button.setDefault(True)
        detail.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        detail.open()

    def _show_records(self, rows: list[dict], message: str, expired: bool) -> None:
        self.refresh_button.setEnabled(True)
        if expired:
            self.hide()
            self.login_expired.emit(message)
            return
        if message or not rows:
            self.status.setText(message or "还没有联机记录。")
            return
        routes = {route.key: route.label for route in DELIVERY_ROUTES}
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            route, difficulty = row.get("route"), row.get("difficulty")
            result = row.get("result")
            result = result if isinstance(result, dict) else {}
            status = _HISTORY_STATUS.get(row.get("status"), "—")
            if row.get("status") == "finished":
                if result.get("succeeded") is True:
                    status = "完成"
                elif result.get("succeeded") is False:
                    status = "双方退出 · 失败" if result.get("reason") == "both_left" else "失败"
            timestamp = row.get("finished_at") or row.get("closed_at") or row.get("started_at") or row.get("created_at")
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp).astimezone().strftime("%Y-%m-%d %H:%M")
                except ValueError:
                    timestamp = None
            elapsed = result.get("elapsed_s")
            members = row.get("members")
            members = members if isinstance(members, dict) else {}
            try:
                detail = decode_delivery_result(result, routes[route]) if row.get("status") == "finished" else None
            except (ValueError, KeyError):
                detail = None
            self._results.append(detail)
            values = (str(timestamp or "—"), routes.get(route, "—"), _DIFFICULTIES.get(difficulty, "—"),
                      status, f"{elapsed:.1f} 秒" if type(elapsed) in (int, float) else "—",
                      str(members.get("A") or "—"), str(members.get("B") or "—"))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(index, column, item)
        self.status.hide()
        self.table.show()
        self.table.selectRow(0)
        self._select_record()


@dataclass(frozen=True)
class _ReturnSeat:
    """An active host or the latest guest invitation, held only in this launcher."""

    config: DeliveryLanConfig
    room: DeliveryLanRoom | None
    renderer: str


class _RoomDialog(QDialog):
    requested = Signal()
    return_requested = Signal()
    code_requested = Signal(str)

    def __init__(self, parent, *, username: str | None = None) -> None:
        super().__init__(parent)
        self.edition = _menu_edition(parent)
        self.setWindowTitle("局域网联机")
        self.setMinimumWidth(360 if self.edition else 520)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + _FIELD_STYLE)
        self.config = None
        self.host_options = None
        self.invitation = None
        self.account_label = QLabel(username or "", self)
        self.account_label.setTextFormat(Qt.TextFormat.PlainText)
        self.history_button = QPushButton("我的联机记录", self)
        self.switch_account_button = QPushButton("切换账号", self)
        account_row = QHBoxLayout()
        account_row.addWidget(self.account_label, 1)
        account_row.addWidget(self.history_button)
        account_row.addWidget(self.switch_account_button)
        for widget in (self.account_label, self.history_button, self.switch_account_button):
            widget.setVisible(username is not None)
        self.create_choice = QPushButton("创建房间", checkable=True)
        self.join_choice = QPushButton("加入队友", checkable=True)
        modes = QButtonGroup(self)
        modes.addButton(self.create_choice)
        modes.addButton(self.join_choice)
        (self.join_choice if self.edition else self.create_choice).setChecked(True)
        mode_buttons = QHBoxLayout()
        mode_buttons.addWidget(self.create_choice)
        mode_buttons.addWidget(self.join_choice)

        self.return_room = QComboBox()
        self.return_button = QPushButton("返回我的房间")
        self.return_button.setObjectName("primary")
        self.return_button.clicked.connect(self.return_requested)
        self.close_room_button = QPushButton("关闭房间")
        self.close_room_button.setAutoDefault(False)
        self.closing_room: DeliveryLanRoom | None = None
        self._return_room_choices: tuple[_ReturnSeat, ...] = ()
        return_row = QHBoxLayout()
        return_row.addWidget(self.return_room, 1)
        return_row.addWidget(self.return_button)
        return_row.addWidget(self.close_room_button)
        self.return_room.hide()
        self.return_button.hide()
        self.close_room_button.hide()

        self.route_input = QComboBox()
        for route in DELIVERY_ROUTES:
            self.route_input.addItem(route.label, route.key)
        self.difficulty_input = QComboBox()
        for key, label in _DIFFICULTIES.items():
            self.difficulty_input.addItem(label, key)
        self.difficulty_input.setCurrentIndex(self.difficulty_input.findData("normal"))
        self.host_address = QComboBox(editable=True)
        self.host_address.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.host_address.lineEdit().setPlaceholderText("选择这台电脑的局域网 IPv4")
        self._suggested_host_address: str | None = None
        self.host_address.activated.connect(self._mark_host_address_selected)
        self.host_address.lineEdit().textEdited.connect(self._mark_host_address_selected)
        self.host_port, self.port = self._port_input(), self._port_input()
        self.host_seat, self.seat = self._seat_input(), self._seat_input()
        self.join_method = QComboBox()
        self.join_method.addItem("邀请文件", "file")
        self.join_method.addItem("手动输入", "manual")
        self.join_method.addItem("六位邀请口令", "code")
        if self.edition:
            self.join_method.setCurrentIndex(self.join_method.findData("code"))
        self.invite_code = QLineEdit(placeholderText="输入 6 位数字，或粘贴房主发来的邀请口令")
        self.invite_code.setMaxLength(128)
        self.invite_picker = QPushButton("导入邀请文件")
        self.invite_picker.clicked.connect(self._import_invitation)
        self.invite_summary = QLabel(wordWrap=True)
        self.room_address = QLineEdit(placeholderText="填邀请中的房主 IPv4")
        self.credential = QLineEdit()
        self.credential.setEchoMode(QLineEdit.EchoMode.Password)
        self.ca = QLineEdit()
        ca_path = QHBoxLayout()
        ca_path.addWidget(self.ca, 1)
        browse = QPushButton("浏览 CA")
        browse.clicked.connect(self._browse_ca)
        ca_path.addWidget(browse)
        self.form = QFormLayout()
        self.renderer_input = QComboBox(objectName="roomRenderer")
        self.renderer_input.addItem("PySide6 轻量版", "pyside6")
        self.renderer_input.addItem("UE5 驾驶室", "ue5")
        self.renderer_input.setToolTip("只选择本机画面，双方可以使用不同的驾驶界面。")
        self.return_room.currentIndexChanged.connect(self._select_return_renderer)
        self.form.addRow("驾驶画面", self.renderer_input)
        if self.edition:
            self.renderer_input.setCurrentIndex(self.renderer_input.findData(self.edition))
            self.form.setRowVisible(self.renderer_input, False)
        host_fields = (
            ("路线", self.route_input), ("难度", self.difficulty_input), ("本机 IPv4", self.host_address),
            ("房间基准端口", self.host_port), ("驾驶座位", self.host_seat),
        )
        manual_fields = (
            ("房主 IPv4", self.room_address), ("房间基准端口", self.port),
            ("驾驶座位", self.seat), ("座位凭据", self.credential), ("公开 CA 证书", ca_path),
        )
        immersive = self.edition == "ue5"
        if self.edition:
            self.methods_row, self.methods = _segments(self.join_method, {
                "code": "六位口令", "file": "邀请文件", "manual": "手动输入",
            })
            self.join_method.setParent(self)
            self.join_method.hide()
            self.network_button = QPushButton("网络设置", checkable=True)
            self.network_button.setAutoDefault(False)
            self.network_button.clicked.connect(self._show_network_fields)
            self.route_input.currentIndexChanged.connect(self._update_trip)
            self.host_seat.currentIndexChanged.connect(self._update_trip)
            self.host_address.currentTextChanged.connect(self._network_label)
            driver, _ = _segments(self.host_seat, {"A": "A 车 · 上山", "B": "B 车 · 下山"})
            itinerary, _ = _segments(self.route_input, {r.key: r.label for r in DELIVERY_ROUTES})
            difficulty, _ = _segments(self.difficulty_input, _DIFFICULTIES)
            for selector in (self.host_seat, self.route_input, self.difficulty_input):
                selector.setParent(self)
                selector.hide()
            host_fields = (
                ("房主驾驶位" if immersive else "驾驶位", driver), ("运输路线" if immersive else "路线", itinerary),
                ("难度", difficulty), ("", self.network_button),
                ("本机 IPv4", self.host_address), ("基准端口", self.host_port),
            )
            self.form.setVerticalSpacing(10)
            self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self._join_row = self.methods_row
        else:
            self._join_row = self.join_method
        join_fields = () if immersive else (("加入方式", self._join_row),)
        for label, widget in (*host_fields, *join_fields, *manual_fields):
            if immersive and not label:
                self.form.addRow(widget)
            else:
                self.form.addRow(label, widget)
        self.form.addRow("邀请口令", self.invite_code)
        for widget in (self.invite_picker, self.invite_summary):
            if immersive:
                self.form.addRow(widget)
            else:
                self.form.addRow("", widget)
        self._create_rows = tuple(widget for _, widget in host_fields)
        self._manual_rows = tuple(widget for _, widget in manual_fields)
        self.details = QLabel(objectName="details", wordWrap=True)
        self.details.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.error = QLabel(wordWrap=True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet("color: #ffc77f")
        self._busy_fields = (self.renderer_input, *self._create_rows, self._join_row, self.invite_picker, self.invite_code,
                             self.room_address, self.port, self.seat, self.credential, self.ca, browse,
                             self.create_choice, self.join_choice, self.return_room, self.return_button,
                             self.close_room_button, self.history_button, self.switch_account_button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm_button.setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回模式选择")
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)
        self.invite_code.returnPressed.connect(self.confirm_button.click)
        layout = QVBoxLayout(self)
        if self.edition:
            _page_header(self, layout, "局域网联机", tag="LOCAL NETWORK")
            buttons.button(QDialogButtonBox.StandardButton.Cancel).hide()
            self.confirm_button.setDefault(True)
            self.confirm_button.setMinimumWidth(184)
            self.account_label.setStyleSheet("color: #8fdfc7")
            self.history_button.setObjectName("secondary")
            self.create_choice.setText("＋ 创建房间")
            self.create_choice.setObjectName("secondary")
            self.create_choice.setAutoDefault(False)
            self.join_choice.setParent(self)
            self.join_choice.hide()
            self.join_title = QLabel("加入队友", objectName="subheading")
            mode_buttons.insertWidget(0, self.join_title, 1)
            layout.addLayout(return_row)
            layout.addLayout(mode_buttons)
            if immersive:
                for options in (driver, itinerary, difficulty, self.methods_row):
                    for option in options.findChildren(QPushButton):
                        option.setObjectName("lanOption")
                self.history_button.setObjectName("lanLink")
                self.switch_account_button.setObjectName("lanLink")
                self.account_label.setWordWrap(True)
                self.invite_code.setObjectName("inviteCode")
                self.invite_code.setPlaceholderText("输入 6 位数字")
                self.invite_code.setAccessibleName("邀请口令")
                self.invite_code.setToolTip("可粘贴房主分享的完整邀请消息")
                self.invite_code.textChanged.connect(lambda: style_invite_field(self.invite_code))
                layout.addWidget(self.methods_row)
                panel = add_lan_panel(layout)
                panel.addLayout(self.form)
                panel.addWidget(self.details)
                layout.addWidget(self.error)
                buttons.removeButton(self.confirm_button)
                self.confirm_button.clicked.connect(self._connect)
                layout.addWidget(self.confirm_button)
            else:
                layout.addLayout(self.form)
                layout.addWidget(self.details)
                layout.addWidget(self.error)
                layout.addWidget(buttons)
            layout.addLayout(account_row)
            layout.addStretch()
        else:
            if username is not None:
                layout.addLayout(account_row)
            layout.addLayout(mode_buttons)
            layout.addLayout(return_row)
            layout.addWidget(self.details)
            layout.addLayout(self.form)
            layout.addWidget(self.error)
            layout.addWidget(buttons)
        self.create_choice.clicked.connect(self._update_mode)
        self.join_choice.clicked.connect(self._update_mode)
        self.join_method.currentIndexChanged.connect(self._update_mode)
        self._update_mode()

    def reject(self) -> None:
        if self.edition and self.create_choice.isChecked() and self.confirm_button.isEnabled():
            self.join_choice.click()
            return
        super().reject()

    @staticmethod
    def _port_input() -> QSpinBox:
        port = QSpinBox()
        port.setRange(1024, 65532)
        port.setValue(DEFAULT_LAN_PORT)
        return port

    @staticmethod
    def _seat_input() -> QComboBox:
        selector = QComboBox()
        for seat in ("A", "B"):
            selector.addItem(f"{seat} 车", seat)
        return selector

    def selected_return(self) -> _ReturnSeat | None:
        index = self.return_room.currentIndex()
        return self._return_room_choices[index] if 0 <= index < len(self._return_room_choices) else None

    def _select_return_renderer(self) -> None:
        target = self.selected_return()
        if target is not None:
            self.return_button.setText("返回我的房间" if target.room is not None else "返回上次房间")
            if not self.edition:
                self.renderer_input.setCurrentIndex(self.renderer_input.findData(target.renderer))
                choice = self.create_choice if target.room is not None else self.join_choice
                choice.setChecked(True)
        self._update_mode()

    def set_return_rooms(self, choices: tuple[_ReturnSeat, ...]) -> None:
        if choices == self._return_room_choices:
            return
        selected = self.selected_return()
        self._return_room_choices = choices
        with QSignalBlocker(self.return_room):
            self.return_room.clear()
            for target in choices:
                config = target.config
                role = "房主" if target.room is not None else "来宾"
                self.return_room.addItem(f"{role} · {config.host}:{config.base_port} · {config.seat} 车")
            if selected in choices:
                self.return_room.setCurrentIndex(choices.index(selected))
        if selected != self.selected_return():
            self._select_return_renderer()
        show = bool(choices) and not (self.edition and self.create_choice.isChecked())
        self.return_room.setVisible(show)
        self.return_button.setVisible(show)
        self.layout().activate()
        self.adjustSize()

    def _update_mode(self) -> None:
        hosting = self.create_choice.isChecked()
        target = self.selected_return()
        self.close_room_button.setVisible(
            target is not None and target.room is not None and not (self.edition and hosting)
        )
        manual = not hosting and self.join_method.currentData() == "manual"
        by_code = not hosting and self.join_method.currentData() == "code"
        by_file = not hosting and self.join_method.currentData() == "file"
        for field in self._create_rows:
            self.form.setRowVisible(field, hosting)
        for field in self._manual_rows:
            self.form.setRowVisible(field, manual)
        if self.edition == "ue5":
            self.methods_row.setVisible(not hosting)
            self.details.setObjectName("details" if hosting else "modeDescription")
            style_lan_label(self.details)
            if not hosting:
                self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows if manual
                                           else QFormLayout.RowWrapPolicy.WrapAllRows)
        else:
            self.form.setRowVisible(self._join_row, not hosting)
        self.form.setRowVisible(self.invite_code, by_code)
        self.form.setRowVisible(self.invite_picker, by_file)
        self.form.setRowVisible(self.invite_summary, by_file and self.invitation is not None)
        self.confirm_button.setText("创建房间" if hosting else "加入房间")
        if hosting:
            self._refresh_host_addresses()
            self.details.setText("核对网卡、路线和难度。建房后可分享六位口令，也可导出邀请文件。")
        elif by_code:
            self.details.setText("与房主使用同一账号服务器和局域网，输入口令即可加入。")
            self.invite_code.setFocus()
        elif manual:
            self.details.setText("按房主提供的信息填写，并选择房主发来的公开 CA。")
        elif self.invitation is None and target is not None and target.room is None:
            self.details.setText("原房间仍在运行时，点「返回上次房间」即可继续。要加入新房间，请导入新邀请。")
        else:
            self.details.setText("导入房主发来的邀请文件，确认房间与座位后加入。")
        if self.edition:
            self.heading.setText("创建房间" if hosting else "局域网联机")
            self.back_button.setText("←  返回局域网联机" if hosting else "←  返回主菜单")
            self.create_choice.setVisible(not hosting)
            self.join_title.setVisible(not hosting)
            for field in (self.return_room, self.return_button):
                field.setVisible(not hosting and target is not None)
            self._show_network_fields()
            if hosting:
                self._update_trip()
                if self.edition == "ue5":
                    self.confirm_button.setFocus()
        self.show_status()

    def _show_network_fields(self) -> None:
        # Expanding the form must not silently replace an edited address with a suggested NIC.
        expanded = self.create_choice.isChecked() and self.network_button.isChecked()
        for field in (self.host_address, self.host_port):
            self.form.setRowVisible(field, expanded)
        if self.edition == "ue5" and self.create_choice.isChecked():
            self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows if expanded
                                       else QFormLayout.RowWrapPolicy.WrapAllRows)
        self._network_label()
        self.updateGeometry()

    def _network_label(self) -> None:
        current = self.host_address.currentText().strip()
        self.network_button.setText("收起网络设置" if self.network_button.isChecked() else
                                    "网络设置　·　" + (current or "请选择网卡"))

    def _update_trip(self) -> None:
        route = DELIVERY_ROUTES[self.route_input.currentIndex()]
        summit = "山顶工程站" if self.edition == "ue5" else "山顶工点"
        journey = (f"{route.start_label}  →  {summit}　·　到站卸货" if self.host_seat.currentData() == "A" else
                   f"{summit}  →  {route.start_label}　·　到站装货")
        self.details.setText(f"{journey}\n{route.length_m:.0f} 米　·　{cargo_name(route.key)}　·　队友驾驶另一辆车")

    def _mark_host_address_selected(self) -> None:
        self._suggested_host_address = None

    def _refresh_host_addresses(self, *, creating: bool = False) -> str:
        field = self.host_address
        selected = field.currentText().strip()
        if selected == field.itemText(field.currentIndex()):
            selected = field.currentData() or selected
        manual = bool(selected) and selected != self._suggested_host_address
        candidates = [entry for entry in local_ipv4_addresses() if not entry.address.is_link_local]
        available = {str(entry.address) for entry in candidates}
        preferred = {str(entry.address) for entry in candidates if entry.physical}
        try:
            loopback = IPv4Address(selected).is_loopback
        except ValueError:
            loopback = False
        keep = manual and (selected in available or loopback)
        suggested = next(iter(preferred)) if not keep and len(preferred) == 1 else None
        chosen = selected if keep else suggested or ""

        field.clear()
        for entry in candidates:
            field.addItem(f"{entry.name} · {entry.address}", str(entry.address))
        field.setCurrentIndex(field.findData(chosen))
        if field.currentIndex() < 0:
            field.setEditText(chosen)
        self._suggested_host_address = suggested

        if creating:
            if manual and not keep:
                raise ValueError("所选本机 IPv4 当前不可用，网卡列表已刷新。请重新确认后创建房间。")
            if not chosen:
                if not candidates:
                    raise ValueError("未发现可用的局域网 IPv4。请连接 Wi-Fi 或有线网后重试。")
                raise ValueError("请选择队友能访问的本机网卡和 IPv4 地址。")
        return chosen

    def show_status(self, message: str = "") -> None:
        self.error.setText(message)
        self.error.setVisible(bool(message))
        self.layout().activate()
        self.adjustSize()

    def set_busy(self, busy: bool, message: str = "") -> None:
        for field in (*self._busy_fields, self.confirm_button):
            field.setEnabled(not busy)
        self.show_status(message)

    def _import_invitation(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入邀请文件", filter="Rover 房间邀请 (*.rover-room)")
        if not path:
            return
        try:
            invitation = DeliveryRoomInvite.load(Path(path))
        except (OSError, ValueError) as exc:
            self.invitation = None
            self._update_mode()
            message = str(exc) if isinstance(exc, ValueError) else "无法打开邀请文件。请确认文件存在并重新选择。"
            self.show_status(message)
            return
        self.invitation = invitation
        self.invite_summary.setText(f"房间 {invitation.host}:{invitation.base_port}   ·   {invitation.seat} 车")
        self._update_mode()

    def _browse_ca(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择房主的公开 CA", filter="证书文件 (*.pem *.crt);;所有文件 (*)")
        if path:
            self.ca.setText(path)

    def _connect(self) -> None:
        self.host_options = None
        self.config = None
        try:
            if self.create_choice.isChecked():
                config = DeliveryLanConfig(
                    self._refresh_host_addresses(creating=True), self.host_port.value(),
                    self.host_seat.currentData(), None, token_urlsafe(18),
                )
                root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
                configured = environ.get("ROVER_TIANMEN_CERTIFICATE_STORE")
                store = Path(configured) if configured else Path(root) / "Rover" / "Tianmen" / "certificates"
                if not store.is_absolute():
                    raise ValueError("ROVER_TIANMEN_CERTIFICATE_STORE 请填写证书存储绝对路径。")
                self.host_options = DeliveryLanHost(
                    self.route_input.currentData(), self.difficulty_input.currentData(), store, token_urlsafe(18),
                )
            elif self.join_method.currentData() == "code":
                code = self.invite_code.text().strip()
                if not code:
                    raise ValueError("请输入房主分享的六位邀请口令。")
                self.code_requested.emit(code)
                return
            elif self.join_method.currentData() == "file":
                if self.invitation is None:
                    raise ValueError("请先导入房主发来的邀请文件。")
                config = self.invitation.connection_config()
            else:
                ca_file = Path(self.ca.text().strip())
                if not ca_file.is_file():
                    raise ValueError("请选择房主发来的公开 CA 证书。")
                config = DeliveryLanConfig(
                    self.room_address.text().strip(), self.port.value(), self.seat.currentData(),
                    ca_file, self.credential.text(),
                )
            self.config = config
        except (OSError, ValueError) as exc:
            if self.edition and self.create_choice.isChecked() and not self.network_button.isChecked():
                self.network_button.click()
            self.show_status(str(exc))
            return
        self.requested.emit()


class _InviteCodePanel(QWidget):
    """Offer one short invitation without blocking manual or file sharing."""

    def __init__(self, room: DeliveryLanRoom, parent: QWidget) -> None:
        super().__init__(parent)
        immersive = parent.property("ueLan")
        self.room = room
        self.code = QLabel(objectName="roomCode")
        self.code.setTextFormat(Qt.TextFormat.PlainText)
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if not immersive:
            self.code.setStyleSheet("color: #f4cc87; font-size: 27px; font-weight: bold; letter-spacing: 3px")
        self.copy = QPushButton("复制口令", objectName="copyCode")
        self.refresh = QPushButton("重新生成", objectName="refreshCode")
        for button in (self.copy, self.refresh):
            button.setAutoDefault(False)
        self.copy.clicked.connect(self._copy)
        self.refresh.clicked.connect(self._issue)
        self.notice = QLabel(wordWrap=True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        if immersive:
            self.setObjectName("lanWell")
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            self.notice.setObjectName("modeDescription")
        else:
            self.notice.setStyleSheet("color: #bbcdc4")
        row = QHBoxLayout()
        row.addWidget(self.code, 1)
        row.addWidget(self.copy)
        row.addWidget(self.refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.addWidget(QLabel("六位邀请口令", objectName="subheading" if immersive else ""))
        layout.addLayout(row)
        layout.addWidget(self.notice)
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self._expired)
        self._issue()

    def _issue(self) -> None:
        self.expiry.stop()
        self.copy.setEnabled(False)
        self.refresh.setEnabled(False)
        self.code.setText("—")
        self.notice.setText("正在生成邀请口令…")
        self.deadline = monotonic() + 600
        _account_request(self, self.room.issue_invite_code, self._ready)

    def _ready(self, result: Future) -> None:
        self.refresh.setEnabled(True)
        try:
            code = result.result()
            if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit():
                raise TianmenAccountError("未收到有效的六位口令。")
        except TianmenAccountError as exc:
            self.notice.setText(f"{exc} 可重试或使用邀请文件、手动加入。")
            self.refresh.setText("重试")
            return
        self.code.setText(code)
        self.copy.setEnabled(True)
        self.refresh.setText("重新生成")
        self.notice.setText("仅限首次入房，10 分钟有效。换码后旧码立即失效。")
        self.expiry.start(max(0, int((self.deadline - monotonic()) * 1000)))

    def _expired(self) -> None:
        self.copy.setEnabled(False)
        self.code.setText("—")
        self.notice.setText("口令已过期，请重新生成。")

    def _copy(self) -> None:
        if monotonic() >= self.deadline:
            self._expired()
            return
        QApplication.clipboard().setText(f"天门山运输 · 邀请口令 {self.code.text()}")
        self.notice.setText("已复制，请只发给队友。在「加入队友 → 六位邀请口令」中粘贴，10 分钟内有效。")


class _RoomControls:
    """One set of room state and leave/reconnect rules for the two display backends."""

    def _init_room(self, connection):
        self.connection = connection
        self.waiting = "正在等待队友加入"
        self.connection_error = ""
        self.host_lan_down = False
        self.host_retry = False
        self.room_prompt = ""
        self.pause_code = None
        self.pause_reason = ""
        self.own_control_blocked = False
        self.seat_confirmed = False
        self.delivery_started = False
        self.peer_status = ""
        self.allow_close = False
        self.leaving = False
        self.taking_back_seat = False
        self.notice = ""
        self.notice_until = 0.0

    def _init_reconnect(self):
        self._base_room_title = f"Rover · 天门山运输 · 局域网联机 · {self.connection.config.seat} 车驾驶"
        self.room_title = self._base_room_title
        self.setWindowTitle(self.room_title)
        self.reconnect_panel = QWidget(self)
        self.reconnect_panel.setStyleSheet(_STYLE + _FIELD_STYLE)
        retry_layout = QHBoxLayout(self.reconnect_panel)
        self._pressed_recovery = None
        self.reconnect_button = QPushButton("重连本局", objectName="primary")
        self.reconnect_button.pressed.connect(self._begin_retry)
        self.reconnect_button.clicked.connect(self._submit_retry)
        retry_layout.addWidget(self.reconnect_button)
        self.reconnect_panel.hide()

    def _begin_retry(self) -> None:
        # An ordinary retry must never become consent to reset while the button is held.
        self._pressed_recovery = ROOM_KEYS.get(self.room_prompt)

    def _submit_retry(self) -> None:
        intent, self._pressed_recovery = self._pressed_recovery, None
        if intent and intent == ROOM_KEYS.get(self.room_prompt):
            self.reconnect_requested.emit(intent)

    def show_reconnect(self, *, waiting: bool, available: bool) -> None:
        label = "复位并重连" if self.room_prompt == "reset_required" else "重连本局"
        self.reconnect_button.setText("正在重连…" if waiting else label)
        self.reconnect_button.setEnabled(available and not waiting)
        if not available or waiting or self._pressed_recovery != ROOM_KEYS.get(self.room_prompt):
            self._pressed_recovery = None
        self.reconnect_panel.setVisible(bool(self.connection_error) and self.simulation.delivery_result is None)

    def show_notice(self, message: str) -> None:
        self.notice = message
        self.notice_until = monotonic() + 4.0
        self.update()

    def _room_message(self):
        sim = self.simulation
        if self.leaving:
            return "正在退出房间", "等待房主确认"
        if self.connection_error and sim.delivery_result is None:
            if self.host_lan_down:
                return "房主网络中断，运输已暂停", self.connection_error
            if self.room_prompt == "host_retry":
                return "运输已暂停", self.connection_error
            if self.room_prompt == "reset_required":
                return "本车已保护停车", "请确认车辆停稳后再复位。重连后按 P 解除驻车。"
            if self.room_prompt == "retrying":
                return "正在恢复本局连接", self.connection_error
            if self.room_prompt == "offline":
                return "房间已关闭或本局已结束", "可退出房间返回大厅。"
            if self.room_prompt == "login_required":
                return "等待验证身份", "请使用原驾驶员账号登录。"
            detail = self.connection_error.removeprefix("房间连接已中断。")
            return "房间连接已中断", detail or "网络恢复后可重连本局。"
        if self.pause_reason and sim.delivery_result is None:
            return "运输已暂停", self.pause_reason
        if self.taking_back_seat:
            return "正在交还驾驶权", "车辆停稳并驻车后接手"
        if self.waiting:
            hint = "两个座位就绪后才能驾驶 · 关窗取消等待"
            return self.waiting, hint
        if monotonic() < self.notice_until and sim.delivery_result is None:
            return self.notice, ""
        return None

    def closeEvent(self, event):
        if (self.allow_close or self.connection_error or self.simulation.elapsed_s == 0.0
                or self.simulation.delivery_result is not None):
            super().closeEvent(event)
            return
        event.ignore()
        if not self.leaving:
            self.leave_requested.emit()


class _RemoteWindow(_RoomControls, MountainWindow):
    _online_drive = True
    leave_requested = Signal()
    reconnect_requested = Signal(str)

    def __init__(self, connection, sim, scene, backend):
        self._init_room(connection)
        self.peer_state = ""
        self._menu_brake = MenuBrake()
        super().__init__(sim, local_truck=connection.config.seat, tianmen=scene, render_backend=backend)
        self._init_reconnect()
        self.reset_requested.connect(lambda: self.show_notice("返回大厅后可创建下一轮。"))

    def _can_open_pause_menu(self) -> bool:
        return not (self.connection_error or self.leaving or self.taking_back_seat or self.host_lan_down
                    or self.pause_reason or self.own_control_blocked or self.waiting
                    or self.simulation.delivery_result is not None)

    def _open_pause_menu(self, pair=None) -> None:
        if self.pause_menu_open or not self._can_open_pause_menu():
            return
        self._menu_brake.reset()
        self.connection.cancel_input()
        super()._open_pause_menu()

    def submit_controls(self, seat, *, fresh: bool) -> None:
        if not self._can_open_pause_menu():
            self.dismiss_pause_menu()
            self.connection.submit_input(_ROOM_IDLE)
        elif self.pause_menu_open:
            self.connection.submit_input(_ROOM_IDLE)
            if fresh and self.seat_confirmed and self._menu_brake.update(self.simulation.vehicle(seat)):
                self.connection.request_action("park")
        else:
            self.connection.submit_input(self._driver_input(seat, self.simulation.vehicle(seat).truck))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "reconnect_panel"):
            self._position_reconnect_panel()

    def _position_reconnect_panel(self) -> None:
        panel = self.reconnect_panel
        panel.adjustSize()
        panel.move(max(0, (self.width() - panel.width()) // 2), max(0, self.height() - panel.height() - 90))

    def show_reconnect(self, *, waiting: bool, available: bool) -> None:
        super().show_reconnect(waiting=waiting, available=available)
        self._position_reconnect_panel()
        self.reconnect_panel.raise_()

    def _transport_action(self, key):
        self._clear_active_input()
        if self._can_open_pause_menu() and not self.pause_menu_open:
            self.connection.request_action("park" if key == Qt.Key.Key_P else "cargo")

    def _delivery_guidance(self, sim, vehicle, destination, phase):
        return self._room_message() or super()._delivery_guidance(sim, vehicle, destination, phase)

    def _delivery_links(self) -> DeliveryLinks:
        if self.simulation.delivery_result is not None:
            return DeliveryLinks()
        if self.connection_error or self.own_control_blocked or self.pause_code == "drivers_disconnected":
            return DeliveryLinks(control_alert="保护停车" if self.room_prompt == "reset_required" else "控制中断")
        return DeliveryLinks(peer=self.peer_state, paused=bool(self.waiting or self.pause_reason or self.taking_back_seat))


class _UERoomPanel(_RoomControls, QWidget):
    """Keep room actions accessible without rendering a second view of the road."""

    closed = Signal()
    leave_requested = Signal()
    reconnect_requested = Signal(str)
    collision_feedback_active = False

    def __init__(self, connection, sim, game: Path):
        super().__init__()
        self.simulation, self.game = sim, game
        self.driver = None
        self.peer_state = ""
        self.launch_error = ""
        self._init_room(connection)
        self._init_reconnect()
        self.setObjectName("roomPanel")
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + "QWidget#roomPanel { background: #142224; }")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        seat = connection.config.seat
        heading = QLabel(f"UE5 联机 · {seat} 车{'上山卸货' if seat == 'A' else '下山装货'}")
        heading.setFont(desktop_font(19, bold=True))
        layout.addWidget(heading)
        self.room_info = QLabel(objectName="modeDescription", wordWrap=True)
        self.status = QLabel(objectName="details", wordWrap=True)
        for label in (self.room_info, self.status):
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        layout.addWidget(self.reconnect_panel)
        actions = QHBoxLayout()
        self.leave_button = QPushButton("退出房间")
        self.leave_button.clicked.connect(self.close)
        actions.addWidget(self.leave_button)
        actions.addStretch()
        self.restart_button = QPushButton("重开 UE5", objectName="primary")
        self.restart_button.clicked.connect(self._start_game)
        self.restart_button.hide()
        actions.addWidget(self.restart_button)
        layout.addLayout(actions)
        self._refresh_status()

    def _start_game(self):
        if self.driver is not None or self.leaving or self.simulation.delivery_result:
            return
        self.launch_error = ""
        self.restart_button.hide()
        sim = self.simulation
        try:
            from rover.desktop.tianmen_ue_lan import DeliveryLanUE

            self.driver = DeliveryLanUE(self.connection.config.seat, route=sim.delivery.key,
                                        difficulty=sim.difficulty.value, game=self.game)
            self.driver.start()
        except (OSError, ValueError, RuntimeError) as exc:
            self.stop_game()
            self.launch_error = str(exc) or "UE5 未能启动。"
        self._refresh_status()

    def stop_game(self, *, wait: bool = False):
        driver, self.driver = self.driver, None
        if driver is not None:
            driver.close(wait=wait)

    def _clear_active_input(self):
        if self.driver is not None and self.simulation.delivery_result is None:
            self.driver.pause()

    def prepare_reconnect(self):
        # A failed process cannot arm the new seat. On the first new snapshot
        # start it again, retaining an existing live window whenever possible.
        if self.driver is not None and self.driver.done.is_set():
            self.stop_game()
        self.launch_error = ""

    def show_interrupted_frame(self) -> None:
        """An already-paused seat can open its chosen renderer without arming controls."""
        if self.driver is not None or self.launch_error:
            return
        self._start_game()
        if self.driver is not None:
            self.driver.set_peer_state(self.peer_state)
            self.driver.update(self.simulation, self.connection, status="retrying", fresh=True)

    def _refresh_status(self):
        sim = self.simulation
        peer = "" if self.connection_error or self.leaving else self.peer_status
        self.room_info.setText("　·　".join(filter(None, (
            sim.delivery.label, _DIFFICULTIES[sim.difficulty.value] + "难度", peer,
        ))))
        message = self._room_message()
        if sim.delivery_result is not None:
            detail = "本局运输已结束，请查看结算。"
        elif self.leaving or self.connection_error:
            detail = "\n".join(message)
        elif self.launch_error:
            detail = self.launch_error
        elif self.driver is None:
            detail = "发送邀请后，请点击「进入驾驶」。"
        elif not self.driver.ready:
            detail = "正在打开 UE5 驾驶室。"
        elif message:
            detail = "\n".join(filter(None, message))
        else:
            detail = "切回 UE5 驾驶。按 P 切换驻车，按 E 装卸。\n断线按 R 重连，提示复位时确认安全再按 Enter。"
        if self.status.text() != detail:
            self.status.setText(detail)
            margins = self.layout().contentsMargins()
            width = self.minimumWidth() - margins.left() - margins.right()
            self.status.setMinimumHeight(self.status.heightForWidth(width))
        self.restart_button.setVisible(bool(self.launch_error) and not (
            self.leaving or self.connection_error or sim.delivery_result
        ))
        self.leave_button.setEnabled(not self.leaving)

    def drive(self, *, fresh: bool, inviting: bool):
        """Forward only the server's snapshot. The adapter owns UE controls on live frames."""
        sim = self.simulation
        if inviting:
            self._refresh_status()
            return
        if self.driver is None and not self.launch_error and sim.delivery_result is None and fresh:
            self._start_game()
        driver = self.driver
        if driver is not None and driver.done.is_set() and sim.delivery_result is None:
            if driver.ready and not driver.error:
                self.close()
                return
            self.launch_error = driver.error or "驾驶室未完成连接，请重开 UE5。"
            self.stop_game()
            driver = None
        if driver is None and sim.delivery_result is None:
            self.connection.submit_input(_ROOM_IDLE)
        elif driver is not None and not driver.done.is_set():
            if driver.ready and sim.delivery_result is None:
                self.connection.activate_input()
            status = ""
            if self.pause_code == "drivers_disconnected":
                status = "both_offline"
            elif self.connection_error:
                status = "retrying"
            elif self.waiting:
                status = "waiting"
            elif self.pause_reason or self.own_control_blocked or self.taking_back_seat or not self.seat_confirmed:
                status = "paused"
            driver.set_peer_state(self.peer_state)
            driver.update(sim, self.connection, status="" if sim.delivery_result else status, fresh=fresh)
        self._refresh_status()

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            self.closed.emit()


class DeliveryLanSession(QObject):
    finished = Signal()

    def __init__(self, launcher, backend: RenderBackend):
        super().__init__(launcher)
        self.launcher = launcher
        self.backend = backend
        self._ue_game: Path | None = None
        self.connection = None
        self.dialog = None
        self.login_dialog: _LoginDialog | None = None
        self.account_dialog: _AccountDialog | None = None
        self.history_dialog: _PlayerHistoryDialog | None = None
        self._target = "room"
        self._profile: TianmenAccountProfile | None = None
        self._login: TianmenLogin | None = None
        root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        self._servers = TianmenProfileStore(Path(root) / "Rover" / "Tianmen")
        self._server_history: list[TianmenAccountProfile] = []
        self._launcher_profile: TianmenAccountProfile | None = None
        self._prefer_saved = False
        self._settings = QSettings("Rover", "TianmenDelivery")
        self.window = None
        self.result = None
        self.invite = None
        self._result_peer_status = None
        self._result_archive_status = None
        self._archive_warning = None
        self._peer_status = ""
        self._peer_was_connected = False
        self._waiting_for_invite = False
        self._leave_deadline: float | None = None
        self._retired_rooms: dict[DeliveryLanRoom, DeliveryLanConfig] = {}
        self._host_probe: Future[set[str] | None] | None = None
        self._return_seats: list[_ReturnSeat] = []
        self._active_room: DeliveryLanRoom | None = None
        self._reconnecting = False
        self._next_host_lan_check = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)

    @property
    def account_name(self) -> str:
        login = self._login
        if login is None or (login.local_deadline and login.local_deadline <= monotonic()):
            return ""
        return login.username

    def open(self, target: str = "room") -> None:
        if target not in ("room", "account", "history"):
            raise ValueError("未知联机页面")
        if any(item is not None for item in (
            self.dialog, self.connection, self.login_dialog, self.account_dialog, self.history_dialog
        )):
            return
        self._target = target
        message = ""
        try:
            accounts = self._load_profile()
        except (OSError, ValueError) as exc:
            accounts, message = None, str(exc)
        if accounts != self._profile:
            self._login = None
        elif self._login is not None and self._login.local_deadline and self._login.local_deadline <= monotonic():
            self._login = None
            message = "登录已过期，请重新登录。"
        self._profile = accounts
        if self._login is None:
            self._show_login(message=message)
        else:
            self._open_target()

    def _display_form(self, form: QDialog) -> None:
        show_page = getattr(self.launcher, "show_lan_page", None)
        if self.window is None and _menu_edition(self.launcher) and callable(show_page):
            show_page(form)
            # Reparenting into the launcher clears the dialog's initial keyboard focus.
            if isinstance(form, _RoomDialog):
                form.invite_code.setFocus()
            elif isinstance(form, _LoginDialog):
                if form.profile is None:
                    form.profile_button.setFocus()
                elif form._switching or not form.username.text():
                    form.username.setFocus()
                    form.username.selectAll()
                else:
                    form.password.setFocus()
            elif isinstance(form, _AccountDialog):
                form.switch_account_button.setFocus()
        else:
            form.setWindowModality(Qt.WindowModality.WindowModal)
            install_menu_focus(form)
            form.show()

    def _open_target(self) -> None:
        if self._target == "history":
            self._show_history()
        elif self._target == "account":
            self.account_dialog = _AccountDialog(self.launcher, self._profile, self._login)
            self.account_dialog.rejected.connect(self.close)
            self.account_dialog.switch_account_button.clicked.connect(lambda: self._switch_account())
            self.account_dialog.logout_button.clicked.connect(self._logout)
            self._display_form(self.account_dialog)
        else:
            self._show_room()

    def _logout(self) -> None:
        self._login = None
        self.close()

    def _load_profile(self) -> TianmenAccountProfile | None:
        self._server_history = []
        self._server_history = self._servers.entries()
        if not self._prefer_saved:
            self._launcher_profile = None
            self._launcher_profile = TianmenAccountProfile.from_environment()
            if self._launcher_profile is not None:
                return self._launcher_profile
        if self._server_history:
            return self._server_history[0]
        # Migrate the old file pointer once. Future launches trust the local copy only.
        remembered = self._settings.value(_ACCOUNT_PROFILE_PATH, "", type=str)
        if not remembered:
            return None
        profile = TianmenAccountProfile.load(Path(remembered))
        self._remember_server(profile)
        return profile

    def _remember_server(self, profile: TianmenAccountProfile) -> None:
        self._servers.remember(profile)
        self._server_history = self._servers.entries()
        self._settings.remove(_ACCOUNT_PROFILE_PATH)

    def _select_profile(self) -> None:
        dialog = self.login_dialog
        if dialog is None or self.window is not None:
            return
        chosen, _ = QFileDialog.getOpenFileName(dialog, "导入账号配置", filter="账号配置 (*.json)")
        if not chosen:
            return
        try:
            path = Path(chosen).resolve()
            profile = TianmenAccountProfile.load(path)
        except (OSError, ValueError) as exc:
            dialog.status.setText(str(exc))
            return
        self._use_server(profile, "账号配置已导入并保存在本机。")

    def _use_server(self, profile: TianmenAccountProfile, message: str = "") -> None:
        dialog = self.login_dialog
        if dialog is None or profile is None or self.window is not None:
            return
        try:
            self._remember_server(profile)
        except TianmenAccountError as exc:
            dialog.set_profile(self._profile, str(exc), servers=self._server_history)
            return
        self._login = None
        self._profile = profile
        self._prefer_saved = True
        if dialog._menu and dialog._switching:
            dialog._login_back = "返回主菜单"
            if not dialog._registering:
                dialog.back_button.setText("←  返回主菜单")
        dialog.set_profile(profile, message, servers=self._server_history)

    def _show_login(self, *, username: str = "", message: str = "") -> None:
        self.login_dialog = _LoginDialog(self.window or self.launcher, self._profile, username, message,
                                         servers=self._server_history, launcher_profile=self._launcher_profile,
                                         reconnecting=self.window is not None, target=self._target,
                                         switching=self.window is None and bool(self.account_name))
        self.login_dialog.profile_button.clicked.connect(self._select_profile)
        servers = self.login_dialog.servers
        servers.currentIndexChanged.connect(lambda: self._use_server(servers.currentData()))
        self.login_dialog.accepted.connect(self._accept_login)
        self.login_dialog.rejected.connect(self._cancel_login)
        self._display_form(self.login_dialog)

    def _accept_login(self) -> None:
        if self.login_dialog is None or self.login_dialog.login is None:
            return
        self._login = self.login_dialog.login
        self._dismiss_login()
        if self.window is None:
            self._open_target()
            if self._profile is not None and self._profile == self._launcher_profile:
                try:
                    self._remember_server(self._profile)
                except TianmenAccountError as exc:
                    if self.dialog is not None:
                        self.dialog.show_status(f"已登录。{exc}")
                    else:
                        page = self.account_dialog or self.history_dialog
                        page.layout().insertWidget(1, QLabel(f"已登录。{exc}", wordWrap=True))
        else:
            self._refresh_reconnect_controls()
            self._reconnect_current()

    def _cancel_login(self) -> None:
        if self.window is not None:
            self._dismiss_login()
        elif self.account_name:
            self._dismiss_login()
            self._open_target()
        else:
            self.close()

    def _dismiss_login(self) -> None:
        dialog, self.login_dialog = self.login_dialog, None
        if dialog is not None:
            dialog.accepted.disconnect(self._accept_login)
            dialog.rejected.disconnect(self._cancel_login)
            dialog.password.clear()
            dialog.confirm_password.clear()
            dialog.login = None
            dialog.hide()
            dialog.deleteLater()

    def _show_room(self) -> None:
        if self._login is None:
            return
        self.dialog = _RoomDialog(self.launcher, username=self._login.username)
        self.dialog.requested.connect(self._connect_room)
        self.dialog.code_requested.connect(self._join_by_code)
        self.dialog.return_requested.connect(self._return_to_room)
        self.dialog.close_room_button.clicked.connect(self._confirm_close_room)
        self.dialog.rejected.connect(self.close)
        self.dialog.history_button.clicked.connect(self._show_history)
        self.dialog.switch_account_button.clicked.connect(lambda: self._switch_account())
        self._refresh_return_rooms()
        self._display_form(self.dialog)
        self.timer.start(_ROOM_LIST_POLL_MS)

    def _show_history(self) -> None:
        if self.history_dialog is not None or self._profile is None or self._login is None:
            return
        history = _PlayerHistoryDialog(self.dialog or self.launcher, self._profile, self._login)
        self.history_dialog = history
        history.login_expired.connect(self._switch_account)
        history.finished.connect(self._history_closed)
        if self._target == "history" and hasattr(self.launcher, "history_button"):
            history.local_button.clicked.connect(self._open_local_history)
        history.open()

    def _open_local_history(self) -> None:
        self.close()
        self.launcher.history_button.click()

    def _history_closed(self) -> None:
        if self._target == "history":
            self.close()
        else:
            self._dismiss_history()

    def _dismiss_history(self) -> None:
        history, self.history_dialog = self.history_dialog, None
        if history is not None:
            history.login_expired.disconnect(self._switch_account)
            history.finished.disconnect(self._history_closed)
            history.hide()
            history.deleteLater()

    def _switch_account(self, message: str = "") -> None:
        username = self._login.username if self._login is not None else ""
        if message or not _menu_edition(self.launcher):
            self._login = None
        self.timer.stop()
        self._dismiss_form()
        self._show_login(username=username, message=message)

    def _remember_return(self, config: DeliveryLanConfig, room: DeliveryLanRoom | None, *, finished: bool) -> None:
        # Hosted rooms have their own lifetime. Retain only the last joined invitation per account.
        if room is None:
            if config.accounts is None or not isinstance(config.username, str) or not config.username:
                return
            owner = config.accounts, config.username
            self._return_seats = [
                seat for seat in self._return_seats
                if seat.room is not None or (seat.config.accounts, seat.config.username) != owner
            ]
        saved = replace(config, password=None, login=None, reset_fault=False)
        if room is not None:
            self._retired_rooms[room] = saved
            self._return_seats = [seat for seat in self._return_seats if seat.room is not room]
        if not finished:
            self._return_seats.insert(0, _ReturnSeat(saved, room, "ue5" if self._ue_game is not None else "pyside6"))

    def _refresh_return_rooms(self) -> None:
        self._retired_rooms = {room: config for room, config in self._retired_rooms.items() if not room.done.is_set()}
        self._return_seats = [seat for seat in self._return_seats
                              if seat.room is None or (seat.room in self._retired_rooms and seat.room.can_resume)]
        if self.dialog is not None:
            username = self._login.username if self._login is not None else None
            self.dialog.set_return_rooms(tuple(
                seat for seat in self._return_seats
                if seat.config.username in (None, username) and seat.config.accounts in (None, self._profile)
            ))
            closing = self.dialog.closing_room
            if closing is not None and closing.done.is_set():
                self.dialog.closing_room = None
                self.dialog.set_busy(False, closing.archive_warning or "房间已关闭。可在「我的联机记录」查看结果。")

    def _confirm_close_room(self) -> None:
        """A host can explicitly end a retained room even if the other device is offline."""
        dialog = self.dialog
        if dialog is None or self.connection is not None or dialog.closing_room is not None:
            return
        target = dialog.selected_return()
        if target is None or target.room is None:
            return
        room = target.room
        box = QMessageBox(
            QMessageBox.Icon.Warning, "关闭自建房间？",
            "关闭后双方都无法返回，仍在驾驶的队友也将断开。未完成的运输将记为提前中止。"
            "\n\n若只想等队友重新联网，请保留房间。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, dialog,
        )
        box.button(QMessageBox.StandardButton.Yes).setText("确认关闭")
        box.button(QMessageBox.StandardButton.Cancel).setText("保留房间")
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def confirmed(result: int) -> None:
            if result != QMessageBox.StandardButton.Yes or self.dialog is not dialog or self.connection is not None:
                return
            # A final snapshot, account change or another room selection can race the prompt.
            if (target != dialog.selected_return() or self._retired_rooms.get(room) != target.config
                    or not room.can_resume or target.config.accounts != self._profile
                    or not self.account_name or target.config.username != self.account_name):
                self._refresh_return_rooms()
                dialog.show_status("房间或账号已变化，请重新确认。")
                return
            dialog.closing_room = room
            room.close()
            dialog.set_busy(True)
            self._refresh_return_rooms()
            if dialog.closing_room is not None:
                dialog.show_status("正在关闭房间并同步联机记录…")

        box.finished.connect(confirmed)
        box.open()

    def _return_to_room(self) -> None:
        dialog = self.dialog
        if dialog is None or self.connection is not None:
            return
        selected = dialog.selected_return()
        room = selected.room if selected is not None else None
        if selected is None or (room is not None and (room not in self._retired_rooms or not room.can_resume)):
            self._refresh_return_rooms()
            dialog.show_status("该房间的运输已结束或房间已关闭。")
            return
        if room is not None and room.lan_available is False:
            dialog.show_status("请先恢复创建房间时的本机网络地址。")
            return
        config = selected.config
        ca_file = room.ca_file if room is not None else config.ca_file
        self._start_connection(replace(config, ca_file=ca_file), room=room)

    def _connect_room(self) -> None:
        dialog = self.dialog
        if dialog is not None and dialog.config is not None:
            self._start_connection(dialog.config, dialog.host_options)

    def _join_by_code(self, code: str) -> None:
        dialog = self.dialog
        if dialog is None or self.connection is not None or not dialog.confirm_button.isEnabled():
            return
        if self._profile is None or self._login is None:
            self._switch_account("请先登录局域网账号。")
            return
        dialog.set_busy(True, "正在验证邀请口令…")
        _account_request(dialog, partial(resolve_invite_code, self._profile, self._login, code),
                         partial(self._resolved_code, dialog))

    def _resolved_code(self, dialog: _RoomDialog, result: Future) -> None:
        if self.dialog is not dialog or self.connection is not None:
            return
        try:
            config = result.result().connection_config()
        except TianmenLoginExpired as exc:
            self._switch_account(str(exc))
        except (TianmenAccountError, ValueError) as exc:
            dialog.set_busy(False, str(exc))
            dialog.invite_code.setFocus()
            dialog.invite_code.selectAll()
        else:
            dialog.set_busy(False)
            self._start_connection(config)

    def _start_connection(self, config: DeliveryLanConfig, host: DeliveryLanHost | None = None,
                          *, room: DeliveryLanRoom | None = None) -> None:
        dialog = self.dialog
        if dialog is None or self.connection is not None:
            return
        try:
            if self._profile is None or self._login is None:
                raise ValueError("请先登录局域网账号。")
            if config.accounts is not None and config.accounts != self._profile:
                raise ValueError("请使用创建房间时的账号服务配置重连。")
            if config.username is not None and config.username != self._login.username:
                raise ValueError("请用原驾驶员账号返回房间。")
            self._ue_game = None
            if (dialog.edition or dialog.renderer_input.currentData()) == "ue5":
                from rover.desktop.tianmen_ue_process import resolve_ue_game

                self._ue_game = resolve_ue_game(shared=True)
            config = replace(config, accounts=self._profile, username=self._login.username,
                             login=self._login, reset_fault=False)
            if room is not None:
                self.connection = DeliveryLanConnection(config, returning_room=room)
            else:
                self.connection = DeliveryLanConnection(config, host) if host is not None else DeliveryLanConnection(config)
        except (ValueError, RuntimeError, OSError) as exc:
            dialog.show_status(str(exc))
            return
        finally:
            dialog.config = None
        message = "正在创建房间并准备证书…" if host is not None else "正在连接房间并验证身份…"
        self._active_room = room or self.connection.room
        self._next_host_lan_check = 0.0
        dialog.set_busy(True, message)
        self.connection.start()
        self.timer.start(_DRIVE_POLL_MS)

    def _dismiss_form(self) -> None:
        self._dismiss_history()
        account, self.account_dialog = self.account_dialog, None
        if account is not None:
            account.rejected.disconnect(self.close)
            account.hide()
            account.deleteLater()
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.rejected.disconnect(self.close)
            dialog.config = None
            dialog.hide()
            dialog.deleteLater()

    def _current_host_room(self) -> DeliveryLanRoom | None:
        if self._active_room is not None:
            return self._active_room
        return self.connection.room if self.connection is not None else None

    def _poll_host_lan(self, now: float) -> None:
        if self._host_probe is not None:
            if not self._host_probe.done():
                return
            hint, self._host_probe = self._host_probe.result(), None
            if hint is not None:
                self._check_host_lan(hint)
        if now < self._next_host_lan_check:
            return
        self._next_host_lan_check = now + _HOST_LAN_POLL_S
        if self._retired_rooms or self._current_host_room() is not None:
            self._host_probe = Future()
            QThreadPool.globalInstance().start(partial(_probe_host_addresses, self._host_probe))

    def _check_host_lan(self, hint: set[str] | None = None) -> None:
        active_room = self._current_host_room()
        rooms = dict(self._retired_rooms)
        if active_room is not None and self.connection is not None:
            rooms[active_room] = self.connection.config
        confirmed = None
        for room, config in rooms.items():
            if room.done.is_set() or not isinstance(config.host, str):
                continue
            window = self.window if room is active_room else None
            loopback = IPv4Address(config.host).is_loopback
            if hint is not None:
                expected = loopback or config.host in hint
                if room.lan_available is expected and (window is None or window.host_lan_down != expected):
                    continue
            # A slow probe can outlive a room switch or a Wi-Fi reconnection.
            # Only re-enumerate on the UI thread to confirm an actual change.
            if confirmed is None:
                confirmed = _host_addresses()
                if confirmed is None:
                    return
            available = loopback or config.host in confirmed
            if room.lan_available is not available:
                room.set_lan_available(available)
            if window is None or available == (not window.host_lan_down):
                continue
            window.host_lan_down = not available
            if window.simulation.delivery_result is not None:
                continue
            if not available:
                window.host_retry = True
                self._connection_failed(f"请恢复建房时的本机网络地址 {config.host}，再手动重连本局。")
            elif window.connection_error:
                self._connection_failed("本机网络已恢复。请手动重连本局。")

    @staticmethod
    def _seat_requires_reset(connection: DeliveryLanConnection, room: DeliveryLanRoom | None) -> bool:
        # A disconnected host can no longer receive snapshots, but its local
        # room still reports the seat latch. Recheck it when accepting input.
        return connection.reset_required is True or (room is not None and room.host_reset_required is True)

    def _refresh_reconnect_controls(self) -> None:
        connection, window = self.connection, self.window
        if connection is None or window is None:
            return
        room = self._current_host_room()
        available = (connection.done.is_set() and not window.host_lan_down
                     and (room is None or room.can_resume))
        prompt = ""
        if window.connection_error and window.simulation.delivery_result is None:
            if window.host_lan_down:
                prompt = "host_offline"
            elif self._reconnecting or not connection.done.is_set():
                prompt = "retrying"
            elif not available:
                prompt = "offline"
            elif self.login_dialog is not None:
                prompt = "login_required"
            elif self._seat_requires_reset(connection, room):
                prompt = "reset_required"
            elif window.host_retry or connection.host_network_unavailable is True:
                prompt = "host_retry"
            else:
                prompt = "reconnecting"
        if window.room_prompt != prompt:
            window.room_prompt = prompt
            window.update()
        window.show_reconnect(waiting=self._reconnecting, available=prompt in ROOM_KEYS)
        if isinstance(window, _UERoomPanel):
            if prompt and window.driver is not None:
                window.driver.set_room_prompt(prompt)
            window._refresh_status()

    def _poll_cab_recovery(self, window: _UERoomPanel) -> None:
        driver = window.driver
        if driver is None or window.simulation.delivery_result is not None:
            return
        if driver.done.is_set():
            if driver.ready and not driver.error:
                window.close()
            else:
                window.stop_game()
                self._sync_cab_panel(window)
            return
        intent = driver.take_room_action()
        if intent and intent == ROOM_KEYS.get(window.room_prompt) and window.reconnect_button.isEnabled():
            self._reconnect_current(intent)

    def _reconnect_current(self, intent: str = "reconnect") -> None:
        connection, window = self.connection, self.window
        if (connection is None or window is None or not window.connection_error or self._reconnecting
                or window.simulation.delivery_result is not None or self.login_dialog is not None):
            return
        room = self._current_host_room()
        if not connection.done.is_set():
            self._connection_failed("正在清理上一条连接，请稍后重连本局。")
            return
        if window.host_lan_down or (room is not None and room.lan_available is False):
            self._connection_failed("请先恢复创建房间时的本机网络地址。")
            return
        if room is not None and not room.can_resume:
            self._connection_failed("该房间的运输已结束或房间已关闭。")
            return
        reset = intent == "recover"
        if (intent not in ROOM_KEYS.values() or intent != ROOM_KEYS.get(window.room_prompt)
                or reset != self._seat_requires_reset(connection, room)):
            self._refresh_reconnect_controls()
            return
        original = connection.config
        if self._login is None:
            self._show_login(username=original.username or "", message="请用原驾驶员账号登录后重连本局。")
            return
        if original.accounts != self._profile or original.username != self._login.username:
            self._login = None
            self._show_login(username=original.username or "", message="请用原驾驶员账号和原账号配置重连本局。")
            return
        config = replace(original, ca_file=room.ca_file if room is not None else original.ca_file,
                         reset_fault=reset, password=None, login=self._login)
        try:
            reconnect = (DeliveryLanConnection(config, returning_room=room)
                         if room is not None else DeliveryLanConnection(config))
        except ValueError as exc:
            self._connection_failed(str(exc))
            return
        self._active_room = room
        self.connection = window.connection = reconnect
        self._reconnecting = True
        window.host_retry = False
        window.pause_code = None
        if isinstance(window, _UERoomPanel):
            window.prepare_reconnect()
        window.seat_confirmed = False
        window._clear_active_input()
        window.connection_error = "正在验证原房间和驾驶身份。"
        self._refresh_reconnect_controls()
        window.update()
        reconnect.start()
        self.timer.start(_DRIVE_POLL_MS)

    def _connection_failed(self, message: str) -> None:
        if self.window is None:
            self.timer.stop()
            connection, self.connection = self.connection, None
            connection.close()
            self._active_room = None
            if connection.login_expired is True:
                self._switch_account(message)
            elif self.dialog is not None:
                self.dialog.set_busy(False, message)
                self.timer.start(_ROOM_LIST_POLL_MS)
            return
        connection = self.connection
        self._reconnecting = False
        if connection.login_expired is True:
            self._login = None
        if not connection.done.is_set():
            room = self._current_host_room()
            connection.submit_input(_ROOM_IDLE)
            connection.close(keep_room=room is not None)
        window = self.window
        window._clear_active_input()
        if isinstance(window, _RemoteWindow):
            window.dismiss_pause_menu()
        window.connection_error = message
        window.setWindowTitle(f"{window.room_title} · 房间连接已中断")
        self._refresh_reconnect_controls()
        if isinstance(window, _UERoomPanel):
            self._sync_cab_panel(window)
        window.update()
        self.timer.start(_DRIVE_POLL_MS if isinstance(window, _UERoomPanel) else _ROOM_LIST_POLL_MS)

    def _sync_cab_panel(self, window: _UERoomPanel) -> None:
        """The immersive cab owns Esc and recovery. Keep a fallback only if it cannot run."""
        if _menu_edition(self.launcher) != "ue5" or self.invite is not None or window.leaving:
            return
        unavailable = window.driver is None and bool(window.launch_error or window.connection_error)
        if unavailable and self._waiting_for_invite:
            self._waiting_for_invite = False
            self.launcher.stop_backdrop()
            self.launcher.hide()
        if unavailable != window.isVisible():
            window.setVisible(unavailable)

    def _poll(self) -> None:
        now = monotonic()
        self._poll_host_lan(now)
        connection = self.connection
        if connection is None:
            self._refresh_return_rooms()
            return
        if self._leave_deadline is not None:
            if connection.left_voluntarily.is_set():
                self._finish_confirmed_leave(connection)
            elif connection.done.is_set() or monotonic() >= self._leave_deadline:
                self.close(keep_host_room=True)
                self._show_unconfirmed_leave()
            return
        window = self.window
        if window is not None and window.connection_error and not self._reconnecting:
            self._update_archive_warning()
            self._refresh_reconnect_controls()
            if isinstance(window, _UERoomPanel):
                self._poll_cab_recovery(window)
            return
        view = connection.consume_snapshot()
        try:
            if view is not None and self.window is None and not connection.done.is_set():
                state = view["state"]
                scene, sim = build_delivery(state["route"], state["difficulty"], ai_truck=None)
                apply_delivery_snapshot(sim, state)
                if self._ue_game is None:
                    self.window = _RemoteWindow(connection, sim, scene, self.backend)
                else:
                    self.window = _UERoomPanel(connection, sim, self._ue_game)
                self.window.closed.connect(self._after_window_close)
                self.window.leave_requested.connect(self._begin_leave)
                self.window.reconnect_requested.connect(self._reconnect_current)
                self._waiting_for_invite = connection.host is not None
                embedded = isinstance(self.window, _UERoomPanel) and _menu_edition(self.launcher) == "ue5"
                if not (embedded and self._waiting_for_invite):
                    stop_backdrop = getattr(self.launcher, "stop_backdrop", None)
                    if callable(stop_backdrop):
                        stop_backdrop()
                    self.launcher.hide()
                if not embedded:
                    self.window.show()
                self._dismiss_form()
                if self._waiting_for_invite:
                    def open_invite() -> None:
                        if self.connection is connection and self._waiting_for_invite:
                            self._show_invite()

                    QTimer.singleShot(0, open_invite)
            elif view is not None and self.window is not None:
                apply_delivery_snapshot(self.window.simulation, view["state"])
        except (KeyError, TypeError, ValueError):
            connection.submit_input(_ROOM_IDLE)
            self._connection_failed("房间数据无法读取。请确认双方使用同一版本后重新加入。")
            return
        window = self.window
        if window is None:
            if connection.done.is_set():
                self._connection_failed(connection.error or "房间连接已结束，请重试。")
            return
        sim, seat = window.simulation, connection.config.seat
        if view is not None:
            self._update_room_status(view)
            own = view["controls"].get(seat, {})
            if sim.delivery_result is None:
                host_lost = window.pause_code == "host_network_unavailable" and self._current_host_room() is None
                # A confirmed one-shot recovery may still show the previous fault
                # in its initial snapshot, before the controller has been armed.
                needs_reset = own.get("fault_latched") is True and (
                    window.seat_confirmed or not connection.config.reset_fault
                )
                if (host_lost or needs_reset) and isinstance(window, _UERoomPanel) and not self._waiting_for_invite:
                    window.show_interrupted_frame()
                if host_lost:
                    window.host_retry = True
                    self._connection_failed("房主网络已中断。请等待房主恢复网络，再手动重连本局。")
                    return
                if needs_reset:
                    connection.reset_required = True
                    self._connection_failed("本车已保护停车。请确认停稳后复位并重连。")
                    return
            window.seat_confirmed = window.seat_confirmed or own.get("receiving") is True
            if self._reconnecting and (own.get("receiving") is True or sim.delivery_result is not None):
                self._reconnecting = False
                window._clear_active_input()
                window.connection_error = ""
                self._refresh_reconnect_controls()
                window.show_notice("已重连本局，请确认驻车状态后继续驾驶。")
            if isinstance(window, _RemoteWindow):
                window._refresh_drive_frame(settled=sim.delivery_result is not None)
        self._update_archive_warning()
        # A final room snapshot may arrive on the same poll as a transport shutdown.
        if isinstance(window, _UERoomPanel) and (sim.delivery_result is not None or not connection.done.is_set()):
            try:
                window.drive(fresh=view is not None, inviting=self._waiting_for_invite)
                self._sync_cab_panel(window)
            except ValueError as exc:
                self._connection_failed(str(exc))
                self._show_result()
                return
            if window.launch_error and self._reconnecting:
                self._connection_failed(window.launch_error)
                return
        if connection.done.is_set():
            self._connection_failed(connection.error or "网络恢复后可重连本局。")
            self._show_result()
            return
        try:
            feedback = connection.feedback.get_nowait()
        except Empty:
            pass
        else:
            try:
                window._transport_feedback = TransportAction(feedback)
            except ValueError:
                window.show_notice("本车暂无有效控制，请检查连接。" if feedback == "control_inactive" else feedback)
            window.update()
        if isinstance(window, _RemoteWindow):
            gpu = window.gpu_view
            if not self._waiting_for_invite and (gpu is None or gpu.draw_seconds > 0.0):
                connection.activate_input()
            if sim.delivery_result is None:
                window.submit_controls(seat, fresh=view is not None)
            else:
                window.dismiss_pause_menu()
        self._show_result()

    def _update_room_status(self, view: dict) -> None:
        window = self.window
        seat = self.connection.config.seat
        other = "B" if seat == "A" else "A"
        own_state = view["controls"].get(seat, {})
        blocked = own_state.get("connected") is False or own_state.get("fault_latched") is True
        window.pause_code = view.get("pause_reason")
        pause = {"host_network_unavailable": "正在等待房主网络恢复",
                 "drivers_disconnected": "双方驾驶控制均中断，等待驾驶员重新接入。"}.get(window.pause_code, "")
        if blocked != window.own_control_blocked or pause != window.pause_reason:
            window._clear_active_input()
        window.own_control_blocked = blocked
        window.pause_reason = pause
        taking_back_seat = own_state.get("left") is True and window.simulation.delivery_result is None
        if taking_back_seat != window.taking_back_seat:
            window._clear_active_input()
            if not taking_back_seat and window.simulation.delivery_result is None:
                window.show_notice("驾驶权已交还，按 P 解除驻车")
        window.taking_back_seat = taking_back_seat
        state = view["controls"].get(other, {})
        connected = state.get("connected")
        left = state.get("left") is True
        ai = state.get("ai") is True
        window.simulation.ai_truck = other if ai else None
        peer = ""
        if window.simulation.delivery_result is not None:
            status = "队友已退出房间" if left or not connected else "本局已结算"
        elif left or ai:
            peer = "ai" if ai else "left"
            status = f"队友已退出，AI 接管 {other} 车" if ai else "队友已退出房间"
        elif not connected and (self._peer_was_connected or window.simulation.elapsed_s > 0):
            peer, status = "offline", "队友连接已中断"
        elif connected and state.get("fault_latched"):
            peer, status = "protected", "队友控制中断，车辆已保护停车"
        elif connected:
            status = "队友已连接"
        else:
            peer, status = "waiting", "正在等待队友加入"
        window.peer_state = peer
        window.delivery_started = window.delivery_started or window.simulation.elapsed_s > 0.0
        if not window.delivery_started and window.simulation.delivery_result is None:
            waiting = "正在等待队友准备就绪" if connected else "正在等待队友加入"
        else:
            waiting = ""
        if window.waiting and not waiting:
            window._clear_active_input()
        window.waiting = waiting
        peer_left = left or (self._peer_was_connected and not connected)
        self._peer_was_connected = self._peer_was_connected or bool(connected)
        names = []
        for slot, controls in ((seat, own_state), (other, state)):
            username = controls.get("driver_name")
            if isinstance(username, str) and username and controls.get("ai") is not True:
                names.append(f"{slot} 车 {username}")
        window.room_title = " · ".join((window._base_room_title, *names))
        window.peer_status = status
        title = f"{window.room_title} · {status}"
        if window.windowTitle() != title:
            window.setWindowTitle(title)
        if self._peer_status != status:
            if window.notice == self._peer_status:
                window.notice_until = 0.0
            self._peer_status = status
            if self._result_peer_status is not None:
                self._result_peer_status.setText(status)
            if peer_left and not waiting:
                window.show_notice(status)

    @staticmethod
    def _lan_result_dialog(outcome, parent: QWidget) -> DeliveryResultDialog:
        dialog = DeliveryResultDialog(outcome, parent)
        dialog.retry_button.hide()
        layout = dialog.layout()
        if outcome.reason == "both_left":
            layout.insertWidget(layout.count() - 1, QLabel("失败原因：两名驾驶员均已退出房间"))
        layout.insertWidget(layout.count() - 1, QLabel(_HISTORY_HINT, wordWrap=True))
        return dialog

    def _show_result(self) -> None:
        window = self.window
        outcome = window.simulation.delivery_result
        if (outcome is None or self.result is not None or self.invite is not None
                or (window.collision_feedback_active and not window.connection_error)):
            return
        owner = self.launcher if isinstance(window, _UERoomPanel) and _menu_edition(self.launcher) == "ue5" else window
        self.result = self._lan_result_dialog(outcome, owner)
        self.result.lobby_button.setText("退出房间")
        # The authoritative terminal snapshot takes precedence over a socket closing in the same tick.
        self._result_peer_status = QLabel(self._peer_status)
        self.result.layout().insertWidget(self.result.layout().count() - 1, self._result_peer_status)
        if self._current_host_room() is not None:
            self._result_archive_status = QLabel(wordWrap=True)
            self._result_archive_status.setTextFormat(Qt.TextFormat.PlainText)
            self._result_archive_status.hide()
            self.result.layout().insertWidget(self.result.layout().count() - 1, self._result_archive_status)
            self._update_archive_warning()
        self.result.setWindowModality(Qt.WindowModality.WindowModal)
        self.result.finished.connect(self.close)
        self.result.show()

    def _update_archive_warning(self) -> None:
        room = self._current_host_room()
        if room is None:
            return
        warning = room.archive_warning
        warning = warning if isinstance(warning, str) else ""
        if (warning and warning != self._archive_warning and self.window is not None
                and self.window.simulation.delivery_result is None):
            self.window.show_notice(warning)
        self._archive_warning = warning
        label = self._result_archive_status
        if label is not None and label.text() != warning:
            label.setText(warning)
            label.setVisible(bool(warning))

    def _begin_leave(self) -> None:
        connection = self.connection
        window = self.window
        if connection is None or window is None or self._leave_deadline is not None:
            return
        self._leave_deadline = monotonic() + _LEAVE_TIMEOUT_S
        window.leaving = True
        window._clear_active_input()
        window.setWindowTitle(f"{window.room_title} · 正在退出房间")
        if isinstance(window, _UERoomPanel):
            window._refresh_status()
        window.update()
        connection.submit_input(_ROOM_IDLE)
        connection.leave()

    def _finish_confirmed_leave(self, connection: DeliveryLanConnection) -> None:
        view = connection.leave_snapshot
        seat = connection.config.seat
        outcome = None
        message = "已确认退席，暂未收到本局结果。"
        if isinstance(view, dict) and view.get("seat") == seat:
            simulation = self.window.simulation
            try:
                apply_delivery_snapshot(simulation, view["state"])
            except (KeyError, TypeError, ValueError):
                pass  # Do not infer a result or a takeover from an invalid frame.
            else:
                outcome = simulation.delivery_result
                controls = view.get("controls", {}).get(seat)
                if isinstance(controls, dict) and controls.get("left") is True and controls.get("ai") is True:
                    message = f"AI 已接管 {seat} 车。房间开放时可以返回本局。"
        self.close(keep_host_room=True)
        if outcome is not None:
            dialog = self._lan_result_dialog(outcome, self.launcher)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.open()
        else:
            self._leave_notice(QMessageBox.Icon.Information, message)

    def _leave_notice(self, icon: QMessageBox.Icon, message: str) -> None:
        dialog = QMessageBox(icon, "已返回大厅", f"{message}\n\n{_HISTORY_HINT}",
                             QMessageBox.StandardButton.Ok, self.launcher)
        dialog.button(QMessageBox.StandardButton.Ok).setText("知道了")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def _show_unconfirmed_leave(self) -> None:
        self._leave_notice(QMessageBox.Icon.Warning, "未收到退席确认。联网后可尝试重连。")

    def _after_window_close(self) -> None:
        connection = self.connection
        window = self.window
        interrupted = (window.connection_error and window.simulation.elapsed_s > 0.0
                       and window.simulation.delivery_result is None)

        def finish() -> None:
            if self.connection is connection:
                self.close()
                if interrupted:
                    self._show_unconfirmed_leave()

        QTimer.singleShot(0, finish)

    def _show_invite(self) -> None:
        connection = self.connection
        if self.window is None or connection is None or connection.host is None or connection.done.is_set():
            return
        config = connection.config
        guest = "B" if config.seat == "A" else "A"
        detail = (f"房主 IPv4：{config.host}\n房间基准端口：{config.base_port}\n"
                  f"驾驶座位：{guest}\n座位凭据：{connection.host.guest_credential}")
        embedded = isinstance(self.window, _UERoomPanel) and _menu_edition(self.launcher) == "ue5"
        invite = QDialog(self.launcher if embedded else self.window)
        self.invite = invite
        invite.setWindowTitle("邀请另一位驾驶员")
        invite.setMinimumWidth(450)
        invite.setFont(desktop_font(14))
        if not embedded:
            invite.setWindowModality(Qt.WindowModality.WindowModal)
            invite.setStyleSheet(_STYLE + _FIELD_STYLE)
        layout = QVBoxLayout(invite)
        cancel = QPushButton("←  取消建房" if embedded else "取消建房")
        if _menu_edition(self.launcher):
            title = QLabel("邀请队友", objectName="lanHeading")
            if embedded:
                invite.setObjectName("lanPage")
                add_lan_header(invite, layout, cancel, title, "INVITE")
            else:
                title.setFont(desktop_font(22, bold=True))
                layout.addWidget(title)
            route = self.window.simulation.delivery
            difficulty = _DIFFICULTIES[self.window.simulation.difficulty.value]
            layout.addWidget(QLabel(f"房主驾驶 {config.seat} 车　·　队友驾驶 {guest} 车　·　{route.label}　·　{difficulty}难度",
                                    objectName="details", wordWrap=True))
            hint = QLabel("两车接入后开始计时。可先进入驾驶等待队友。", objectName="modeDescription", wordWrap=True)
            if not embedded:
                layout.addWidget(hint)
        if connection.room is not None:
            layout.addWidget(_InviteCodePanel(connection.room, invite))
        choices = QHBoxLayout()
        export = QPushButton("导出邀请文件")
        manual = QPushButton("展开手动加入信息", checkable=True, objectName="manualToggle")
        choices.addWidget(export)
        choices.addWidget(manual)
        layout.addLayout(choices)

        credentials = QLabel(detail, objectName="manualDetails")
        credentials.setWordWrap(embedded)
        credentials.setTextFormat(Qt.TextFormat.PlainText)
        credentials.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(credentials)

        status = QLabel()
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setWordWrap(True)
        layout.addWidget(status)
        buttons = QHBoxLayout()
        copy = QPushButton("复制加入信息")
        ca = QPushButton("保存公开 CA")
        for button in (copy, ca):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        done = QPushButton("进入驾驶", objectName="primary")
        done.setDefault(True)
        if embedded:
            layout.addWidget(done)
            layout.addWidget(hint)
            layout.addStretch()
        else:
            actions = QHBoxLayout()
            actions.addStretch(1)
            actions.addWidget(cancel)
            actions.addWidget(done)
            layout.addLayout(actions)

        def copy_detail() -> None:
            QApplication.clipboard().setText(detail)
            status.setText("已复制加入信息。手动加入还需要公开 CA。")

        def show_manual(visible: bool) -> None:
            manual.setText("收起手动加入信息" if visible else "展开手动加入信息")
            for widget in (credentials, copy, ca):
                widget.setVisible(visible)
            status.setText("手动加入时请发送以上信息与公开 CA。" if visible else "")
            if embedded:
                invite.updateGeometry()
            else:
                invite.adjustSize()

        manual.toggled.connect(show_manual)
        show_manual(False)
        export.clicked.connect(lambda: self._export_invite(connection, guest, status))
        copy.clicked.connect(copy_detail)
        ca.clicked.connect(lambda: self._export_ca(connection.ca_file, status))
        cancel.clicked.connect(invite.reject)
        done.clicked.connect(invite.accept)
        invite.finished.connect(self._invite_finished)
        if embedded:
            self.launcher.show_lan_page(invite)
            done.setFocus()
        else:
            install_menu_focus(invite)
            invite.show()

    def _invite_finished(self, code: int) -> None:
        invite, self.invite = self.invite, None
        self._waiting_for_invite = False
        if invite is not None:
            invite.deleteLater()
        if code != QDialog.DialogCode.Accepted:
            self.close()
        elif isinstance(self.window, _UERoomPanel) and _menu_edition(self.launcher) == "ue5":
            self.launcher.stop_backdrop()
            self.launcher.hide()
            self._sync_cab_panel(self.window)

    def _export_invite(self, connection, guest, status: QLabel) -> None:
        target, _ = QFileDialog.getSaveFileName(
            self.invite, "导出邀请文件", f"tianmen-{guest}.rover-room", "Rover 房间邀请 (*.rover-room)",
        )
        if not target:
            return
        filename = Path(target)
        if filename.suffix.lower() != ".rover-room":
            filename = filename.with_suffix(".rover-room")
            if filename.exists():
                status.setText("同名邀请已存在。请指定带 .rover-room 后缀的文件名后重试。")
                return
        try:
            config = connection.config
            invitation = DeliveryRoomInvite(
                config.host, config.base_port, guest, connection.host.guest_credential,
                connection.ca_file.read_text(encoding="ascii"),
            )
            invitation.save(filename)
        except (OSError, ValueError):
            status.setText("邀请文件保存失败。请确认目录可写后重试。")
            return
        status.setText(f"邀请文件已保存 · {filename.name}。请单独发给队友。")

    def _export_ca(self, source: Path, status: QLabel) -> None:
        target, _ = QFileDialog.getSaveFileName(self.invite, "保存公开 CA", "tianmen-ca.pem", "PEM 证书 (*.pem)")
        if not target:
            return
        try:
            if Path(target).resolve() != source.resolve():
                copyfile(source, target)
        except OSError:
            status.setText("公开 CA 保存失败。请确认目录可写后重试。")
            return
        status.setText("公开 CA 已保存。")

    def close(self, *, wait: bool = False, notify: bool = True, keep_host_room: bool = False) -> None:
        room = self._current_host_room()
        connection, self.connection = self.connection, None
        window, self.window = self.window, None
        self._active_room = None
        self._reconnecting = False
        keep_room = bool(not wait and connection is not None and room is not None and window is not None
                         and (keep_host_room or window.simulation.delivery_result is not None
                              or (window.connection_error and window.simulation.elapsed_s > 0.0)))
        if not wait and window is None and room in self._retired_rooms:
            # Cancelling a pending return affects this driver only. The teammate may still be playing.
            keep_room = True
        self.timer.stop()
        had_form = any(item is not None for item in (
            self.dialog, self.login_dialog, self.account_dialog, self.history_dialog
        ))
        self._dismiss_login()
        self._dismiss_form()
        self._peer_status = ""
        self._peer_was_connected = False
        self._waiting_for_invite = False
        self._leave_deadline = None
        self._result_peer_status = None
        self._result_archive_status = None
        self._archive_warning = None
        if self.invite is not None:
            invite, self.invite = self.invite, None
            invite.finished.disconnect(self._invite_finished)
            invite.close()
            invite.deleteLater()
        if self.result is not None:
            self.result.finished.disconnect(self.close)
            self.result.close()
            self.result.deleteLater()
            self.result = None
        if window is not None:
            window.closed.disconnect(self._after_window_close)
            window.leave_requested.disconnect(self._begin_leave)
            window.reconnect_requested.disconnect(self._reconnect_current)
            window.allow_close = True
            if isinstance(window, _UERoomPanel):
                window.stop_game(wait=wait)
            window.close()
            window.deleteLater()
        if connection is not None:
            if not wait and window is not None and (keep_room or room is None):
                self._remember_return(connection.config, room, finished=window.simulation.delivery_result is not None)
            connection.close(wait=wait, keep_room=keep_room)
            if room is not None and room is not connection.room:
                if keep_room:
                    room.local_driver_left()
                else:
                    self._retired_rooms.pop(room, None)
                    room.close(wait=wait)
        if wait:
            self._login = None
            self._profile = None
            self._prefer_saved = False
            self._server_history = []
            self._launcher_profile = None
            for room in self._retired_rooms:
                room.close(wait=True)
            self._retired_rooms.clear()
            self._return_seats.clear()
        elif self._retired_rooms:
            self.timer.start(_ROOM_LIST_POLL_MS)
        if notify and (had_form or connection is not None):
            self.finished.emit()
