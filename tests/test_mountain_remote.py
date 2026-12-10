import io
from pathlib import Path
import socket
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import replace
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep

from examples.demo_mountain_remote import _Driver, main
from rover.core.driving import DriveInput
from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.secure_connection import AuthenticationRejected, connect_expert_management
from rover.protocol.control_codec import AuthorityGeneration, ControlCommand
from rover.transport.udp_transport import send_expert_control_command
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import mountain_remote_server


class TestMountainRemote(unittest.TestCase):
    def _started_delivery(self, stack, *, standby=None):
        host = "127.0.0.1"
        _, simulation = build_delivery("short", "normal", ai_truck=None)
        directory = stack.enter_context(TemporaryDirectory(prefix="rover-network-pause-"))
        certs = ensure_vehicle_certificate(Path(directory), host)
        endpoints = stack.enter_context(mountain_remote_server(
            certs, {"A": {"A": b"valid-a"}, "B": {"B": b"valid-b"}}, simulation=simulation,
            host_network_available=standby.is_set if standby is not None else None,
        ))
        udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))

        def driver(seat, session_stack):
            endpoint = endpoints[seat]
            client = session_stack.enter_context(connect_expert_management(
                endpoint.management_address, ca_file=certs / "ca.pem", server_hostname=host,
                client_id=seat, credential=f"valid-{seat.lower()}",
            ))
            return _Driver(client, udp, endpoint.control_address)

        a_stack = stack.enter_context(ExitStack())
        b_stack = stack.enter_context(ExitStack())
        a, b = driver("A", a_stack), driver("B", b_stack)
        for player in (a, b):
            player.acquire()
            player.enable()
        brake = MountainDriveInput(0, 1, 0)
        self._pump_delivery(a, [(a, brake), (b, brake)], lambda view: view["state"]["elapsed_s"] > 0)
        for player in (a, b):
            self.assertEqual(player.client.request_delivery_action(player.session, "park")["outcome"], "released")
        return a, b, a_stack, b_stack, driver

    def _pump_delivery(self, observer, drivers, ready):
        deadline = monotonic() + 3.0
        while True:
            for driver, target in drivers:
                driver.send(target)
            view = observer.client.request_delivery_snapshot(observer.session)
            if ready(view):
                return view
            self.assertLess(monotonic(), deadline, view)
            sleep(0.01)

    def test_host_lan_pause_revokes_old_drive_controls_and_blocks_actions(self):
        network = Event()
        network.set()
        target = MountainDriveInput(0.70, 0, 0, forward_speed_limit_mps=2.5)
        with ExitStack() as stack:
            a, b, a_stack, b_stack, driver = self._started_delivery(stack, standby=network)
            drivers = [(a, target), (b, target)]
            self._pump_delivery(a, drivers, lambda view: all(
                vehicle["truck"]["speed_mps"] > 0.2 for vehicle in view["state"]["vehicles"].values()
            ))

            old_window = a.client.issue_control_window(a.session, a.generation)["window_id"]
            old_command = ControlCommand(
                a.session, a.seq, target, window_id=old_window,
                generation=AuthorityGeneration(a.generation["epoch"], a.generation["number"]),
            )
            network.clear()
            paused = self._pump_delivery(a, [], lambda view: view.get("pause_reason") == "host_network_unavailable")["state"]
            for vehicle in paused["vehicles"].values():
                self.assertEqual(vehicle["truck"]["speed_mps"], 0.0)
                self.assertTrue(vehicle["parking_brake"])
            for player in (a, b):
                self.assertFalse(player.client.query_authority(player.session)["owns_authority"])
            for action in ("park", "cargo"):
                reply = a.client.request_delivery_action(a.session, action)
                self.assertFalse(reply["accepted"])
                self.assertEqual(reply["reason"], "host_network_unavailable")
            self.assertEqual(a.client.request_delivery_snapshot(a.session)["state"], paused)

            network.set()
            send_expert_control_command(a.udp, old_command, a.address, key=a.key)
            waiting = self._pump_delivery(a, [], lambda view: view.get("pause_reason") == "drivers_disconnected")
            self.assertEqual(waiting["state"], paused)
            self.assertFalse(a.client.issue_control_window(a.session, a.generation)["accepted"])

            a_stack.close()
            b_stack.close()
            returned = driver("A", stack)
            returned.acquire()
            returned.enable()
            drivers = [(returned, target)]
            recovered = self._pump_delivery(returned, drivers, lambda view: view.get("pause_reason") is None)["state"]
            self.assertEqual(recovered["vehicles"], paused["vehicles"])
            self.assertEqual(returned.client.request_delivery_action(returned.session, "park")["outcome"], "released")
            following = self._pump_delivery(
                returned, drivers, lambda view: view["state"]["vehicles"]["A"]["truck"]["speed_mps"] > 0.2,
            )
            self.assertEqual(following["state"]["vehicles"]["B"], paused["vehicles"]["B"])

    def test_one_disconnect_parks_only_that_seat_and_two_freeze_the_clock(self):
        target = MountainDriveInput(0.70, 0, 0, forward_speed_limit_mps=2.5)
        with ExitStack() as stack:
            a, b, a_stack, b_stack, driver = self._started_delivery(stack)
            moving = self._pump_delivery(a, [(a, target), (b, target)], lambda view: all(
                vehicle["truck"]["speed_mps"] > 0.2 for vehicle in view["state"]["vehicles"].values()
            ))
            a_stack.close()
            apart = self._pump_delivery(b, [(b, target)], lambda view: not view["controls"]["A"]["connected"])
            self.assertIsNone(apart.get("pause_reason"))
            self.assertTrue(apart["state"]["vehicles"]["A"]["parking_brake"])
            self.assertEqual(apart["state"]["vehicles"]["A"]["truck"]["speed_mps"], 0.0)
            self.assertFalse(apart["controls"]["A"]["ai"])
            self.assertGreater(apart["state"]["elapsed_s"], moving["state"]["elapsed_s"])
            self.assertGreater(apart["state"]["vehicles"]["B"]["truck"]["speed_mps"], 0.2)

            b_stack.close()
            returned = driver("A", stack)
            stopped = self._pump_delivery(returned, [], lambda view: view.get("pause_reason") == "drivers_disconnected")["state"]
            sleep(0.15)
            self.assertEqual(returned.client.request_delivery_snapshot(returned.session)["state"], stopped)
            self.assertIsNone(stopped["result"])
            for vehicle in stopped["vehicles"].values():
                self.assertTrue(vehicle["parking_brake"])
                self.assertEqual(vehicle["truck"]["speed_mps"], 0.0)

            returned.acquire()
            returned.enable()
            recovered = self._pump_delivery(returned, [(returned, target)], lambda view: view.get("pause_reason") is None)
            self.assertEqual(recovered["state"]["vehicles"], stopped["vehicles"])

    def test_account_room_requires_ticket_and_retains_original_seat_identity(self):
        host = "127.0.0.1"
        _, simulation = build_delivery("short", "normal", ai_truck=None)
        tickets = {
            "abandon-a": ("A", "dave"), "first-a": ("A", "alice"), "return-a": ("A", "alice"),
            "race-a": ("A", "carol"), "replace-a": ("A", "carol"), "other-seat": ("B", "alice"),
            "first-b": ("B", "bob"),
        }

        def verify_ticket(seat, credential, ticket):
            match = tickets.get(ticket)
            if credential == f"valid-{seat.lower()}" and match is not None and match[0] == seat:
                del tickets[ticket]
                return match[1]
            return None

        with ExitStack() as stack:
            directory = stack.enter_context(TemporaryDirectory(prefix="rover-delivery-account-"))
            certs = ensure_vehicle_certificate(Path(directory), host)
            endpoints = stack.enter_context(mountain_remote_server(
                certs, {"A": {"A": b"valid-a"}, "B": {"B": b"valid-b"}},
                simulation=simulation, verify_account_ticket=verify_ticket,
            ))

            def connect(seat, ticket=None, credential=None):
                return connect_expert_management(
                    endpoints[seat].management_address, ca_file=certs / "ca.pem", server_hostname=host,
                    client_id=seat, credential=credential or f"valid-{seat.lower()}", account_ticket=ticket,
                )

            for options in (("A",), ("A", "first-a", "wrong-seat-credential"), ("B", "first-a")):
                with self.assertRaises(AuthenticationRejected), connect(*options):
                    self.fail("an invalid account admission was accepted")

            with connect("A", "abandon-a"):
                pass  # Login succeeded but this client disconnected before opening a driving session.

            with connect("A", "race-a") as competing, connect("A", "first-a") as client:
                session = client.open_session()
                with self.assertRaisesRegex(ValueError, "^account_seat_claimed$"):
                    competing.open_session()
                controls = client.request_delivery_snapshot(session)["controls"]
                self.assertEqual(controls["A"]["driver_name"], "alice")
                self.assertIsNone(controls["B"]["driver_name"])

            for options in (("A", "first-a"), ("A", "replace-a"), ("B", "other-seat")):
                with self.assertRaises(AuthenticationRejected), connect(*options):
                    self.fail("a replay or a different account was admitted")

            with connect("A", "return-a") as first, connect("B", "first-b") as second:
                sessions = [(client, client.open_session()) for client in (first, second)]
                for client, session in sessions:
                    controls = client.request_delivery_snapshot(session)["controls"]
                    self.assertEqual(controls["A"]["driver_name"], "alice")
                    self.assertEqual(controls["B"]["driver_name"], "bob")

    def test_two_tls_udp_clients_can_drive_and_stop_independently(self):
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            result = main(["--check"])

        self.assertEqual(result, 0, output.getvalue() + errors.getvalue())
        transcript = output.getvalue()
        self.assertIn("A advanced while B held the brake", transcript)
        self.assertIn("Both trucks moving", transcript)
        self.assertIn("A UDP watchdog latched and speed reached zero", transcript)
        self.assertIn("B continued while A was stopped", transcript)
        self.assertIn("A re-enabled with a new generation", transcript)
        self.assertIn("A TLS close stopped A while B continued", transcript)
        self.assertIn("Wrong-truck TLS credentials rejected", transcript)
        self.assertIn("Wrong-truck UDP commands rejected", transcript)
        self.assertIn("Mountain remote loopback: passed", transcript)

    def test_delivery_requires_a_valid_udp_command_and_serves_cargo_through_the_seat_owner(self):
        host = "127.0.0.1"
        _, sim = build_delivery("short", "hard", ai_truck=None)
        for seat in ("A", "B"):
            vehicle = sim.vehicle(seat)
            start, end = sim.destination_zone(seat)
            truck = _at_road_point(sim.road.at((start + end) / 2), 0, vehicle.truck.dimensions, reverse=seat == "B")
            sim._vehicles[seat] = replace(vehicle, truck=truck)

        with ExitStack() as stack:
            directory = stack.enter_context(TemporaryDirectory(prefix="rover-delivery-test-"))
            certs = ensure_vehicle_certificate(Path(directory), host)
            endpoints = stack.enter_context(mountain_remote_server(
                certs, {"A": {"seat-a": b"valid-a"}, "B": {"seat-b": b"valid-b"}},
                simulation=sim,
            ))
            udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))

            def driver(seat: str, session_stack: ExitStack) -> _Driver:
                endpoint = endpoints[seat]
                client = session_stack.enter_context(connect_expert_management(
                    endpoint.management_address, ca_file=certs / "ca.pem", server_hostname=host,
                    client_id=f"seat-{seat.lower()}", credential=f"valid-{seat.lower()}",
                ))
                return _Driver(client, udp, endpoint.control_address)

            def action(driver: _Driver, name: str) -> dict[str, object]:
                return driver.client._exchange(
                    "mountain_action", "mountain_action_result", session_id=driver.session, action=name,
                )

            def snapshot(driver: _Driver) -> dict[str, object]:
                return driver.client._exchange("mountain_snapshot", "mountain_snapshot_result", session_id=driver.session)

            a_stack = stack.enter_context(ExitStack())
            a = driver("A", a_stack)
            b = driver("B", stack)
            a.acquire()
            a.enable()
            denied = action(a, "cargo")
            self.assertFalse(denied["accepted"])
            self.assertEqual(denied["reason"], "control_inactive")
            self.assertFalse(snapshot(b)["state"]["vehicles"]["A"]["cargo_serviced"])

            a.send(DriveInput(0, 1, 0))
            snapshot(a)
            self.assertFalse(action(a, "park")["accepted"])
            brake = MountainDriveInput(0, 1, 0)
            a.send(brake)
            snapshot(a)
            self.assertEqual(action(a, "park")["outcome"], "released")
            reverse = MountainDriveInput(0.55, 0, 0, reverse=True)
            for _ in range(3):
                a.send(reverse)
                waiting = snapshot(a)["state"]
                self.assertEqual(waiting["elapsed_s"], 0.0)
                self.assertEqual(waiting["vehicles"]["A"]["truck"]["speed_mps"], 0.0)
            b.acquire()
            b.enable()
            deadline = monotonic() + 1.0
            while True:
                b.send(brake)
                a.send(reverse)
                truck = snapshot(a)["state"]["vehicles"]["A"]["truck"]
                if truck["speed_mps"] > 0.2 or monotonic() >= deadline:
                    break
                sleep(0.01)
            self.assertTrue(truck["reversing"])
            self.assertGreater(truck["speed_mps"], 0.2)
            self.assertLess(truck["s_m"], sum(sim.destination_zone("A")) / 2)
            self.assertEqual(action(a, "park")["outcome"], "moving")
            deadline = monotonic() + 1.0
            while True:
                b.send(brake)
                a.send(brake)
                truck = snapshot(a)["state"]["vehicles"]["A"]["truck"]
                if truck["speed_mps"] == 0.0 or monotonic() >= deadline:
                    break
                sleep(0.01)
            self.assertEqual(action(a, "park")["outcome"], "parked")
            result = action(a, "cargo")
            self.assertEqual(result["outcome"], "unloaded")
            state = snapshot(b)["state"]
            self.assertTrue(state["vehicles"]["A"]["cargo_serviced"])
            self.assertFalse(state["vehicles"]["B"]["cargo_serviced"])
            self.assertIsNone(state["result"])

            a_stack.close()
            deadline = monotonic() + 1.0
            while monotonic() < deadline:
                b.send(brake)
                if not snapshot(b)["controls"]["A"]["connected"]:
                    break
                sleep(0.01)
            before = snapshot(b)["state"]
            self.assertEqual(action(b, "park")["outcome"], "released")
            deadline = monotonic() + 1.0
            while True:
                b.send(MountainDriveInput(0.55, 0, 0, forward_speed_limit_mps=1.5))
                after = snapshot(b)["state"]
                if after["vehicles"]["B"]["truck"]["speed_mps"] > 0.2 or monotonic() >= deadline:
                    break
                sleep(0.01)
            self.assertEqual(after["vehicles"]["A"], before["vehicles"]["A"])
            self.assertGreater(after["vehicles"]["B"]["truck"]["speed_mps"], 0.2)
            self.assertGreater(after["elapsed_s"], before["elapsed_s"])
            deadline = monotonic() + 1.0
            while True:
                b.send(brake)
                truck = snapshot(b)["state"]["vehicles"]["B"]["truck"]
                if truck["speed_mps"] == 0.0 or monotonic() >= deadline:
                    break
                sleep(0.01)
            self.assertEqual(action(b, "park")["outcome"], "parked")
            result = action(b, "cargo")
            self.assertEqual(result["outcome"], "loaded")
            delivery = snapshot(b)
            self.assertEqual(delivery["seat"], "B")
            self.assertFalse(delivery["controls"]["A"]["connected"])
            self.assertTrue(delivery["state"]["result"]["succeeded"])
