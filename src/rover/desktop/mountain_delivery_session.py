"""Run a Tianmen lobby and present one result for each shared simulation."""

import sys

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication

from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_view import MountainWindow, RenderBackend, show_two_truck_windows


class DeliverySession(QObject):
    def __init__(self, app: QApplication, *, animate: bool = True, render_backend: RenderBackend = "software") -> None:
        super().__init__(app)
        self._app = app
        self._animate = animate
        self._render_backend = render_backend
        self.launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.launcher.accepted.connect(self._start_drive)
        self.launcher.lan_button.clicked.connect(self._open_lan)
        self._lan = None
        self.launcher.rejected.connect(app.quit)
        self.drive = None
        self.result_dialog = None
        self._result_timer = QTimer(self)
        self._result_timer.setInterval(100)
        self._result_timer.timeout.connect(self.show_result_if_ready)

    def _open_lan(self) -> None:
        if self._lan is None:
            from rover.desktop.mountain_lan_session import DeliveryLanSession

            self._lan = DeliveryLanSession(self.launcher, self._render_backend)
            self._lan.finished.connect(self._show_lobby)
        self._lan.open()

    def _start_drive(self) -> None:
        choice = self.launcher.choice
        if choice is None or self.drive is not None:
            return
        scene, simulation = build_delivery(choice.route, choice.difficulty, choice.ai_truck)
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
        self.result_dialog = DeliveryResultDialog(result, parent)
        self.result_dialog.finished.connect(self._finish_result)
        self.result_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.result_dialog.show()

    def _finish_result(self) -> None:
        dialog = self.result_dialog
        self.result_dialog = None
        dialog.deleteLater()
        if dialog.action == "retry":
            self.drive.reset()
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
