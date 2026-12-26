"""Run a Tianmen lobby and present one result for each shared simulation."""

from collections.abc import Callable
import logging
import os
from pathlib import Path
import sqlite3
import sys
from threading import Event, Thread
from uuid import uuid4

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from rover.core.mountain_traffic import DeliveryResult
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_view import MountainWindow, RenderBackend, show_two_truck_windows
from rover.desktop.tianmen_local_history import LocalDeliveryHistory, LocalHistoryDialog, local_history_path


class DeliverySession(QObject):
    _history_saved = Signal(str, bool, bool)
    _ue_finished = Signal(object, object, str)

    def __init__(
        self, app: QApplication, *, animate: bool = True, render_backend: RenderBackend = "software",
        history_path: Path | None = None,
        ue_runner: Callable[..., DeliveryResult | None] | None = None,
        edition: str | None = None,
    ) -> None:
        super().__init__(app)
        self._app = app
        self._animate = animate
        self._render_backend = render_backend
        self.edition = edition
        self._inherited_ue_settings = {
            name: os.environ.get(name)
            for name in ("ROVER_TIANMEN_PRESET", "ROVER_TIANMEN_VOLUME")
        } if edition == "ue5" else {}
        self._renderer_override = render_backend
        if edition is None:
            # Retain the combined launcher for earlier API clients and QA tools.
            self.launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
            self.launcher.ue_button.clicked.connect(self._start_ue)
        else:
            from rover.desktop.tianmen_menu import TransportMenu

            self.launcher = TransportMenu(DELIVERY_ROUTES, edition)
            self.launcher.ue_requested.connect(self._start_ue)
            self.launcher.account_button.clicked.connect(lambda: self._open_lan("account"))
            self.launcher.settings_applied.connect(self._apply_settings)
            self._apply_settings()
        self.launcher.accepted.connect(self._start_drive)
        self.launcher.ue_stop_button.clicked.connect(self._stop_ue)
        self._ue_runner = ue_runner
        self._ue_stop: Event | None = None
        self._ue_finished.connect(self._finish_ue, Qt.ConnectionType.QueuedConnection)
        self.launcher.lan_button.clicked.connect(lambda: self._open_lan("room"))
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

    def _apply_settings(self) -> None:
        from rover.desktop.tianmen_settings import load_settings

        preset, volume = load_settings(self.edition)
        if self.edition == "ue5":
            # Only the launcher process and its children inherit these overrides.
            os.environ["ROVER_TIANMEN_PRESET"] = preset
            os.environ["ROVER_TIANMEN_VOLUME"] = str(volume)
        elif self._renderer_override == "auto":
            self._render_backend = preset

    def _start_ue(self) -> None:
        if self._ue_stop is not None or self.drive is not None or self.result_dialog is not None:
            return
        choice = self.launcher.show_ue_drive()
        self._start_history_attempt()
        self._ue_stop = stop = Event()
        notify = self._ue_finished
        runner = self._ue_runner

        def drive() -> None:
            result, error = None, ""
            try:
                if choice.two_windows:
                    from rover.desktop.tianmen_ue_dual import run_ue_dual

                    options = {"focus_truck": "B"} if choice.host_truck == "B" else {}
                    result = run_ue_dual(stop, route=choice.route, difficulty=choice.difficulty, **options)
                elif runner is None:
                    from rover.desktop.tianmen_ue_process import run_ue_delivery

                    result = run_ue_delivery(stop, player=choice.host_truck, route=choice.route,
                                             difficulty=choice.difficulty)
                else:
                    # Older injected runners accept only a stop event or a non-default seat.
                    options = {}
                    if choice.host_truck != "A":
                        options["player"] = choice.host_truck
                    if choice.route != "short":
                        options["route"] = choice.route
                    if choice.difficulty != "normal":
                        options["difficulty"] = choice.difficulty
                    result = runner(stop, **options)
            except RuntimeError as exc:
                error = str(exc) or "无法启动 UE5 试驾。"
            except Exception as exc:
                # An unexpected worker failure must not strand the lobby in its active page.
                logging.getLogger(__name__).error("UE5 delivery worker failed (%s)", type(exc).__name__)
                error = "UE5 试驾异常中断，请重试。"
            try:
                notify.emit(stop, result, error)
            except RuntimeError:
                # The main window was closed while the UE process was exiting.
                pass

        Thread(target=drive, name="tianmen-ue-delivery", daemon=False).start()

    def _stop_ue(self) -> None:
        if self._ue_stop is not None:
            self._ue_stop.set()
            self.launcher.ue_stop_button.setText("正在结束试驾…")
            self.launcher.ue_stop_button.setEnabled(False)

    def _finish_ue(self, stop: Event, result: DeliveryResult | None, error: str) -> None:
        if self._ue_stop is not stop:
            return
        self._ue_stop = None
        if result is None:
            self._history_match_id = None
            self._show_lobby()
            if error and not stop.is_set():
                self.launcher.ue_error.setText(error)
                self.launcher.ue_error.show()
            return
        if self.launcher.isMinimized():
            self._present_launcher()
        self._show_result(result, self.launcher)

    def _open_lan(self, target: str = "room") -> None:
        if self._lan is None:
            from rover.desktop.mountain_lan_session import DeliveryLanSession

            self._lan = DeliveryLanSession(self.launcher, self._render_backend)
            self._lan.finished.connect(self._show_lobby)
        self._lan.backend = self._render_backend
        self._lan.open(target)

    def _show_history(self) -> None:
        if self.history_dialog is None:
            dialog = LocalHistoryDialog(self._history, self.launcher)
            self.history_dialog = dialog
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            dialog.finished.connect(self._close_history)
            if self.edition:
                dialog.online_requested.connect(lambda: self._open_lan("history"))
            dialog.show()

    def _close_history(self) -> None:
        dialog, self.history_dialog = self.history_dialog, None
        if dialog is not None:
            dialog.deleteLater()

    def _start_history_attempt(self) -> None:
        self._history_match_id = uuid4().hex
        self.history_status = ""

    def _save_local_result(self, result: DeliveryResult | None) -> None:
        match_id = self._history_match_id
        choice = self.launcher.choice
        if match_id is None or choice is None or result is None or self.history_status:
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
        self._show_result(result, parent)

    def _show_result(self, result: DeliveryResult, parent: QWidget) -> None:
        self._save_local_result(result)
        self.result_dialog = DeliveryResultDialog(result, parent)
        layout = self.result_dialog.layout()
        choice = self.launcher.choice
        if self.edition and choice is not None:
            self.result_dialog.set_local_mode(choice)
        elif parent is self.launcher and choice is not None:
            seats = ("同机双窗 · A 车与 B 车均由玩家驾驶" if choice.two_windows else
                     f"你驾驶 {choice.host_truck} 车　·　AI 驾驶 {choice.ai_truck} 车")
            layout.insertWidget(1, QLabel(
                f"{seats}　·　{choice.difficulty_label}",
                objectName="modeDescription", wordWrap=True,
            ))
        if self.history_status:
            label = QLabel(self.history_status, objectName="localHistoryStatus", wordWrap=True)
            layout.insertWidget(layout.count() - 1, label)
        self.result_dialog.finished.connect(self._finish_result)
        self.result_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.result_dialog.show()

    def _finish_result(self) -> None:
        dialog = self.result_dialog
        self.result_dialog = None
        dialog.deleteLater()
        if self.drive is None:
            # The UE child has exited. A retry needs a new process and match ID.
            self._history_match_id = None
            if dialog.action == "retry":
                self._start_ue()
            else:
                self._show_lobby()
        elif dialog.action == "retry":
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
        if self.edition and self._lan:
            self.launcher.account_button.setText("联机账号　│　" + (self._lan.account_name or "未登录"))
        self.launcher.prepare_setup()
        self._present_launcher()

    def _present_launcher(self) -> None:
        if self.edition == "ue5":
            # On Windows a pending restore from minimized can undo showFullScreen.
            if self.launcher.isMinimized():
                self.launcher.setWindowState(self.launcher.windowState() & ~Qt.WindowState.WindowMinimized)
            # Pre-position the dialog so Qt does not centre its previous windowed
            # geometry in the work area before the first fullscreen resize.
            self.launcher.setGeometry(self.launcher.screen().geometry())
            self.launcher.showFullScreen()
            self.launcher.raise_()
            self.launcher.activateWindow()
        elif self.launcher.isMinimized():
            self.launcher.showNormal()
        else:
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
        if self.drive is not None:
            self._save_local_result(self.drive.simulation.delivery_result)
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
        if self.edition:
            self.launcher.stop_backdrop()
        if self._ue_stop is not None:
            self._ue_stop.set()
            self._ue_stop = None
        if self._lan is not None:
            self._lan.close(wait=True, notify=False)
        for name, value in self._inherited_ue_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self._close_result()
        self._close_drive()
        if self.history_dialog is not None:
            self.history_dialog.close()
        self.launcher.rejected.disconnect(self._app.quit)
        self.launcher.close()
        self.launcher.deleteLater()
        self.deleteLater()


def run_delivery_app(*, render_backend: RenderBackend = "auto", edition: str = "pyside6") -> int:
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    session = DeliverySession(app, render_backend=render_backend, edition=edition)
    session._present_launcher()
    try:
        return app.exec()
    finally:
        session.dispose()
        # Destroy the OpenGL widgets while QApplication still owns their contexts.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
