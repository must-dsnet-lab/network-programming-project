"""Route, difficulty, and local seat selection for the mountain delivery."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from rover.core.mountain_traffic import TruckId
from rover.desktop.appearance import desktop_font

if TYPE_CHECKING:
    from rover.core.tianmen_delivery import DeliveryRoute


_DIFFICULTIES = {"easy": "简单", "normal": "普通", "hard": "困难"}
_STYLE = """
QDialog { background: #142224; }
QLabel { color: #e8eddf; }
QLabel#modeDescription { color: #bbcdc4; }
QPushButton#modeChoice { padding: 12px 16px; text-align: left; font-weight: 700; }
QPushButton#modeChoice:hover, QPushButton:checked { background: #45645b; }
QLabel#details { color: #bbcdc4; background: #203235; padding: 11px; border-radius: 6px; }
QComboBox, QPushButton { background: #203235; color: #edf1e7; padding: 6px 12px;
    border: 1px solid #526660; border-radius: 5px; }
QComboBox:focus, QPushButton:focus { border-color: #d6aa66; }
QComboBox:drop-down { width: 29px; }
QComboBox QAbstractItemView { background: #203235; color: #edf1e7;
    selection-background-color: #45645b; }
QPushButton#primary { background: #d6aa66; color: #182327; border-color: #d6aa66; font-weight: 700; }
QPushButton#primary:hover { background: #ebc68b; }
QPushButton#primary:focus { border: 2px solid #f2d7ad; }
"""


@dataclass(frozen=True)
class DeliveryChoice:
    route: str
    difficulty: str
    ai_truck: TruckId | None
    host_truck: TruckId = "A"

    @property
    def two_windows(self) -> bool:
        return self.ai_truck is None


@dataclass(frozen=True)
class ObserverSeat:
    room_id: str
    status: Literal["reserved"] = "reserved"


class DeliveryLaunchDialog(QDialog):
    def __init__(self, routes: "Sequence[DeliveryRoute]") -> None:
        super().__init__()
        self.setWindowTitle("天门山双车运输")
        self.setMinimumWidth(450)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE)
        self.choice: DeliveryChoice | None = None
        self._rooms: dict[str, DeliveryChoice] = {}
        self._routes = {route.key: route for route in routes}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(15)
        title = QLabel("天门山双车运输")
        title.setFont(desktop_font(23, bold=True))
        layout.addWidget(title)
        self._pages = QStackedWidget()
        layout.addWidget(self._pages)

        self._home = QWidget()
        home_layout = QVBoxLayout(self._home)
        home_layout.setContentsMargins(0, 0, 0, 0)
        home_layout.setSpacing(9)
        home_layout.addStretch(1)
        self.local_button = QPushButton("本机驾驶", objectName="modeChoice")
        self.local_button.clicked.connect(self._show_local_setup)
        self.lan_button = QPushButton("局域网联机", objectName="modeChoice")
        for button, description in (
            (self.local_button, "离线运行。单人带 AI，或在这台电脑上打开两个驾驶窗口。"),
            (self.lan_button, "两台电脑各开一辆车。一位真人创建房间，另一位加入。"),
        ):
            home_layout.addWidget(button)
            home_layout.addWidget(QLabel(description, objectName="modeDescription", wordWrap=True))
            home_layout.addSpacing(6)
        home_layout.addStretch(1)
        self._pages.addWidget(self._home)

        self._local_setup = QWidget()
        setup_layout = QVBoxLayout(self._local_setup)
        setup_layout.setContentsMargins(0, 0, 0, 0)
        setup_layout.setSpacing(13)
        local_title = QLabel("本机驾驶 · 离线")
        local_title.setFont(desktop_font(17, bold=True))
        setup_layout.addWidget(local_title)
        form = QFormLayout()
        form.setSpacing(9)
        self.route_input = QComboBox()
        for route in routes:
            self.route_input.addItem(route.label, route.key)
        form.addRow("路线", self.route_input)
        self.difficulty_input = QComboBox()
        for key, label in _DIFFICULTIES.items():
            self.difficulty_input.addItem(label, key)
        self.difficulty_input.setCurrentIndex(self.difficulty_input.findData("normal"))
        form.addRow("难度", self.difficulty_input)
        self.role_input = QComboBox()
        self.role_input.addItem("单人 A · AI 驾驶 B", "A")
        self.role_input.addItem("单人 B · AI 驾驶 A", "B")
        self.role_input.addItem("同机双窗 · 这台电脑开 A 和 B", "AB")
        form.addRow("玩法", self.role_input)
        self.host_input = QComboBox()
        self.host_input.addItem("A 车", "A")
        self.host_input.addItem("B 车", "B")
        form.addRow("起始窗口", self.host_input)
        self._host_label = form.labelForField(self.host_input)
        setup_layout.addLayout(form)

        self.route_details = QLabel(objectName="details", wordWrap=True)
        setup_layout.addWidget(self.route_details)
        setup_layout.addStretch(1)
        setup_actions = QHBoxLayout()
        self.mode_back_button = QPushButton("返回模式选择")
        self.mode_back_button.clicked.connect(self.prepare_setup)
        self.room_list_button = QPushButton("本次双窗配置")
        self.room_list_button.clicked.connect(self._show_rooms)
        self.continue_button = QPushButton(objectName="primary")
        self.continue_button.setDefault(True)
        self.continue_button.clicked.connect(self._continue)
        setup_actions.addWidget(self.mode_back_button)
        setup_actions.addWidget(self.room_list_button)
        setup_actions.addStretch()
        setup_actions.addWidget(self.continue_button)
        setup_layout.addLayout(setup_actions)
        self._pages.addWidget(self._local_setup)

        self._local_presets = QWidget()
        room_layout = QVBoxLayout(self._local_presets)
        room_layout.setContentsMargins(0, 0, 0, 0)
        room_layout.setSpacing(13)
        status = QLabel("本机双窗配置 · 离线")
        status.setFont(desktop_font(17, bold=True))
        room_layout.addWidget(status)
        room_form = QFormLayout()
        self.room_input = QComboBox(objectName="roomSelection")
        self.room_input.currentIndexChanged.connect(self._update_room)
        room_form.addRow("配置", self.room_input)
        room_layout.addLayout(room_form)
        self.room_details = QLabel(objectName="details", wordWrap=True)
        room_layout.addWidget(self.room_details)
        room_layout.addStretch(1)
        room_actions = QHBoxLayout()
        self.back_button = QPushButton("返回本机设置")
        self.back_button.clicked.connect(self._show_local_setup)
        self.join_button = QPushButton("启动同机双窗", objectName="primary")
        self.join_button.clicked.connect(self._join)
        room_actions.addStretch()
        room_actions.addWidget(self.back_button)
        room_actions.addWidget(self.join_button)
        room_layout.addLayout(room_actions)
        self._pages.addWidget(self._local_presets)

        self.route_input.currentIndexChanged.connect(self._update_route_details)
        self.role_input.currentIndexChanged.connect(self._update_role)
        self._update_route_details()
        self._update_role()
        self.prepare_setup()

    def _update_route_details(self) -> None:
        route = self._routes[self.route_input.currentData()]
        bay = "会在固定会车湾让行。" if route.bay_center_m is not None else "可在可通行路段交错。"
        self.route_details.setText(
            f"{route.start_label} 至山顶工点   ·   约 {route.length_m / 1000:.2f} 公里\nA 上山，B 下山。{bay}"
        )

    def _update_role(self) -> None:
        shared = self.role_input.currentData() == "AB"
        self.host_input.setVisible(shared)
        self._host_label.setVisible(shared)
        self.continue_button.setText("启动同机双窗" if shared else "开始运输")
        self.room_list_button.setVisible(shared and bool(self._rooms))

    def _continue(self) -> None:
        route = self.route_input.currentData()
        difficulty = self.difficulty_input.currentData()
        role = self.role_input.currentData()
        if role == "AB":
            self.choice = DeliveryChoice(route, difficulty, None, self.host_input.currentData())
            self._remember_local_setup(self.choice)
        else:
            self.choice = DeliveryChoice(route, difficulty, "B" if role == "A" else "A", role)
        self.accept()

    def _remember_local_setup(self, choice: DeliveryChoice) -> None:
        room_id = next((key for key, remembered in self._rooms.items() if remembered == choice), None)
        if room_id is None:
            room_id = uuid4().hex
            self._rooms[room_id] = choice
            route = self._routes[choice.route]
            self.room_input.addItem(
                f"{route.label} · {_DIFFICULTIES[choice.difficulty]} · {choice.host_truck} 车窗口优先", room_id,
            )
        self.room_input.setCurrentIndex(self.room_input.findData(room_id))
        self._update_role()

    def _show_rooms(self) -> None:
        self._pages.setCurrentWidget(self._local_presets)
        self.join_button.setDefault(True)
        focus = self.room_input if self.room_input.count() > 1 else self.join_button
        focus.setFocus()

    def _update_room(self) -> None:
        room = self._rooms.get(self.room_input.currentData())
        self.join_button.setEnabled(room is not None)
        if room is None:
            self.room_details.clear()
            return
        route = self._routes[room.route]
        self.room_details.setText(
            f"{route.label} · {_DIFFICULTIES[room.difficulty]}\n"
            f"{route.start_label} 至山顶工点，约 {route.length_m / 1000:.2f} 公里\n"
            f"在这台电脑打开 A、B 两个窗口，优先聚焦 {room.host_truck} 车。"
        )

    def _show_local_setup(self) -> None:
        self._pages.setCurrentWidget(self._local_setup)
        self.continue_button.setDefault(True)
        self.route_input.setFocus()

    def prepare_setup(self) -> None:
        """Return to mode selection with local setup history intact."""
        self.choice = None
        self._pages.setCurrentWidget(self._home)
        self.local_button.setDefault(True)
        self.local_button.setFocus()

    def join_room(self, room_id: str) -> DeliveryChoice | None:
        """Resolve the chosen local room for the same-process driving preview."""
        return self._rooms.get(room_id)

    def request_observer_join(self, room_id: str) -> ObserverSeat | None:
        """Expose the observer entry without assigning any driving seat."""
        return ObserverSeat(room_id) if room_id in self._rooms else None

    def _join(self) -> None:
        choice = self.join_room(self.room_input.currentData())
        if choice is not None:
            self.choice = choice
            self.accept()
