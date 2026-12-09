"""Host or join an authoritative Tianmen delivery room in a local network."""

from os import environ
from pathlib import Path
from queue import Empty
from secrets import token_urlsafe
from shutil import copyfile

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QSpinBox, QVBoxLayout,
)

from rover.core.mountain_traffic import TransportAction
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import _STYLE
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import DEFAULT_LAN_PORT, DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_view import MountainWindow, RenderBackend
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot


class _RoomDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("局域网运输")
        self.setMinimumWidth(475)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + "QLineEdit, QSpinBox { padding: 5px; }")
        self.config = None
        self.host_options = None
        self.mode = QComboBox()
        self.mode.addItem("创建房间", True)
        self.mode.addItem("按地址加入", False)
        self.address = QComboBox()
        self.address.setEditable(True)
        self.address.lineEdit().setPlaceholderText("房主在局域网中的 IPv4 地址")
        for entry in QNetworkInterface.allAddresses():
            if entry.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not entry.isLoopback():
                self.address.addItem(entry.toString())
        if self.address.count() != 1:
            self.address.setEditText("")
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
        for label, widget in (("操作", self.mode), ("房主 IPv4", self.address), ("房间基准端口", self.port),
                              ("驾驶座位", self.seat), ("座位凭据", self.credential)):
            self.form.addRow(label, widget)
        self.form.addRow("公开 CA 证书", ca_path)
        self.form.addRow("", self.reset_fault)
        self.details = QLabel(objectName="details", wordWrap=True)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color: #ffc77f")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("连接")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(self.details)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self._update_mode)
        self._update_mode()

    def _update_mode(self) -> None:
        hosting = self.mode.currentData()
        for row in (4, 5, 6):
            self.form.setRowVisible(row, not hosting)
        lobby = self.parent()
        if hosting:
            self.details.setText(f"{lobby.route_input.currentText()} · {lobby.difficulty_input.currentText()}\n"
                                 "房间建立后，向另一位驾驶员发放加入信息与公开 CA。")
        else:
            self.address.setEditText("")
            self.details.setText("限同一局域网。路线和难度由房主设定。")
        self.error.clear()

    def _browse_ca(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择房主的公开 CA", filter="证书文件 (*.pem *.crt);;所有文件 (*)")
        if path:
            self.ca.setText(path)

    def _connect(self) -> None:
        hosting = self.mode.currentData()
        try:
            ca_file = None if hosting else Path(self.ca.text().strip())
            if ca_file is not None and not ca_file.is_file():
                raise ValueError("请选择房主发来的公开 CA 证书。")
            self.config = DeliveryLanConfig(
                self.address.currentText().strip(), self.port.value(), self.seat.currentData(), ca_file,
                token_urlsafe(18) if hosting else self.credential.text(), not hosting and self.reset_fault.isChecked(),
            )
            if hosting:
                root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
                configured = environ.get("ROVER_TIANMEN_CERTIFICATE_STORE")
                store = Path(configured) if configured else Path(root) / "Rover" / "Tianmen" / "certificates"
                if not store.is_absolute():
                    raise ValueError("ROVER_TIANMEN_CERTIFICATE_STORE 请填写证书存储绝对路径。")
                lobby = self.parent()
                self.host_options = DeliveryLanHost(lobby.route_input.currentData(),
                                                     lobby.difficulty_input.currentData(),
                                                     store,
                                                     token_urlsafe(18))
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class _RemoteWindow(MountainWindow):
    closed = Signal()

    def __init__(self, connection, sim, scene, backend):
        super().__init__(sim, local_truck=connection.config.seat, tianmen=scene, render_backend=backend)
        self.connection = connection
        self.reset_requested.connect(lambda: self.connection.feedback.put("请返回大厅，由房主创建下一轮。"))

    def _transport_action(self, key):
        self._clear_active_input()
        self.connection.request_action("park" if key == Qt.Key.Key_P else "cargo")

    def closeEvent(self, event):
        self.connection.close()
        super().closeEvent(event)
        self.closed.emit()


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
        self.progress.setWindowTitle("局域网运输")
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
                window.setWindowTitle(f"Rover · 天门山局域网运输 · {seat} 车驾驶 · {other} 车{status}")
        try:
            feedback = connection.feedback.get_nowait()
        except Empty:
            pass
        else:
            try:
                window._transport_feedback = TransportAction(feedback)
            except ValueError:
                notice = "本车暂无有效控制，请检查连接。" if feedback == "control_inactive" else feedback
                window.setWindowTitle(f"Rover · {seat} 车驾驶 · {notice}")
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
        QTimer.singleShot(0, self.close)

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
