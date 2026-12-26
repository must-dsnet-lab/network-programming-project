"""Display the final statistics for one mountain delivery round."""

from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import DeliveryChoice, _STYLE
from rover.desktop.tianmen_history_store import delivery_failure_text
from rover.desktop.tianmen_ue_style import TransportSheet

if TYPE_CHECKING:
    from rover.core.mountain_traffic import DeliveryResult


def _card() -> QFrame:
    panel = QFrame(objectName="scoreCard")
    rows = QVBoxLayout(panel)
    rows.setContentsMargins(15, 11, 15, 11)
    rows.setSpacing(6)
    return panel


def _metric(panel: QFrame, title: str, value: str) -> None:
    row = QHBoxLayout()
    row.addWidget(QLabel(title, objectName="modeDescription"))
    row.addStretch(1)
    metric = QLabel(value)
    metric.setTextFormat(Qt.TextFormat.PlainText)
    metric.setFont(desktop_font(15, bold=True))
    row.addWidget(metric)
    panel.layout().addLayout(row)


class DeliveryResultDialog(TransportSheet):
    def __init__(self, result: "DeliveryResult", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action: Literal["lobby", "retry"] = "lobby"
        self.setWindowTitle("天门山运输结算")
        self.setMinimumWidth(536)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE + """
            QDialog { background: #1a3034; }
            QFrame#scoreCard { background: #112529; border-radius: 6px; }
            QLabel#seat, QLabel#failure { color: #ffc35e; }
            QLabel#completed { color: #93dfd4; }
            QPushButton { min-height: 25px; min-width: 124px; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(11)
        self.title = QLabel("运输完成" if result.succeeded else "运输失败")
        self.title.setFont(desktop_font(24, bold=True))
        layout.addWidget(self.title)
        self._route = result.route_label
        self.mode = QLabel(self._route, objectName="modeDescription", wordWrap=True)
        self.mode.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.mode)
        course = _card()
        _metric(course, "本轮用时", f"{result.elapsed_s:.1f} 秒")
        _metric(course, "会车停等", f"{result.bay_wait_s:.1f} 秒")
        # The LAN dialog already adds its own room departure notice.
        if not result.succeeded and result.reason != "both_left":
            failure = delivery_failure_text(result.failure_reason, result.falling_truck,
                                            (v.truck_id for v in result.vehicles if v.health <= 0))
            _metric(course, "失败原因", failure)
        layout.addWidget(course)

        vehicles = QHBoxLayout()
        vehicles.setSpacing(12)
        for vehicle in result.vehicles:
            card = _card()
            heading = QLabel(f"{vehicle.truck_id} 车", objectName="seat")
            heading.setFont(desktop_font(16, bold=True))
            card.layout().addWidget(heading)

            operation = "卸货" if vehicle.truck_id == "A" else "装货"
            progress = "已完成" if vehicle.cargo_serviced else "待完成"
            card.layout().addWidget(QLabel(f"{operation}{progress}", objectName=(
                "completed" if vehicle.cargo_serviced else "failure"
            )))
            _metric(card, "碰撞", f"{vehicle.collision_count} 次")
            _metric(card, "剩余耐久", f"{vehicle.health:.1f}%")
            vehicles.addWidget(card, 1)
        layout.addLayout(vehicles)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.lobby_button = QPushButton("返回大厅")
        self.lobby_button.clicked.connect(self.reject)
        actions.addWidget(self.lobby_button)
        self.retry_button = QPushButton("重开", objectName="primary")
        self.retry_button.setDefault(True)
        self.retry_button.clicked.connect(self._retry)
        actions.addWidget(self.retry_button)
        layout.addLayout(actions)
        self.finish_sheet(self.title)

    def set_local_mode(self, choice: DeliveryChoice) -> None:
        seats = ("同机双窗 · A 车与 B 车均由玩家驾驶" if choice.two_windows else
                 f"你驾驶 {choice.host_truck} 车 · AI 驾驶 {choice.ai_truck} 车")
        self.mode.setText(f"{self._route} · {choice.difficulty_label}　/　{seats}")
        self.lobby_button.setText("返回主菜单")
        self.retry_button.setText("再来一局")

    def _retry(self) -> None:
        self.action = "retry"
        self.accept()

    def reject(self) -> None:
        self.action = "lobby"
        super().reject()
