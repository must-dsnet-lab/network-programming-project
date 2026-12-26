from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from random import randrange
import socket
import ssl
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost, DeliveryLanRoom, _Driver
from rover.desktop.secure_connection import connect_expert_management
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.protocol.control_codec import ControlCommand
from rover.protocol.tianmen_accounts import TianmenAccountProfile, TianmenLoginExpired
from rover.transport.udp_transport import send_expert_control_command
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener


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

    def test_host_accepts_tls_connections_with_platform_provisioned_certificates(self):
        with TemporaryDirectory(prefix="rover-room-certificate-") as directory, ExitStack() as resources:
            root = Path(directory)
            provision = Mock(side_effect=ensure_vehicle_certificate)
            config = DeliveryLanConfig(_HOST, _available_base_port(), "B", None, "owner")
            options = DeliveryLanHost("short", "normal", root, "guest", certificate_provider=provision)
            host = DeliveryLanConnection(config, options)
            resources.callback(host.close, wait=True)
            host.start()
            self._wait_for(host, lambda view: view["seat"] == "B")

            guest = DeliveryLanConnection(DeliveryLanConfig(_HOST, config.base_port, "A", host.ca_file, "guest"))
            resources.callback(guest.close, wait=True)
            guest.start()
            self._wait_for(guest, lambda view: view["seat"] == "A")
            self.assertEqual(provision.call_args.args, (root, _HOST))

    def test_local_host_keeps_tls_identity_and_udp_when_advertised_address_is_unavailable(self):
        advertised = "192.0.2.10"
        with TemporaryDirectory(prefix="rover-room-loopback-") as directory, ExitStack() as resources:
            config = DeliveryLanConfig(advertised, _available_base_port(), "A", None, "owner")
            options = DeliveryLanHost("short", "normal", Path(directory), "guest", bind_host="0.0.0.0")
            host = DeliveryLanConnection(config, options, connection_host=_HOST)
            resources.callback(host.close, wait=True)
            host.start()
            host.activate_input()
            connected = self._wait_for(host, lambda view: view["controls"]["A"]["receiving"])
            self.assertEqual(connected["seat"], "A")
            self.assertEqual(host.config.host, advertised)

    def test_host_lan_loss_pauses_authoritative_clock_even_if_local_sockets_survive(self):
        self._check_host_lan_loss(close_local_first=False)

    def test_host_lan_loss_still_latches_if_local_driver_socket_already_closed(self):
        self._check_host_lan_loss(close_local_first=True)

    def _check_host_lan_loss(self, *, close_local_first):
        with TemporaryDirectory(prefix="rover-room-lan-pause-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite"))
            resources.callback(host.room.close, wait=True)
            resources.callback(host.close, wait=True, keep_room=True)
            host.start()
            self._wait_for(host, lambda view: view["seat"] == "A")
            peer = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "B", host.ca_file, "invite"))
            resources.callback(peer.close, wait=True)
            peer.start()
            host.activate_input()
            peer.activate_input()
            self._wait_for(host, lambda view: view["state"]["elapsed_s"] > 0.0)
            host.request_action("park")
            peer.request_action("park")
            self._wait_for(host, lambda view: all(
                not vehicle["parking_brake"] for vehicle in view["state"]["vehicles"].values()))

            if close_local_first:
                host.close(wait=True, keep_room=True)
                lost = self._wait_for(peer, lambda view: not view["controls"]["A"]["connected"])
                self.assertFalse(lost["controls"]["A"]["ai"])
                self.assertFalse(host.room.host_reset_required)
            host.room.set_lan_available(False)
            self.assertTrue(host.done.wait(4.0))
            self.assertTrue(peer.done.wait(4.0))
            reconnect = DeliveryLanConnection(replace(host.config, ca_file=host.ca_file))
            resources.callback(reconnect.close, wait=True)
            reconnect.start()
            frozen = self._wait_for(reconnect, lambda view: view.get("pause_reason") == "host_network_unavailable")
            sleep(0.16)
            still_frozen = self._wait_for(reconnect, lambda view: view.get("pause_reason") == "host_network_unavailable")
            self.assertEqual(still_frozen["state"]["elapsed_s"], frozen["state"]["elapsed_s"])
            self.assertTrue(all(vehicle["parking_brake"] for vehicle in frozen["state"]["vehicles"].values()))
            self.assertTrue(still_frozen["controls"]["A"]["fault_latched"])
            self.assertFalse(still_frozen["controls"]["B"]["fault_latched"])
            self.assertTrue(host.room.host_reset_required)

            host.room.set_lan_available(True)
            waiting = self._wait_for(reconnect, lambda view: view.get("pause_reason") == "drivers_disconnected")
            self.assertEqual(waiting["state"]["elapsed_s"], frozen["state"]["elapsed_s"])
            reconnect.activate_input()
            self.assertTrue(reconnect.done.wait(4))
            self.assertTrue(reconnect.reset_required)
            self.assertTrue(host.room.host_reset_required)
            # The unaffected peer can return first. Neither rejoining the room
            # nor receiving fresh peer input clears the owner's latch.
            guest = DeliveryLanConnection(peer.config)
            resources.callback(guest.close, wait=True)
            guest.start()
            guest.activate_input()
            resumed = self._wait_for(guest, lambda view: view["state"]["elapsed_s"] > frozen["state"]["elapsed_s"])
            self.assertTrue(all(vehicle["parking_brake"] for vehicle in resumed["state"]["vehicles"].values()))
            self.assertTrue(resumed["controls"]["A"]["fault_latched"])
            confirmed = DeliveryLanConnection(replace(reconnect.config, reset_fault=True), returning_room=host.room)
            resources.callback(confirmed.close, wait=True)
            confirmed.start()
            confirmed.activate_input()
            back = self._wait_for(confirmed, lambda view: view["controls"]["A"]["receiving"])
            self.assertFalse(back["controls"]["A"]["fault_latched"])
            self.assertTrue(back["state"]["vehicles"]["A"]["parking_brake"])
            self.assertFalse(host.room.host_reset_required)

    def test_cancelled_room_finishes_even_before_its_listener_starts(self):
        provision = Mock(side_effect=AssertionError("cancelled room must not load certificates"))
        config = DeliveryLanConfig(_HOST, 19477, "A", None, "owner")
        options = DeliveryLanHost("short", "normal", Path("."), "guest", certificate_provider=provision)
        room = DeliveryLanRoom(config, options)

        room.close(wait=True)
        self.assertTrue(room.done.is_set())
        self.assertTrue(room.ready.is_set())
        room.start()
        room.close(wait=True)
        self.assertFalse(room.can_resume)
        provision.assert_not_called()

    def test_local_host_only_can_reenter_its_authorized_seat_during_account_outage(self):
        with TemporaryDirectory(prefix="rover-host-reentry-") as directory, ExitStack() as resources:
            root = Path(directory)
            certs = ensure_vehicle_certificate(root / "central", _HOST)
            endpoint = resources.enter_context(tianmen_account_listener(certs, (_HOST, 0), root / "accounts.sqlite3"))
            profile = TianmenAccountProfile(*endpoint, (certs / "ca.pem").read_text(encoding="ascii"))
            register_tianmen_account(profile, "alice", "alice-test-password")
            login = login_tianmen_account(profile, "alice", "alice-test-password")
            config = DeliveryLanConfig(_HOST, _available_base_port(), "A", None, "owner", accounts=profile,
                                       username="alice", login=login)
            host = DeliveryLanConnection(config, DeliveryLanHost("short", "normal", root / "room", "guest"))
            resources.callback(host.room.close, wait=True)
            resources.callback(host.close, wait=True, keep_room=True)
            host.start()
            self._wait_for(host, lambda view: view["controls"]["A"]["driver_name"] == "alice")
            host.close(wait=True, keep_room=True)
            returning = replace(config, ca_file=host.ca_file)

            def attempt(candidate, room=host.room):
                conn = DeliveryLanConnection(candidate, returning_room=room)
                resources.callback(conn.close, wait=True)
                conn.start()
                return conn

            def rejected(candidate, room=host.room):
                conn = attempt(candidate, room)
                self.assertTrue(conn.done.wait(4))
                self.assertIsNotNone(conn.error)
                self.assertFalse(conn.reset_required)
                return conn

            exchange = "rover.desktop.tianmen_account_client._verified_tls_socket"
            with patch(exchange, side_effect=ssl.SSLCertVerificationError()):
                self.assertIn("TLS", rejected(returning).error)
            room = host.room
            ticket = room._local_return_ticket(returning, login, _HOST)
            self.assertIsNotNone(ticket)
            self.assertIsNone(room._redeem_local_return("B", "guest", ticket))
            self.assertEqual(room._redeem_local_return("A", "owner", ticket), "alice")
            self.assertIsNone(room._redeem_local_return("A", "owner", ticket))
            with patch("rover.desktop.mountain_lan_client.monotonic", return_value=login.local_deadline):
                self.assertIsNone(room._local_return_ticket(returning, login, _HOST))
            with patch(exchange, side_effect=ConnectionRefusedError()):
                rejected(returning, None)
                rejected(replace(returning, seat="B", credential="guest"))
                rejected(replace(returning, credential="different"))
                rejected(replace(returning, login=replace(login, token="0" * 64)))
                rejected(replace(returning, base_port=config.base_port + 1))
                conn = attempt(returning)
                conn.activate_input()
                frame = self._wait_for(conn, lambda view: view["controls"]["A"]["receiving"])
                self.assertEqual(frame["controls"]["A"]["driver_name"], "alice")
                self.assertFalse(conn.config.reset_fault)
                conn.close(wait=True)
            with patch("rover.desktop.mountain_lan_client.issue_login_seat_ticket",
                       side_effect=TianmenLoginExpired("登录已失效")):
                self.assertTrue(rejected(returning).login_expired)
            with patch(exchange, side_effect=ConnectionRefusedError()):
                rejected(returning)
            refreshed = replace(returning, login=login_tianmen_account(profile, "alice", "alice-test-password"))
            online = attempt(refreshed)
            self._wait_for(online, lambda view: view["controls"]["A"]["driver_name"] == "alice")
            online.close(wait=True)
            with patch(exchange, side_effect=ConnectionRefusedError()):
                rejected(returning)
                self._wait_for(attempt(refreshed), lambda view: view["controls"]["A"]["driver_name"] == "alice")

    def test_central_accounts_join_named_seats_and_publish_the_result_for_both_players(self):
        with TemporaryDirectory(prefix="rover-room-accounts-") as directory, ExitStack() as resources:
            root = Path(directory)
            certs = ensure_vehicle_certificate(root / "central-certificate", _HOST)
            endpoint = resources.enter_context(tianmen_account_listener(
                certs, (_HOST, 0), root / "accounts.sqlite3",
            ))
            profile = TianmenAccountProfile(*endpoint, (certs / "ca.pem").read_text(encoding="ascii"))
            for username in ("alice", "bob", "outsider"):
                register_tianmen_account(profile, username, f"{username}-test-password")
            alice = login_tianmen_account(profile, "alice", "alice-test-password")
            bob = login_tianmen_account(profile, "bob", "bob-test-password")
            outsider = login_tianmen_account(profile, "outsider", "outsider-test-password")

            port = _available_base_port()
            host_config = DeliveryLanConfig(
                _HOST, port, "A", None, "owner", accounts=profile, login=alice,
            )
            options = DeliveryLanHost("short", "normal", root / "room-certificate", "invite")
            rejected = DeliveryLanConnection(
                replace(host_config, login=None, username="alice", password="wrong-password"), options,
            )
            resources.callback(rejected.close, wait=True)
            rejected.start()
            self.assertTrue(rejected.done.wait(4.0))
            self.assertIsNotNone(rejected.error)
            self.assertTrue(rejected.room.done.wait(4.0))
            self.assertNotIn("wrong-password", rejected.error)

            host = DeliveryLanConnection(host_config, options)
            resources.callback(host.close, wait=True)
            host.start()
            self._wait_for(host, lambda view: view["controls"]["A"]["driver_name"] == "alice")
            self.assertIsNone(host.config.password)
            guest = DeliveryLanConnection(DeliveryLanConfig(
                _HOST, port, "B", host.ca_file, "invite", accounts=profile, login=bob,
            ))
            resources.callback(guest.close, wait=True)
            guest.start()
            host.activate_input()
            guest.activate_input()
            view = self._wait_for(guest, lambda snapshot: all(
                value["receiving"] for value in snapshot["controls"].values()))
            self.assertEqual(view["controls"]["A"]["driver_name"], "alice")
            self.assertEqual(view["controls"]["B"]["driver_name"], "bob")
            guest.leave()
            self.assertTrue(guest.done.wait(2.0))
            self._wait_for(host, lambda state: state["controls"]["B"]["ai"])
            host.leave()
            self.assertTrue(host.done.wait(2.0))
            deadline = monotonic() + 4.0
            while True:
                matches = list_player_matches(profile, bob)
                if matches and matches[0]["status"] == "finished" and matches[0]["closed_at"]:
                    break
                self.assertLess(monotonic(), deadline, host.room.archive_warning)
                sleep(0.04)
            self.assertEqual(matches, list_player_matches(profile, alice))
            self.assertEqual(matches[0]["members"], {"A": "alice", "B": "bob"})
            self.assertEqual(matches[0]["result"]["reason"], "both_left")
            self.assertEqual(list_player_matches(profile, outsider), [])

    def test_leaving_an_already_stopped_local_driver_still_releases_the_host_seat(self):
        config = DeliveryLanConfig(_HOST, 19477, "A", None, "owner")
        options = DeliveryLanHost("short", "normal", Path("."), "guest")
        host = DeliveryLanConnection(config, options)
        host.room = Mock()
        host.done.set()
        host.close(keep_room=True)
        host.room.local_driver_left.assert_called_once_with()
        host.room.close.assert_not_called()

    def test_voluntary_host_exit_hands_live_pose_to_ai_and_two_exits_settle_as_failure(self):
        scene, sim = build_delivery("short", ai_truck=None)
        with TemporaryDirectory(prefix="rover-room-leave-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite"))
            resources.callback(host.close, wait=True)
            with patch("rover.desktop.mountain_lan_client.build_delivery", return_value=(scene, sim)):
                host.start()
                self._wait_for(host, lambda _: True)
            resources.callback(host.room.close, wait=True)
            guest = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "B", host.ca_file, "invite"))
            resources.callback(guest.close, wait=True)
            guest.start()
            original_send = host._send_input
            former_controls = []

            def capture_controls(driver, *, action_ready):
                original_send(driver, action_ready=action_ready)
                if not former_controls:
                    former_controls.append(driver)

            with patch.object(host, "_send_input", side_effect=capture_controls):
                host.activate_input()
                guest.activate_input()
                initial = self._wait_for(guest, lambda view: all(
                    value["receiving"] for value in view["controls"].values()))
                host.leave()
                self.assertTrue(host.done.wait(2.0))
            self.assertTrue(host.left_voluntarily.is_set())
            host.close(wait=True, keep_room=True)
            former = former_controls[0]
            stale = ControlCommand(
                former.session, former._sequence, MountainDriveInput(0, 1, 0),
                window_id=former._window_id, generation=former.generation,
            )
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stale_udp:
                send_expert_control_command(stale_udp, stale, former.address, key=former.key)
            taken_over = self._wait_for(guest, lambda view: view["controls"]["A"]["ai"]
                                        and view["state"]["vehicles"]["A"]["truck"]["speed_mps"] > 0.1)
            self.assertTrue(taken_over["controls"]["A"]["left"])
            self.assertFalse(taken_over["controls"]["A"]["connected"])
            self.assertFalse(taken_over["controls"]["A"]["receiving"])
            self.assertTrue(taken_over["controls"]["B"]["receiving"])
            self.assertGreater(taken_over["state"]["vehicles"]["A"]["truck"]["s_m"],
                               initial["state"]["vehicles"]["A"]["truck"]["s_m"])
            self.assertIsNone(taken_over["state"]["result"])
            self.assertFalse(host.room.done.is_set())

            with connect_expert_management(
                host.config.management_address, ca_file=host.ca_file, server_hostname=_HOST,
                client_id="A", credential="owner",
            ) as former_driver:
                former_session = former_driver.open_session()
                self.assertEqual(former_driver.acquire_authority(former_session)["reason"], "seat_left")

            rejoin = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", host.ca_file, "owner"))
            resources.callback(rejoin.close, wait=True)
            rejoin.start()
            self._wait_for(rejoin, lambda view: view["controls"]["A"]["left"])
            rejoin.activate_input()
            returned = self._wait_for(rejoin, lambda view: view["controls"]["A"]["receiving"])
            self.assertFalse(returned["controls"]["A"]["ai"])
            self.assertFalse(returned["controls"]["A"]["left"])
            truck = returned["state"]["vehicles"]["A"]["truck"]
            self.assertGreaterEqual(truck["s_m"], taken_over["state"]["vehicles"]["A"]["truck"]["s_m"])
            self.assertEqual(truck["speed_mps"], 0.0)
            self.assertTrue(returned["state"]["vehicles"]["A"]["parking_brake"])
            self.assertGreaterEqual(returned["state"]["elapsed_s"], taken_over["state"]["elapsed_s"])
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stale_udp:
                send_expert_control_command(stale_udp, stale, former.address, key=former.key)

            rejoin.request_action("park")
            self._wait_for(rejoin, lambda view: not view["state"]["vehicles"]["A"]["parking_brake"])
            deadline = monotonic() + 2.0
            while True:
                rejoin.submit_input(MountainDriveInput(0.4, 0.0, 0.0, forward_speed_limit_mps=1.5))
                if self._wait_for(rejoin, lambda _view: True)["state"]["vehicles"]["A"]["truck"]["speed_mps"] > 0.2:
                    break
                self.assertLess(monotonic(), deadline)

            rejoin.leave()
            self.assertTrue(rejoin.done.wait(2.0))
            self.assertTrue(rejoin.left_voluntarily.is_set())

            guest.leave()
            self.assertTrue(guest.done.wait(2.0))
            self.assertTrue(guest.left_voluntarily.is_set())
            self.assertTrue(host.room.done.wait(3.0))
            self.assertIsNotNone(sim.delivery_result)
            self.assertEqual(sim.delivery_result.reason, "both_left")
            self.assertFalse(sim.delivery_result.succeeded)
            self.assertIsNone(sim.delivery_result.falling_truck)
            self.assertTrue(all(vehicle.collision_count == 0 for vehicle in sim.delivery_result.vehicles))

    def test_explicit_leave_during_udp_fault_still_allows_ai_to_unload_and_keep_completed_result(self):
        scene, sim = build_delivery("short", ai_truck=None)
        for seat in ("A", "B"):
            start, end = sim.destination_zone(seat)
            current = sim.vehicle(seat)
            truck = _at_road_point(sim.road.at((start + end) / 2), 0, current.truck.dimensions,
                                   reverse=seat == "B")
            sim._vehicles[seat] = replace(current, truck=truck)
        with TemporaryDirectory(prefix="rover-room-ai-cargo-") as directory, ExitStack() as resources:
            port = _available_base_port()
            host = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "A", None, "owner"),
                                         DeliveryLanHost("short", "normal", Path(directory), "invite"))
            resources.callback(host.close, wait=True)
            with patch("rover.desktop.mountain_lan_client.build_delivery", return_value=(scene, sim)):
                host.start()
                self._wait_for(host, lambda _: True)
            resources.callback(host.room.close, wait=True)
            guest = DeliveryLanConnection(DeliveryLanConfig(_HOST, port, "B", host.ca_file, "invite"))
            resources.callback(guest.close, wait=True)
            guest.start()
            host.activate_input()
            guest.activate_input()
            first = self._wait_for(guest, lambda view: all(value["receiving"] for value in view["controls"].values()))
            self.assertFalse(first["state"]["vehicles"]["A"]["cargo_serviced"])

            with patch.object(host, "_send_input", return_value=None):
                self._wait_for(guest, lambda view: view["controls"]["A"]["fault_latched"])
                host.leave()
                self.assertTrue(host.done.wait(2.0))
            self.assertTrue(host.left_voluntarily.is_set())
            host.close(wait=True, keep_room=True)
            unloaded = self._wait_for(guest, lambda view: view["state"]["vehicles"]["A"]["cargo_serviced"])
            self.assertTrue(unloaded["controls"]["A"]["ai"])
            self.assertFalse(unloaded["state"]["vehicles"]["A"]["loaded"])
            self.assertIsNone(unloaded["state"]["result"])
            self.assertTrue(host.room.can_resume)

            config = DeliveryLanConfig(_HOST, port, "A", host.ca_file, "owner")
            protected = DeliveryLanConnection(config)
            resources.callback(protected.close, wait=True)
            protected.start()
            self._wait_for(protected, lambda view: view["controls"]["A"]["left"])
            protected.activate_input()
            self.assertTrue(protected.done.wait(2.0))
            self.assertIn("保护停车", protected.error)
            self._wait_for(guest, lambda view: view["controls"]["A"]["ai"])

            returned = DeliveryLanConnection(replace(config, reset_fault=True))
            resources.callback(returned.close, wait=True)
            returned.start()
            returned.activate_input()
            reclaimed = self._wait_for(returned, lambda view: view["controls"]["A"]["receiving"])
            self.assertFalse(reclaimed["controls"]["A"]["ai"])
            self.assertTrue(reclaimed["state"]["vehicles"]["A"]["parking_brake"])
            self.assertTrue(reclaimed["state"]["vehicles"]["A"]["cargo_serviced"])

            guest.request_action("cargo")
            completed = self._wait_for(returned, lambda view: view["state"]["result"] is not None)
            self.assertTrue(completed["state"]["result"]["succeeded"])
            completed_result = sim.delivery_result
            self.assertIsNone(completed_result.reason)
            self.assertFalse(host.room.can_resume)

            guest.leave()
            self.assertTrue(guest.done.wait(2.0))
            self.assertTrue(guest.left_voluntarily.is_set())
            self._wait_for(returned, lambda view: not view["controls"]["B"]["connected"])
            self.assertFalse(host.room.done.is_set())
            returned.close(wait=True)
            self.assertTrue(host.room.done.wait(3.0))
            self.assertIs(sim.delivery_result, completed_result)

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
            self.assertTrue(saved["parking_brake"])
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
                self.assertEqual(client.request_delivery_action(driver.session, "park")["outcome"], "released")
                deadline = monotonic() + 2.0
                while True:
                    driver.send(target)
                    view = self._wait_for(host, lambda _: True)
                    if view["state"]["vehicles"]["B"]["truck"]["speed_mps"] > 0.2:
                        break
                    self.assertLess(monotonic(), deadline)
