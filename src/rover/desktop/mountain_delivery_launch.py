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
    bay_practice: bool = False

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

        setup = QWidget()
        setup_layout = QVBoxLayout(setup)
        setup_layout.setContentsMargins(0, 0, 0, 0)
        setup_layout.setSpacing(13)
        form = QFormLayout()
        form.setSpacing(9)
        self.route_input = QComboBox()
        for route in routes:
            self.route_input.addItem(route.label, route.key)
        form.addRow("路线", self.route_input)
        self.mode_input = QComboBox()
        self.mode_input.addItem("完整运输", False)
        self.mode_input.addItem("会车练习", True)
        form.addRow("玩法", self.mode_input)
        self.difficulty_input = QComboBox()
        for key, label in _DIFFICULTIES.items():
            self.difficulty_input.addItem(label, key)
        self.difficulty_input.setCurrentIndex(self.difficulty_input.findData("normal"))
        form.addRow("难度", self.difficulty_input)
        self.role_input = QComboBox()
        self.role_input.addItem("单人 A · AI 驾驶 B", "A")
        self.role_input.addItem("单人 B · AI 驾驶 A", "B")
        self.role_input.addItem("A / B 双人 · 同机双窗口", "AB")
        form.addRow("角色", self.role_input)
        self.host_input = QComboBox()
        self.host_input.addItem("A 车", "A")
        self.host_input.addItem("B 车", "B")
        form.addRow("房主座位", self.host_input)
        self._host_label = form.labelForField(self.host_input)
        setup_layout.addLayout(form)

        self.route_details = QLabel(objectName="details", wordWrap=True)
        setup_layout.addWidget(self.route_details)
        setup_layout.addStretch(1)
        setup_actions = QHBoxLayout()
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        self.room_list_button = QPushButton("房间列表")
        self.room_list_button.clicked.connect(self._show_rooms)
        self.continue_button = QPushButton(objectName="primary")
        self.continue_button.setDefault(True)
        self.continue_button.clicked.connect(self._continue)
        setup_actions.addWidget(self.room_list_button)
        setup_actions.addStretch()
        setup_actions.addWidget(cancel_button)
        setup_actions.addWidget(self.continue_button)
        setup_layout.addLayout(setup_actions)
        self._pages.addWidget(setup)

        room = QWidget()
        room_layout = QVBoxLayout(room)
        room_layout.setContentsMargins(0, 0, 0, 0)
        room_layout.setSpacing(13)
        status = QLabel("本机房间")
        status.setFont(desktop_font(17, bold=True))
        room_layout.addWidget(status)
        room_form = QFormLayout()
        self.room_input = QComboBox(objectName="roomSelection")
        self.room_input.currentIndexChanged.connect(self._update_room)
        room_form.addRow("选择房间", self.room_input)
        room_layout.addLayout(room_form)
        self.room_details = QLabel(objectName="details", wordWrap=True)
        room_layout.addWidget(self.room_details)
        room_layout.addStretch(1)
        room_actions = QHBoxLayout()
        self.back_button = QPushButton("返回设置")
        self.back_button.clicked.connect(self._back)
        self.join_button = QPushButton(objectName="primary")
        self.join_button.clicked.connect(self._join)
        room_actions.addStretch()
        room_actions.addWidget(self.back_button)
        room_actions.addWidget(self.join_button)
        room_layout.addLayout(room_actions)
        self._pages.addWidget(room)

        self.route_input.currentIndexChanged.connect(self._update_route_details)
        self.mode_input.currentIndexChanged.connect(self._update_route_details)
        self.mode_input.currentIndexChanged.connect(self._update_role)
        self.role_input.currentIndexChanged.connect(self._update_role)
        self._update_route_details()
        self._update_role()
        self.route_input.setFocus()

    def _update_route_details(self) -> None:
        route = self._routes[self.route_input.currentData()]
        if self.mode_input.currentData():
            self.route_details.setText(
                f"{route.label}会车湾\n两车从湾口两端出发，让行车并回主路后完成练习。"
            )
            return
        bay = "会在固定会车湾让行。" if route.bay_center_m is not None else "可在可通行路段交错。"
        self.route_details.setText(
            f"{route.start_label} 至山顶工点   ·   约 {route.length_m / 1000:.2f} 公里\nA 上山，B 下山。{bay}"
        )

    def _update_role(self) -> None:
        shared = self.role_input.currentData() == "AB"
        self.host_input.setVisible(shared)
        self._host_label.setVisible(shared)
        start_label = "开始练习" if self.mode_input.currentData() else "开始运输"
        self.continue_button.setText("创建房间" if shared else start_label)
        self.room_list_button.setVisible(shared and bool(self._rooms))

    def _continue(self) -> None:
        route = self.route_input.currentData()
        difficulty = self.difficulty_input.currentData()
        role = self.role_input.currentData()
        bay_practice = self.mode_input.currentData()
        if role != "AB":
            self.choice = DeliveryChoice(route, difficulty, "B" if role == "A" else "A", role, bay_practice)
            self.accept()
            return
        host = self.host_input.currentData()
        room_id = uuid4().hex
        self._rooms[room_id] = DeliveryChoice(route, difficulty, None, host, bay_practice)
        mode_label = " · 会车练习" if bay_practice else ""
        self.room_input.addItem(
            f"房间 {len(self._rooms):02d} · {self._routes[route].label} · {_DIFFICULTIES[difficulty]}{mode_label}", room_id,
        )
        self.room_input.setCurrentIndex(self.room_input.count() - 1)
        self._update_role()
        self._show_rooms()

    def _show_rooms(self) -> None:
        self._pages.setCurrentIndex(1)
        self.join_button.setDefault(True)
        focus = self.room_input if self.room_input.count() > 1 else self.join_button
        focus.setFocus()

    def _update_room(self) -> None:
        room = self._rooms.get(self.room_input.currentData())
        self.join_button.setEnabled(room is not None)
        if room is None:
            self.room_details.clear()
            return
        guest = "B" if room.host_truck == "A" else "A"
        route = self._routes[room.route]
        description = ("从会车湾两端出发，完成让行和出湾。"
                       if room.bay_practice else
                       f"{route.start_label} 至山顶工点，约 {route.length_m / 1000:.2f} 公里")
        self.room_details.setText(
            f"{route.label} · {_DIFFICULTIES[room.difficulty]}\n"
            f"{description}\n"
            f"房主驾驶 {room.host_truck} 车，{guest} 车等待加入。\n观察席预留"
        )
        self.join_button.setText(f"以 {guest} 车加入")

    def _back(self) -> None:
        self._pages.setCurrentIndex(0)
        self.continue_button.setDefault(True)
        self.continue_button.setFocus()

    def prepare_setup(self) -> None:
        """Reuse the launch dialog while keeping the selected settings and rooms."""
        self.choice = None
        self._back()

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
