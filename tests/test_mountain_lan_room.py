from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from random import randrange
import socket
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost, _Driver
from rover.desktop.secure_connection import connect_expert_management


_HOST = "127.0.0.1"


def _available_base_port() -> int:
    for _ in range(20):
        try:
            with ExitStack() as stack:
                # Keep the room block below the Windows default ephemeral range.
                port = randrange(20_000, 48_000)
                for offset in range(4):
                    protocol = socket.SOCK_STREAM if offset < 2 else socket.SOCK_DGRAM
                    sock = stack.enter_context(socket.socket(socket.AF_INET, protocol))
                    sock.bind((_HOST, port + offset))
            return port
        except OSError:
            continue
    raise RuntimeError("could not find four free room ports")


class TestMountainLanRoom(unittest.TestCase):
    def _wait_for(self, connection, test):
        deadline = monotonic() + 4.0
        while monotonic() < deadline:
            view = connection.consume_snapshot()
            if view is not None and test(view):
                return view
            if connection.done.is_set():
                self.fail(connection.error or "LAN connection closed")
            sleep(0.02)
        self.fail("timed out waiting for room state")

    def test_leaving_an_already_stopped_local_driver_still_releases_the_host_seat(self):
        config = DeliveryLanConfig(_HOST, 19477, "A", None, "owner")
        options = DeliveryLanHost("short", "normal", Path("."), "guest")
        host = DeliveryLanConnection(config, options)
        host.room = Mock()
        host.done.set()
        host.close(keep_room=True)
        host.room.local_driver_left.assert_called_once_with()
        host.room.close.assert_not_called()

    def test_terminal_host_can_leave_a_guest_its_result_and_room_stops_after_guest_leaves(self):
        scene, simulation = build_delivery("short", ai_truck=None)
        for seat in ("A", "B"):
            low, high = simulation.destination_zone(seat)
            vehicle = simulation.vehicle(seat)
            truck = _at_road_point(simulation.road.at((low + high) / 2), 0, vehicle.truck.dimensions,
                                   reverse=seat == "B")
            simulation._vehicles[seat] = replace(vehicle, truck=truck)

        with TemporaryDirectory(prefix="rover-room-test-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "host-credential"),
                                         DeliveryLanHost("short", "normal", Path(directory), "guest-credential"))
            resources.callback(host.close, wait=True)
            with patch("rover.desktop.mountain_lan_client.build_delivery", return_value=(scene, simulation)):
                host.start()
                self._wait_for(host, lambda _: True)
            room = host.room
            resources.callback(room.close, wait=True)
            pem = host.ca_file.read_text(encoding="ascii")
            guest = DeliveryLanConnection(DeliveryLanConfig(
                _HOST, port, "B", None, "guest-credential", ca_pem=pem,
            ))
            resources.callback(guest.close, wait=True)
            guest.start()
            self._wait_for(guest, lambda view: view["controls"]["A"]["connected"])
            host.activate_input()
            guest.activate_input()
            self._wait_for(guest, lambda view: all(seat["receiving"] for seat in view["controls"].values()))
            host.request_action("cargo")
            guest.request_action("cargo")
            self._wait_for(host, lambda view: view["state"]["result"] is not None)

            host.close(wait=True, keep_room=True)
            result = self._wait_for(guest, lambda view: not view["controls"]["A"]["connected"])
            self.assertTrue(result["state"]["result"]["succeeded"])
            self.assertTrue(result["controls"]["B"]["connected"])
            self.assertFalse(room.done.is_set())

            guest.close(wait=True)
            self.assertTrue(room.done.wait(3.0))

    def test_bad_seat_or_credential_is_reported_in_chinese(self):
        with TemporaryDirectory(prefix="rover-room-auth-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite-secret"))
            resources.callback(host.close, wait=True)
            host.start()
            self._wait_for(host, lambda _: True)
            rejected = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "B", host.ca_file, "bad"))
            resources.callback(rejected.close, wait=True)
            rejected.start()
            self.assertTrue(rejected.done.wait(3.0))
            self.assertIn("驾驶座位", rejected.error)
            self.assertIn("凭据", rejected.error)

    def test_closing_host_room_ends_both_connections_with_guest_still_present(self):
        with TemporaryDirectory(prefix="rover-room-close-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "B", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite"))
            resources.callback(host.close, wait=True)
            host.start()
            self._wait_for(host, lambda _: True)
            guest = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", host.ca_file, "invite"))
            resources.callback(guest.close, wait=True)
            guest.start()
            self._wait_for(guest, lambda view: view["controls"]["B"]["connected"])

            host.room.close(wait=True)
            self.assertTrue(host.room.done.is_set())
            self.assertTrue(host.done.wait(3.0))
            self.assertTrue(guest.done.wait(3.0))
            self.assertIn("连接已中断", guest.error)

    def test_guest_rejoins_unfinished_room_at_stopped_pose_and_resets_only_after_udp_timeout(self):
        with TemporaryDirectory(prefix="rover-room-rejoin-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite"))
            resources.callback(host.close, wait=True)
            host.start()
            self._wait_for(host, lambda _: True)
            host.activate_input()
            self._wait_for(host, lambda view: view["controls"]["A"]["receiving"])
            config = DeliveryLanConfig(_HOST, port, "B", host.ca_file, "invite")
            brake = MountainDriveInput(0, 1, 0)

            def seat_b():
                return connect_expert_management(
                    config.management_address, ca_file=config.ca_file, server_hostname=_HOST,
                    client_id=config.seat, credential=config.credential,
                )

            with seat_b() as client, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                driver = _Driver(client, udp, config.control_address)
                driver.send(brake)
                window = self._wait_for(host, lambda view: view["controls"]["B"]["receiving"])
                self.assertEqual(window["state"]["vehicles"]["B"]["truck"]["speed_mps"], 0.0)
                self.assertEqual(client.request_delivery_action(driver.session, "park")["outcome"], "released")
                target = MountainDriveInput(0.33, 0, 0, forward_speed_limit_mps=1.5)
                client_clock = monotonic() + 2.0
                while True:
                    driver.send(target)
                    view = self._wait_for(host, lambda _: True)
                    if view["state"]["vehicles"]["B"]["truck"]["speed_mps"] > 0.2:
                        break
                    self.assertLess(monotonic(), client_clock)

            stopped = self._wait_for(host, lambda view: not view["controls"]["B"]["connected"])
            saved = stopped["state"]["vehicles"]["B"]
            self.assertEqual(saved["truck"]["speed_mps"], 0.0)
            self.assertFalse(stopped["controls"]["B"]["fault_latched"])
            self.assertTrue(stopped["controls"]["A"]["receiving"])
            self.assertFalse(host.room.done.is_set())
            self.assertIsNone(stopped["state"]["result"])
            self.assertGreater(stopped["state"]["elapsed_s"], 0)

            with seat_b() as client, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                driver = _Driver(client, udp, config.control_address)
                driver.send(brake)
                rejoined = self._wait_for(host, lambda view: view["controls"]["B"]["receiving"])
                self.assertEqual(rejoined["state"]["vehicles"]["B"], saved)
                self.assertGreaterEqual(rejoined["state"]["elapsed_s"], stopped["state"]["elapsed_s"])
                timeout = self._wait_for(host, lambda view: view["controls"]["B"]["fault_latched"])
                self.assertTrue(timeout["controls"]["B"]["connected"])
                self.assertTrue(timeout["controls"]["A"]["receiving"])
                self.assertEqual(timeout["state"]["vehicles"]["B"], saved)

            self._wait_for(host, lambda view: not view["controls"]["B"]["connected"])
            with seat_b() as client, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                session = client.open_session()
                self.assertEqual(client.acquire_authority(session)["reason"], "fault_latched")
                driver = _Driver(client, udp, config.control_address, session=session, reset_fault=True)
                driver.send(brake)
                recovered = self._wait_for(host, lambda view: view["controls"]["B"]["receiving"])
                self.assertFalse(recovered["controls"]["B"]["fault_latched"])
                self.assertEqual(recovered["state"]["vehicles"]["B"], saved)
                deadline = monotonic() + 2.0
                while True:
                    driver.send(target)
                    view = self._wait_for(host, lambda _: True)
                    if view["state"]["vehicles"]["B"]["truck"]["speed_mps"] > 0.2:
                        break
                    self.assertLess(monotonic(), deadline)
