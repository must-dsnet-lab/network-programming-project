"""Shared, Qt-free SQLite storage for desktop and Android local matches."""

from collections.abc import Iterable
from contextlib import closing
import csv
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from typing import TextIO

from rover.core.mountain_traffic import DeliveryResult, TruckId


DIFFICULTIES = {"easy": "简单", "normal": "普通", "hard": "困难"}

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


def save_delivery(
    path: Path, match_id: str, route: str, difficulty: str, ai_truck: TruckId | None, result: DeliveryResult,
) -> None:
    """Commit one completed round and both seats atomically, ignoring duplicate callbacks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.1)) as database, database:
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
            (match_id, datetime.now(UTC).isoformat(), route, result.route_label,
             difficulty, result.succeeded, result.elapsed_s, result.bay_wait_s,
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
                (match_id, vehicle.truck_id, "ai" if vehicle.truck_id == ai_truck else "human",
                 vehicle.cargo_serviced, vehicle.collision_count, vehicle.health)
                for vehicle in result.vehicles
            ),
        )


def read_deliveries(path: Path) -> list[sqlite3.Row]:
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as database:
        return query_matches(database)


def query_matches(database: sqlite3.Connection) -> list[sqlite3.Row]:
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


_CSV_HEADERS = (
    "对局编号", "结束时间", "路线", "难度", "结果", "用时（秒）", "会车停等（秒）", "失败原因",
    "A 车驾驶方式", "A 车货运完成", "A 车碰撞次数", "A 车剩余耐久（%）",
    "B 车驾驶方式", "B 车货运完成", "B 车碰撞次数", "B 车剩余耐久（%）",
)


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


def match_failure(row: sqlite3.Row) -> str:
    if row["succeeded"]:
        return ""
    return delivery_failure_text(row["reason"], row["falling_truck"],
                                 (seat.upper() for seat in ("a", "b") if row[f"{seat}_health"] <= 0))


def match_summary(row: sqlite3.Row, *, include_failure: bool = False) -> tuple[str, ...]:
    timestamp = datetime.fromisoformat(row["ended_at"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    difficulty = row["difficulty"]
    outcome = "完成" if row["succeeded"] else "失败"
    if include_failure and (failure := match_failure(row)):
        outcome += f" · {failure}"
    return timestamp, row["route_label"], DIFFICULTIES.get(difficulty, difficulty), outcome


def driver_name(kind: str) -> str:
    return "AI" if kind == "ai" else "玩家"


def write_csv(stream: TextIO, records: list[sqlite3.Row]) -> None:
    writer = csv.writer(stream)
    writer.writerow(_CSV_HEADERS)
    for row in records:
        writer.writerow((
            row["match_id"], *match_summary(row), round(row["elapsed_s"], 3),
            round(row["bay_wait_s"], 3), match_failure(row),
            driver_name(row["a_driver"]), "是" if row["a_cargo"] else "否",
            row["a_collisions"], row["a_health"],
            driver_name(row["b_driver"]), "是" if row["b_cargo"] else "否",
            row["b_collisions"], row["b_health"],
        ))
