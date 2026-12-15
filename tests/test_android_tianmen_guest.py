from contextlib import ExitStack
from dataclasses import replace
from json import loads
from pathlib import Path
from queue import Queue
from runpy import run_path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, TianmenLoginExpired
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.test_mountain_lan_room import _available_base_port


_GUEST_FILE = Path(__file__).resolve().parents[1].joinpath(
    "examples/android_tianmen_preflight/app/src/main/python/guest.py",
)
_HOST = "127.0.0.1"


class AndroidTianmenGuestTest(TestCase):
    def guest(self, *args, **kwargs):
        return run_path(str(_GUEST_FILE))["GuestSession"](*args, **kwargs)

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

    def test_guest_link_loss_requests_brake_and_disconnects_without_voluntary_leave(self):
        guest = self.guest()
        connection = Mock(done=Event(), feedback=Queue())
        connection.consume_snapshot.return_value = None
        guest._connection = connection
        guest._status = "joined"
        self.assertTrue(loads(guest.set_lan_available(False))["ok"])
        connection.submit_input.assert_called_once_with(MountainDriveInput(0.0, 1.0, 0.0))
        connection.close.assert_called_once_with(keep_room=False)
        connection.leave.assert_not_called()
        state = loads(guest.state())
        self.assertEqual(state["status"], "closed")
        self.assertIn("本机局域网中断", state["message"])
        self.assertNotIn("房间已暂停", state["message"])
        self.assertFalse(state["reset_required"])
        self.assertNotIn("departure_title", state)

    def test_recovery_is_in_cab_has_one_manual_action_and_never_leaves_or_resets_on_its_own(self):
        guest = self.guest()
        config = DeliveryLanConfig(_HOST, 19477, "B", Path("test-ca.pem"), "driver")
        guest._invite = Mock(seat="B")
        guest._invite.connection_config.return_value = config
        guest._profile = Mock()
        guest._login = Mock(username="guest")
        connection = Mock(done=Event(), feedback=Queue(), login_expired=False, config=config,
                          left_voluntarily=Event(), error=None)
        connection.consume_snapshot.return_value = None
        guest._start(connection, "connecting")
        guest._status = "joined"
        guest.set_lan_available(False)
        offline = loads(guest.state())
        self.assertTrue(offline["recovery_active"])
        self.assertFalse(offline["recovery_ready"])
        self.assertFalse(loads(guest.reconnect())["ok"])
        connection.done.set()
        guest.set_lan_available(True)
        ready = loads(guest.state())
        self.assertTrue(ready["recovery_ready"])
        self.assertFalse(ready["reset_required"])
        self.assertFalse(loads(guest.reconnect(True))["ok"])
        self.assertFalse(loads(guest.join(True))["ok"])
        connection.leave.assert_not_called()
        with patch.dict(guest._start.__globals__, DeliveryLanConnection=Mock()) as registry:
            create = registry["DeliveryLanConnection"]
            retry = create.return_value
            retry.done = Event()
            retry.feedback = Queue()
            retry.left_voluntarily = Event()
            retry.consume_snapshot.return_value = None
            retry.login_expired = False
            retry.reset_required = True
            retry.error = "本车保护停车"
            self.assertTrue(loads(guest.reconnect())["ok"])
            self.assertFalse(create.call_args.args[0].reset_fault)
            self.assertFalse(loads(guest.reconnect())["ok"])
            self.assertFalse(loads(guest.state())["recovery_ready"])
            retry.done.set()
            locked = loads(guest.state())
            self.assertTrue(locked["reset_required"])
            self.assertIn("复位并重连", locked["message"])
            self.assertFalse(loads(guest.reconnect(False))["ok"])
            self.assertTrue(loads(guest.reconnect(True))["ok"])
            self.assertTrue(create.call_args.args[0].reset_fault)
            retry.reset_required = False
            retry.login_expired = True
            retry.error = "登录已过期"
            expired = loads(guest.state())
            self.assertTrue(expired["recovery_active"])
            self.assertFalse(expired["recovery_ready"])
            self.assertFalse(expired["reset_required"])
            self.assertFalse(loads(guest.reconnect(True))["ok"])
            self.assertNotIn("username", expired)
            retry.leave.assert_not_called()
            self.assertEqual(create.call_count, 2)

    def test_pause_and_failed_rejoin_only_offer_reset_for_confirmed_own_lock(self):
        for reason in ("host_network_unavailable", "paused_error", "unknown", "fault_latched"):
            with self.subTest(reason=reason):
                guest = self.guest()
                guest._invite = Mock(seat="A")
                connection = Mock(done=Event(), feedback=Queue(), login_expired=False,
                                  left_voluntarily=Event(), error="连接已中断。",
                                  reset_required=reason == "fault_latched",
                                  host_network_unavailable=reason == "paused_error")
                guest._start(connection, "connecting")
                connection.consume_snapshot.return_value = None
                if reason == "host_network_unavailable":
                    connection.consume_snapshot.return_value = {"pause_reason": reason}
                connection.done.set()
                state = loads(guest.state())
                self.assertEqual(state["reset_required"], reason == "fault_latched")
                if reason != "unknown":
                    self.assertTrue(state["guest_reconnect_ready"])
                    self.assertIn("复位并重连" if reason == "fault_latched" else "房间已暂停", state["message"])
                self.assertNotIn("departure_title", state)
                connection.activate_input.assert_not_called()

    def test_dismissing_a_broken_link_does_not_leave_and_new_invitation_cannot_inherit_consent(self):
        guest = self.guest()
        guest._invite = Mock(seat="B")
        guest._profile, guest._login = Mock(), Mock(username="driver")
        connection = Mock(done=Event(), feedback=Queue(), login_expired=False,
                          left_voluntarily=Event(), reset_required=True, error="保护停车")
        connection.consume_snapshot.return_value = None
        guest._start(connection, "connecting")
        connection.done.set()
        self.assertTrue(loads(guest.state())["reset_required"])
        self.assertTrue(loads(guest.dismiss_recovery())["ok"])
        connection.leave.assert_not_called()
        self.assertTrue(loads(guest.state())["reset_required"])
        with patch.object(guest, "_load", return_value=Mock(seat="A", host=_HOST)):
            self.assertTrue(loads(guest.invite("{}"))["ok"])
        fresh = loads(guest.state())
        self.assertFalse(fresh["recovery_active"])
        self.assertFalse(fresh["reset_required"])
        self.assertFalse(loads(guest.reconnect(True))["ok"])
        self.assertFalse(loads(guest.join(True))["ok"])

    def test_leave_without_a_usable_final_frame_never_promises_ai_or_settlement(self):
        guest = self.guest()
        _, sim = build_delivery("short", ai_truck=None)
        config = DeliveryLanConfig(_HOST, 19477, "B", Path("test-ca.pem"), "driver")
        sim.leave_delivery_seat("B")
        stale = {"state": encode_delivery_snapshot(sim), "seat": "B",
                 "controls": {"B": {"ai": True, "left": True}}}
        for view in (None, dict(stale, seat="A"), dict(stale, state={}), dict(stale, controls={})):
            with self.subTest(frame=view is not None):
                connection = Mock(config=config, done=Event(), feedback=Queue(), login_expired=False,
                                  left_voluntarily=Event(), error=None, leave_snapshot=view)
                connection.consume_snapshot.return_value = None
                guest._start(connection, "connecting")
                self.assertNotIn("departure_title", loads(guest.state()))
                guest._simulation = sim
                guest._view = stale
                guest._status = "joined"
                self.assertTrue(loads(guest.leave())["ok"])
                connection.consume_snapshot.return_value = stale
                connection.left_voluntarily.set()
                connection.done.set()
                reply = loads(guest.state())
                self.assertEqual(reply["status"], "closed")
                self.assertEqual(reply.get("departure_title"), "已退出驾驶位")
                self.assertIn("暂未收到", reply["message"])
                self.assertNotIn("AI", reply["message"])
                self.assertNotIn("view", reply)

    def test_final_received_frame_can_report_own_lock_after_socket_closes(self):
        guest = self.guest()
        guest._invite = Mock(seat="A")
        config = DeliveryLanConfig(_HOST, 19477, "A", Path("test-ca.pem"), "driver")
        connection = Mock(config=config, done=Event(), feedback=Queue(), login_expired=False,
                          left_voluntarily=Event(), error="连接已中断。", reset_required=False,
                          host_network_unavailable=False)
        guest._start(connection, "connecting")
        guest._status = "joined"
        guest._control_established = True
        connection.consume_snapshot.return_value = {
            "seat": "A", "state": {"result": None}, "controls": {"A": {"fault_latched": True}},
        }
        connection.done.set()
        state = loads(guest.state())
        self.assertTrue(state["guest_reconnect_ready"])
        self.assertTrue(state["reset_required"])
        self.assertIn("复位并重连", state["message"])

    def test_guest_requires_explicit_reconnect_for_a_latch_after_receiving_control(self):
        guest = self.guest()
        _, simulation = build_delivery("short", ai_truck=None)
        world = encode_delivery_snapshot(simulation)

        def snapshot(*, own_receiving=False, own_latched=False, peer_latched=False):
            def control(receiving, latched):
                return {"connected": True, "enabled": not latched, "receiving": receiving,
                        "fault_latched": latched, "ai": False, "left": False}

            return {"state": world, "controls": {
                "A": control(not peer_latched, peer_latched), "B": control(own_receiving, own_latched),
            }}

        def connection_with(*frames):
            config = DeliveryLanConfig(_HOST, 19477, "B", Path("test-ca.pem"), "driver")
            connection = Mock(config=config, done=Event(), feedback=Queue(), login_expired=False,
                              left_voluntarily=Event(), error=None)
            connection.consume_snapshot.side_effect = (*frames, None)
            return connection

        guest._invite = Mock(seat="B")
        connection = connection_with(snapshot(own_latched=True), snapshot(own_receiving=True, peer_latched=True),
                                     snapshot(), snapshot(own_latched=True))
        guest._start(connection, "connecting")
        for _ in range(3):
            live = loads(guest.state())
            self.assertEqual(live["status"], "joined")
            self.assertFalse(live["reset_required"])
            connection.close.assert_not_called()
        connection.activate_input.assert_called_once_with()

        disconnected = loads(guest.state())
        self.assertEqual(disconnected["status"], "closed")
        self.assertTrue(disconnected["guest_reconnect"])
        self.assertTrue(disconnected["reset_required"])
        self.assertIn("复位并重连", disconnected["message"])
        connection.close.assert_called_once_with(keep_room=False)
        connection.leave.assert_not_called()
        connection.done.set()
        self.assertTrue(loads(guest.state())["guest_reconnect_ready"])
        guest.set_lan_available(False)
        guest.set_lan_available(True)
        restored = loads(guest.state())
        self.assertTrue(restored["reset_required"])
        self.assertIn("复位并重连", restored["message"])

        reconnect = connection_with(snapshot(own_latched=True), snapshot(own_receiving=True))
        guest._start(reconnect, "reconnecting")
        self.assertEqual(loads(guest.state())["status"], "joined")
        reconnect.activate_input.assert_called_once_with()
        resumed = loads(guest.state())
        self.assertEqual(resumed["status"], "joined")
        self.assertFalse(resumed["reset_required"])
        reconnect.close.assert_not_called()

    def test_android_input_moves_a_loaded_truck_uphill_using_the_shared_speed_band(self):
        guest = self.guest()
        _, world = build_delivery("short", ai_truck=None)
        vehicle = world.vehicle("A")
        # The short route's uphill ramp here exceeds the legacy full-power launch grade.
        truck = _at_road_point(world.road.at(5398.0), 0.0, vehicle.truck.dimensions)
        world._vehicles["A"] = replace(vehicle, truck=truck, parking_brake=False)
        self.assertTrue(vehicle.loaded)
        connection = DeliveryLanConnection(DeliveryLanConfig(_HOST, 19477, "A", Path("test-ca.pem"), "owner"))

        with patch.object(guest, "_drive_connection", return_value=connection):
            self.assertTrue(loads(guest.input(1.0, 0.0, 0.0, False))["ok"])
            forward = connection._current_input()
            for _ in range(35):
                world.step(forward, MountainDriveInput(0.0, 1.0, 0.0), 0.02)
            self.assertGreater(world.vehicle("A").truck.s_m, truck.s_m + 0.2)
            self.assertAlmostEqual(forward.forward_speed_limit_mps, 24.0 / 3.6)

    def test_android_input_rejects_invalid_speed_bands_and_preserves_reverse_request(self):
        guest = self.guest()
        connection = DeliveryLanConnection(DeliveryLanConfig(_HOST, 19477, "A", Path("test-ca.pem"), "owner"))

        with patch.object(guest, "_drive_connection", return_value=connection):
            self.assertTrue(loads(guest.input(0.75, 0.0, 0.20, True, 100))["ok"])
            expected = MountainDriveInput(0.75, 0.0, 0.20, True, forward_speed_limit_mps=48.0 / 3.6)
            self.assertEqual(connection._current_input(), expected)
            with patch.object(connection, "submit_input", wraps=connection.submit_input) as submit:
                for invalid in (True, -20, 21, 120, 60.0, "60"):
                    with self.subTest(invalid=invalid):
                        self.assertFalse(loads(guest.input(1.0, 0.0, 0.0, False, invalid))["ok"])
                submit.assert_not_called()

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

            self.assertTrue(loads(guest.set_lan_available(False))["ok"])
            offline = self.wait_for(state, lambda value: value.get("guest_reconnect", False))
            self.assertFalse(offline["guest_reconnect_ready"])
            self.assertFalse(loads(guest.input(1.0, 0.0, 0.0, False))["ok"])
            interrupted = self.wait_for(host.consume_snapshot, lambda view: not view["controls"]["B"]["connected"])
            self.assertFalse(interrupted["controls"]["B"]["left"])
            self.assertTrue(interrupted["controls"]["A"]["receiving"])
            self.assertTrue(loads(guest.set_lan_available(True))["ok"])
            self.wait_for(state, lambda value: value["guest_reconnect_ready"])
            self.assertFalse(loads(guest.reconnect(True))["ok"])
            self.assertTrue(loads(guest.reconnect())["ok"])
            recovered = self.wait_for(state, lambda value: not value["recovery_active"] or value["reset_required"])
            if recovered["reset_required"]:
                self.assertTrue(loads(guest.reconnect(True))["ok"])
            recovered = self.wait_for(state, lambda value: (
                value.get("view", {}).get("controls", {}).get("B", {}).get("receiving")
            ))
            self.assertFalse(recovered["recovery_active"])
            self.assertTrue(recovered["view"]["state"]["vehicles"]["B"]["parking_brake"])

            self.assertTrue(loads(guest.leave())["ok"])
            left = self.wait_for(state, lambda value: value["status"] == "closed")
            self.assertIn("AI 已接管 B 车", left["message"])
            self.assertIn("我的联机记录", left["message"])
            self.wait_for(host.consume_snapshot, lambda view: view["controls"]["B"]["left"])

            self.assertTrue(loads(guest.join(False))["ok"])
            resumed = self.wait_for(state, lambda value: value.get("view", {}).get("controls", {}).get("B", {}).get("receiving"))
            self.assertNotIn("departure_title", resumed)
            host.leave()
            self.assertTrue(host.done.wait(3))
            self.wait_for(state, lambda value: value["view"]["controls"]["A"]["ai"])
            self.assertTrue(loads(guest.leave())["ok"])
            final = self.wait_for(state, lambda value: value["status"] == "closed")
            self.assertEqual(final.get("departure_title"), "运输失败")
            self.assertIn("双方", final["message"])
            self.assertFalse(final["guest_reconnect"])
            self.assertTrue(host.room.done.wait(5))
            matches = list_player_matches(profile, host_login)
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["result"]["reason"], "both_left")

    def test_host_network_pause_locks_only_a_playing_owner_and_guest_can_return_first(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            cert = ensure_vehicle_certificate(root / "account-certs", _HOST)
            address = stack.enter_context(tianmen_account_listener(cert, (_HOST, 0), root / "accounts.sqlite3"))
            profile = TianmenAccountProfile(*address, (cert / "ca.pem").read_text(encoding="ascii"))
            owner = self.guest(str(root), certificate_provider=ensure_vehicle_certificate)
            peer = self.guest(str(root))
            for session, username in ((owner, "owner"), (peer, "peer")):
                stack.callback(session.close)
                self.assertTrue(loads(session.configure(profile.to_json()))["ok"])
                self.assertTrue(loads(session.register(username, "temporary-test-password"))["ok"])
                self.assertTrue(loads(session.login(username, "temporary-test-password"))["ok"])

            def owner_state():
                return loads(owner.state())

            def peer_state():
                return loads(peer.state())

            self.assertTrue(loads(owner.host(_HOST, _available_base_port(), "A", "short", "normal"))["ok"])
            waiting = self.wait_for(owner_state, lambda value: (
                value.get("view", {}).get("controls", {}).get("A", {}).get("receiving")
            ))
            self.assertEqual(waiting["view"]["state"]["elapsed_s"], 0)
            self.assertTrue(loads(owner.set_lan_available(False))["ok"])
            self.wait_for(owner_state, lambda value: value["recovery_active"] and owner._connection is None)
            self.assertTrue(loads(owner.set_lan_available(True))["ok"])
            waiting = self.wait_for(owner_state, lambda value: value["recovery_ready"])
            self.assertFalse(waiting["reset_required"])
            self.assertFalse(loads(owner.reconnect(True))["ok"])
            self.assertTrue(loads(owner.reconnect())["ok"])
            self.wait_for(owner_state, lambda value: not value["recovery_active"])

            self.assertTrue(loads(peer.invite(loads(owner.host_invite())["invitation"]))["ok"])
            self.assertTrue(loads(peer.join())["ok"])
            self.wait_for(peer_state, lambda value: value.get("view", {}).get("state", {}).get("elapsed_s", 0) > 0)
            self.assertTrue(loads(owner.set_lan_available(False))["ok"])
            paused_peer = self.wait_for(peer_state, lambda value: value["recovery_ready"])
            self.assertFalse(paused_peer["reset_required"])
            self.assertIn("房间已暂停", paused_peer["message"])
            paused = owner_state()
            self.assertTrue(paused["recovery_active"])
            self.assertFalse(paused["recovery_ready"])
            self.assertFalse(loads(owner.reconnect(True))["ok"])
            self.assertTrue(loads(owner.set_lan_available(True))["ok"])
            ready = self.wait_for(owner_state, lambda value: value["recovery_ready"])
            self.assertTrue(ready["reset_required"])
            self.assertIn("复位并重连", ready["message"])
            self.assertFalse(loads(owner.reconnect())["ok"])
            self.assertFalse(loads(peer.reconnect(True))["ok"])
            self.assertTrue(loads(peer.reconnect())["ok"])
            peer_back = self.wait_for(peer_state, lambda value: not value["recovery_active"])
            self.assertTrue(peer_back["view"]["controls"]["A"]["fault_latched"])
            self.assertFalse(peer_back["view"]["controls"]["B"]["fault_latched"])
            self.assertTrue(loads(owner.reconnect(True))["ok"])
            back = self.wait_for(owner_state, lambda value: not value["recovery_active"])
            self.assertFalse(back["reset_required"])
            self.assertTrue(back["view"]["state"]["vehicles"]["A"]["parking_brake"])
            self.assertTrue(loads(owner.leave())["ok"])
            self.wait_for(owner_state, lambda value: value["host_returnable"])
            self.wait_for(peer_state, lambda value: value["view"]["controls"]["A"]["ai"])
            self.assertTrue(loads(owner.set_lan_available(False))["ok"])
            self.wait_for(peer_state, lambda value: value["recovery_ready"])
            self.assertTrue(loads(owner.set_lan_available(True))["ok"])
            left = owner_state()
            self.assertFalse(left["reset_required"])
            self.assertFalse(left["recovery_active"])
            self.assertFalse(loads(owner.return_to_host(True))["ok"])
            self.assertTrue(loads(owner.return_to_host())["ok"])
            self.wait_for(owner_state, lambda value: (
                value.get("view", {}).get("controls", {}).get("A", {}).get("receiving")
            ))

    def test_android_host_exports_windows_invite_and_can_return_to_its_seat(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            account_cert = ensure_vehicle_certificate(root / "account-certs", _HOST)
            address = stack.enter_context(tianmen_account_listener(account_cert, (_HOST, 0), root / "accounts.sqlite3"))
            profile = TianmenAccountProfile(*address, (account_cert / "ca.pem").read_text(encoding="ascii"))
            register_tianmen_account(profile, "android", "android-test-password")
            register_tianmen_account(profile, "windows", "windows-test-password")
            guest_login = login_tianmen_account(profile, "windows", "windows-test-password")

            host = self.guest(str(root), certificate_provider=ensure_vehicle_certificate)
            stack.callback(host.close)
            state = lambda: loads(host.state())
            port = _available_base_port()
            self.assertFalse(loads(host.host(_HOST, port, "B", "short", "normal"))["ok"])
            self.assertTrue(loads(host.configure(profile.to_json()))["ok"])
            self.assertTrue(loads(host.login("android", "android-test-password"))["ok"])
            self.assertFalse(loads(host.host(_HOST, True, "B", "short", "normal"))["ok"])
            self.assertFalse(loads(host.host(_HOST, port, "B", "invalid", "normal"))["ok"])
            self.assertTrue(loads(host.host(_HOST, port, "B", "short", "normal"))["ok"])
            self.wait_for(state, lambda value: value["host_invite_ready"])
            data = loads(host.host_invite())
            self.assertTrue(data["ok"])
            self.assertEqual((data["host"], data["seat"]), (_HOST, "A"))
            invite_path = root / "A.rover-room"
            invite_path.write_text(data["invitation"], encoding="utf-8")
            invite = DeliveryRoomInvite.load(invite_path)
            self.assertEqual((invite.host, invite.base_port, invite.seat), (_HOST, port, "A"))
            self.assertNotIn(invite.credential, host.state())

            windows = DeliveryLanConnection(
                DeliveryLanConfig(_HOST, port, "A", None, invite.credential, ca_pem=invite.ca_pem,
                                  accounts=profile, login=guest_login),
            )
            stack.callback(windows.close, wait=True)
            windows.start()
            windows.activate_input()
            self.wait_for(state, lambda value: value.get("view", {}).get("state", {}).get("elapsed_s", 0) > 0)
            self.wait_for(windows.consume_snapshot, lambda view: view["controls"]["B"]["receiving"])

            self.assertTrue(loads(host.leave())["ok"])
            left = self.wait_for(state, lambda value: value["status"] == "closed" and value["host_returnable"])
            self.assertIn("AI 已接管 B 车", left["message"])
            self.wait_for(windows.consume_snapshot, lambda view: view["controls"]["B"]["ai"])
            self.assertFalse(loads(host.return_to_host(True))["ok"])
            with patch("rover.desktop.mountain_lan_client.issue_login_seat_ticket",
                       side_effect=TianmenAccountError("test account explicitly denied")):
                self.assertTrue(loads(host.return_to_host(False))["ok"])
                failed_return = self.wait_for(state, lambda value: value["status"] == "failed")
                self.assertTrue(failed_return["host_returnable"])
            self.wait_for(windows.consume_snapshot, lambda view: view["controls"]["B"]["ai"])
            self.assertTrue(loads(host.return_to_host(False))["ok"])
            resumed = self.wait_for(state, lambda value: (
                value.get("view", {}).get("controls", {}).get("B", {}).get("receiving")
            ))
            self.assertEqual(resumed["seat"], "B")
            self.assertFalse(resumed["view"]["controls"]["B"]["left"])
            self.assertTrue(resumed["view"]["state"]["vehicles"]["B"]["parking_brake"])

            self.assertTrue(loads(host.set_lan_available(False))["ok"])
            offline = self.wait_for(state, lambda value: value.get("host_reconnect", False))
            self.assertTrue(offline["host_active"])
            self.assertTrue(offline["recovery_active"])
            self.assertFalse(offline["host_returnable"])
            self.assertIn("房间已暂停", offline["message"])
            self.assertFalse(loads(host.input(1.0, 0.0, 0.0, False))["ok"])
            self.wait_for(state, lambda value: value["reset_required"])
            self.assertTrue(loads(host.set_lan_available(True))["ok"])
            ready = self.wait_for(state, lambda value: value["host_returnable"])
            self.assertIn("复位并重连", ready["message"])
            self.assertTrue(ready["reset_required"])
            self.assertEqual(loads(host.host_invite())["invitation"], data["invitation"])
            with patch("rover.desktop.mountain_lan_client.issue_login_seat_ticket",
                       side_effect=TianmenLoginExpired("test login expired")):
                self.assertTrue(loads(host.reconnect(True))["ok"])
                expired = self.wait_for(state, lambda value: value["status"] == "failed")
            self.assertTrue(expired["recovery_active"])
            self.assertFalse(expired["recovery_ready"])
            self.assertNotIn("username", expired)
            self.assertTrue(loads(host.dismiss_recovery())["ok"])
            self.assertTrue(loads(host.login("windows", "windows-test-password"))["ok"])
            self.assertFalse(loads(host.return_to_host())["ok"])
            self.assertFalse(state()["recovery_ready"])
            self.assertTrue(loads(host.login("android", "android-test-password"))["ok"])
            self.assertTrue(state()["recovery_ready"])
            self.assertTrue(state()["reset_required"])
            self.assertTrue(loads(host.reconnect(True))["ok"])
            restored = self.wait_for(state, lambda value: (
                value.get("view", {}).get("controls", {}).get("B", {}).get("receiving")
            ))
            self.assertTrue(restored["view"]["state"]["vehicles"]["B"]["parking_brake"])
            self.assertFalse(restored["recovery_active"])

            # The Windows guest also runs the account service. Neither is needed for a
            # verified local owner to resume the same live room after leaving the cab.
            self.assertTrue(loads(host.leave())["ok"])
            self.wait_for(state, lambda value: value["status"] == "closed" and value["host_returnable"])
            windows.close(wait=True)
            with patch("rover.desktop.tianmen_account_client._verified_tls_socket",
                       side_effect=ConnectionRefusedError()):
                self.assertTrue(loads(host.return_to_host())["ok"])
                solo = self.wait_for(state, lambda value: (
                    value.get("view", {}).get("controls", {}).get("B", {}).get("receiving")
                    and not value["view"].get("pause_reason")
                ))
                self.assertFalse(solo["view"]["controls"]["A"]["connected"])
                self.assertFalse(solo["view"]["controls"]["B"]["left"])
                start = solo["view"]["state"]["vehicles"]["B"]["truck"]["s_m"]
                self.assertTrue(loads(host.action("park"))["ok"])
                self.wait_for(state, lambda value: (
                    value["view"]["state"]["vehicles"]["B"]["truck"]["s_m"] < start - 0.1
                ), tick=lambda: host.input(0.8, 0.0, 0.0, False))
            windows = DeliveryLanConnection(replace(invite.connection_config(), accounts=profile, login=guest_login))
            stack.callback(windows.close, wait=True)
            windows.start()
            self.wait_for(windows.consume_snapshot, lambda view: view["controls"]["B"]["receiving"])
            windows.leave()
            self.assertTrue(windows.done.wait(3))
            self.wait_for(state, lambda value: value["view"]["controls"]["A"]["ai"])
            self.assertTrue(loads(host.leave())["ok"])
            final = self.wait_for(state, lambda value: value["status"] == "closed" and not value["host_active"])
            self.assertEqual(final.get("departure_title"), "运输失败")
            self.assertIn("双方", final["message"])
            self.assertIn("我的联机记录", final["message"])
            self.assertFalse(final["host_returnable"])
            matches = list_player_matches(profile, guest_login)
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["result"]["reason"], "both_left")

    def test_android_host_and_windows_peer_complete_cargo_and_share_central_settlement(self):
        scene, simulation = build_delivery("short", ai_truck=None)
        for seat in ("A", "B"):
            near, far = simulation.destination_zone(seat)
            vehicle = simulation.vehicle(seat)
            truck = _at_road_point(simulation.road.at((near + far) / 2), 0, vehicle.truck.dimensions,
                                   reverse=seat == "B")
            simulation._vehicles[seat] = replace(vehicle, truck=truck)

        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            account_cert = ensure_vehicle_certificate(root / "account-certs", _HOST)
            address = stack.enter_context(tianmen_account_listener(account_cert, (_HOST, 0), root / "accounts.sqlite3"))
            profile = TianmenAccountProfile(*address, (account_cert / "ca.pem").read_text(encoding="ascii"))
            for username in ("android", "windows"):
                register_tianmen_account(profile, username, f"{username}-test-password")
            windows_login = login_tianmen_account(profile, "windows", "windows-test-password")
            host = self.guest(str(root), certificate_provider=ensure_vehicle_certificate)
            stack.callback(host.close)
            self.assertTrue(loads(host.configure(profile.to_json()))["ok"])
            self.assertTrue(loads(host.login("android", "android-test-password"))["ok"])
            port = _available_base_port()
            state = lambda: loads(host.state())
            with patch("rover.desktop.mountain_lan_client.build_delivery", return_value=(scene, simulation)):
                self.assertTrue(loads(host.host(_HOST, port, "A", "short", "normal"))["ok"])
                self.wait_for(state, lambda value: value["host_invite_ready"])
            invite_path = root / "B.rover-room"
            invite_path.write_text(loads(host.host_invite())["invitation"], encoding="utf-8")
            invitation = DeliveryRoomInvite.load(invite_path)
            windows = DeliveryLanConnection(replace(invitation.connection_config(), accounts=profile, login=windows_login))
            stack.callback(windows.close, wait=True)
            windows.start()
            windows.activate_input()
            self.wait_for(windows.consume_snapshot, lambda view: all(item["receiving"] for item in view["controls"].values()),
                          tick=state)
            self.wait_for(state, lambda value: value.get("view", {}).get("controls", {}).get("A", {}).get("receiving"))
            self.assertTrue(loads(host.action("cargo"))["ok"])
            self.wait_for(windows.consume_snapshot, lambda view: view["state"]["vehicles"]["A"]["cargo_serviced"])
            windows.request_action("cargo")
            driver_view = self.wait_for(windows.consume_snapshot, lambda view: view["state"]["result"] is not None)
            host_view = self.wait_for(state, lambda value: value.get("view", {}).get("state", {}).get("result") is not None)
            result = driver_view["state"]["result"]
            self.assertTrue(result["succeeded"])
            self.assertEqual(result, host_view["view"]["state"]["result"])
            self.assertTrue(all(vehicle["cargo_serviced"] for vehicle in result["vehicles"]))

            matches = self.wait_for(lambda: list_player_matches(profile, windows_login),
                                    lambda value: value and value[0]["status"] == "finished")
            self.assertEqual(matches[0]["members"], {"A": "android", "B": "windows"})
            self.assertEqual(matches[0]["result"], result)
            android_login = login_tianmen_account(profile, "android", "android-test-password")
            self.assertEqual(list_player_matches(profile, android_login), matches)
            self.assertTrue(list(root.glob("tianmen-host-*")))
            windows.close(wait=True)
            with patch("rover.desktop.mountain_lan_client.RoomArchivePublisher.flush_one",
                       side_effect=TianmenAccountError("test account connection lost during final close")):
                self.assertTrue(loads(host.close())["ok"])
                closed = self.wait_for(state, lambda value: value["status"] == "closed" and not value["host_active"])
            self.assertIn("未全部同步", closed.get("archive_warning", ""))
            self.assertFalse(list(root.glob("tianmen-host-*")))
