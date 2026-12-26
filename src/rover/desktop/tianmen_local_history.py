"""Persistence and viewing for completed deliveries on this computer."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import monotonic, sleep

from PySide6.QtCore import QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import DeliveryChoice, _STYLE
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.tianmen_ue_style import TransportSheet
from rover.desktop.tianmen_history_store import (
    driver_name, match_failure, match_summary, query_matches, read_deliveries, save_delivery, write_csv,
)


def local_history_path() -> Path:
    root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(root) / "Rover" / "Tianmen" / "local-history.sqlite3"


class LocalDeliveryHistory:
    def __init__(self, path: Path) -> None:
        self.path = path

    @property
    def csv_path(self) -> Path:
        return self.path.with_suffix(".csv").absolute()

    def record_with_retry(self, match_id: str, choice: DeliveryChoice, result: DeliveryResult) -> bool:
        """Persist the match, then report whether its CSV copy also refreshed."""
        deadline = monotonic() + 2.0
        while True:
            try:
                self.record(match_id, choice, result)
                break
            except sqlite3.OperationalError as error:
                error_code = getattr(error, "sqlite_errorcode", 0) & 0xFF
                remaining = deadline - monotonic()
                if error_code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or remaining <= 0:
                    raise
                sleep(min(0.05, remaining))
        try:
            return self.export_csv() is not None
        except (OSError, sqlite3.Error, ValueError):
            return False

    def record(self, match_id: str, choice: DeliveryChoice, result: DeliveryResult) -> None:
        save_delivery(self.path, match_id, choice.route, choice.difficulty, choice.ai_truck, result)

    def records(self) -> list[sqlite3.Row]:
        return read_deliveries(self.path)

    def rows(self) -> list[tuple[str, ...]]:
        return [_table_row(row) for row in self.records()]

    def csv_for_open(self) -> Path | None:
        target = self.csv_path
        if target.is_file() and self.path.is_file() and target.stat().st_mtime_ns >= self.path.stat().st_mtime_ns:
            return target
        return self.export_csv()

    def export_csv(self) -> Path | None:
        if not self.path.exists():
            return None
        target = self.csv_path
        if target.resolve() == self.path.resolve():
            raise OSError("CSV export conflicts with the history database")
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0.1)) as database:
            with database:
                # Serialize snapshot replacement across simultaneous game processes.
                database.execute("BEGIN IMMEDIATE")
                records = query_matches(database)
                if not records:
                    return None
                self._write_csv(target, records)
        return target

    @staticmethod
    def _write_csv(target: Path, records: list[sqlite3.Row]) -> None:
        stream = NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=target.parent, prefix=f".{target.name}.", delete=False,
        )
        temporary = Path(stream.name)
        try:
            with stream:
                write_csv(stream, records)
            # Windows can reject replacement while the previous file is open in Excel.
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def _driver_summary(kind: str, collisions: int) -> str:
    return f"{driver_name(kind)} · 碰撞 {collisions} 次"


def _table_row(row: sqlite3.Row) -> tuple[str, ...]:
    return (*match_summary(row, include_failure=True), f"{row['elapsed_s']:.1f} 秒",
            _driver_summary(row["a_driver"], row["a_collisions"]),
            _driver_summary(row["b_driver"], row["b_collisions"]))


HISTORY_STYLE = _STYLE + """
    QTableWidget { background: #192e31; alternate-background-color: #1c3437;
        color: #edf1e7; border: 1px solid #36504e; border-radius: 5px;
        selection-background-color: #355b5a; selection-color: #fff3da; }
    QTableWidget::item { padding: 4px; }
    QTableWidget::item:selected { background: #355b5a; color: #fff3da; border: none; }
    QHeaderView::section { background: #233f42; color: #c1d6d4; border: 0; padding: 8px; }
    QPushButton { min-height: 24px; }
    QPushButton#current { color: #ffca70; background: #34413b; border-color: #d6aa66; }
"""


class LocalHistoryDialog(TransportSheet):
    online_requested = Signal()

    def __init__(self, history: LocalDeliveryHistory, parent: QWidget) -> None:
        super().__init__(parent)
        self._history = history
        self.setWindowTitle("运输记录")
        self.resize(910, 490)
        self.setFont(desktop_font(14))
        self.setStyleSheet(HISTORY_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        tabs = QHBoxLayout()
        title = QLabel("运输记录")
        title.setFont(desktop_font(22, bold=True))
        tabs.addWidget(title)
        tabs.addStretch(1)
        active = QPushButton("本机记录", objectName="current")
        active.setEnabled(False)
        tabs.addWidget(active)
        self.online_button = QPushButton("我的联机记录")
        self.online_button.clicked.connect(self._open_online)
        tabs.addWidget(self.online_button)
        layout.addLayout(tabs)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(("结束时间", "路线", "难度", "结果", "用时", "A 车", "B 车"))
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(56)
        layout.addWidget(self.table)

        self._records = []
        try:
            source = history.records()
            records = [_table_row(record) for record in source]
        except (OSError, sqlite3.Error, TypeError, ValueError):
            layout.addWidget(QLabel("无法读取本机记录。请检查数据库文件。"))
        else:
            self._records = source
            self.table.setRowCount(len(records))
            for row, values in enumerate(records):
                for column, value in enumerate(values):
                    self.table.setItem(row, column, QTableWidgetItem(value))
            if not records:
                layout.addWidget(QLabel("完成一局本机驾驶后，结算会显示在这里。"))
            else:
                self.table.selectRow(0)

        note = QLabel("本机记录仅包含单人运输和同机双人。双击一行查看本局详情。", objectName="modeDescription")
        note.setToolTip(str(history.path))
        layout.addWidget(note)
        self.csv_status = QLabel(wordWrap=True)
        self.csv_status.setTextFormat(Qt.TextFormat.PlainText)
        self.csv_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.csv_status.hide()
        layout.addWidget(self.csv_status)
        buttons = QHBoxLayout()
        back = QPushButton("←  返回主菜单")
        back.clicked.connect(self.reject)
        buttons.addWidget(back)
        buttons.addStretch(1)
        self.csv_button = QPushButton("打开 CSV")
        self.csv_button.clicked.connect(self._open_csv)
        buttons.addWidget(self.csv_button)
        self.detail_button = QPushButton("查看详情", objectName="primary")
        self.detail_button.setEnabled(bool(self._records))
        self.detail_button.clicked.connect(self._open_detail)
        self.detail_button.setDefault(True)
        self.table.cellDoubleClicked.connect(self._open_detail)
        buttons.addWidget(self.detail_button)
        layout.addLayout(buttons)
        self.finish_sheet(title, self.table)

    def _open_online(self) -> None:
        self.reject()
        self.online_requested.emit()

    def _open_detail(self) -> None:
        index = self.table.currentRow()
        if not 0 <= index < len(self._records):
            return
        # Use the displayed snapshot even if a simultaneous run writes a newer record.
        row = self._records[index]
        vehicles = tuple(
            DeliveryVehicleResult(seat, bool(row[f"{key}_cargo"]), row[f"{key}_collisions"], row[f"{key}_health"])
            for seat, key in (("A", "a"), ("B", "b"))
        )
        result = DeliveryResult(row["route_label"], bool(row["succeeded"]), row["elapsed_s"], row["bay_wait_s"],
                                vehicles, row["falling_truck"], "both_left" if row["reason"] == "both_left" else None)
        ai = "A" if row["a_driver"] == "ai" else "B" if row["b_driver"] == "ai" else None
        choice = DeliveryChoice(row["route_key"], row["difficulty"], ai, "B" if ai == "A" else "A")
        detail = DeliveryResultDialog(result, self)
        detail.set_local_mode(choice)
        detail.setWindowTitle("运输详情")
        detail.title.setText(f"{detail.title.text()}　·　{self.table.item(index, 0).text()}")
        if result.reason == "both_left":
            detail.layout().insertWidget(2, QLabel(match_failure(row)))
        detail.lobby_button.setText("返回记录")
        detail.retry_button.hide()
        detail.lobby_button.setDefault(True)
        detail.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        detail.open()

    def _open_csv(self) -> None:
        try:
            csv_path = self._history.csv_for_open()
        except PermissionError:
            message = "CSV 更新失败。请关闭已打开的 CSV，或检查记录目录是否可写。"
        except (OSError, sqlite3.Error, ValueError):
            message = "无法打开 CSV。请检查本机记录文件和目录是否可用。"
        else:
            if csv_path is None:
                message = "暂无可导出的本机记录。"
            elif QDesktopServices.openUrl(QUrl.fromLocalFile(str(csv_path))):
                message = str(csv_path)
            else:
                message = f"系统未能打开 CSV。请手动打开下方文件。\n{csv_path}"
        self.csv_status.setText(message)
        self.csv_status.show()
