"""Display the final statistics for one mountain delivery round."""

from collections.abc import Iterable
from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import _STYLE

if TYPE_CHECKING:
    from rover.core.mountain_traffic import DeliveryResult


def delivery_failure_text(reason: str | None, falling_truck: str | None, depleted: Iterable[str]) -> str:
    if falling_truck:
        return f"{falling_truck} 车坠落"
    if reason == "both_left":
        return "两名驾驶员均已退出房间"
    if reason == "collision":
        return "车辆碰撞"
    # Older local matches have no damage code, but preserve both trucks' final health.
    trucks = "、".join(depleted)
    if trucks:
        return f"{trucks} 车耐久耗尽"
    return "车辆耐久耗尽" if reason == "damage" else reason or ""


class DeliveryResultDialog(QDialog):
    def __init__(self, result: "DeliveryResult", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action: Literal["lobby", "retry"] = "lobby"
        self.setWindowTitle("天门山运输结算")
        self.setMinimumWidth(450)
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(15)
        title = QLabel("运输完成" if result.succeeded else "运输失败")
        title.setFont(desktop_font(23, bold=True))
        layout.addWidget(title)

        course = QFormLayout()
        route = QLabel(result.route_label)
        route.setTextFormat(Qt.TextFormat.PlainText)
        course.addRow("路线", route)
        course.addRow("本轮用时", QLabel(f"{result.elapsed_s:.1f} 秒"))
        course.addRow("会车停等", QLabel(f"{result.bay_wait_s:.1f} 秒"))
        # The LAN dialog already adds its own room departure notice.
        if not result.succeeded and result.reason != "both_left":
            failure = delivery_failure_text(result.failure_reason, result.falling_truck,
                                            (v.truck_id for v in result.vehicles if v.health <= 0))
            course.addRow("失败原因", QLabel(failure))
        layout.addLayout(course)

        vehicles = QHBoxLayout()
        vehicles.setSpacing(16)
        for vehicle in result.vehicles:
            column = QVBoxLayout()
            heading = QLabel(f"{vehicle.truck_id} 车", objectName="details")
            heading.setFont(desktop_font(16, bold=True))
            column.addWidget(heading)

            stats = QFormLayout()
            operation = "卸货" if vehicle.truck_id == "A" else "装货"
            progress = "已完成" if vehicle.cargo_serviced else "待完成"
            stats.addRow(QLabel(f"{operation}{progress}"))
            stats.addRow("碰撞", QLabel(f"{vehicle.collision_count} 次"))
            stats.addRow("剩余耐久", QLabel(f"{vehicle.health:.1f}%"))
            column.addLayout(stats)
            vehicles.addLayout(column, 1)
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

    def _retry(self) -> None:
        self.action = "retry"
        self.accept()

    def reject(self) -> None:
        self.action = "lobby"
        super().reject()
