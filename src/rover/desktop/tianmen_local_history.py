"""Persistence and viewing for completed deliveries on this computer."""

from contextlib import closing
import csv
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import monotonic, sleep

from PySide6.QtCore import QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from rover.core.mountain_traffic import DeliveryResult
from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_delivery_launch import DeliveryChoice, _DIFFICULTIES, _STYLE
from rover.desktop.mountain_delivery_result import delivery_failure_text


_SCHEMA = """
CREATE TABLE IF NOT EXISTS local_matches (
    match_id TEXT PRIMARY KEY,
    ended_at TEXT NOT NULL,
    route_key TEXT NOT NULL,
    route_label TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    succeeded INTEGER NOT NULL,
    elapsed_s REAL NOT NULL,
    bay_wait_s REAL NOT NULL,
    falling_truck TEXT,
    reason TEXT
);
CREATE TABLE IF NOT EXISTS local_match_vehicles (
    match_id TEXT NOT NULL REFERENCES local_matches(match_id),
    seat TEXT NOT NULL,
    driver_kind TEXT NOT NULL,
    cargo_serviced INTEGER NOT NULL,
    collision_count INTEGER NOT NULL,
    health REAL NOT NULL,
    PRIMARY KEY (match_id, seat)
);
"""
_CSV_HEADERS = (
    "对局编号", "结束时间", "路线", "难度", "结果", "用时（秒）", "会车停等（秒）", "失败原因",
    "A 车驾驶方式", "A 车货运完成", "A 车碰撞次数", "A 车剩余耐久（%）",
    "B 车驾驶方式", "B 车货运完成", "B 车碰撞次数", "B 车剩余耐久（%）",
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
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.1)) as database, database:
            database.execute("PRAGMA foreign_keys = ON")
            database.executescript(_SCHEMA)
            inserted = database.execute(
                """
                INSERT INTO local_matches
                    (match_id, ended_at, route_key, route_label, difficulty, succeeded,
                     elapsed_s, bay_wait_s, falling_truck, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (match_id) DO NOTHING
                """,
                (match_id, datetime.now(UTC).isoformat(), choice.route, result.route_label,
                 choice.difficulty, result.succeeded, result.elapsed_s, result.bay_wait_s,
                 result.falling_truck, result.failure_reason or None),
            )
            if inserted.rowcount == 0:
                return
            database.executemany(
                """
                INSERT INTO local_match_vehicles
                    (match_id, seat, driver_kind, cargo_serviced, collision_count, health)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    (match_id, vehicle.truck_id, "ai" if vehicle.truck_id == choice.ai_truck else "human",
                     vehicle.cargo_serviced, vehicle.collision_count, vehicle.health)
                    for vehicle in result.vehicles
                ),
            )

    def _records(self) -> list[sqlite3.Row]:
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as database:
            return _query_matches(database)

    def rows(self) -> list[tuple[str, ...]]:
        return [
            (*_match_summary(row, include_failure=True), f"{row['elapsed_s']:.1f} 秒",
             _driver_summary(row["a_driver"], row["a_collisions"]),
             _driver_summary(row["b_driver"], row["b_collisions"]))
            for row in self._records()
        ]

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
                records = _query_matches(database)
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
                writer = csv.writer(stream)
                writer.writerow(_CSV_HEADERS)
                for row in records:
                    writer.writerow((
                        row["match_id"], *_match_summary(row), round(row["elapsed_s"], 3),
                        round(row["bay_wait_s"], 3), _failure_text(row),
                        _driver_name(row["a_driver"]), "是" if row["a_cargo"] else "否",
                        row["a_collisions"], row["a_health"],
                        _driver_name(row["b_driver"]), "是" if row["b_cargo"] else "否",
                        row["b_collisions"], row["b_health"],
                    ))
            # Windows can reject replacement while the previous file is open in Excel.
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def _query_matches(database: sqlite3.Connection) -> list[sqlite3.Row]:
    database.row_factory = sqlite3.Row
    return database.execute(
        """
        SELECT m.*, a.driver_kind AS a_driver, a.cargo_serviced AS a_cargo,
            a.collision_count AS a_collisions, a.health AS a_health,
            b.driver_kind AS b_driver, b.cargo_serviced AS b_cargo,
            b.collision_count AS b_collisions, b.health AS b_health
        FROM local_matches AS m
        JOIN local_match_vehicles AS a ON a.match_id = m.match_id AND a.seat = 'A'
        JOIN local_match_vehicles AS b ON b.match_id = m.match_id AND b.seat = 'B'
        ORDER BY m.ended_at DESC, m.match_id DESC
        """,
    ).fetchall()


def _failure_text(row: sqlite3.Row) -> str:
    if row["succeeded"]:
        return ""
    return delivery_failure_text(row["reason"], row["falling_truck"],
                                 (seat.upper() for seat in ("a", "b") if row[f"{seat}_health"] <= 0))


def _match_summary(row: sqlite3.Row, *, include_failure: bool = False) -> tuple[str, ...]:
    timestamp = datetime.fromisoformat(row["ended_at"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    difficulty = row["difficulty"]
    outcome = "完成" if row["succeeded"] else "失败"
    if include_failure and (failure := _failure_text(row)):
        outcome += f" · {failure}"
    return timestamp, row["route_label"], _DIFFICULTIES.get(difficulty, difficulty), outcome


def _driver_name(kind: str) -> str:
    return "AI" if kind == "ai" else "玩家"


def _driver_summary(kind: str, collisions: int) -> str:
    return f"{_driver_name(kind)} · 碰撞 {collisions} 次"


class LocalHistoryDialog(QDialog):
    def __init__(self, history: LocalDeliveryHistory, parent: QWidget) -> None:
        super().__init__(parent)
        self._history = history
        self.setWindowTitle("本机记录")
        self.resize(850, 430)
        self.setFont(desktop_font(13))
        self.setStyleSheet(_STYLE + """
            QTableWidget { background: #203235; color: #edf1e7; border: 1px solid #526660;
                gridline-color: #36504e; selection-background-color: #45645b; }
            QHeaderView::section { background: #30494a; color: #edf1e7; border: 0; padding: 5px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(("结束时间", "路线", "难度", "结果", "用时", "A 车", "B 车"))
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        try:
            records = history.rows()
        except (OSError, sqlite3.Error, ValueError):
            layout.addWidget(QLabel("无法读取本机记录。请检查数据库文件。"))
        else:
            self.table.setRowCount(len(records))
            for row, values in enumerate(records):
                for column, value in enumerate(values):
                    self.table.setItem(row, column, QTableWidgetItem(value))
            if not records:
                layout.addWidget(QLabel("完成一局本机驾驶后，结算会显示在这里。"))

        path = QLabel(str(history.path), wordWrap=True)
        path.setTextFormat(Qt.TextFormat.PlainText)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path)
        self.csv_status = QLabel(wordWrap=True)
        self.csv_status.setTextFormat(Qt.TextFormat.PlainText)
        self.csv_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.csv_status.hide()
        layout.addWidget(self.csv_status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.csv_button = buttons.addButton("打开 CSV", QDialogButtonBox.ButtonRole.ActionRole)
        self.csv_button.setAutoDefault(False)
        self.csv_button.clicked.connect(self._open_csv)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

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
