"""Host or join an authoritative Tianmen delivery room in a local network."""

from dataclasses import replace
from os import environ
from pathlib import Path
from queue import Empty
from secrets import token_urlsafe
from shutil import copyfile
from time import monotonic

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout,
)

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import TransportAction
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import _DIFFICULTIES, _STYLE
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import (
    DEFAULT_LAN_PORT, DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost, DeliveryLanRoom,
)
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.mountain_view import MountainWindow, RenderBackend
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot


_ROOM_IDLE = MountainDriveInput(0.0, 1.0, 0.0)
_LEAVE_TIMEOUT_S = 2.5
_ROOM_LIST_POLL_MS = 250
_DRIVE_POLL_MS = 16


class _RoomDialog(QDialog):
    requested = Signal()
    return_requested = Signal()

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("局域网联机")
        self.setMinimumWidth(520)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + """
QLineEdit, QSpinBox { background: #203235; color: #edf1e7; padding: 5px;
    border: 1px solid #526660; border-radius: 5px; }
QLineEdit:focus, QSpinBox:focus { border-color: #d6aa66; }
QComboBox QLineEdit { border: 0; padding: 0; }
QCheckBox { color: #e8eddf; }
""")
        self.config = None
        self.host_options = None
        self.invitation = None
        self.create_choice = QPushButton("创建房间", checkable=True)
        self.join_choice = QPushButton("加入队友", checkable=True)
        modes = QButtonGroup(self)
        modes.addButton(self.create_choice)
        modes.addButton(self.join_choice)
        self.create_choice.setChecked(True)
        mode_buttons = QHBoxLayout()
        mode_buttons.addWidget(self.create_choice)
        mode_buttons.addWidget(self.join_choice)

        self.return_room = QComboBox()
        self.return_button = QPushButton("返回我的房间")
        self.return_button.clicked.connect(self.return_requested)
        self._return_room_choices: tuple[tuple[str, DeliveryLanRoom], ...] = ()
        return_row = QHBoxLayout()
        return_row.addWidget(self.return_room, 1)
        return_row.addWidget(self.return_button)
        self.return_room.hide()
        self.return_button.hide()

        self.route_input = QComboBox()
        for route in DELIVERY_ROUTES:
            self.route_input.addItem(route.label, route.key)
        self.difficulty_input = QComboBox()
        for key, label in _DIFFICULTIES.items():
            self.difficulty_input.addItem(label, key)
        self.difficulty_input.setCurrentIndex(self.difficulty_input.findData("normal"))
        self.host_address = QComboBox(editable=True)
        self.host_address.lineEdit().setPlaceholderText("选择这台电脑的局域网 IPv4")
        for entry in QNetworkInterface.allAddresses():
            if entry.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not entry.isLoopback():
                self.host_address.addItem(entry.toString())
        if self.host_address.count() != 1:
            self.host_address.setEditText("")
        self.host_port, self.port = self._port_input(), self._port_input()
        self.host_seat, self.seat = self._seat_input(), self._seat_input()
        self.join_method = QComboBox()
        self.join_method.addItem("邀请文件", "file")
        self.join_method.addItem("手动输入", "manual")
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
        self.reset_fault = QCheckBox("重连时显式复位本车")
        self.reset_fault.setToolTip("用于重新加入仍在运行的房间，并解除本车已经锁存的停车保护。")
        self.form = QFormLayout()
        host_fields = (
            ("路线", self.route_input), ("难度", self.difficulty_input), ("本机 IPv4", self.host_address),
            ("房间基准端口", self.host_port), ("驾驶座位", self.host_seat),
        )
        manual_fields = (
            ("房主 IPv4", self.room_address), ("房间基准端口", self.port),
            ("驾驶座位", self.seat), ("座位凭据", self.credential), ("公开 CA 证书", ca_path),
        )
        for label, widget in (*host_fields, ("加入方式", self.join_method), *manual_fields):
            self.form.addRow(label, widget)
        self.form.addRow("", self.invite_picker)
        self.form.addRow("", self.invite_summary)
        self.form.addRow("", self.reset_fault)
        self._create_rows = tuple(widget for _, widget in host_fields)
        self._manual_rows = tuple(widget for _, widget in manual_fields)
        self.details = QLabel(objectName="details", wordWrap=True)
        self.details.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.error = QLabel(wordWrap=True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet("color: #ffc77f")
        self._busy_fields = (*self._create_rows, self.join_method, self.invite_picker, self.room_address,
                             self.port, self.seat, self.credential, self.ca, browse, self.reset_fault,
                             self.create_choice, self.join_choice, self.return_room, self.return_button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm_button.setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回模式选择")
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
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

    def set_return_rooms(self, choices: tuple[tuple[str, DeliveryLanRoom], ...]) -> None:
        if choices == self._return_room_choices:
            return
        self._return_room_choices = choices
        selected = self.return_room.currentData()
        self.return_room.clear()
        for label, room in choices:
            self.return_room.addItem(label, room)
        index = self.return_room.findData(selected)
        if index >= 0:
            self.return_room.setCurrentIndex(index)
        self.return_room.setVisible(bool(choices))
        self.return_button.setVisible(bool(choices))
        self.form.setRowVisible(self.reset_fault, bool(choices) or self.join_choice.isChecked())
        self.layout().activate()
        self.adjustSize()

    def _update_mode(self) -> None:
        hosting = self.create_choice.isChecked()
        manual = not hosting and self.join_method.currentData() == "manual"
        for field in self._create_rows:
            self.form.setRowVisible(field, hosting)
        for field in self._manual_rows:
            self.form.setRowVisible(field, manual)
        self.form.setRowVisible(self.join_method, not hosting)
        self.form.setRowVisible(self.reset_fault, not hosting or bool(self._return_room_choices))
        self.form.setRowVisible(self.invite_picker, not hosting and not manual)
        self.form.setRowVisible(self.invite_summary, not hosting and not manual and self.invitation is not None)
        self.confirm_button.setText("创建房间" if hosting else "加入房间")
        if hosting:
            self.details.setText("选择路线和难度。建房后可以导出邀请文件发给队友。")
        elif manual:
            self.details.setText("按房主提供的信息填写，并选择房主发来的公开 CA。")
        else:
            self.details.setText("导入房主发来的邀请文件，确认房间与座位后加入。")
        self.show_status()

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
                self.config = DeliveryLanConfig(
                    self.host_address.currentText().strip(), self.host_port.value(),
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
            elif self.join_method.currentData() == "file":
                if self.invitation is None:
                    raise ValueError("请先导入房主发来的邀请文件。")
                self.config = self.invitation.connection_config(reset_fault=self.reset_fault.isChecked())
            else:
                ca_file = Path(self.ca.text().strip())
                if not ca_file.is_file():
                    raise ValueError("请选择房主发来的公开 CA 证书。")
                self.config = DeliveryLanConfig(
                    self.room_address.text().strip(), self.port.value(), self.seat.currentData(),
                    ca_file, self.credential.text(), self.reset_fault.isChecked(),
                )
        except (OSError, ValueError) as exc:
            self.show_status(str(exc))
            return
        self.requested.emit()


class _RemoteWindow(MountainWindow):
    leave_requested = Signal()

    def __init__(self, connection, sim, scene, backend):
        self.connection = connection
        self.waiting = "正在等待队友加入"
        self.connection_error = ""
        self.allow_close = False
        self.leaving = False
        self.taking_back_seat = False
        self.notice = ""
        self.notice_until = 0.0
        super().__init__(sim, local_truck=connection.config.seat, tianmen=scene, render_backend=backend)
        self.room_title = f"Rover · 天门山运输 · 局域网联机 · {connection.config.seat} 车驾驶"
        self.setWindowTitle(self.room_title)
        self.reset_requested.connect(lambda: self.show_notice("返回大厅后可创建下一轮。"))

    def _transport_action(self, key):
        self._clear_active_input()
        if not (self.waiting or self.connection_error or self.leaving or self.taking_back_seat):
            self.connection.request_action("park" if key == Qt.Key.Key_P else "cargo")

    def show_notice(self, message: str) -> None:
        self.notice = message
        self.notice_until = monotonic() + 4.0
        self.update()

    def _delivery_guidance(self, sim, vehicle, destination, phase):
        if self.leaving:
            return "正在退出房间", "等待房主确认"
        if self.connection_error and sim.delivery_result is None:
            return "房间连接已中断", self.connection_error
        if self.taking_back_seat:
            return "正在交还驾驶权", "车辆停稳并驻车后接手"
        if self.waiting:
            hint = "两个座位就绪后才能驾驶 · 关窗取消等待"
            return self.waiting, hint
        if monotonic() < self.notice_until and sim.delivery_result is None:
            return self.notice, ""
        return super()._delivery_guidance(sim, vehicle, destination, phase)

    def closeEvent(self, event):
        if (self.allow_close or self.connection_error or self.simulation.elapsed_s == 0.0
                or self.simulation.delivery_result is not None):
            super().closeEvent(event)
            return
        event.ignore()
        if not self.leaving:
            self.leave_requested.emit()


class DeliveryLanSession(QObject):
    finished = Signal()

    def __init__(self, launcher, backend: RenderBackend):
        super().__init__(launcher)
        self.launcher = launcher
        self.backend = backend
        self.connection = None
        self.dialog = None
        self.window = None
        self.result = None
        self.invite = None
        self._result_peer_status = None
        self._peer_status = ""
        self._peer_was_connected = False
        self._waiting_for_invite = False
        self._leave_deadline: float | None = None
        self._retired_rooms: dict[DeliveryLanRoom, DeliveryLanConfig] = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)

    def open(self) -> None:
        if self.dialog is not None or self.connection is not None:
            return
        self.dialog = _RoomDialog(self.launcher)
        self.dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.dialog.requested.connect(self._connect_room)
        self.dialog.return_requested.connect(self._return_to_room)
        self.dialog.rejected.connect(self.close)
        self._refresh_return_rooms()
        self.dialog.show()
        self.timer.start(_ROOM_LIST_POLL_MS)

    def _refresh_return_rooms(self) -> None:
        self._retired_rooms = {room: config for room, config in self._retired_rooms.items() if not room.done.is_set()}
        if self.dialog is not None:
            self.dialog.set_return_rooms(tuple(
                (f"{config.host}:{config.base_port} · {config.seat} 车", room)
                for room, config in self._retired_rooms.items() if room.can_resume
            ))

    def _return_to_room(self) -> None:
        dialog = self.dialog
        if dialog is None or self.connection is not None:
            return
        room = dialog.return_room.currentData()
        config = self._retired_rooms.get(room)
        if config is None or not room.can_resume:
            self._refresh_return_rooms()
            dialog.show_status("该房间的运输已结束或房间已关闭。")
            return
        self._start_connection(replace(config, ca_file=room.ca_file, reset_fault=dialog.reset_fault.isChecked()))

    def _connect_room(self) -> None:
        dialog = self.dialog
        if dialog is not None and dialog.config is not None:
            self._start_connection(dialog.config, dialog.host_options)

    def _start_connection(self, config: DeliveryLanConfig, host: DeliveryLanHost | None = None) -> None:
        dialog = self.dialog
        if dialog is None or self.connection is not None:
            return
        try:
            self.connection = DeliveryLanConnection(config, host) if host is not None else DeliveryLanConnection(config)
        except ValueError as exc:
            dialog.show_status(str(exc))
            return
        message = "正在创建房间并准备证书…" if host is not None else "正在连接房间并验证身份…"
        dialog.set_busy(True, message)
        self.connection.start()
        self.timer.start(_DRIVE_POLL_MS)

    def _dismiss_form(self) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.rejected.disconnect(self.close)
            dialog.hide()
            dialog.deleteLater()

    def _connection_failed(self, message: str) -> None:
        self.timer.stop()
        if self.window is None:
            connection, self.connection = self.connection, None
            connection.close()
            if self.dialog is not None:
                self.dialog.set_busy(False, message)
                self.timer.start(_ROOM_LIST_POLL_MS)
            return
        window = self.window
        window._clear_active_input()
        window.connection_error = message
        window.setWindowTitle(f"{window.room_title} · 房间连接已中断")
        if self._result_peer_status is not None:
            self._result_peer_status.setText("房间连接已中断")
        window.update()

    def _poll(self) -> None:
        connection = self.connection
        if connection is None:
            self._refresh_return_rooms()
            return
        if self._leave_deadline is not None:
            if connection.left_voluntarily.is_set():
                self.close(keep_host_room=True)
            elif connection.done.is_set() or monotonic() >= self._leave_deadline:
                self.close(keep_host_room=True)
                self._show_unconfirmed_leave()
            return
        view = connection.consume_snapshot()
        try:
            if view is not None and self.window is None and not connection.done.is_set():
                state = view["state"]
                scene, sim = build_delivery(state["route"], state["difficulty"], ai_truck=None)
                apply_delivery_snapshot(sim, state)
                self.window = _RemoteWindow(connection, sim, scene, self.backend)
                self.window.closed.connect(self._after_window_close)
                self.window.leave_requested.connect(self._begin_leave)
                self._waiting_for_invite = connection.host is not None
                self.window.show()
                self.launcher.hide()
                self._dismiss_form()
                if self._waiting_for_invite:
                    QTimer.singleShot(0, self._show_invite)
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
            window._refresh_drive_frame(settled=sim.delivery_result is not None)
        if connection.done.is_set():
            self._connection_failed(connection.error or "房间连接已结束，请返回大厅。")
            self._show_result()
            return
        gpu = window.gpu_view
        if not self._waiting_for_invite and (gpu is None or gpu.draw_seconds > 0.0):
            connection.activate_input()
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
        if sim.delivery_result is None:
            controls = (_ROOM_IDLE if window.waiting or window.taking_back_seat
                        else window._driver_input(seat, sim.vehicle(seat).truck))
            connection.submit_input(controls)
        self._show_result()

    def _update_room_status(self, view: dict) -> None:
        window = self.window
        seat = self.connection.config.seat
        other = "B" if seat == "A" else "A"
        own_state = view["controls"].get(seat, {})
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
        if left:
            status = (f"队友已退出，AI 接管 {other} 车" if ai and window.simulation.delivery_result is None
                      else "队友已退出房间")
        elif connected:
            status = "队友车辆已保护停车" if state.get("fault_latched") else "队友已连接"
        elif self._peer_was_connected:
            status = "队友已退出房间" if window.simulation.delivery_result is not None else "队友连接已中断"
        else:
            status = "正在等待队友加入"
        if not window.simulation.elapsed_s and window.simulation.delivery_result is None:
            waiting = "正在等待队友准备就绪" if connected else "正在等待队友加入"
        else:
            waiting = ""
        if window.waiting and not waiting:
            window._clear_active_input()
        window.waiting = waiting
        peer_left = left or (self._peer_was_connected and not connected)
        self._peer_was_connected = self._peer_was_connected or bool(connected)
        if self._peer_status != status:
            self._peer_status = status
            window.setWindowTitle(f"{window.room_title} · {status}")
            if self._result_peer_status is not None:
                self._result_peer_status.setText(status)
            if peer_left and not waiting:
                window.show_notice(status)

    def _show_result(self) -> None:
        window = self.window
        outcome = window.simulation.delivery_result
        if (outcome is None or self.result is not None or self.invite is not None
                or (window.collision_feedback_active and not window.connection_error)):
            return
        self.result = DeliveryResultDialog(outcome, window)
        self.result.retry_button.hide()
        self.result.lobby_button.setText("退出房间")
        if outcome.reason == "both_left":
            self.result.layout().insertWidget(self.result.layout().count() - 1, QLabel("失败原因：两名驾驶员均已退出房间"))
        self._result_peer_status = QLabel("房间连接已中断" if window.connection_error else self._peer_status)
        self.result.layout().insertWidget(self.result.layout().count() - 1, self._result_peer_status)
        self.result.setWindowModality(Qt.WindowModality.WindowModal)
        self.result.finished.connect(self.close)
        self.result.show()

    def _begin_leave(self) -> None:
        connection = self.connection
        window = self.window
        if connection is None or window is None or self._leave_deadline is not None:
            return
        self._leave_deadline = monotonic() + _LEAVE_TIMEOUT_S
        window.leaving = True
        window._clear_active_input()
        window.setWindowTitle(f"{window.room_title} · 正在退出房间")
        window.update()
        connection.submit_input(_ROOM_IDLE)
        connection.leave()

    def _show_unconfirmed_leave(self) -> None:
        warning = QMessageBox(QMessageBox.Icon.Warning, "已返回大厅", "未收到房主的退出确认。请由队友核对房间状态。",
                              QMessageBox.StandardButton.Ok, self.launcher)
        warning.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        warning.open()

    def _after_window_close(self) -> None:
        connection = self.connection
        QTimer.singleShot(0, lambda: self.close() if self.connection is connection else None)

    def _show_invite(self) -> None:
        connection = self.connection
        if self.window is None or connection is None or connection.host is None or connection.done.is_set():
            return
        config = connection.config
        guest = "B" if config.seat == "A" else "A"
        detail = (f"房主 IPv4：{config.host}\n房间基准端口：{config.base_port}\n"
                  f"驾驶座位：{guest}\n座位凭据：{connection.host.guest_credential}")
        invite = QDialog(self.window)
        self.invite = invite
        invite.setWindowTitle("邀请另一位驾驶员")
        invite.setWindowModality(Qt.WindowModality.WindowModal)
        invite.setStyleSheet(_STYLE)
        layout = QVBoxLayout(invite)
        layout.addWidget(QLabel("将邀请文件单独发给队友。手动加入时，请发送以下信息与公开 CA。", wordWrap=True))
        credentials = QLabel(detail)
        credentials.setTextFormat(Qt.TextFormat.PlainText)
        credentials.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(credentials)

        status = QLabel()
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setWordWrap(True)
        layout.addWidget(status)
        buttons = QHBoxLayout()
        export = QPushButton("导出邀请文件")
        copy = QPushButton("复制加入信息")
        ca = QPushButton("保存公开 CA")
        for button in (export, copy, ca):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = QPushButton("取消建房")
        done = QPushButton("进入驾驶", objectName="primary")
        done.setDefault(True)
        actions.addWidget(cancel)
        actions.addWidget(done)
        layout.addLayout(actions)

        def copy_detail() -> None:
            QApplication.clipboard().setText(detail)
            status.setText("已复制加入信息。手动加入还需要公开 CA。")

        export.clicked.connect(lambda: self._export_invite(connection, guest, status))
        copy.clicked.connect(copy_detail)
        ca.clicked.connect(lambda: self._export_ca(connection.ca_file, status))
        cancel.clicked.connect(invite.reject)
        done.clicked.connect(invite.accept)
        invite.finished.connect(self._invite_finished)
        invite.show()

    def _invite_finished(self, code: int) -> None:
        invite, self.invite = self.invite, None
        self._waiting_for_invite = False
        if invite is not None:
            invite.deleteLater()
        if code != QDialog.DialogCode.Accepted:
            self.close()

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
        connection, self.connection = self.connection, None
        window, self.window = self.window, None
        keep_room = bool(not wait and connection is not None and connection.room is not None and window is not None
                         and (keep_host_room or window.simulation.delivery_result is not None
                              or (window.connection_error and window.simulation.elapsed_s > 0.0)))
        self.timer.stop()
        had_form = self.dialog is not None
        self._dismiss_form()
        self._peer_status = ""
        self._peer_was_connected = False
        self._waiting_for_invite = False
        self._leave_deadline = None
        self._result_peer_status = None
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
            window.allow_close = True
            window.close()
            window.deleteLater()
        if connection is not None:
            if keep_room:
                self._retired_rooms[connection.room] = connection.config
            connection.close(wait=wait, keep_room=keep_room)
        if wait:
            for room in self._retired_rooms:
                room.close(wait=True)
            self._retired_rooms.clear()
        if notify and (had_form or connection is not None):
            self.finished.emit()
