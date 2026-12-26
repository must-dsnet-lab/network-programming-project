"""Central SQLite archive for authoritative room events and player history."""

import argparse
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
from secrets import compare_digest
import sqlite3
import sys

from rover.core.mountain_impacts import Difficulty
from rover.core.tianmen_delivery import DELIVERY_ROUTES
from rover.protocol.expert_management_codec import encode_expert_management
from rover.protocol.mountain_delivery_codec import decode_delivery_result
from rover.protocol.tianmen_accounts import is_seat_ticket_value


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tianmen_rooms (
    room_id TEXT PRIMARY KEY,
    publisher_hash BLOB NOT NULL,
    host_id TEXT NOT NULL REFERENCES accounts(client_id),
    host_seat TEXT NOT NULL,
    route TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    started_at TEXT,
    finished_at TEXT,
    closed_at TEXT,
    result_json TEXT,
    last_sequence INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tianmen_room_members (
    room_id TEXT NOT NULL REFERENCES tianmen_rooms(room_id),
    seat TEXT NOT NULL,
    username TEXT NOT NULL REFERENCES accounts(client_id),
    PRIMARY KEY (room_id, seat),
    UNIQUE (room_id, username)
);
CREATE TABLE IF NOT EXISTS tianmen_room_scopes (
    room_id TEXT NOT NULL REFERENCES tianmen_rooms(room_id),
    seat TEXT NOT NULL,
    scope TEXT NOT NULL,
    PRIMARY KEY (room_id, seat)
);
CREATE TABLE IF NOT EXISTS tianmen_verified_seats (
    room_id TEXT NOT NULL REFERENCES tianmen_rooms(room_id),
    seat TEXT NOT NULL,
    username TEXT NOT NULL REFERENCES accounts(client_id),
    PRIMARY KEY (room_id, seat, username)
);
CREATE TABLE IF NOT EXISTS tianmen_room_events (
    room_id TEXT NOT NULL REFERENCES tianmen_rooms(room_id),
    sequence INTEGER NOT NULL,
    event TEXT NOT NULL,
    data_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (room_id, sequence)
);
CREATE INDEX IF NOT EXISTS tianmen_room_member_history ON tianmen_room_members(username, room_id);
"""
_FIELDS = {"type", "version", "request_id"}
_OPEN_FIELDS = {"login_token", "room_id", "publisher_key", "route", "difficulty", "host_seat", "scope_a", "scope_b"}
_EVENT_FIELDS = {"room_id", "publisher_key", "sequence", "event", "data"}
_REDEEM_FIELDS = {"room_id", "publisher_key", "seat", "scope", "ticket"}
_SEAT_FLAGS = {"connected", "ai", "left", "fault_latched"}
_ROUTES = {route.key: route.label for route in DELIVERY_ROUTES}
_ROOM_ID = re.compile(r"[a-f0-9]{32}")
_ACCOUNT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_NOW_SQL = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
_PAGE_SIZE = 12


def _refused(reason: str) -> dict[str, object]:
    return {"ok": False, "reason": reason}


def _valid_event(kind: object, data: object, route: str) -> bool:
    if not isinstance(data, dict):
        return False
    if kind in ("started", "closed"):
        return not data
    if kind == "seat_state":
        return (
            data.keys() == {"seat", "username"} | _SEAT_FLAGS
            and data["seat"] in ("A", "B")
            and isinstance(data["username"], str)
            and _ACCOUNT_ID.fullmatch(data["username"]) is not None
            and all(type(data[flag]) is bool for flag in _SEAT_FLAGS)
        )
    if kind == "finished":
        try:
            return decode_delivery_result(data, _ROUTES[route]) is not None
        except ValueError:
            return False
    return False


class TianmenRoomArchive:
    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self._path = path.resolve()
        self._read_only = read_only
        if not read_only:
            with closing(self._connect()) as database:
                database.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        database = (
            sqlite3.connect(self._path.as_uri() + "?mode=ro", uri=True)
            if self._read_only else sqlite3.connect(self._path)
        )
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA foreign_keys = ON")
        return database

    def invite_parties(self, room_id: str, publisher_key: str | None = None) -> tuple[str, str] | None:
        """Return owner and free guest seat. Issuance and grant redemption also require the publisher."""
        if not isinstance(room_id, str) or not _ROOM_ID.fullmatch(room_id):
            return None
        with closing(self._connect()) as db:
            room = db.execute(
                "SELECT publisher_hash, host_id, host_seat FROM tianmen_rooms AS r "
                "WHERE room_id=? AND closed_at IS NULL AND status IN ('waiting','running') "
                "AND NOT EXISTS (SELECT 1 FROM tianmen_room_members AS m "
                "WHERE m.room_id=r.room_id AND m.seat<>r.host_seat)", (room_id,),
            ).fetchone()
        if room is None:
            return None
        if publisher_key is not None and (not is_seat_ticket_value(publisher_key) or not compare_digest(
                room["publisher_hash"], sha256(publisher_key.encode("ascii")).digest())):
            return None
        return room["host_id"], "B" if room["host_seat"] == "A" else "A"

    def dispatch(
        self, request: dict[str, object], lookup_login: Callable[[str], str | None],
    ) -> dict[str, object]:
        kind = request["type"]
        if kind in ("open_tianmen_room", "list_tianmen_player_matches"):
            expected = _OPEN_FIELDS if kind == "open_tianmen_room" else {"login_token"}
            allowed_fields = _FIELDS | expected
            allowed = (allowed_fields, allowed_fields | {"before"}) if kind == "list_tianmen_player_matches" else (allowed_fields,)
            if request.keys() not in allowed:
                return _refused("invalid_request")
            token = request["login_token"]
            username = lookup_login(token) if isinstance(token, str) else None
            if username is None:
                return _refused("login_expired")
            if kind == "list_tianmen_player_matches":
                before = request.get("before")
                if before is not None and (not isinstance(before, str) or _ROOM_ID.fullmatch(before) is None):
                    return _refused("invalid_request")
                rooms = self.recent_rooms(username, before=before, limit=_PAGE_SIZE + 1)
                page = []
                for room in rooms[:_PAGE_SIZE]:
                    candidate = page + [room]
                    try:
                        encode_expert_management(
                            "tianmen_account_result", request["request_id"], ok=True,
                            matches=candidate, next_before=room["room_id"],
                        )
                    except ValueError:
                        break
                    page.append(room)
                if rooms and not page:
                    return _refused("history_item_too_large")
                return {"ok": True, "matches": page,
                        "next_before": page[-1]["room_id"] if len(page) < len(rooms) else None}
        elif kind == "record_tianmen_room_event" and request.keys() == _FIELDS | _EVENT_FIELDS:
            username = None
        else:
            return _refused("invalid_request")

        room_id, key = request["room_id"], request["publisher_key"]
        if not isinstance(room_id, str) or _ROOM_ID.fullmatch(room_id) is None or not is_seat_ticket_value(key):
            return _refused("invalid_request")
        digest = sha256(key.encode("ascii")).digest()
        if username is not None:
            return self._open(room_id, digest, username, request)
        return self._append(room_id, digest, request)

    def _open(self, room_id: str, digest: bytes, username: str, request: dict) -> dict[str, object]:
        route, difficulty, seat = request["route"], request["difficulty"], request["host_seat"]
        scopes = {"A": request["scope_a"], "B": request["scope_b"]}
        if (not isinstance(route, str) or route not in _ROUTES or difficulty not in tuple(Difficulty)
                or seat not in ("A", "B") or not all(is_seat_ticket_value(scope) for scope in scopes.values())):
            return _refused("invalid_request")
        with closing(self._connect()) as database, database:
            database.execute(
                "INSERT INTO tianmen_rooms (room_id, publisher_hash, host_id, host_seat, route, difficulty)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(room_id) DO NOTHING",
                (room_id, digest, username, seat, route, difficulty),
            )
            existing = database.execute(
                "SELECT publisher_hash, host_id, host_seat, route, difficulty FROM tianmen_rooms WHERE room_id=?",
                (room_id,),
            ).fetchone()
            if not compare_digest(existing["publisher_hash"], digest) or tuple(existing)[1:] != (username, seat, route, difficulty):
                return _refused("room_conflict")
            saved = dict(database.execute(
                "SELECT seat, scope FROM tianmen_room_scopes WHERE room_id=?", (room_id,),
            ).fetchall())
            if saved and saved != scopes:
                return _refused("room_conflict")
            if not saved:
                database.executemany(
                    "INSERT INTO tianmen_room_scopes (room_id, seat, scope) VALUES (?, ?, ?)",
                    ((room_id, which, scope) for which, scope in scopes.items()),
                )
            database.execute(
                "INSERT INTO tianmen_room_members (room_id, seat, username) VALUES (?, ?, ?)"
                " ON CONFLICT(room_id, seat) DO NOTHING",
                (room_id, seat, username),
            )
        return {"ok": True}

    def redeem_for_room(
        self, request: dict[str, object], redeem: Callable[[str, str], str | None],
    ) -> dict[str, object]:
        if request.keys() != _FIELDS | _REDEEM_FIELDS:
            return _refused("invalid_request")
        room_id, key, seat = request["room_id"], request["publisher_key"], request["seat"]
        ticket, scope = request["ticket"], request["scope"]
        if (not isinstance(room_id, str) or _ROOM_ID.fullmatch(room_id) is None or seat not in ("A", "B")
                or not all(is_seat_ticket_value(value) for value in (key, ticket, scope))):
            return _refused("invalid_request")
        digest = sha256(key.encode("ascii")).digest()
        with closing(self._connect()) as database, database:
            database.execute("BEGIN IMMEDIATE")
            room = database.execute(
                "SELECT publisher_hash, scope, status, closed_at FROM tianmen_rooms"
                " JOIN tianmen_room_scopes USING (room_id) WHERE room_id=? AND seat=?", (room_id, seat),
            ).fetchone()
            if room is None or room["closed_at"] or not compare_digest(room["publisher_hash"], digest):
                return _refused("invalid_publisher")
            if not compare_digest(room["scope"], scope) or (username := redeem(ticket, scope)) is None:
                return _refused("invalid_ticket")
            owners = self._members(database, room_id)
            assigned = owners.get(seat)
            if (assigned is not None and assigned != username
                    or assigned is None and (username in owners.values() or room["status"] == "finished")):
                return _refused("invalid_ticket")
            database.execute(
                "INSERT INTO tianmen_verified_seats (room_id, seat, username) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (room_id, seat, username),
            )
        return {"ok": True, "username": username}

    def _append(self, room_id: str, digest: bytes, request: dict) -> dict[str, object]:
        sequence, kind, data = request["sequence"], request["event"], request["data"]
        if type(sequence) is not int or not 1 <= sequence <= 2**31 - 1:
            return _refused("invalid_request")
        with closing(self._connect()) as database, database:
            database.execute("BEGIN IMMEDIATE")
            room = database.execute("SELECT * FROM tianmen_rooms WHERE room_id=?", (room_id,)).fetchone()
            if room is None or not compare_digest(room["publisher_hash"], digest):
                return _refused("invalid_publisher")
            if not _valid_event(kind, data, room["route"]):
                return _refused("invalid_request")
            if kind == "finished":
                data = asdict(decode_delivery_result(data, _ROUTES[room["route"]]))
            payload = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
            if sequence <= room["last_sequence"]:
                previous = database.execute(
                    "SELECT event, data_json FROM tianmen_room_events WHERE room_id=? AND sequence=?",
                    (room_id, sequence),
                ).fetchone()
                return {"ok": True} if previous and tuple(previous) == (kind, payload) else _refused("event_conflict")
            if sequence != room["last_sequence"] + 1:
                return _refused("event_out_of_order")
            if room["closed_at"] or (room["status"] == "finished" and kind != "closed"):
                return _refused("room_closed")
            if kind == "seat_state":
                owners = self._members(database, room_id)
                seat, name = data["seat"], data["username"]
                if (seat in owners and owners[seat] != name) or (seat not in owners and name in owners.values()):
                    return _refused("invalid_room_member")
                if seat not in owners and not database.execute(
                    "SELECT 1 FROM tianmen_verified_seats WHERE room_id=? AND seat=? AND username=?",
                    (room_id, seat, name),
                ).fetchone():
                    return _refused("invalid_room_member")
                database.execute(
                    "INSERT INTO tianmen_room_members (room_id, seat, username) VALUES (?, ?, ?)"
                    " ON CONFLICT(room_id, seat) DO NOTHING",
                    (room_id, seat, name),
                )
            elif kind == "started":
                if room["status"] != "waiting":
                    return _refused("invalid_room_transition")
                database.execute(f"UPDATE tianmen_rooms SET status='running', started_at={_NOW_SQL} WHERE room_id=?",
                                 (room_id,))
            elif kind == "finished":
                database.execute(f"UPDATE tianmen_rooms SET status='finished', finished_at={_NOW_SQL}, result_json=?"
                                 " WHERE room_id=?", (payload, room_id))
            elif kind == "closed":
                database.execute(f"UPDATE tianmen_rooms SET closed_at={_NOW_SQL},"
                                 " status=CASE WHEN status='finished' THEN status ELSE 'aborted' END WHERE room_id=?",
                                 (room_id,))
            database.execute(
                "INSERT INTO tianmen_room_events (room_id, sequence, event, data_json) VALUES (?, ?, ?, ?)",
                (room_id, sequence, kind, payload),
            )
            database.execute("UPDATE tianmen_rooms SET last_sequence=? WHERE room_id=?", (sequence, room_id))
        return {"ok": True}

    @staticmethod
    def _members(database: sqlite3.Connection, room_id: str) -> dict[str, str]:
        return dict(database.execute(
            "SELECT seat, username FROM tianmen_room_members WHERE room_id=? ORDER BY seat", (room_id,),
        ).fetchall())

    def recent_rooms(
        self, username: str | None = None, *, before: str | None = None, limit: int = _PAGE_SIZE,
    ) -> list[dict[str, object]]:
        columns = "room_id, route, difficulty, status, created_at, started_at, finished_at, closed_at, result_json"
        with closing(self._connect()) as database, database:
            query = f"SELECT {columns} FROM tianmen_rooms"
            parameters = []
            if username is not None:
                query += " WHERE room_id IN (SELECT room_id FROM tianmen_room_members WHERE username=?)"
                parameters.append(username)
                if before is not None:
                    query += (" AND (created_at, room_id) < (SELECT created_at, room_id FROM tianmen_rooms"
                              " JOIN tianmen_room_members USING (room_id) WHERE room_id=? AND username=?)")
                    parameters.extend((before, username))
            # Full event and result rows remain available for operator inspection in SQLite.
            rows = database.execute(query + " ORDER BY created_at DESC, room_id DESC LIMIT ?", (*parameters, limit))
            rooms = []
            for row in rows:
                room = dict(row)
                room["members"] = self._members(database, room["room_id"])
                result = room.pop("result_json")
                room["result"] = json.loads(result) if result is not None else None
                rooms.append(room)
            return rooms


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="查看管理电脑上的天门山联机房间记录")
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.exit(1, "账号数据库文件不存在。请使用开发端的 accounts.sqlite3。\n")
    try:
        archive = TianmenRoomArchive(args.db, read_only=True)
        print(json.dumps(archive.recent_rooms(), ensure_ascii=False, indent=2))
    except sqlite3.Error as exc:
        print(f"无法读取联机记录。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
