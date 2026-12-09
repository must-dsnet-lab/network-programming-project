"""Host or join an authoritative Tianmen delivery room in a local network."""

from os import environ
from pathlib import Path
from queue import Empty
from secrets import token_urlsafe
from shutil import copyfile

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QSpinBox, QVBoxLayout,
)

from rover.core.mountain_traffic import TransportAction
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import _DIFFICULTIES, _STYLE
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import DEFAULT_LAN_PORT, DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_view import MountainWindow, RenderBackend
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot


class _RoomDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("局域网联机")
        self.setMinimumWidth(475)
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
        self.create_choice = QPushButton("创建房间", checkable=True)
        self.join_choice = QPushButton("加入队友", checkable=True)
        modes = QButtonGroup(self)
        modes.addButton(self.create_choice)
        modes.addButton(self.join_choice)
        self.create_choice.setChecked(True)
        mode_buttons = QHBoxLayout()
        mode_buttons.addWidget(self.create_choice)
        mode_buttons.addWidget(self.join_choice)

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
        self.room_address = QLineEdit(placeholderText="填邀请中的房主 IPv4")
        self.port = QSpinBox()
        self.port.setRange(1024, 65532)
        self.port.setValue(DEFAULT_LAN_PORT)
        self.seat = QComboBox()
        for seat in ("A", "B"):
            self.seat.addItem(f"{seat} 车", seat)
        self.credential = QLineEdit()
        self.credential.setEchoMode(QLineEdit.EchoMode.Password)
        self.ca = QLineEdit()
        ca_path = QHBoxLayout()
        ca_path.addWidget(self.ca, 1)
        browse = QPushButton("浏览 CA")
        browse.clicked.connect(self._browse_ca)
        ca_path.addWidget(browse)
        self.reset_fault = QCheckBox("重连时显式复位本车")
        self.form = QFormLayout()
        for label, widget in (("路线", self.route_input), ("难度", self.difficulty_input),
                              ("本机 IPv4", self.host_address), ("房主 IPv4", self.room_address),
                              ("房间基准端口", self.port), ("驾驶座位", self.seat), ("座位凭据", self.credential)):
            self.form.addRow(label, widget)
        self.form.addRow("公开 CA 证书", ca_path)
        self.form.addRow("", self.reset_fault)
        self._create_rows = (self.route_input, self.difficulty_input, self.host_address)
        self._join_rows = (self.room_address, self.credential, ca_path, self.reset_fault)
        self.details = QLabel(objectName="details", wordWrap=True)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color: #ffc77f")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm_button.setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回模式选择")
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(mode_buttons)
        layout.addWidget(self.details)
        layout.addLayout(self.form)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.create_choice.clicked.connect(self._update_mode)
        self.join_choice.clicked.connect(self._update_mode)
        self._update_mode()

    def _update_mode(self) -> None:
        hosting = self.create_choice.isChecked()
        for field in self._create_rows:
            self.form.setRowVisible(field, hosting)
        for field in self._join_rows:
            self.form.setRowVisible(field, not hosting)
        self.confirm_button.setText("创建房间" if hosting else "加入房间")
        if hosting:
            self.details.setText("选好路线和难度，创建后把邀请信息与公开 CA 发给队友。")
        else:
            self.details.setText("使用队友发来的邀请和公开 CA，路线和难度由房主设置。")
        self.error.clear()
        self.error.hide()
        (self.route_input if hosting else self.room_address).setFocus()

    def _browse_ca(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择房主的公开 CA", filter="证书文件 (*.pem *.crt);;所有文件 (*)")
        if path:
            self.ca.setText(path)

    def _connect(self) -> None:
        hosting = self.create_choice.isChecked()
        address = self.host_address.currentText() if hosting else self.room_address.text()
        try:
            ca_file = None if hosting else Path(self.ca.text().strip())
            if ca_file is not None and not ca_file.is_file():
                raise ValueError("请选择房主发来的公开 CA 证书。")
            self.config = DeliveryLanConfig(
                address.strip(), self.port.value(), self.seat.currentData(), ca_file,
                token_urlsafe(18) if hosting else self.credential.text(), not hosting and self.reset_fault.isChecked(),
            )
            if hosting:
                root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
                configured = environ.get("ROVER_TIANMEN_CERTIFICATE_STORE")
                store = Path(configured) if configured else Path(root) / "Rover" / "Tianmen" / "certificates"
                if not store.is_absolute():
                    raise ValueError("ROVER_TIANMEN_CERTIFICATE_STORE 请填写证书存储绝对路径。")
                self.host_options = DeliveryLanHost(self.route_input.currentData(),
                                                     self.difficulty_input.currentData(),
                                                     store,
                                                     token_urlsafe(18))
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


class _RemoteWindow(MountainWindow):
    def __init__(self, connection, sim, scene, backend):
        super().__init__(sim, local_truck=connection.config.seat, tianmen=scene, render_backend=backend)
        self.connection = connection
        self.setWindowTitle(f"Rover · 天门山运输 · 局域网联机 · {connection.config.seat} 车驾驶")
        self.reset_requested.connect(lambda: self.connection.feedback.put("请返回大厅，由房主创建下一轮。"))

    def _transport_action(self, key):
        self._clear_active_input()
        self.connection.request_action("park" if key == Qt.Key.Key_P else "cargo")

    def closeEvent(self, event):
        self.connection.close()
        super().closeEvent(event)


class DeliveryLanSession(QObject):
    finished = Signal()

    def __init__(self, launcher, backend: RenderBackend):
        super().__init__(launcher)
        self.launcher = launcher
        self.backend = backend
        self.connection = None
        self.window = None
        self.result = None
        self.progress = None
        self.invite = None
        self._other_status = None
        self._waiting_for_invite = False
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._poll)

    def open(self) -> None:
        dialog = _RoomDialog(self.launcher)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            self.connection = DeliveryLanConnection(dialog.config, dialog.host_options)
        finally:
            dialog.deleteLater()
        self.progress = QProgressDialog("正在连接房间并验证身份…", "取消", 0, 0, self.launcher)
        self.progress.setWindowTitle("局域网联机")
        self.progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress.setAutoClose(False)
        self.progress.setMinimumDuration(0)
        self.progress.canceled.connect(self.close)
        self.progress.show()
        self.connection.start()
        self.timer.start()

    def _close_progress(self) -> None:
        progress, self.progress = self.progress, None
        if progress is not None:
            progress.canceled.disconnect(self.close)
            progress.close()
            progress.deleteLater()

    def _poll(self) -> None:
        connection = self.connection
        if connection is None:
            return
        if connection.done.is_set():
            error = connection.error
            self.close()
            if error:
                QMessageBox.warning(self.launcher, "房间连接中断", error)
            return
        view = connection.consume_snapshot()
        try:
            if view is not None and self.window is None:
                state = view["state"]
                scene, sim = build_delivery(state["route"], state["difficulty"], ai_truck=None)
                apply_delivery_snapshot(sim, state)
                self._close_progress()
                self.window = _RemoteWindow(connection, sim, scene, self.backend)
                self.window.closed.connect(self._after_window_close)
                self.launcher.hide()
                self.window.show()
                if connection.host is not None:
                    self._waiting_for_invite = True
                    QTimer.singleShot(0, self._show_invite)
            elif view is not None:
                apply_delivery_snapshot(self.window.simulation, view["state"])
        except (KeyError, TypeError, ValueError) as exc:
            self.close()
            QMessageBox.warning(self.launcher, "房间数据校验失败", str(exc))
            return
        window = self.window
        if window is None:
            return
        gpu = window.gpu_view
        if not self._waiting_for_invite and (gpu is None or gpu.draw_seconds > 0.0):
            connection.activate_input()
        sim, seat = window.simulation, connection.config.seat
        if view is not None:
            window._refresh_drive_frame(settled=sim.delivery_result is not None)
            other = "B" if seat == "A" else "A"
            other_state = view["controls"].get(other, {})
            status = "已连接" if other_state.get("connected") else "未连接"
            if other_state.get("fault_latched"):
                status = "保护停车"
            if status != self._other_status:
                self._other_status = status
                window.setWindowTitle(f"Rover · 天门山运输 · 局域网联机 · {seat} 车驾驶 · {other} 车{status}")
        try:
            feedback = connection.feedback.get_nowait()
        except Empty:
            pass
        else:
            try:
                window._transport_feedback = TransportAction(feedback)
            except ValueError:
                notice = "本车暂无有效控制，请检查连接。" if feedback == "control_inactive" else feedback
                window.setWindowTitle(f"Rover · 天门山运输 · 局域网联机 · {seat} 车驾驶 · {notice}")
            window.update()
        if sim.delivery_result is None:
            connection.submit_input(window._driver_input(seat, sim.vehicle(seat).truck))
        elif self.result is None and not window.collision_feedback_active and self.invite is None:
            self.result = DeliveryResultDialog(sim.delivery_result, window)
            self.result.retry_button.hide()
            self.result.setWindowModality(Qt.WindowModality.WindowModal)
            self.result.finished.connect(self.close)
            self.result.show()

    def _after_window_close(self) -> None:
        connection = self.connection
        QTimer.singleShot(0, lambda: self.close() if self.connection is connection else None)

    def _show_invite(self) -> None:
        connection = self.connection
        if self.window is None or connection is None or connection.host is None:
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
        layout.addWidget(QLabel("将加入信息和公开 CA 发给队友。"))
        credentials = QLabel(detail)
        credentials.setTextFormat(Qt.TextFormat.PlainText)
        credentials.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(credentials)
        buttons = QHBoxLayout()
        copy = QPushButton("复制加入信息")
        export = QPushButton("保存公开 CA")
        done = QPushButton("进入驾驶")
        done.setDefault(True)
        for button in (copy, export, done):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(detail))
        export.clicked.connect(lambda: self._export_ca(connection.ca_file))
        done.clicked.connect(invite.accept)
        invite.finished.connect(self._invite_finished)
        invite.show()

    def _invite_finished(self) -> None:
        invite, self.invite = self.invite, None
        self._waiting_for_invite = False
        if invite is not None:
            invite.deleteLater()

    def _export_ca(self, source: Path) -> None:
        target, _ = QFileDialog.getSaveFileName(self.invite, "保存公开 CA", "tianmen-ca.pem", "PEM 证书 (*.pem)")
        if target and Path(target).resolve() != source.resolve():
            try:
                copyfile(source, target)
            except OSError as exc:
                QMessageBox.warning(self.invite, "保存 CA 失败", str(exc))

    def close(self, *, wait: bool = False, notify: bool = True) -> None:
        connection, self.connection = self.connection, None
        if connection is None:
            return
        self.timer.stop()
        self._other_status = None
        self._waiting_for_invite = False
        self._close_progress()
        if self.invite is not None:
            self.invite.close()
        if self.result is not None:
            self.result.finished.disconnect(self.close)
            self.result.close()
            self.result.deleteLater()
            self.result = None
        window, self.window = self.window, None
        if window is not None:
            window.closed.disconnect(self._after_window_close)
            window.close()
            window.deleteLater()
        connection.close(wait=wait)
        if notify:
            self.finished.emit()
