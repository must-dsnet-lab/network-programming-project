"""Route, difficulty, and local seat selection for the mountain delivery."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from rover.core.mountain_traffic import TruckId
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_cargo import cargo_name
from rover.desktop.tianmen_history_store import DIFFICULTIES as _DIFFICULTIES

if TYPE_CHECKING:
    from rover.core.tianmen_delivery import DeliveryRoute


_STYLE = """
QDialog { background: #142224; }
QLabel { color: #e8eddf; }
QLabel#modeDescription { color: #bbcdc4; }
QLabel#ueError { color: #f0bc79; }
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

    @property
    def difficulty_label(self) -> str:
        return _DIFFICULTIES[self.difficulty] + "难度"


class DeliveryLaunchDialog(QDialog):
    def __init__(self, routes: "Sequence[DeliveryRoute]") -> None:
        super().__init__()
        self.setWindowTitle("天门山双车运输")
        self.setMinimumWidth(450)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE)
        self.choice: DeliveryChoice | None = None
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
        self.ue_button = QPushButton(objectName="modeChoice")
        self.ue_role_input = QComboBox(objectName="ueRole")
        self.ue_role_input.setAccessibleName("试驾车辆")
        self.ue_role_input.addItem("A 车 · 上山卸货", "A")
        self.ue_role_input.addItem("B 车 · 下山装货", "B")
        self.ue_role_input.addItem("同机双窗 · A + B", "AB")
        self.ue_route_input = QComboBox(objectName="ueRoute")
        self.ue_route_input.setAccessibleName("试驾路线")
        for route in routes:
            self.ue_route_input.addItem(f"{route.label} · {route.length_m:.0f} 米", route.key)
        self.ue_difficulty_input = QComboBox(objectName="ueDifficulty")
        self.ue_difficulty_input.setAccessibleName("试驾难度")
        for key, label in _DIFFICULTIES.items():
            self.ue_difficulty_input.addItem(label + "难度", key)
        self.ue_difficulty_input.setCurrentIndex(self.ue_difficulty_input.findData("normal"))
        home_layout.addWidget(self.local_button)
        home_layout.addWidget(QLabel("PySide6 轻量版。可单人带 AI，也可同机双窗驾驶。",
                                     objectName="modeDescription", wordWrap=True))
        home_layout.addSpacing(6)
        home_layout.addWidget(self.ue_button)
        trial = QHBoxLayout()
        for selector in (self.ue_role_input, self.ue_route_input, self.ue_difficulty_input):
            trial.addWidget(selector)
            selector.currentIndexChanged.connect(self._update_ue_details)
        home_layout.addLayout(trial)
        self._ue_details = QLabel(objectName="modeDescription", wordWrap=True)
        home_layout.addWidget(self._ue_details)
        self.ue_error = QLabel(objectName="ueError", wordWrap=True)
        self.ue_error.setTextFormat(Qt.TextFormat.PlainText)
        home_layout.addWidget(self.ue_error)
        self._update_ue_details()
        home_layout.addSpacing(6)
        self.lan_button = QPushButton("局域网联机", objectName="modeChoice")
        home_layout.addWidget(self.lan_button)
        home_layout.addWidget(QLabel("电脑可选 UE5 或轻量版，与同一网络中的队友各开一辆车。",
                                     objectName="modeDescription", wordWrap=True))
        home_layout.addSpacing(6)
        self.history_button = QPushButton("本机记录")
        self.history_button.setAutoDefault(False)
        home_layout.addWidget(self.history_button, alignment=Qt.AlignmentFlag.AlignLeft)
        home_layout.addStretch(1)
        self._pages.addWidget(self._home)

        self._ue_drive = QWidget()
        ue_layout = QVBoxLayout(self._ue_drive)
        ue_layout.setContentsMargins(0, 0, 0, 0)
        ue_layout.setSpacing(14)
        self._ue_title = QLabel()
        self._ue_title.setFont(desktop_font(17, bold=True))
        ue_layout.addWidget(self._ue_title)
        self._ue_route = QLabel(wordWrap=True)
        ue_layout.addWidget(self._ue_route)
        self._ue_mission = QLabel(objectName="modeDescription", wordWrap=True)
        ue_layout.addWidget(self._ue_mission)
        ue_layout.addWidget(QLabel(
            "Shift 轻点升档，长按降档\n"
            "W 前进　S 倒车　A / D 转向　空格制动\n"
            "F 切换车内外　V 全图　C 回正视角\n"
            "P 切换驻车　E 装卸　Esc 退出试驾",
            objectName="details", wordWrap=True,
        ))
        ue_layout.addStretch()
        self.ue_stop_button = QPushButton("结束试驾并返回大厅")
        self.ue_stop_button.setAutoDefault(False)
        ue_layout.addWidget(self.ue_stop_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self._pages.addWidget(self._ue_drive)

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
        self.continue_button = QPushButton(objectName="primary")
        self.continue_button.setDefault(True)
        self.continue_button.clicked.connect(self._continue)
        setup_actions.addWidget(self.mode_back_button)
        setup_actions.addStretch()
        setup_actions.addWidget(self.continue_button)
        setup_layout.addLayout(setup_actions)
        self._pages.addWidget(self._local_setup)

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

    def _continue(self) -> None:
        route = self.route_input.currentData()
        difficulty = self.difficulty_input.currentData()
        role = self.role_input.currentData()
        if role == "AB":
            self.choice = DeliveryChoice(route, difficulty, None, self.host_input.currentData())
        else:
            self.choice = DeliveryChoice(route, difficulty, "B" if role == "A" else "A", role)
        self.accept()

    def _show_local_setup(self) -> None:
        self._pages.setCurrentWidget(self._local_setup)
        self.continue_button.setDefault(True)
        self.route_input.setFocus()

    def _ue_choice(self) -> DeliveryChoice:
        player = self.ue_role_input.currentData()
        if player == "AB":
            return DeliveryChoice(self.ue_route_input.currentData(), self.ue_difficulty_input.currentData(), None)
        return DeliveryChoice(self.ue_route_input.currentData(), self.ue_difficulty_input.currentData(),
                              "B" if player == "A" else "A", player)

    def _ue_stations(self, choice: DeliveryChoice) -> tuple[str, str]:
        station = self._routes[choice.route].start_label
        return (station, "山顶工程站") if choice.host_truck == "A" else ("山顶工程站", station)

    def _update_ue_details(self) -> None:
        choice = self._ue_choice()
        origin, destination = self._ue_stations(choice)
        mode = "双窗" if choice.two_windows else "试驾"
        self.ue_button.setText(f"UE5 {self._routes[choice.route].label}{mode}")
        if choice.two_windows:
            self._ue_details.setText(f"{origin} ⇄ {destination}　·　双人驾驶，可切换窗口操控 A / B 车")
        else:
            self._ue_details.setText(
                f"{origin} → {destination}　·　{cargo_name(choice.route)}　·　AI 驾驶 {choice.ai_truck} 车"
            )
        self.ue_error.hide()

    def show_ue_drive(self) -> DeliveryChoice:
        # Keep the finished round's immutable selection for retry until returning to the lobby.
        if self.choice is None:
            self.choice = self._ue_choice()
        choice = self.choice
        route = self._routes[choice.route]
        origin, destination = self._ue_stations(choice)
        bay_start, bay_end = route.bay_zone
        if choice.two_windows:
            self._ue_title.setText(f"UE5 {route.label}双窗 · 双人驾驶 · {choice.difficulty_label}")
            self._ue_route.setText(f"{origin} ⇄ {destination}　·　{route.length_m:.0f} 米　·　{cargo_name(route.key)}")
            self._ue_mission.setText(
                "A 车满载上山卸货，B 车空载下山装货。\n"
                "点击窗口或按 Alt + Tab 切换车辆，失去焦点的车会自动驻车。\n"
                "先到指定会车湾的车入湾驻车让行。到站后按 P 驻车，再按 E 作业。\n"
                "两车完成后统一结算，关闭任一试驾窗口将结束本局。"
            )
        else:
            if choice.host_truck == "A":
                direction, cargo, service = "上山", "满载", "卸货"
                bay_distance = bay_start - route.start_m
            else:
                direction, cargo, service = "下山", "空载", "装货"
                bay_distance = route.end_m - bay_end
            self._ue_title.setText(f"UE5 {route.label}试驾 · {choice.host_truck} 车{direction} · {choice.difficulty_label}")
            self._ue_route.setText(f"{origin} → {destination}　·　{route.length_m:.0f} 米　·　{cargo_name(route.key)}")
            self._ue_mission.setText(
                f"你{cargo}出发，AI 驾驶 {choice.ai_truck} 车。\n"
                f"指定会车湾距起点约 {bay_distance:.0f} 米，先到的车入湾驻车让行。\n"
                f"整车进入{destination}后停稳，按 P 驻车，再按 E {service}。\n"
                "两车完成作业后，试驾窗口关闭并返回大厅结算。"
            )
        self.local_button.setDefault(False)
        self.ue_stop_button.setText("结束试驾并返回大厅")
        self.ue_stop_button.setEnabled(True)
        self._pages.setCurrentWidget(self._ue_drive)
        return self.choice

    def prepare_setup(self) -> None:
        """Return to mode selection, keeping the current local form values."""
        self.choice = None
        self.ue_error.hide()
        self._pages.setCurrentWidget(self._home)
        self.local_button.setDefault(True)
        self.local_button.setFocus()
