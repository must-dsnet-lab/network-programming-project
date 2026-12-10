from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from rover.desktop.tianmen_account_client import login_tianmen_account
from rover.desktop.tianmen_room_archive_client import RoomArchivePublisher, list_player_matches
from rover.protocol.tianmen_accounts import TianmenAccountProfile, seat_ticket_scope
from rover.vehicle.accounts import AccountStore
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from rover.vehicle.tianmen_room_archive import TianmenRoomArchive


_RESULT = {
    "route_label": "短途", "succeeded": True, "elapsed_s": 125.5, "bay_wait_s": 12.5,
    "falling_truck": None, "reason": None, "vehicles": [
        {"truck_id": "A", "cargo_serviced": True, "collision_count": 0, "health": 100},
        {"truck_id": "B", "cargo_serviced": True, "collision_count": 1, "health": 91},
    ],
}


class TestTianmenRoomArchive(TestCase):
    def test_room_events_are_idempotent_and_history_uses_verified_login(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "accounts.sqlite3"
            accounts = AccountStore(database)
            for name in ("driver-a", "driver-b", "outsider"):
                self.assertIsNone(accounts.register(name, "test-only-password"))
            archive = TianmenRoomArchive(database)
            room_id, publisher_key = "a1" * 16, "b2" * 32
            active_logins = {"token-a": "driver-a", "token-b": "driver-b", "token-c": "outsider"}

            def request(kind, **fields):
                return archive.dispatch(
                    {"type": kind, "version": 2, "request_id": 1, **fields}, active_logins.get,
                )

            opening = dict(
                login_token="token-a", room_id=room_id, publisher_key=publisher_key,
                route="short", difficulty="normal", host_seat="A",
                scope_a="c3" * 32, scope_b="d4" * 32,
            )
            self.assertEqual(request("open_tianmen_room", **(opening | {"login_token": "expired"})),
                             {"ok": False, "reason": "login_expired"})
            self.assertEqual(request("open_tianmen_room", **opening), {"ok": True})
            self.assertEqual(request("open_tianmen_room", **opening), {"ok": True})

            def event(sequence, kind, data, key=publisher_key):
                return request(
                    "record_tianmen_room_event", room_id=room_id, publisher_key=key,
                    sequence=sequence, event=kind, data=data,
                )

            member = dict(seat="B", username="driver-b", connected=True, ai=False, left=False, fault_latched=False)
            self.assertFalse(event(1, "seat_state", member, key="12" * 32)["ok"])
            self.assertFalse(event(2, "started", {})["ok"])
            self.assertFalse(event(1, "seat_state", member)["ok"])
            claim = {
                "type": "redeem_tianmen_room_seat_ticket", "version": 2, "request_id": 1,
                "room_id": room_id, "publisher_key": publisher_key, "seat": "B",
                "scope": "d4" * 32, "ticket": "e5" * 32,
            }
            self.assertFalse(archive.redeem_for_room(claim | {"scope": "c3" * 32}, lambda *_: "driver-b")["ok"])
            self.assertFalse(archive.redeem_for_room(claim, lambda *_: "driver-a")["ok"])
            self.assertFalse(archive.redeem_for_room(
                claim | {"seat": "A", "scope": "c3" * 32}, lambda *_: "driver-b",
            )["ok"])
            self.assertEqual(archive.redeem_for_room(claim, lambda *_: "driver-b"),
                             {"ok": True, "username": "driver-b"})
            self.assertTrue(event(1, "seat_state", member)["ok"])
            self.assertTrue(event(1, "seat_state", member)["ok"])
            self.assertFalse(event(1, "seat_state", member | {"connected": False})["ok"])
            self.assertTrue(event(2, "started", {})["ok"])
            self.assertTrue(event(3, "seat_state", member | {"connected": False, "ai": True, "left": True})["ok"])
            self.assertTrue(event(4, "finished", _RESULT)["ok"])
            self.assertTrue(event(5, "closed", {})["ok"])

            archive = TianmenRoomArchive(database)
            mine = request("list_tianmen_player_matches", login_token="token-b")["matches"]
            self.assertEqual(len(mine), 1)
            self.assertEqual(mine[0]["status"], "finished")
            self.assertEqual(mine[0]["result"], _RESULT)
            self.assertEqual(mine[0]["members"], {"A": "driver-a", "B": "driver-b"})
            self.assertNotIn("publisher_key", mine[0])
            self.assertEqual(request("list_tianmen_player_matches", login_token="token-c")["matches"], [])
            self.assertFalse(request("list_tianmen_player_matches", login_token="token-c", username="driver-b")["ok"])
            self.assertEqual(len(archive.recent_rooms()), 1)

    def test_history_paginates_without_exposing_other_users_rooms(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "accounts.sqlite3"
            self.assertIsNone(AccountStore(database).register("driver-a", "test-only-password"))
            archive = TianmenRoomArchive(database)
            for number in range(13):
                self.assertTrue(archive.dispatch(
                    {"type": "open_tianmen_room", "request_id": 1, "version": 2, "login_token": "ok",
                     "room_id": f"{number:032x}", "publisher_key": "c3" * 32,
                     "route": "short", "difficulty": "normal", "host_seat": "A",
                     "scope_a": "c3" * 32, "scope_b": "d4" * 32},
                    lambda _token: "driver-a",
                )["ok"])
            query = {"type": "list_tianmen_player_matches", "request_id": 1, "version": 2, "login_token": "ok"}
            first = archive.dispatch(query, lambda _token: "driver-a")
            second = archive.dispatch(query | {"before": first["next_before"]}, lambda _token: "driver-a")
            self.assertEqual(len(first["matches"]), 12)
            self.assertEqual(len(second["matches"]), 1)
            self.assertIsNone(second["next_before"])
            self.assertEqual(len({room["room_id"] for room in first["matches"] + second["matches"]}), 13)

    def test_finished_history_uses_multiple_pages_under_the_tls_record_limit(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            certs = ensure_vehicle_certificate(root / "certs", "127.0.0.1")
            database = root / "accounts.sqlite3"
            username, password = "driver-" + "a" * 57, "test-only-password"
            self.assertIsNone(AccountStore(database).register(username, password))
            with tianmen_account_listener(certs, ("127.0.0.1", 0), database) as endpoint:
                profile = TianmenAccountProfile(*endpoint, (certs / "ca.pem").read_text("ascii"))
                login = login_tianmen_account(profile, username, password)
                for _ in range(10):
                    publisher = RoomArchivePublisher(profile)
                    publisher.open(login, "short", "normal", "A", {
                        seat: seat_ticket_scope(seat, "test-secret") for seat in ("A", "B")
                    })
                    publisher.enqueue("finished", _RESULT)
                    self.assertTrue(publisher.flush_one(wait_s=0.0))
                records = list_player_matches(profile, login)
            self.assertEqual(len(records), 10)
            self.assertEqual(len({record["room_id"] for record in records}), 10)
            self.assertTrue(all(record["result"] == _RESULT for record in records))
