from contextlib import ExitStack
from json import loads
from pathlib import Path
from queue import Queue
from runpy import run_path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.protocol.tianmen_accounts import TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.test_mountain_lan_room import _available_base_port


_GUEST_FILE = Path(__file__).resolve().parents[1].joinpath(
    "examples/android_tianmen_preflight/app/src/main/python/guest.py",
)
_HOST = "127.0.0.1"


class AndroidTianmenGuestTest(TestCase):
    def guest(self):
        return run_path(str(_GUEST_FILE))["GuestSession"]()

    def wait_for(self, read, predicate, tick=lambda: None):
        deadline = monotonic() + 6
        while monotonic() < deadline:
            tick()
            result = read()
            if result is not None and predicate(result):
                return result
            if isinstance(result, dict) and result.get("status") == "failed":
                self.fail(result.get("message"))
            sleep(0.025)
        self.fail("timed out waiting for the real room state")

    def test_rejects_bad_files_controls_and_join_without_account(self):
        guest = self.guest()
        self.assertFalse(loads(guest.configure('{"version":1}'))["ok"])
        self.assertFalse(loads(guest.invite("{" * 20_000))["ok"])
        self.assertFalse(loads(guest.join(False))["ok"])
        self.assertFalse(loads(guest.input(float("nan"), 0.0, 0.0, False))["ok"])
        self.assertFalse(loads(guest.action("invalid"))["ok"])
        self.assertEqual(loads(guest.state())["status"], "idle")
        self.assertIsNone(loads(guest.map_data()))

    def test_opted_in_control_keeps_sending_on_a_current_window_during_a_snapshot_stall(self):
        snapshot_blocked, release_snapshot = Event(), Event()
        packets = Queue()
        client = Mock()
        client.open_session.return_value = "seat-session"
        client.acquire_authority.return_value = {"accepted": True, "generation": {"epoch": "room", "number": 1}}
        client.set_authority_enabled.return_value = {"accepted": True, "control_key": "ab" * 32}
        client.issue_control_window.return_value = {"accepted": True, "window_id": "live", "lifetime_s": 0.25}

        def snapshot(_session):
            if client.issue_control_window.called:
                snapshot_blocked.set()
                release_snapshot.wait(timeout=1.0)
            return {"seat": "B", "controls": {"B": {"receiving": True}}}

        def capture(_udp, command, _address, **_fields):
            if snapshot_blocked.is_set() and not release_snapshot.is_set():
                packets.put(command)

        client.request_delivery_snapshot.side_effect = snapshot
        tls = MagicMock()
        tls.__enter__.return_value = client
        config = DeliveryLanConfig(_HOST, 19477, "B", Path("test-ca.pem"), "guest-seat")
        connection = DeliveryLanConnection(config, periodic_udp=True)
        with (
            patch("rover.desktop.mountain_lan_client.connect_expert_management", return_value=tls),
            patch("rover.desktop.mountain_lan_client.send_expert_control_command", side_effect=capture) as send,
        ):
            connection.activate_input()
            connection.start()
            try:
                self.assertTrue(snapshot_blocked.wait(timeout=2.0))
                commands = [packets.get(timeout=0.20) for _ in range(2)]
                self.assertEqual([command.window_id for command in commands], ["live", "live"])
                self.assertEqual(commands[1].seq, commands[0].seq + 1)
                self.assertEqual(commands[-1].target.brake, 1.0)
                self.assertFalse(release_snapshot.is_set())
                client.issue_control_window.assert_called_once()
            finally:
                connection.close()
                release_snapshot.set()
                connection.close(wait=True)
            sent_count = send.call_count
            sleep(0.10)
            self.assertEqual(send.call_count, sent_count)
            self.assertTrue(connection.done.is_set())

    def test_real_account_invite_signed_drive_and_leave(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            account_cert = ensure_vehicle_certificate(root / "account-certs", _HOST)
            address = stack.enter_context(tianmen_account_listener(account_cert, (_HOST, 0), root / "accounts.sqlite3"))
            profile = TianmenAccountProfile(*address, (account_cert / "ca.pem").read_text(encoding="ascii"))
            register_tianmen_account(profile, "host", "host-test-password")
            host_login = login_tianmen_account(profile, "host", "host-test-password")
            port = _available_base_port()
            host_config = DeliveryLanConfig(_HOST, port, "A", None, "host-seat", accounts=profile, login=host_login)
            host = DeliveryLanConnection(host_config, DeliveryLanHost("short", "normal", root / "room-certs", "guest-seat"))
            stack.callback(host.close, wait=True)
            host.start()
            self.wait_for(host.consume_snapshot, lambda view: view["controls"]["A"]["driver_name"] == "host")
            host.activate_input()

            invite = DeliveryRoomInvite(_HOST, port, "B", "guest-seat", host.ca_file.read_text(encoding="ascii"))
            invite_path = root / "B.rover-room"
            invite.save(invite_path)
            guest = self.guest()
            stack.callback(guest.close)
            self.assertTrue(loads(guest.configure(profile.to_json()))["ok"])
            self.assertTrue(loads(guest.register("guest", "guest-test-password"))["ok"])
            self.assertFalse(loads(guest.login("guest", "wrong-password"))["ok"])
            self.assertEqual(loads(guest.login("guest", "guest-test-password"))["username"], "guest")
            self.assertEqual(loads(guest.invite(invite_path.read_text(encoding="utf-8")))["seat"], "B")
            self.assertTrue(loads(guest.join(False))["ok"])
            state = lambda: loads(guest.state())
            connected = self.wait_for(state, lambda status: status.get("view", {}).get("controls", {}).get("B", {}).get("receiving"))
            self.assertEqual(connected["view"]["controls"]["B"]["driver_name"], "guest")
            self.assertNotIn("guest-seat", guest.state())
            geometry = loads(guest.map_data())
            self.assertAlmostEqual(geometry["end_m"] - geometry["start_m"], 775.0)
            self.assertGreater(len(geometry["points"]), 100)
            self.assertEqual(len(geometry["points"][0]), 9)

            starting_station = connected["view"]["state"]["vehicles"]["B"]["truck"]["s_m"]
            self.assertTrue(loads(guest.action("park"))["ok"])
            self.wait_for(state, lambda value: not value["view"]["state"]["vehicles"]["B"]["parking_brake"])
            forward = lambda: guest.input(0.8, 0.0, 0.0, False)
            self.wait_for(host.consume_snapshot, lambda view: (
                view["state"]["vehicles"]["B"]["truck"]["s_m"] < starting_station - 0.1
            ), tick=forward)

            self.assertTrue(loads(guest.leave())["ok"])
            self.wait_for(state, lambda value: value["status"] == "closed")
            self.wait_for(host.consume_snapshot, lambda view: view["controls"]["B"]["left"])
