"""Short-lived room discovery on the account listener. No driving credentials are stored here."""

from collections.abc import Callable
from dataclasses import dataclass
from secrets import randbelow, token_hex
from threading import Lock
from time import monotonic

from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, is_seat_ticket_value
from rover.vehicle.tianmen_room_archive import TianmenRoomArchive


_ENVELOPE = {"type", "version", "request_id"}
_PUBLISHER = {"room_id", "publisher_key"}
_ISSUE = "issue_tianmen_invite"
_LOOKUP = "resolve_tianmen_invite"
_REDEEM = "redeem_tianmen_invite_grant"
INVITE_REQUESTS = {_ISSUE, _LOOKUP, _REDEEM}
_CODE_SECONDS = 600
_GRANT_SECONDS = 30
_LIMIT = 512


@dataclass(frozen=True)
class _Listing:
    room_id: str
    endpoint: TianmenAccountProfile
    expires: float


def _error(reason: str = "invite_invalid") -> dict:
    return {"ok": False, "reason": reason}


class InviteCodes:
    def __init__(self, archive: TianmenRoomArchive) -> None:
        self._archive = archive
        self._lock = Lock()
        self._codes: dict[str, _Listing] = {}
        self._grants: dict[str, tuple[_Listing, float]] = {}
        self._attempts: dict[tuple[str, str], tuple[float, int]] = {}

    def _prune(self, now: float) -> None:
        self._codes = {c: x for c, x in self._codes.items() if x.expires > now}
        self._grants = {g: v for g, v in self._grants.items() if v[1] > now}
        self._attempts = {k: v for k, v in self._attempts.items() if v[0] > now}

    def _allowed(self, key: tuple[str, str], limit: int, now: float) -> bool:
        until, count = self._attempts.get(key, (now + 60, 0))
        if count >= limit or (not count and len(self._attempts) >= _LIMIT * 4):
            return False
        self._attempts[key] = until, count + 1
        return True

    def dispatch(self, request: dict, lookup_login: Callable[[str], str | None], peer: str) -> dict:
        kind = request["type"]
        fields = request.keys() - _ENVELOPE
        if kind == _LOOKUP and fields == {"code", "login_token"}:
            token, code = request["login_token"], request["code"]
            username = lookup_login(token) if is_seat_ticket_value(token) else None
            if not username:
                return _error("login_expired")
            if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit():
                return _error()
            with self._lock:
                now = monotonic()
                self._prune(now)
                if not self._allowed(("user", username), 6, now) or not self._allowed(("ip", peer), 24, now):
                    return _error("invite_rate_limited")
                listing = self._codes.get(code)
                parties = self._archive.invite_parties(listing.room_id) if listing else None
                if not listing or not parties or username == parties[0]:
                    return _error()
                if len(self._grants) >= _LIMIT:
                    return _error("service_busy")
                grant = token_hex(32)
                self._grants[grant] = listing, min(listing.expires, now + _GRANT_SECONDS)
                return {"ok": True, "host": listing.endpoint.host, "base_port": listing.endpoint.port,
                        "ca_pem": listing.endpoint.ca_pem, "seat": parties[1], "grant": grant}

        room, key = request.get("room_id"), request.get("publisher_key")
        if not isinstance(room, str) or not is_seat_ticket_value(key):
            return _error("invalid_request")
        if kind == _ISSUE and fields == _PUBLISHER | {"host", "base_port", "ca_pem"}:
            try:
                endpoint = TianmenAccountProfile(request["host"], request["base_port"], request["ca_pem"])
            except TianmenAccountError:
                return _error("invalid_request")
            if not 1024 <= endpoint.port <= 65532:
                return _error("invalid_request")
            with self._lock:
                now = monotonic()
                self._prune(now)
                if not self._archive.invite_parties(room, key):
                    return _error("invite_unavailable")
                if len(self._codes) >= _LIMIT and not any(x.room_id == room for x in self._codes.values()):
                    return _error("service_busy")
                for _ in range(32):
                    code = f"{randbelow(1_000_000):06d}"
                    if code not in self._codes:
                        break
                else:
                    return _error("service_busy")
                self._codes = {c: x for c, x in self._codes.items() if x.room_id != room}
                self._grants = {g: v for g, v in self._grants.items() if v[0].room_id != room}
                self._codes[code] = _Listing(room, endpoint, now + _CODE_SECONDS)
                return {"ok": True, "code": code}

        if kind == _REDEEM and fields == _PUBLISHER | {"grant"} and is_seat_ticket_value(request["grant"]):
            grant = request["grant"]
            with self._lock:
                self._prune(monotonic())
                pending = self._grants.get(grant)
                if pending and pending[0].room_id == room and self._archive.invite_parties(room, key):
                    del self._grants[grant]
                    return {"ok": True}
            return _error()
        return _error("invalid_request")
