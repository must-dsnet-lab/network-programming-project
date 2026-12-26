"""Report host-owned lifecycle events and query the signed-in player's history."""

from queue import Empty, SimpleQueue
from secrets import token_hex

from rover.desktop.tianmen_account_client import _exchange, _refusal
from rover.protocol.tianmen_accounts import (
    TianmenAccountError, TianmenAccountProfile, TianmenLogin, is_seat_ticket_value,
)


class RoomArchivePublisher:
    def __init__(self, profile: TianmenAccountProfile) -> None:
        self._profile = profile
        self._room_id = token_hex(16)
        self._publisher_key = token_hex(32)
        self._events: SimpleQueue[tuple[str, dict[str, object]]] = SimpleQueue()
        self._pending: tuple[str, dict[str, object]] | None = None
        self._sequence = 1

    def open(
        self, login: TianmenLogin, route: str, difficulty: str, host_seat: str,
        scopes: dict[str, str],
    ) -> None:
        reply = _exchange(
            self._profile, "open_tianmen_room", login_token=login.token, room_id=self._room_id,
            publisher_key=self._publisher_key, route=route, difficulty=difficulty, host_seat=host_seat,
            scope_a=scopes["A"], scope_b=scopes["B"],
        )
        if reply != {"ok": True}:
            raise _refusal(reply)

    def issue_invite_code(self, host: str, port: int, ca_pem: str) -> str:
        reply = _exchange(
            self._profile, "issue_tianmen_invite", room_id=self._room_id,
            publisher_key=self._publisher_key, host=host, base_port=port, ca_pem=ca_pem,
        )
        code = reply.get("code")
        if (reply.get("ok") is not True or not isinstance(code, str)
                or len(code) != 6 or not code.isascii() or not code.isdigit()):
            raise _refusal(reply)
        return code

    def redeem_invite(self, grant: str) -> bool:
        return is_seat_ticket_value(grant) and _exchange(
            self._profile, "redeem_tianmen_invite_grant", room_id=self._room_id,
            publisher_key=self._publisher_key, grant=grant,
        ) == {"ok": True}

    def enqueue(self, event: str, data: dict[str, object]) -> None:
        self._events.put((event, data))

    @property
    def has_pending_events(self) -> bool:
        return self._pending is not None or not self._events.empty()

    def redeem(self, seat: str, ticket: str, scope: str) -> str | None:
        reply = _exchange(
            self._profile, "redeem_tianmen_room_seat_ticket", room_id=self._room_id,
            publisher_key=self._publisher_key, seat=seat, ticket=ticket, scope=scope,
        )
        if reply == {"ok": False, "reason": "invalid_ticket"}:
            return None
        username = reply.get("username")
        if reply.get("ok") is not True or not isinstance(username, str) or not username:
            raise _refusal(reply)
        return username

    def flush_one(self, *, wait_s: float) -> bool:
        """Retry the same sequence until it is acknowledged. Return False when idle."""
        if self._pending is None:
            try:
                self._pending = self._events.get(timeout=wait_s)
            except Empty:
                return False
        event, data = self._pending
        reply = _exchange(
            self._profile, "record_tianmen_room_event", room_id=self._room_id,
            publisher_key=self._publisher_key, sequence=self._sequence, event=event, data=data,
        )
        if reply != {"ok": True}:
            raise _refusal(reply)
        self._sequence += 1
        self._pending = None
        return True


def list_player_matches(profile: TianmenAccountProfile, login: TianmenLogin) -> list[dict]:
    matches = []
    before = None
    while True:
        fields = {"login_token": login.token}
        if before is not None:
            fields["before"] = before
        reply = _exchange(profile, "list_tianmen_player_matches", **fields)
        if reply.get("ok") is not True:
            raise _refusal(reply)
        page = reply.get("matches")
        next_before = reply.get("next_before")
        if not isinstance(page, list) or not all(isinstance(item, dict) for item in page):
            raise TianmenAccountError("联机记录返回了无效的列表。")
        matches.extend(page)
        if next_before is None:
            return matches
        if not page or not isinstance(next_before, str) or next_before != page[-1].get("room_id") or next_before == before:
            raise TianmenAccountError("联机记录返回了无效的分页位置。")
        before = next_before
