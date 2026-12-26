"""Run Tianmen's central SQLite accounts and short-lived seat ticket service."""

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex
import socket
import sqlite3
import sys
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep

from rover.protocol.expert_management_codec import decode_expert_management, encode_expert_management
from rover.protocol.tianmen_accounts import (
    DEFAULT_ACCOUNT_PORT,
    LOGIN_LIFETIME_S,
    TianmenAccountError,
    TianmenAccountProfile,
    is_seat_ticket_value,
)
from rover.transport.parallel_tls_server import parallel_tls_server
from rover.transport.tcp_transport import iter_records, send_record
from rover.vehicle.accounts import AccountStore
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_invite_codes import INVITE_REQUESTS, InviteCodes
from rover.vehicle.tianmen_room_archive import TianmenRoomArchive


_TICKET_LIFETIME_S = 30.0
_MAX_TICKETS = 512
_MAX_LOGINS = 512
_FIELDS = {"type", "version", "request_id"}
_ARCHIVE_REQUESTS = {"open_tianmen_room", "record_tianmen_room_event", "list_tianmen_player_matches"}


class _SeatTickets:
    def __init__(self) -> None:
        self._lock = Lock()
        self._pending: dict[str, tuple[str, str, float]] = {}

    def issue(self, username: str, scope: str) -> str | None:
        with self._lock:
            now = monotonic()
            expired = [ticket for ticket, (_, _, expiry) in self._pending.items() if expiry <= now]
            for ticket in expired:
                del self._pending[ticket]
            if len(self._pending) >= _MAX_TICKETS:
                return None
            ticket = token_hex(32)
            self._pending[ticket] = (username, scope, now + _TICKET_LIFETIME_S)
            return ticket

    def redeem(self, ticket: str, scope: str) -> str | None:
        with self._lock:
            candidate = self._pending.get(ticket)
            if candidate is None:
                return None
            username, expected_scope, expiry = candidate
            if expiry <= monotonic():
                del self._pending[ticket]
                return None
            if scope != expected_scope:
                return None
            del self._pending[ticket]
            return username


class _LoginSessions:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[str, tuple[str, float]] = {}

    def issue(self, username: str) -> str | None:
        with self._lock:
            now = monotonic()
            expired = [token for token, (_, expiry) in self._active.items() if expiry <= now]
            for token in expired:
                del self._active[token]
            if len(self._active) >= _MAX_LOGINS:
                return None
            token = token_hex(32)
            self._active[token] = (username, now + LOGIN_LIFETIME_S)
            return token

    def lookup(self, token: object) -> str | None:
        if not is_seat_ticket_value(token):
            return None
        with self._lock:
            login = self._active.get(token)
            if login is None:
                return None
            username, expiry = login
            if expiry <= monotonic():
                del self._active[token]
                return None
            return username


