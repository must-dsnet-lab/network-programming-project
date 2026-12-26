"""Opt-in Win64 package checks. No live accounts, network interfaces or game history."""

import argparse
from contextlib import closing
from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path
from runpy import run_path
from secrets import token_urlsafe
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from rover.core.mountain_simulation import _at_road_point
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_delivery_session import DeliverySession
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite, resolve_invite_code
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.desktop.tianmen_ue_dual import run_ue_dual
from rover.desktop.tianmen_ue_lan import DeliveryLanUE
from rover.desktop.tianmen_ue_peer import UEPeer
from rover.protocol.tianmen_accounts import TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.test_mountain_lan_room import _available_base_port

_HOST = "127.0.0.1"
_ANDROID = Path(__file__).resolve().parents[1] / "examples/android_tianmen_preflight/app/src/main/python/guest.py"


class SharedPackage(unittest.TestCase):
    """Run actual Qt and UE, substituting only the scripted driver, network and fixture data."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        if cls.app.platformName() == "offscreen":
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"
            if font.exists():
                families = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(font)))
                if families:
                    cls.app.setFont(QFont(families[0], 11))

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.output = options.output / self._testMethodName
        self.output.mkdir(parents=True, exist_ok=True)
        self.room = self.android = None

    def wait(self, condition, timeout=15):
        deadline = monotonic() + timeout
        while True:
            self.app.processEvents()
            if self.android:
                self.mobile = json.loads(self.android.state())
            if self.room:
                self.room._poll()
                window = self.room.window
                if window and window.launch_error:
                    self.fail(window.launch_error)
            if condition():
                return
            if monotonic() > deadline:
                self.fail("Condition timed out in shared delivery")
            sleep(.012)

    def test_dual(self):
        history = self.root / "local.sqlite3"
        existing = set(self.output.glob("shared-*.log"))
        run = partial(run_ue_dual, game=options.game, log_dir=self.output,
                      check="render" if options.render else "route")
        self.enterContext(patch("rover.desktop.tianmen_ue_dual.run_ue_dual", run))
        session = DeliverySession(self.app, animate=False, history_path=history)
        self.addCleanup(session.dispose)
        lobby = session.launcher
        lobby.show()
        for control, value in ((lobby.ue_role_input, "AB"), (lobby.ue_route_input, "short"),
                               (lobby.ue_difficulty_input, "normal")):
            control.setCurrentIndex(control.findData(value))
            self.assertEqual(control.currentData(), value)
        lobby.ue_button.click()
        self.wait(lambda: session.result_dialog and session.history_status.startswith("已保存"), 240)
        session.result_dialog.grab().save(str(self.output / "result.png"))
        with closing(sqlite3.connect(history)) as db:
            self.assertEqual(db.execute(
                "SELECT seat, driver_kind FROM local_match_vehicles ORDER BY seat"
            ).fetchall(), [("A", "human"), ("B", "human")])
        session.result_dialog.lobby_button.click()
        self.wait(lobby.ue_button.isVisible)
        routes = []
        for player in "AB":
            logs = set(self.output.glob(f"shared-{player}-*.log")) - existing
            self.assertEqual(len(logs), 1)
            log = logs.pop()
            text = log.read_text(encoding="utf-8", errors="replace")
            self.assertIn(f"TIANMEN_DELIVERY_SEAT player={player} route=short difficulty=normal", text)
            frames = [line.split("TIANMEN_DELIVERY phase=")[1] for line in text.splitlines()
                      if "TIANMEN_DELIVERY phase=" in line]
            phases = [frame.split()[0] for frame in frames]
            self.assertEqual(phases[-5:], ["ready_to_pass", "passing", "ready_to_merge", "complete", "complete"])
            self.assertIn("loaded=0/1 done=1 success=1", frames[-1])
            routes.append(frames[-5:])
            if options.render:
                self.assertTrue(log.with_suffix(".png").is_file())
                self.assertIn("size=1280x800", text)
                self.assertNotIn("Non-Nanite Marking Job Queue overflow", text)
        self.assertEqual(*routes)

    def _accounts(self):
        certs = ensure_vehicle_certificate(self.root / "account", _HOST)
        address = self.enterContext(tianmen_account_listener(certs, (_HOST, 0), self.root / "private.sqlite3"))
        self.profile = TianmenAccountProfile(*address, (certs / "ca.pem").read_text(encoding="ascii"))
        self.port = _available_base_port()
        self.mobile_password = token_urlsafe(18)
        password = token_urlsafe(18)
        register_tianmen_account(self.profile, "windows", password)
        self.login = login_tianmen_account(self.profile, "windows", password)
        guest = run_path(str(_ANDROID))["GuestSession"]
        self.android = guest(str(self.root), certificate_provider=ensure_vehicle_certificate)
        self.addCleanup(self.android.close)
        self.ok(self.android.configure(self.profile.to_json()))
        self.ok(self.android.register("android", self.mobile_password))
        self.ok(self.android.login("android", self.mobile_password))

    def ok(self, raw):
        result = json.loads(raw)
        self.assertTrue(result["ok"])
        return result

    def _open(self, config, host=None):
        # Use the normal seat activation, invite, connection polling and result flow.
        parent = QWidget()
        self.addCleanup(parent.close)
        self.room = room = DeliveryLanSession(parent, "software")
        self.addCleanup(room.close, wait=True, notify=False)
        room._profile, room._login, room._ue_game = self.profile, self.login, options.game
        room._next_host_lan_check = float("inf")  # Loopback has no physical network adapter.
        runner = partial(DeliveryLanUE, log_dir=self.output, check="route")
        self.enterContext(patch("rover.desktop.tianmen_ue_lan.DeliveryLanUE", runner))
        room.connection = DeliveryLanConnection(replace(config, accounts=self.profile, login=self.login,
                                                       username="windows"), host)
        room.connection.start()
        self.wait(lambda: room.window is not None)
        if host:
            self.wait(lambda: room.invite is not None)
            if options.invite_code:
                self.wait(room.invite.findChild(QPushButton, "copyCode").isEnabled)
                self.windows_code = room.invite.findChild(QLabel, "roomCode").text()
            room.invite.accept()
        self.wait(lambda: room.window.driver and room.window.driver.ready, 100)

    def _ready(self):
        return self.room.window.seat_confirmed and not self.room.window.waiting and all(
            self.mobile.get("view", {}).get("controls", {}).get(seat, {}).get("receiving") for seat in "AB"
        )

    def test_windows_host(self):
        self._accounts()
        credential = token_urlsafe(24)
        self._open(DeliveryLanConfig(_HOST, self.port, "A", None, token_urlsafe(24)),
                   DeliveryLanHost("short", "normal", self.root / "room", credential))
        self.assertTrue(self.room.window.waiting)
        if options.invite_code:
            self.ok(self.android.join_code(self.windows_code))
        else:
            path = self.root / "B.rover-room"
            DeliveryRoomInvite(_HOST, self.port, "B", credential,
                               self.room.connection.ca_file.read_text(encoding="ascii")).save(path)
            self.ok(self.android.invite(path.read_text(encoding="utf-8")))
            self.ok(self.android.join(False))
        self.wait(self._ready)
        sim = self.room.window.simulation
        start = sim.vehicle("B").truck.s_m
        self.ok(self.android.action("park"))
        self.wait(lambda: not sim.vehicle("B").parking_brake)

        def moved():
            self.ok(self.android.input(.8, 0, 0, False))
            return sim.vehicle("B").truck.s_m < start - .1

        self.wait(moved)
        self.ok(self.android.set_lan_available(False))
        self.wait(lambda: self.mobile.get("guest_reconnect") and "中断" in self.room.window.peer_status)
        self.wait(lambda: abs(sim.vehicle("B").truck.speed_mps) < .01)
        self.ok(self.android.set_lan_available(True))
        self.wait(lambda: self.mobile.get("guest_reconnect_ready"))
        self.assertFalse(self.mobile["reset_required"])
        self.ok(self.android.join(False))
        self.wait(self._ready)
        self.ok(self.android.leave())
        self.wait(lambda: sim.ai_truck == "B")

    def _android_host(self, scene, sim):
        from rover.desktop.mountain_lan_client import mountain_remote_server

        def loopback(*args, **kwargs):
            return mountain_remote_server(*args, **dict(kwargs, bind_host=_HOST))

        with (patch("rover.desktop.mountain_lan_client.build_delivery", return_value=(scene, sim)),
              patch("rover.desktop.mountain_lan_client.mountain_remote_server", loopback)):
            self.ok(self.android.host(_HOST, self.port, "A", "short", "normal"))
            self.wait(lambda: self.mobile["host_invite_ready"])
        if options.invite_code:
            self.wait(lambda: self.mobile.get("offer_code"))
            self.ok(self.android.issue_code())
            self.wait(lambda: self.mobile.get("invite_code"))
            invite = resolve_invite_code(self.profile, self.login, self.mobile["invite_code"])
        else:
            path = self.root / "B.rover-room"
            path.write_text(self.ok(self.android.host_invite())["invitation"], encoding="utf-8")
            invite = DeliveryRoomInvite.load(path)
        self._open(invite.connection_config())
        self.wait(self._ready)

    def test_android_returns_before_windows_guest_or_account_service(self):
        self._accounts()
        scene, sim = build_delivery("short", ai_truck=None)
        self._android_host(scene, sim)
        window, connection = self.room.window, self.room.connection
        driver = window.driver
        connection.close()
        self.wait(lambda: window.connection_error and not self.mobile["view"]["controls"]["B"]["connected"])
        with patch("rover.desktop.tianmen_account_client._verified_tls_socket", side_effect=ConnectionRefusedError()):
            self.ok(self.android.leave())
            self.wait(lambda: self.mobile["status"] == "closed" and self.mobile["host_returnable"])
            self.ok(self.android.return_to_host())
            self.wait(lambda: self.mobile.get("view", {}).get("controls", {}).get("A", {}).get("receiving"))
            self.assertFalse(self.mobile["view"]["controls"]["B"]["connected"])
            self.assertFalse(self.mobile["reset_required"])
            self.assertIsNone(sim.ai_truck)
            self.assertTrue(all(sim.vehicle(s).parking_brake for s in "AB"))
            self.ok(self.android.action("park"))
            self.wait(lambda: not sim.vehicle("A").parking_brake)
            start = sim.vehicle("A").truck.s_m

            def moving():
                self.ok(self.android.input(.8, 0, 0, False))
                return sim.vehicle("A").truck.s_m > start + .1

            self.wait(moving)
            self.assertTrue(sim.vehicle("B").parking_brake)
            self.assertIs(self.room.connection, connection)
        self.wait(lambda: window.reconnect_button.isEnabled())
        window.reconnect_button.click()
        self.wait(lambda: self.room.connection is not connection and self._ready() and not window.connection_error)
        self.assertIs(self.room.window.driver, driver)
        self.assertFalse(self.room.connection.config.reset_fault)
        print("Windows guest offline, Android host left then drove solo, same UE seat restored PASS", flush=True)

    def test_android_host(self):
        self._accounts()
        # Stage both trucks at their own docks. All cargo actions and settlement still go through the room.
        scene, sim = build_delivery("short", ai_truck=None)
        for seat in "AB":
            vehicle = sim.vehicle(seat)
            truck = _at_road_point(sim.road.at(sum(sim.destination_zone(seat)) / 2), 0,
                                   vehicle.truck.dimensions, reverse=seat == "B")
            sim._vehicles[seat] = replace(vehicle, truck=truck)
        self._android_host(scene, sim)
        driver = self.room.window.driver
        # Simulate Android's network callback, keeping the same Android room,
        # UE process and private account service. The guest can return first.
        original = self.room.connection
        self.ok(self.android.set_lan_available(False))
        self.wait(lambda: self.mobile.get("host_reconnect") and self.mobile.get("reset_required")
                  and self.room.window.room_prompt == "host_retry")
        self.assertEqual(self.room.window.reconnect_button.text(), "重连本局")
        self.assertFalse(self.mobile["recovery_ready"])
        frozen = sim.elapsed_s
        until = monotonic() + .65  # Longer than the control timeout.
        self.wait(lambda: monotonic() >= until)
        self.assertEqual(sim.elapsed_s, frozen)
        self.assertTrue(all(sim.vehicle(s).parking_brake for s in "AB"))
        self.assertIsNone(sim.ai_truck)
        self.ok(self.android.set_lan_available(True))
        self.wait(lambda: self.mobile.get("host_returnable") and self.mobile.get("recovery_ready"))
        self.assertTrue(self.mobile["reset_required"])
        self.room.window.reconnect_button.click()
        self.wait(lambda: self.room.connection is not original and self.room.window.seat_confirmed
                  and not self.room.window.connection_error and sim.elapsed_s > frozen)
        self.assertTrue(sim.vehicle("A").parking_brake)
        self.assertFalse(self.room.connection.config.reset_fault)
        self.assertFalse(json.loads(self.android.reconnect())["ok"])
        self.ok(self.android.reconnect(True))
        self.wait(self._ready)
        self.assertFalse(self.mobile["reset_required"])
        self.assertIs(self.room.window.driver, driver)
        self.assertTrue(all(sim.vehicle(s).parking_brake for s in "AB"))
        print("Windows guest first without reset, Android host explicit reset PASS", flush=True)
        self.ok(self.android.action("cargo"))
        self.wait(lambda: self.room.window.simulation.vehicle("A").cargo_serviced)
        # Inject one E edge after a real UE packet, without emulating the adapter or the account server.
        poll = UEPeer.poll
        sent = False

        def service(peer):
            nonlocal sent
            msg = poll(peer)
            if msg is not None and not sent and not peer._blocked and msg["focused"]:
                msg["action"] = "service"
                sent = True
            return msg

        with patch.object(UEPeer, "poll", service):
            self.wait(lambda: self.room.result and driver.acknowledged and driver.done.is_set())
        self.assertIsNone(driver.error)
        self.wait(lambda: self.mobile["view"]["state"]["result"])
        result = self.mobile["view"]["state"]["result"]
        self.assertTrue(result["succeeded"])
        self.assertTrue(self.room.window.simulation.delivery_result.succeeded)
        self.wait(lambda: any(m["status"] == "finished" for m in list_player_matches(self.profile, self.login)))
        matches = list_player_matches(self.profile, self.login)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["result"], result)
        login = login_tianmen_account(self.profile, "android", self.mobile_password)
        self.assertEqual(list_player_matches(self.profile, login), matches)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--render", action="store_true", help="Render the dual trip instead of NullRHI")
    parser.add_argument("--invite-code", action="store_true", help="Join mobile sessions by code instead of a file")
    options, remaining = parser.parse_known_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main(argv=[__file__, *remaining], verbosity=2)
