from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rover.desktop.tianmen_account_client import (
    _exchange,
    issue_login_seat_ticket,
    issue_seat_ticket,
    login_tianmen_account,
    redeem_seat_ticket,
    register_tianmen_account,
)
from rover.protocol.tianmen_accounts import (
    TianmenAccountError,
    TianmenAccountProfile,
    TianmenLoginExpired,
    seat_ticket_scope,
)
from rover.vehicle.accounts import AccountStore
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener


class TianmenAccountsTest(TestCase):
    @classmethod
    def setUpClass(cls):
        folder = cls.enterClassContext(TemporaryDirectory())
        cls.root = Path(folder)
        cls.certs = ensure_vehicle_certificate(cls.root / "certs", "127.0.0.1")
        cls.ca = (cls.certs / "ca.pem").read_text(encoding="ascii")

    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory(dir=self.root)))
        self.db = self.data / "accounts.sqlite3"
        self.password = "test-only-password"
        self.scope = seat_ticket_scope("B", "test-room-invitation")

    def start_service(self):
        return tianmen_account_listener(self.certs, ("127.0.0.1", 0), self.db)

    def test_lobby_login_can_issue_two_scoped_seat_tickets_without_resending_password(self):
        with self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            register_tianmen_account(profile, "driver-b", self.password)
            with self.assertRaisesRegex(TianmenAccountError, "不正确"):
                login_tianmen_account(profile, "driver-b", "incorrect-password")
            login = login_tianmen_account(profile, "driver-b", self.password)
            self.assertEqual(login.username, "driver-b")
            self.assertNotIn(login.token, repr(login))

            changed_name = replace(login, username="forged-driver")
            for source in (login, changed_name):
                ticket = issue_login_seat_ticket(profile, source, self.scope)
                self.assertIsNone(redeem_seat_ticket(profile, ticket, seat_ticket_scope("A", "test-room-invitation")))
                self.assertEqual(redeem_seat_ticket(profile, ticket, self.scope), "driver-b")
                self.assertIsNone(redeem_seat_ticket(profile, ticket, self.scope))

    def test_lobby_login_rejects_expired_tokens_after_time_or_service_restart(self):
        with self.start_service() as endpoint, patch(
            "rover.vehicle.tianmen_accounts.monotonic", return_value=100.0,
        ) as clock:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            register_tianmen_account(profile, "driver-b", self.password)
            login = login_tianmen_account(profile, "driver-b", self.password)
            clock.return_value += 24 * 60 * 60
            with self.assertRaises(TianmenLoginExpired):
                issue_login_seat_ticket(profile, login, self.scope)
            login_after_expiry = login_tianmen_account(profile, "driver-b", self.password)

        with self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            with self.assertRaises(TianmenLoginExpired):
                issue_login_seat_ticket(profile, login_after_expiry, self.scope)
            updated = login_tianmen_account(profile, "driver-b", self.password)
            self.assertEqual(updated.username, "driver-b")

    def test_room_ticket_redemption_delegates_to_archive_with_ticket_validator(self):
        with patch(
            "rover.vehicle.tianmen_accounts.TianmenRoomArchive.redeem_for_room", create=True,
        ) as redeem, self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            register_tianmen_account(profile, "driver-b", self.password)
            ticket = issue_seat_ticket(profile, "driver-b", self.password, self.scope)
            redeem.side_effect = lambda request, validate: {
                "ok": True,
                "username": validate(request["ticket"], self.scope),
            }
            result = _exchange(profile, "redeem_tianmen_room_seat_ticket", ticket=ticket)
            self.assertEqual(result, {"ok": True, "username": "driver-b"})
            self.assertIsNone(redeem_seat_ticket(profile, ticket, self.scope))

    def test_registration_and_seat_verified_against_same_db_after_restart(self):
        with self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            register_tianmen_account(profile, "driver-b", self.password)
            with self.assertRaises(TianmenAccountError):
                register_tianmen_account(profile, "driver-b", self.password)
            with self.assertRaises(TianmenAccountError):
                issue_seat_ticket(profile, "driver-b", "incorrect-password", self.scope)

        self.assertEqual(AccountStore(self.db).list_accounts(), [("driver-b", "observer")])
        with self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            ticket = issue_seat_ticket(profile, "driver-b", self.password, self.scope)
            for other_scope in (
                seat_ticket_scope("A", "test-room-invitation"),
                seat_ticket_scope("B", "different-room-invitation"),
            ):
                self.assertIsNone(redeem_seat_ticket(profile, ticket, other_scope))
            self.assertEqual(redeem_seat_ticket(profile, ticket, self.scope), "driver-b")
            self.assertIsNone(redeem_seat_ticket(profile, ticket, self.scope))

    def test_ticket_redemption_is_atomic_and_expires(self):
        with self.start_service() as endpoint, patch(
            "rover.vehicle.tianmen_accounts.monotonic", return_value=100.0,
        ) as clock, ThreadPoolExecutor(max_workers=4) as pool:
            profile = TianmenAccountProfile(*endpoint, self.ca)
            register_tianmen_account(profile, "driver-b", self.password)
            ticket = issue_seat_ticket(profile, "driver-b", self.password, self.scope)
            futures = [pool.submit(redeem_seat_ticket, profile, ticket, self.scope) for _ in range(4)]
            self.assertEqual([future.result() for future in futures].count("driver-b"), 1)

            ticket = issue_seat_ticket(profile, "driver-b", self.password, self.scope)
            clock.return_value += 600.0
            self.assertIsNone(redeem_seat_ticket(profile, ticket, self.scope))

    def test_desktop_uses_only_the_configured_ca(self):
        other_certs = ensure_vehicle_certificate(self.root / "other-certs", "127.0.0.1")
        with self.start_service() as endpoint:
            profile = TianmenAccountProfile(*endpoint, (other_certs / "ca.pem").read_text("ascii"))
            with self.assertRaisesRegex(TianmenAccountError, "证书"):
                register_tianmen_account(profile, "driver-b", self.password)
        self.assertEqual(AccountStore(self.db).list_accounts(), [])

    def test_separate_operator_profile_is_loaded_or_rejected(self):
        profile = TianmenAccountProfile("127.0.0.1", 19476, self.ca)
        file = self.data / "tianmen-accounts.json"
        file.write_text(profile.to_json(), encoding="utf-8")
        with patch.dict("os.environ", {"ROVER_TIANMEN_ACCOUNTS": str(file)}):
            self.assertEqual(TianmenAccountProfile.from_environment(), profile)
            file.write_text("{}", encoding="utf-8")
            with self.assertRaises(TianmenAccountError):
                TianmenAccountProfile.from_environment()
        with patch.dict("os.environ", {"ROVER_TIANMEN_ACCOUNTS": ""}):
            self.assertIsNone(TianmenAccountProfile.from_environment())