def _dispatch(
    request: dict[str, object], accounts: AccountStore, tickets: _SeatTickets, logins: _LoginSessions,
) -> dict[str, object]:
    kind = request["type"]
    username, password = request.get("username"), request.get("password")
    if kind == "register_tianmen_account":
        if request.keys() != _FIELDS | {"username", "password"}:
            return {"ok": False, "reason": "invalid_request"}
        if not isinstance(username, str) or not isinstance(password, str):
            return {"ok": False, "reason": "invalid_request"}
        if (reason := accounts.register(username, password)) is not None:
            return {"ok": False, "reason": reason}
        return {"ok": True}
    if kind == "login_tianmen_account":
        if request.keys() != _FIELDS | {"username", "password"}:
            return {"ok": False, "reason": "invalid_request"}
        if not isinstance(username, str) or not isinstance(password, str):
            return {"ok": False, "reason": "invalid_request"}
        if accounts.authenticate(username, password) is None:
            return {"ok": False, "reason": "invalid_login"}
        token = logins.issue(username)
        if token is None:
            return {"ok": False, "reason": "service_busy"}
        return {"ok": True, "username": username, "token": token}

    scope = request.get("scope")
    if not is_seat_ticket_value(scope):
        return {"ok": False, "reason": "invalid_request"}
    if kind == "issue_seat_ticket":
        if "token" in request:
            if request.keys() != _FIELDS | {"token", "scope"}:
                return {"ok": False, "reason": "invalid_request"}
            username = logins.lookup(request["token"])
            if username is None:
                return {"ok": False, "reason": "login_expired"}
        else:
            if request.keys() != _FIELDS | {"username", "password", "scope"}:
                return {"ok": False, "reason": "invalid_request"}
            if not isinstance(username, str) or not isinstance(password, str):
                return {"ok": False, "reason": "invalid_request"}
            if accounts.authenticate(username, password) is None:
                return {"ok": False, "reason": "invalid_login"}
        ticket = tickets.issue(username, scope)
        if ticket is None:
            return {"ok": False, "reason": "service_busy"}
        return {"ok": True, "ticket": ticket}
    if kind == "redeem_seat_ticket":
        ticket = request.get("ticket")
        if request.keys() != _FIELDS | {"ticket", "scope"} or not is_seat_ticket_value(ticket):
            return {"ok": False, "reason": "invalid_request"}
        username = tickets.redeem(ticket, scope)
        if username is None:
            return {"ok": False, "reason": "invalid_ticket"}
        return {"ok": True, "username": username}
    return {"ok": False, "reason": "invalid_request"}


@contextmanager
def tianmen_account_listener(
    cert_dir: Path, address: tuple[str, int], database_path: Path,
) -> Iterator[tuple[str, int]]:
    accounts = AccountStore(database_path)
    tickets = _SeatTickets()
    logins = _LoginSessions()
    archive = TianmenRoomArchive(database_path)
    invites = InviteCodes(archive)

    def serve(tls: socket.socket) -> None:
        record = next(iter_records(tls, record_timeout_s=2.0), None)
        if record is None:
            return
        request = decode_expert_management(record)
        try:
            if request["type"] == "probe_tianmen_account" and request.keys() == _FIELDS:
                reply = {"ok": True}
            elif request["type"] in INVITE_REQUESTS:
                reply = invites.dispatch(request, logins.lookup, tls.getpeername()[0])
            elif request["type"] == "redeem_tianmen_room_seat_ticket":
                reply = archive.redeem_for_room(request, tickets.redeem)
            elif request["type"] in _ARCHIVE_REQUESTS:
                reply = archive.dispatch(request, logins.lookup)
            else:
                reply = _dispatch(request, accounts, tickets, logins)
        except sqlite3.Error:
            reply = {"ok": False, "reason": "database_unavailable"}
        send_record(tls, encode_expert_management("tianmen_account_result", request["request_id"], **reply))

    with parallel_tls_server(cert_dir, address, serve, max_connections=8, io_timeout_s=3.0) as endpoint:
        yield endpoint


def _save_profile(path: Path, profile: TianmenAccountProfile) -> None:
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    pending = Path(temporary.name)
    try:
        with temporary:
            temporary.write(profile.to_json())
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行天门山账号服务")
    parser.add_argument("--bind", default="127.0.0.1", help="服务使用的本机 IPv4")
    parser.add_argument("--port", type=int, default=DEFAULT_ACCOUNT_PORT)
    parser.add_argument("--data-dir", type=Path, required=True, help="保存中央账号库与证书的目录")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.port <= 65535:
            raise ValueError("账号服务端口需要是 1–65535 的整数。")
        data_dir = args.data_dir.resolve()
        cert_dir = ensure_vehicle_certificate(data_dir / "certificates", args.bind)
        profile = TianmenAccountProfile(args.bind, args.port, (cert_dir / "ca.pem").read_text("ascii"))
        with tianmen_account_listener(cert_dir, (profile.host, profile.port), data_dir / "accounts.sqlite3"):
            profile_file = data_dir / "tianmen-accounts.json"
            _save_profile(profile_file, profile)
            print(f"天门山账号服务在 {profile.host}:{profile.port} 启动", flush=True)
            print(f"公开连接配置 {profile_file}", flush=True)
            while True:
                sleep(0.25)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"账号服务无法启动。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
