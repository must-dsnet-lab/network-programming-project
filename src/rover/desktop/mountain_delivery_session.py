"""Run a Tianmen lobby and present one result for each shared simulation."""

from pathlib import Path
import sqlite3
import sys
from threading import Thread
from uuid import uuid4

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel

from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_view import MountainWindow, RenderBackend, show_two_truck_windows
from rover.desktop.tianmen_local_history import LocalDeliveryHistory, LocalHistoryDialog, local_history_path


class DeliverySession(QObject):
    _history_saved = Signal(str, bool, bool)

    def __init__(
        self, app: QApplication, *, animate: bool = True, render_backend: RenderBackend = "software",
        history_path: Path | None = None,
    ) -> None:
        super().__init__(app)
        self._app = app
        self._animate = animate
        self._render_backend = render_backend
        self.launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.launcher.accepted.connect(self._start_drive)
        self.launcher.lan_button.clicked.connect(self._open_lan)
        self.launcher.history_button.clicked.connect(self._show_history)
        self._lan = None
        self.launcher.rejected.connect(app.quit)
        self.drive = None
        self.result_dialog = None
        self.history_dialog: LocalHistoryDialog | None = None
        self.history_status = ""
        self._history = LocalDeliveryHistory(history_path if history_path is not None else local_history_path())
        self._history_match_id: str | None = None
        self._history_saved.connect(self._complete_history_save, Qt.ConnectionType.QueuedConnection)
        self._result_timer = QTimer(self)
        self._result_timer.setInterval(100)
        self._result_timer.timeout.connect(self.show_result_if_ready)

    def _open_lan(self) -> None:
        if self._lan is None:
            from rover.desktop.mountain_lan_session import DeliveryLanSession

            self._lan = DeliveryLanSession(self.launcher, self._render_backend)
            self._lan.finished.connect(self._show_lobby)
        self._lan.open()

    def _show_history(self) -> None:
        if self.history_dialog is None:
            dialog = LocalHistoryDialog(self._history, self.launcher)
            self.history_dialog = dialog
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            dialog.finished.connect(self._close_history)
            dialog.show()

    def _close_history(self) -> None:
        dialog, self.history_dialog = self.history_dialog, None
        if dialog is not None:
            dialog.deleteLater()

    def _start_history_attempt(self) -> None:
        self._history_match_id = uuid4().hex
        self.history_status = ""

    def _save_local_result(self) -> None:
        match_id = self._history_match_id
        choice = self.launcher.choice
        if match_id is None or choice is None or self.drive is None or self.history_status:
            return
        result = self.drive.simulation.delivery_result
        if result is None:
            return
        self.history_status = "本机记录保存中…"
        history = self._history
        notify = self._history_saved

        def save() -> None:
            csv_refreshed = False
            try:
                csv_refreshed = history.record_with_retry(match_id, choice, result)
            except (OSError, sqlite3.Error):
                succeeded = False
            else:
                succeeded = True
            try:
                notify.emit(match_id, succeeded, csv_refreshed)
            except RuntimeError:
                # A pending write can finish after the desktop session closes.
                pass

        Thread(target=save, name="tianmen-local-history", daemon=False).start()

    def _complete_history_save(self, match_id: str, succeeded: bool, csv_refreshed: bool) -> None:
        if succeeded:
            status = (
                "已保存到本机记录。" if csv_refreshed else
                "已保存到本机记录。CSV 暂未更新，可关闭占用文件后再从本机记录打开 CSV。"
            )
        else:
            status = "本机记录保存失败。请检查记录目录是否可写，以及数据库是否被占用。"
            self.launcher.history_button.setText("本机记录 · 有结算保存失败")
            self.launcher.history_button.setToolTip(status)
        if match_id == self._history_match_id:
            self.history_status = status
            if self.result_dialog is not None:
                self.result_dialog.findChild(QLabel, "localHistoryStatus").setText(status)

    def _start_drive(self) -> None:
        choice = self.launcher.choice
        if choice is None or self.drive is not None:
            return
        scene, simulation = build_delivery(choice.route, choice.difficulty, choice.ai_truck)
        self._start_history_attempt()
        if choice.two_windows:
            self.drive = show_two_truck_windows(
                simulation, tianmen=scene, focus_truck=choice.host_truck, animate=self._animate,
                render_backend=self._render_backend,
            )
        else:
            self.drive = MountainWindow(simulation, tianmen=scene, animate=self._animate,
                                        render_backend=self._render_backend)
            self.drive.show()
        for window in self._windows():
            window.closed.connect(self._on_drive_window_closed)
        self._result_timer.start()

    def _windows(self) -> tuple[MountainWindow, ...]:
        if self.drive is None:
            return ()
        if isinstance(self.drive, MountainWindow):
            return (self.drive,)
        return self.drive.windows

    def show_result_if_ready(self) -> None:
        if self.drive is None or self.result_dialog is not None:
            return
        result = self.drive.simulation.delivery_result
        if result is None:
            return
        windows = self._windows()
        if any(window.isVisible() and window.collision_feedback_active for window in windows):
            return
        parent = next((window for window in windows if window.isActiveWindow()), None)
        if parent is None:
            parent = next((window for window in windows if window.isVisible()), None)
        if parent is None:
            return
        self._result_timer.stop()
        self._save_local_result()
        self.result_dialog = DeliveryResultDialog(result, parent)
        if self.history_status:
            layout = self.result_dialog.layout()
            label = QLabel(self.history_status, objectName="localHistoryStatus", wordWrap=True)
            layout.insertWidget(layout.count() - 1, label)
        self.result_dialog.finished.connect(self._finish_result)
        self.result_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.result_dialog.show()

    def _finish_result(self) -> None:
        dialog = self.result_dialog
        self.result_dialog = None
        dialog.deleteLater()
        if dialog.action == "retry":
            self.drive.reset()
            self._start_history_attempt()
            for window in self._windows():
                if not window.isVisible():
                    window.show()
            self._result_timer.start()
        else:
            self._close_drive()
            self._show_lobby()

    def _show_lobby(self) -> None:
        self.launcher.prepare_setup()
        self.launcher.show()

    def _on_drive_window_closed(self) -> None:
        closing_drive = self.drive
        if closing_drive is not None:
            QTimer.singleShot(0, lambda: self._return_from_closed_drive(closing_drive))

    def _return_from_closed_drive(self, closing_drive) -> None:
        if self.drive is closing_drive and not any(window.isVisible() for window in self._windows()):
            self._close_result()
            self._close_drive()
            self._show_lobby()

    def _close_drive(self) -> None:
        self._result_timer.stop()
        self._save_local_result()
        self._history_match_id = None
        drive = self.drive
        for window in self._windows():
            window.closed.disconnect(self._on_drive_window_closed)
        self.drive = None
        if drive is not None:
            drive.close()
            drive.deleteLater()

    def _close_result(self) -> None:
        result, self.result_dialog = self.result_dialog, None
        if result is not None:
            result.finished.disconnect(self._finish_result)
            result.close()
            result.deleteLater()

    def dispose(self) -> None:
        if self._lan is not None:
            self._lan.close(wait=True, notify=False)
        self._close_result()
        self._close_drive()
        if self.history_dialog is not None:
            self.history_dialog.close()
        self.launcher.rejected.disconnect(self._app.quit)
        self.launcher.close()
        self.launcher.deleteLater()
        self.deleteLater()


def run_delivery_app(*, render_backend: RenderBackend = "auto") -> int:
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    session = DeliverySession(app, render_backend=render_backend)
    session.launcher.show()
    try:
        return app.exec()
    finally:
        session.dispose()
        # Destroy the OpenGL widgets while QApplication still owns their contexts.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
