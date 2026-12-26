"""Invitation redemption is a single TLS exchange, separate from driver login."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rover.core.tianmen_delivery import build_delivery
from rover.desktop.secure_connection import AuthenticationRejected, _verified_tls_socket, connect_expert_management
from rover.protocol.expert_management_codec import decode_expert_management, encode_expert_management
from rover.transport.tcp_transport import iter_records, send_record
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import mountain_remote_server


class TestInviteChannel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.certs = ensure_vehicle_certificate(Path(root), "127.0.0.1")
        cls.ca = cls.certs / "ca.pem"

    def room(self, *, host="A", verify=True, redeem=None):
        _, simulation = build_delivery("short", "normal", ai_truck=None)
        return mountain_remote_server(
            self.certs, {"A": {"A": b"driver-a"}, "B": {"B": b"driver-b"}},
            simulation=simulation, host_seat=host,
            verify_account_ticket=(lambda seat, credential, ticket: None) if verify else None,
            redeem_guest_invite=redeem,
        )

    def request(self, endpoint, **fields):
        with _verified_tls_socket(endpoint.management_address, self.ca, "127.0.0.1", 3.0) as tls:
            send_record(tls, encode_expert_management("redeem_tianmen_invite", 17, **fields))
            records = iter_records(tls)
            reply = decode_expert_management(next(records))
            self.assertEqual(reply.pop("request_id"), 17)
            self.assertEqual(reply.pop("version"), 2)
            self.assertIsNone(next(records, None), "invitation connection must close before driver login")
            return reply

    def test_only_guest_port_returns_credential_and_regular_login_is_still_required(self):
        for host, guest in (("A", "B"), ("B", "A")):
            credential = "driver-" + guest.lower()
            grants = {"a" * 64: credential}
            with self.subTest(host=host), self.room(host=host, redeem=lambda g: grants.pop(g, None)) as ports:
                self.assertEqual(self.request(ports[host], grant="a" * 64),
                                 {"type": "management_error", "reason": "authentication_required"})
                self.assertEqual(self.request(ports[guest], grant="a" * 64),
                                 {"type": "tianmen_invite_result", "ok": True, "credential": credential})
                self.assertEqual(self.request(ports[guest], grant="a" * 64),
                                 {"type": "tianmen_invite_result", "ok": False})
                with self.assertRaises(AuthenticationRejected):
                    with connect_expert_management(ports[guest].management_address, ca_file=self.ca,
                                                   server_hostname="127.0.0.1", client_id=guest,
                                                   credential=credential):
                        self.fail("a room credential cannot replace an account ticket")

    def test_invalid_fields_never_reach_callback_and_errors_do_not_leak(self):
        calls = []

        def unavailable(grant):
            calls.append(grant)
            raise RuntimeError("private failure")

        with self.room(redeem=unavailable) as ports:
            for fields in ({}, {"grant": 123456}, {"grant": "1" * 63}, {"grant": "z" * 64},
                           {"grant": "b" * 64, "seat": "A"}, {"grant": "c" * 64}):
                with self.subTest(fields=fields):
                    self.assertEqual(self.request(ports["B"], **fields),
                                     {"type": "tianmen_invite_result", "ok": False})
            self.assertEqual(calls, ["c" * 64])

    def test_channel_requires_a_known_host_and_the_account_service(self):
        for host, verify in ((None, True), ("A", False)):
            with self.subTest(host=host), self.room(host=host, verify=verify, redeem=lambda g: "secret") as ports:
                self.assertEqual(self.request(ports["B"], grant="d" * 64),
                                 {"type": "management_error", "reason": "authentication_required"})
