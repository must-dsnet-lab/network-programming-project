"""Non-blocking driving menu shared by the lightweight delivery views."""

from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import _DIFFICULTIES, _STYLE
from rover.desktop.tianmen_focus import install_menu_focus


class DriveMenu(QDialog):
    """Collect intent only. The owning window controls the clock or LAN seat."""

    def __init__(self, parent: QWidget, *, seat: str, route: str, difficulty: str,
                 dual: bool = False, online: bool = False) -> None:
        super().__init__(parent)
        self._online = online
        self._dual = dual
        self.action: Literal["resume", "retry", "leave"] = "resume"
        self._page = "menu"
        self.setWindowTitle("天门山运输")
        self.setMinimumWidth(410)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + """
            QPushButton { min-height: 25px; }
            QLabel#driveStatus { background: #203437; padding: 12px; border-radius: 6px; color: #edfaf3; }
        """)
        self.setWindowModality(Qt.WindowModality.ApplicationModal if dual else Qt.WindowModality.WindowModal)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(10)
        mode = "局域网联机" if online else "同机双人" if dual else "单人运输"
        layout.addWidget(QLabel(f"天门山运输　/　{mode}", objectName="modeDescription"))
        self.title = QLabel()
        self.title.setFont(desktop_font(24, bold=True))
        layout.addWidget(self.title)
        status = QLabel(f"{route} · {_DIFFICULTIES.get(difficulty, difficulty)}难度　　　{seat} 车驾驶",
                        objectName="driveStatus")
        status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(status)
        self.message = QLabel(objectName="modeDescription", wordWrap=True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        layout.addStretch(1)
        self.resume_button = QPushButton("继续驾驶", objectName="primary")
        self.action_button = QPushButton("房间信息" if online else "重新开始")
        self.guide_button = QPushButton("按键说明")
        self.leave_button = QPushButton("暂时离开房间" if online else "结束本局")
        self._menu_buttons = (self.resume_button, self.action_button, self.guide_button, self.leave_button)
        for button in self._menu_buttons:
            layout.addWidget(button)
        actions = QHBoxLayout()
        self.back_button = QPushButton()
        self.confirm_button = QPushButton(objectName="primary")
        for button in (self.back_button, self.confirm_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.resume_button.clicked.connect(self.reject)
        self.action_button.clicked.connect(lambda: self._show("info" if online else "retry"))
        self.leave_button.clicked.connect(lambda: self._show("leave"))
        self.guide_button.clicked.connect(self._open_guide)
        self.back_button.clicked.connect(lambda: self._show("menu"))
        self.confirm_button.clicked.connect(self._confirm)
        if online:
            parent.windowTitleChanged.connect(self._refresh_room)
        install_menu_focus(self)
        self._show("menu")

    def _show(self, page: str) -> None:
        self._page = page
        confirming = page in ("retry", "leave")
        for button in self._menu_buttons:
            button.setVisible(page == "menu")
        self.back_button.setVisible(page != "menu")
        self.back_button.setText("取消" if confirming else "返回菜单")
        self.confirm_button.setVisible(confirming)
        if page == "menu":
            self.title.setText("联机菜单" if self._online else "运输已暂停")
            self.message.setText(
                "本车制动，停稳后驻车。队友可继续驾驶，房间计时继续。" if self._online else
                "两扇窗口与本局计时已同步暂停。" if self._dual else "本车、AI 与本局计时已暂停。"
            )
            self.resume_button.setFocus()
        elif page == "info":
            self.title.setText("房间信息")
            self._refresh_room()
        elif page == "retry":
            self.title.setText("重新开始？")
            self.message.setText("沿用本局的路线、难度和驾驶位。"
                                 + ("两扇窗口一起重开。" if self._dual else "本局进度将清空。"))
            self.confirm_button.setText("确认重开")
        elif page == "leave":
            self.title.setText("暂时离开房间？" if self._online else "结束本局？")
            self.message.setText(
                "离席后 AI 接管本车。双方都离席时本局中止，不能再返回。" if self._online else
                "本局进度将清空，未完成的任务不会计为成功。"
            )
            self.confirm_button.setText("确认离席" if self._online else "返回主菜单")
        if page != "menu":
            self.back_button.setFocus()

    def _refresh_room(self) -> None:
        if self._page == "info":
            window = self.parentWidget()
            self.message.setText(f"{window.room_title}\n{window.peer_status}")

    def _open_guide(self) -> None:
        from rover.desktop.tianmen_settings import show_key_guide

        show_key_guide(self, edition="pyside6")

    def ask_restart(self) -> None:
        if not self._online:
            self._show("retry")

    def _confirm(self) -> None:
        if self._page in ("leave", "retry"):
            self.action = self._page
            self.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.focusNextPrevChild(key == Qt.Key.Key_Down)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            button = self.focusWidget()
            if not event.isAutoRepeat() and isinstance(button, QPushButton):
                button.click()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            if not event.isAutoRepeat():
                if self._page == "menu":
                    self.reject()
                else:
                    self._show("menu")
            event.accept()
            return
        super().keyPressEvent(event)
