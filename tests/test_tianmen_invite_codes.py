"""Room codes locate an existing room, never bypass its two-seat authentication."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch

from rover.desktop import mountain_lan_invite as invites
from rover.desktop import tianmen_account_client as accounts
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.tianmen_room_archive_client import RoomArchivePublisher, list_player_matches
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, TianmenLoginExpired
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.test_mountain_lan_room import _available_base_port


class RoomCodesTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        certs = ensure_vehicle_certificate(self.root / "account", "127.0.0.1")
        address = self.enterContext(tianmen_account_listener(
            certs, ("127.0.0.1", 0), self.root / "records.sqlite3"))
        self.profile = TianmenAccountProfile(*address, (certs / "ca.pem").read_text(encoding="ascii"))
        self.owner, self.other = (self.login(name) for name in ("owner", "guest"))

    def login(self, username):
        password = "room-test-only"
        accounts.register_tianmen_account(self.profile, username, password)
        return accounts.login_tianmen_account(self.profile, username, password)

    def publisher(self):
        archive = RoomArchivePublisher(self.profile)
        archive.open(self.owner, "short", "normal", "B", {"A": "a"*64, "B": "b"*64})
        return archive

    def lookup(self, code, login=None):
        return accounts._exchange(self.profile, "resolve_tianmen_invite", code=code,
                                  login_token=(login or self.other).token)

    def test_probe_requires_live_verified_service(self):
        self.assertEqual(accounts._exchange(self.profile, "probe_tianmen_account"), {"ok": True})
        accounts.probe_tianmen_account(self.profile)
        wrong = ensure_vehicle_certificate(self.root / "untrusted", "127.0.0.1")
        with self.assertRaisesRegex(TianmenAccountError, "TLS"):
            accounts.probe_tianmen_account(replace(self.profile, ca_pem=(wrong / "ca.pem").read_text()))

    def test_non_ascii_certificate_reports_normal_configuration_error(self):
        with self.assertRaises(TianmenAccountError):
            TianmenAccountProfile("127.0.0.1", 19500, "-----BEGIN CERTIFICATE-----\n损坏\n-----END CERTIFICATE-----")

    def test_legacy_probe_rejection_explains_other_join_options(self):
        with patch.object(accounts, "_exchange", return_value={"ok": False, "reason": "invalid_request"}):
            with self.assertRaisesRegex(TianmenAccountError, "手动.*文件"):
                accounts.probe_tianmen_account(self.profile)

    def test_service_preserves_leading_zeroes(self):
        with patch("rover.vehicle.tianmen_invite_codes.randbelow", return_value=17):
            code = self.publisher().issue_invite_code("127.0.0.1", 20000, self.profile.ca_pem)
        self.assertEqual(code, "000017")
        self.assertTrue(self.lookup(code)["ok"])

    def connect_guest(self, config):
        guest = DeliveryLanConnection(config)
        self.addCleanup(guest.close, wait=True)
        guest.start()
        deadline = monotonic() + 5
        while monotonic() < deadline:
            snapshot = guest.consume_snapshot()
            if snapshot and snapshot["seat"] == config.seat:
                return guest
            self.assertFalse(guest.done.is_set(), guest.error)
            sleep(0.02)
        self.fail("guest did not get the authoritative snapshot")

    def test_real_guest_seat_from_code_both_directions_and_reconnect(self):
        for match_count, seat in enumerate(("A", "B"), start=1):
            with self.subTest(seat=seat):
                port = _available_base_port()
                config = DeliveryLanConfig("127.0.0.1", port, seat, None, "owner-secret",
                                           accounts=self.profile, login=self.owner)
                host = DeliveryLanConnection(config, DeliveryLanHost(
                    "short", "normal", self.root / seat, "guest-secret"))
                self.addCleanup(host.close, wait=True)
                host.start()
                self.assertTrue(host.room.ready.wait(6))
                self.assertIsNone(host.room.error)
                code = host.room.issue_invite_code()
                self.assertRegex(code, r"^[0-9]{6}$")
                self.assertFalse(self.lookup(code, self.owner)["ok"])
                with self.assertRaises(TianmenLoginExpired):
                    invites.resolve_invite_code(self.profile, replace(self.other, token="1"*64), code)
                invite = invites.resolve_invite_code(self.profile, self.other,
                                                      f"天门山运输 · 邀请口令 {code[:3]} {code[3:]}")
                self.assertNotEqual(invite.seat, seat)
                self.assertEqual(invite.base_port, port)
                self.assertEqual(invite.credential, "guest-secret")
                guest_config = replace(invite.connection_config(), accounts=self.profile, login=self.other)
                guest = self.connect_guest(guest_config)
                deadline = monotonic() + 5
                while len(list_player_matches(self.profile, self.other)) < match_count:
                    self.assertLess(monotonic(), deadline, "guest was never bound to the room")
                    sleep(0.04)
                with self.assertRaises(TianmenAccountError):
                    host.room.issue_invite_code()
                self.assertEqual(self.lookup(code)["reason"], "invite_invalid")
                guest.leave()
                self.assertTrue(guest.done.wait(3))
                self.assertTrue(guest.left_voluntarily.is_set(), guest.error)
                guest.close(wait=True)
                # The retained invitation still works after the short code is no longer available.
                self.connect_guest(guest_config).close(wait=True)
                host.close(wait=True)

    def test_rotation_and_close_revoke_codes_and_outstanding_grants(self):
        archive = self.publisher()
        code = archive.issue_invite_code("127.0.0.1", 20000, self.profile.ca_pem)
        reply = self.lookup(code)
        self.assertEqual(reply.keys(), {"ok", "seat", "grant", "host", "base_port", "ca_pem"})
        self.assertEqual(reply["seat"], "A")
        another = archive.issue_invite_code("127.0.0.1", 20000, self.profile.ca_pem)
        self.assertNotEqual(another, code)
        self.assertFalse(self.lookup(code)["ok"])
        self.assertFalse(archive.redeem_invite(reply["grant"]))
        grant = self.lookup(another)["grant"]
        self.assertFalse(self.publisher().redeem_invite(grant))
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sum(pool.map(archive.redeem_invite, [grant]*3)), 1)
        grant = self.lookup(another)["grant"]
        archive.enqueue("closed", {})
        archive.flush_one(wait_s=0)
        self.assertFalse(archive.redeem_invite(grant))
        self.assertFalse(self.lookup(another)["ok"])
        with self.assertRaises(TianmenAccountError):
            archive.issue_invite_code("127.0.0.1", 20000, self.profile.ca_pem)

    def test_rate_limit_and_expiry_are_enforced_by_service(self):
        archive = self.publisher()
        with patch("rover.vehicle.tianmen_invite_codes.monotonic", return_value=10.) as clock:
            code = archive.issue_invite_code("127.0.0.1", 20000, self.profile.ca_pem)
            grant = self.lookup(code)["grant"]
            for _ in range(7):
                self.assertFalse(self.lookup("000000" if code != "000000" else "999999")["ok"])
            self.assertEqual(self.lookup(code)["reason"], "invite_rate_limited")
            clock.return_value += 61
            self.assertFalse(archive.redeem_invite(grant))
            self.assertTrue(self.lookup(code)["ok"])
            clock.return_value += 540
            self.assertFalse(self.lookup(code)["ok"])

    def test_malformed_codes_rejected_before_any_network_request(self):
        with patch("socket.create_connection", side_effect=AssertionError("must not connect")):
            for code in ("", "1234567", "1e4000", "１２３４５６", "123456 234567", "198.123456.1.2"):
                with self.subTest(code=code), self.assertRaises(TianmenAccountError):
                    invites.resolve_invite_code(self.profile, self.other, code)
