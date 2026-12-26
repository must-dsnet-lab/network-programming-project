"""Host link loss ordered against per-seat control timeouts."""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from examples.demo_mountain_remote import _Driver
from rover.core.mountain_simulation import MountainDriveInput
from rover.core.tianmen_delivery import build_delivery
from rover.core.vehicle_model import VehicleState
from rover.desktop.secure_connection import connect_expert_management
from rover.vehicle.control_watchdog import AcceptedTarget, CONTROL_TIMEOUT_S
from rover.vehicle.expert_management_runtime import ExpertManagementRuntime
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.mountain_remote import (
    _DeliveryNetworkState, _TruckChannel, _run_traffic, mountain_remote_server,
)


def _dispatch(channel, connection, action, **fields):
    channel.guard, (_, reply) = channel.management._dispatch(
        channel.guard, connection, connection, {"type": action, **fields}, 0.0, 0.0,
    )
    return reply


class HostPauseTests(unittest.TestCase):
    def test_loss_between_watchdog_and_status_cannot_publish_stale_ownership(self):
        lost = Event()
        runtime = ExpertManagementRuntime({}, 1.0, control_blocked=lost.is_set)
        channel = _TruckChannel(runtime, Mock(), None, None)
        session = _dispatch(channel, "local", "open_session")["session_id"]
        self.assertTrue(_dispatch(channel, "local", "acquire_authority", session_id=session)["accepted"])
        channel.guard = runtime.advance_time(channel.guard, 0.0)
        lost.set()
        status = _dispatch(channel, "local", "query_authority", session_id=session)
        self.assertFalse(status["owns_authority"])
        self.assertIsNone(status["authority_generation"])
        self.assertEqual(status["allowed_actions"], [])

    def test_pause_cancels_transfer_already_waiting_for_stopped_pose(self):
        runtime = ExpertManagementRuntime({}, 1.0)
        channel = _TruckChannel(runtime, Mock(), None, None)
        session = _dispatch(channel, "old", "open_session")["session_id"]
        next_session = _dispatch(channel, "new", "open_session")["session_id"]
        grant = _dispatch(channel, "old", "acquire_authority", session_id=session)["generation"]
        reply = _dispatch(channel, "old", "transfer_authority", session_id=session,
                          generation=grant, target_session_id=next_session)
        self.assertTrue(reply["accepted"])
        self.assertIsNotNone(runtime.authority.pending_holder)
        channel.guard = runtime.revoke_active_control(channel.guard)
        runtime.observe_vehicle(channel.guard, VehicleState(), now_s=0.1)
        self.assertIsNone(runtime.authority.pending_holder)
        self.assertIsNone(runtime.authority.grant)

    def test_loss_while_polling_either_seat_stops_this_tick_before_timeout(self):
        for interrupted in ("A", "B"):
            with self.subTest(interrupted=interrupted):
                _, simulation = build_delivery("short", "normal", ai_truck=None)
                channels = {}
                for seat in ("A", "B"):
                    runtime = ExpertManagementRuntime({}, 1.0)
                    channel = channels[seat] = _TruckChannel(runtime, Mock(), None, None)

                    session = _dispatch(channel, seat, "open_session")["session_id"]
                    grant = _dispatch(channel, seat, "acquire_authority", session_id=session)["generation"]
                    _dispatch(channel, seat, "set_authority_enabled",
                              session_id=session, generation=grant, enabled=True)
                    channel.guard = replace(
                        channel.guard, last_accepted=AcceptedTarget(MountainDriveInput(0.6, 0, 0), 0.0),
                    )
                    simulation.toggle_parking_brake(seat)

                online = Event()
                online.set()
                network = _DeliveryNetworkState()
                stop = Event()

                def read_udp(sock, **_kwargs):
                    if sock is channels[interrupted].control_socket:
                        online.clear()

                def clock():
                    return CONTROL_TIMEOUT_S - 0.001 if online.is_set() else CONTROL_TIMEOUT_S

                with (
                    patch("rover.vehicle.mountain_remote.try_receive_expert_control_command", read_udp),
                    patch("rover.vehicle.mountain_remote.monotonic", clock),
                    patch("rover.vehicle.expert_management_runtime.monotonic", clock),
                ):
                    _run_traffic(channels, stop, simulation, lambda *_: stop.set(), None, dict,
                                 network, online.is_set)
                self.assertEqual(network.pause_reason, "host_network_unavailable")
                self.assertEqual(simulation.elapsed_s, 0.0)
                for seat, channel in channels.items():
                    self.assertTrue(simulation.vehicle(seat).parking_brake)
                    self.assertFalse(channel.guard.fault_latched)
                    self.assertIsNone(channel.guard.last_accepted)
                    self.assertIsNone(channel.management.authority.grant)

    def test_prior_guest_timeout_and_host_loss_require_independent_explicit_resets(self):
        for owner, peer in (("A", "B"), ("B", "A")):
            with self.subTest(owner=owner):
                self._check_guest_timeout_then_host_return(owner, peer, leave=False)

    def test_host_can_reclaim_parked_ai_while_guest_is_still_disconnected(self):
        for owner, peer in (("A", "B"), ("B", "A")):
            with self.subTest(owner=owner):
                self._check_guest_timeout_then_host_return(owner, peer, leave=True)

    def _check_guest_timeout_then_host_return(self, owner, peer, *, leave):
        online = Event()
        online.set()
        host = "127.0.0.1"
        _, simulation = build_delivery("short", "normal", ai_truck=None)
        with ExitStack() as stack:
            directory = stack.enter_context(TemporaryDirectory(prefix="rover-host-pause-"))
            certs = ensure_vehicle_certificate(Path(directory), host)
            endpoints = stack.enter_context(mountain_remote_server(
                certs, {seat: {seat: b"example"} for seat in ("A", "B")},
                simulation=simulation, host_network_available=online.is_set, host_seat=owner,
            ))

            udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))

            def connect(seat, resources):
                client = resources.enter_context(connect_expert_management(
                    endpoints[seat].management_address, ca_file=certs / "ca.pem", server_hostname=host,
                    client_id=seat, credential="example",
                ))
                return _Driver(client, udp, endpoints[seat].control_address)

            def wait_for(driver, predicate, *sending):
                deadline = monotonic() + 3.0
                while True:
                    for sender in sending:
                        sender.send(MountainDriveInput(0.6, 0, 0, forward_speed_limit_mps=2.5))
                    view = driver.client.request_delivery_snapshot(driver.session)
                    if predicate(view):
                        return view
                    self.assertLess(monotonic(), deadline, view)

            old = stack.enter_context(ExitStack())
            peer_stack = stack.enter_context(ExitStack())
            local, guest = connect(owner, old), connect(peer, peer_stack)
            # The lobby has no driving task yet. Losing the host interface
            # while waiting for the first controls must not lock either seat.
            online.clear()
            wait_for(local, lambda v: v["pause_reason"] == "host_network_unavailable")
            online.set()
            lobby = wait_for(local, lambda v: v["pause_reason"] is None)
            self.assertFalse(any(c["fault_latched"] for c in lobby["controls"].values()))
            for player in (local, guest):
                player.acquire()
                player.enable()
            wait_for(local, lambda v: v["state"]["elapsed_s"] > 0, local, guest)
            for player in (local, guest):
                response = player.client.request_delivery_action(player.session, "park")
                self.assertEqual(response["outcome"], "released")
            # Only the guest stops sending. A live TLS socket alone cannot
            # keep a vehicle moving past the normal UDP watchdog deadline.
            lost = wait_for(local, lambda v: v["controls"][peer]["fault_latched"], local)
            self.assertTrue(lost["state"]["vehicles"][peer]["parking_brake"])
            self.assertGreater(lost["state"]["vehicles"][owner]["truck"]["speed_mps"], 0)
            self.assertIsNone(lost["pause_reason"])
            if leave:
                peer_stack.close()
                wait_for(local, lambda v: not v["controls"][peer]["connected"], local)
                self.assertTrue(local.client.request_delivery_leave(local.session)["accepted"])
                parked = wait_for(local, lambda v: v["pause_reason"] == "drivers_disconnected")
                self.assertTrue(parked["controls"][owner]["ai"])
                self.assertIsNone(parked["state"]["result"])
                online.clear()
                wait_for(local, lambda v: v["pause_reason"] == "host_network_unavailable")
                online.set()
                wait_for(local, lambda v: v["pause_reason"] == "drivers_disconnected")
                old.close()
                returned = connect(owner, stack)
                client, session = returned.client, returned.session
                self.assertEqual(client.request_delivery_snapshot(session)["state"], parked["state"])
                self.assertEqual(client.acquire_authority(session)["reason"], "seat_left")
                handback = client.request_delivery_resume(session, reset_fault=False)
                self.assertTrue(handback["accepted"])
                returned.generation = handback["generation"]
                returned.renewed_at_s = monotonic()
                self.assertEqual(client.reset_control(session)["reason"], "fault_not_latched")
                returned.enable()
                resumed = wait_for(returned, lambda v: v["pause_reason"] is None, returned)
                self.assertGreater(resumed["state"]["elapsed_s"], parked["state"]["elapsed_s"])
                self.assertTrue(resumed["controls"][owner]["receiving"])
                self.assertFalse(resumed["controls"][owner]["ai"])
                self.assertTrue(resumed["state"]["vehicles"][owner]["parking_brake"])
                self.assertFalse(resumed["controls"][peer]["connected"])
                self.assertTrue(resumed["controls"][peer]["fault_latched"])
                self.assertEqual(client.request_delivery_action(session, "park")["outcome"], "released")
                moving = wait_for(
                    returned, lambda v: v["state"]["vehicles"][owner]["truck"]["speed_mps"] > 0.1, returned,
                )
                self.assertEqual(moving["state"]["vehicles"][peer], parked["state"]["vehicles"][peer])
                return
            online.clear()
            paused = wait_for(local, lambda v: v["pause_reason"] == "host_network_unavailable")
            for vehicle in paused["state"]["vehicles"].values():
                self.assertTrue(vehicle["parking_brake"])
                self.assertEqual(vehicle["truck"]["speed_mps"], 0)
            for player, action in ((local, local.client.acquire_authority), (guest, guest.client.reset_control)):
                self.assertEqual(player.client.query_authority(player.session)["allowed_actions"], [])
                self.assertEqual(action(player.session)["reason"], "host_network_unavailable")
            online.set()
            waiting = wait_for(local, lambda v: v["pause_reason"] == "drivers_disconnected")
            self.assertEqual(waiting["state"], paused["state"])
            self.assertTrue(waiting["controls"][owner]["fault_latched"])
            self.assertTrue(waiting["controls"][peer]["fault_latched"])
            self.assertFalse(local.client.issue_control_window(local.session, local.generation)["accepted"])
            self.assertFalse(local.client.reset_control(local.session)["accepted"])
            # A delayed close from the old connection must not stop its successor.
            returned = connect(owner, stack)
            self.assertEqual(returned.client.acquire_authority(returned.session)["reason"], "fault_latched")
            self.assertTrue(returned.client.reset_control(returned.session)["accepted"])
            returned.acquire()
            returned.enable()
            self.assertFalse(local.client.reset_control(local.session)["accepted"])
            self.assertTrue(returned.client.query_authority(returned.session)["owns_authority"])
            old.close()
            resumed = wait_for(returned, lambda v: v["pause_reason"] is None, returned)
            self.assertTrue(resumed["controls"][owner]["receiving"])
            self.assertEqual(resumed["state"]["vehicles"], waiting["state"]["vehicles"])
            self.assertGreater(resumed["state"]["elapsed_s"], waiting["state"]["elapsed_s"])
            self.assertEqual(guest.client.acquire_authority(guest.session)["reason"], "fault_latched")
            self.assertTrue(guest.client.reset_control(guest.session)["accepted"])
            guest.acquire()
