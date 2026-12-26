"""Opt-in Qt LAN checks in both host directions. Pass --game to use the Win64 package."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from rover.core.tianmen_delivery import DELIVERY_ROUTES
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanHost
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.desktop.tianmen_account_client import login_tianmen_account, register_tianmen_account
from rover.desktop.tianmen_room_archive_client import list_player_matches
from rover.desktop.tianmen_ue_peer import ROOM_KEYS, UEPeer
from rover.protocol.tianmen_accounts import TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.test_mountain_lan_room import _available_base_port


_HOST = "127.0.0.1"


class _ScriptedDriver:
    """Inject controls only on received UE frames, with an optional stand-in for the process."""

    def __init__(self, game, output, render):
        self.game, self.output, self.render = game, output, render
        self.status = "waiting"
        self.frame = None
        self.release = Event()
        self.throttle = 0.
        self.focused = True
        self.recovery = []
        self.transitions = []
        self._next = 0.

    def _tick(self):
        if monotonic() >= self._next:
            self._next = monotonic() + .016
            return dict(focused=True, throttle=0., steer=0., brake=True, limit=24, action="")
        return None

    def _script(self, peer):
        poll, reply = peer.poll, peer.reply

        def scripted_poll():
            packet = poll()
            if packet is not None and self.status in ROOM_KEYS:
                if self.game is None:
                    packet["action"] = ROOM_KEYS[self.status]
                if packet["action"]:
                    self.recovery.append(packet["action"])
            if packet is not None and not self.status and packet["focused"]:
                action = ""
                if self.release.is_set():
                    action = "park"
                    self.release.clear()
                packet.update(focused=self.focused, throttle=self.throttle, steer=0., brake=False,
                              limit=24, action=action)
            return packet

        def observe(state, *, status):
            reply(state, status=status)
            if status != self.status:
                self.transitions.append(status)
            self.frame, self.status = state, status

        peer.poll, peer.reply = scripted_poll, observe
        return peer

    @contextmanager
    def open(self, seat, **kwargs):
        if self.game is None:
            peer = SimpleNamespace(log=None, screenshot=None, exit_code=None, acknowledged=False,
                                   stale=False, poll=self._tick, reply=lambda state, status: None)
            yield self._script(peer)
        else:
            kwargs.update(log_dir=self.output, check="render" if self.render else "route")
            probe = UEPeer(seat, **kwargs)
            probe._args.append("-TianmenRecoveryCheck")
            if options.audio:
                probe._args.remove("-NoSound")
                # An offscreen test window never acquires focus. Only this isolated
                # process needs a mixer gain, never change the driver's settings.
                probe._args.append("-ini:Engine:[Audio]:UnfocusedVolumeMultiplier=0.25")
                self.audio_log = probe.log
            with probe as peer:
                yield self._script(peer)


class MixedRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        output = options.output / self._testMethodName if options.output else self.temp
        output.mkdir(parents=True, exist_ok=True)
        self.script = _ScriptedDriver(options.game, output, options.render)
        self.enterContext(patch("rover.desktop.tianmen_ue_lan.UEPeer", self.script.open))
        if options.game:
            self.enterContext(patch.dict(os.environ, ROVER_TIANMEN_UE_GAME=str(options.game)))
        else:
            self.enterContext(patch("rover.desktop.tianmen_ue_process.resolve_ue_game",
                                    return_value=self.temp / "no-process"))
        certs = ensure_vehicle_certificate(self.temp / "service", _HOST)
        address = self.enterContext(tianmen_account_listener(certs, (_HOST, 0), self.temp / "accounts.sqlite3"))
        self.profile = TianmenAccountProfile(*address, (certs / "ca.pem").read_text("ascii"))

    def _open(self, username, *, ue):
        password = token_urlsafe()
        register_tianmen_account(self.profile, username, password)
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(launcher.close)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(session.close, wait=True, notify=False)
        session._login = login_tianmen_account(self.profile, username, password)
        session._profile = self.profile
        session._show_room()
        choice = session.dialog.renderer_input
        choice.setCurrentIndex(choice.findData("ue5" if ue else "pyside6"))
        return session

    def wait(self, step, condition, *, timeout=12):
        start = monotonic()
        while monotonic() < start + timeout:
            self.app.processEvents()
            if self.ue.window and self.ue.window.launch_error:
                self.fail(self.ue.window.launch_error)
            if condition():
                print(f"{step} PASS {monotonic() - start:.3f}s", flush=True)
                return
            sleep(.008)
        self.fail(f"Timed out at {step}. Last UE status {self.script.status!r}.")

    def test_ue_host(self):
        self._mixed(host_ue=True)

    def test_ue_guest(self):
        self._mixed(host_ue=False)

    def _check_host_outage(self, host, guest):
        # Simulate withdrawal of the advertised address on the room owner's Qt
        # side only. The real loopback TLS and UDP listeners remain available.
        original = (host.connection, guest.connection)
        self.script.transitions.clear()
        self.script.recovery.clear()
        with (
            patch("rover.desktop.mountain_lan_session.IPv4Address", return_value=SimpleNamespace(is_loopback=False)),
            patch("rover.desktop.mountain_lan_session.local_ipv4_addresses", return_value=[]),
        ):
            host._check_host_lan()
            self.wait("host interface pause", lambda: host.window.room_prompt == "host_offline"
                      and host.connection.done.is_set())
            self.assertFalse(host.window.reconnect_button.isEnabled())
            self.assertNotEqual(host.window.reconnect_button.text(), "复位并重连")
            if host is self.ue:
                self.wait("cab waits without a key", lambda: "host_offline" in self.script.transitions)
                self.wait("guest received host pause", lambda: guest.window.room_prompt == "host_retry")
            else:
                self.wait("guest cab received host pause", lambda: "host_retry" in self.script.transitions)
        host._check_host_lan()
        desktop = guest if host is self.ue else host
        self.wait("desktop retry enabled", lambda: desktop.window.reconnect_button.isEnabled())
        self.assertEqual(desktop.window.reconnect_button.text(), "复位并重连" if desktop is host else "重连本局")
        desktop.window.reconnect_button.click()
        self.wait("host and guest recovered", lambda: not self.script.status and all(
            s.connection is not old and s.window.seat_confirmed and not s.window.connection_error
            for s, old in zip((host, guest), original)
        ))
        if host is self.ue:
            self.assertEqual(set(self.script.recovery), {"recover"})
            self.assertIn("reset_required", self.script.transitions)
            self.assertNotIn("host_retry", self.script.transitions)
        else:
            self.assertEqual(set(self.script.recovery), {"reconnect"})
            self.assertIn("host_retry", self.script.transitions)
            self.assertNotIn("reset_required", self.script.transitions)
        for participant in (host, guest):
            self.assertEqual(participant.connection.config.reset_fault, participant is host)
            self.assertTrue(all(participant.window.simulation.vehicle(seat).parking_brake for seat in "AB"))
        print("host outage transitions", self.script.transitions, flush=True)

    def _mixed(self, *, host_ue):
        host, guest = self._open("alice", ue=host_ue), self._open("bob", ue=not host_ue)
        self.ue, seat = (host, "A") if host_ue else (guest, "B")
        port = _available_base_port()
        key = token_urlsafe()
        host._start_connection(DeliveryLanConfig(_HOST, port, "A", None, token_urlsafe()),
                               DeliveryLanHost("short", "normal", self.temp / "room", key))
        self.wait("host invitation", lambda: host.invite is not None)
        if options.invite_code:
            self.wait("invitation issued", host.invite.findChild(QPushButton, "copyCode").isEnabled)
            code = host.invite.findChild(QLabel, "roomCode").text()
            self.assertRegex(code, r"^[0-9]{6}$")
            host.invite.accept()
            form = guest.dialog
            form.join_choice.click()
            form.join_method.setCurrentIndex(form.join_method.findData("code"))
            form.invite_code.setText(code)
            form.confirm_button.click()
            self.wait("guest accepted by code", lambda: guest.connection is not None)
            self.assertEqual(guest.connection.config.base_port, port)
            self.assertEqual(guest.connection.config.seat, "B")
        else:
            host.invite.accept()
            guest._start_connection(DeliveryLanConfig(_HOST, port, "B", host.connection.ca_file, key))
        self.wait("both seats active", lambda: self.script.frame and not self.script.status and all(
            s.window and s.window.seat_confirmed and s.window.simulation.elapsed_s > 0 for s in (host, guest)
        ), timeout=105)

        def both(predicate):
            return all(predicate(s.window.simulation.vehicle(seat)) for s in (host, guest))

        self.script.release.set()
        self.wait("unpark mirrored", lambda: both(lambda v: not v.parking_brake))
        self.script.throttle = 1.
        self.wait("motion mirrored", lambda: both(lambda v: v.truck.speed_mps > .15))
        self.script.focused = False
        self.wait("focus brake", lambda: both(lambda v: abs(v.truck.speed_mps) < .01))

        # Disconnect one transport without a voluntary departure. Do not recreate the UE window.
        old_driver, old_link = self.ue.window.driver, self.ue.connection
        self.script.throttle = 0.
        self.script.focused = True
        old_link.close(keep_room=host_ue)
        self.wait("cab requested reconnect", lambda: self.ue.connection is not old_link)
        self.assertIsNot(self.ue.connection, old_link)
        self.wait("same seat reconnected", lambda: self.ue.window.seat_confirmed and
                  not self.ue.window.connection_error and not self.script.status)
        self.assertIs(self.ue.window.driver, old_driver)
        self.assertEqual(self.script.recovery[0], "reconnect")
        self.assertEqual(self.ue.connection.config.reset_fault, "recover" in self.script.recovery)
        print("cab actions", sorted(set(self.script.recovery)), flush=True)
        self.assertEqual(self.ue.connection.config.seat, seat)
        self._check_host_outage(host, guest)
        self.assertIs(self.ue.window.driver, old_driver)
        # Drop only this seat's control stream. Keep TLS open for the actual
        # watchdog snapshot, and require the separate Enter binding to recover.
        self.script.recovery.clear()
        stalled = self.ue.connection
        with patch.object(stalled, "_send_input", return_value=None):
            self.wait("cab requested explicit reset", lambda: "recover" in self.script.recovery)
            self.wait("authority restored after reset", lambda: self.ue.connection is not stalled
                      and self.ue.window.seat_confirmed and not self.ue.window.connection_error
                      and not self.script.status)
        self.assertIs(self.ue.window.driver, old_driver)
        self.assertTrue(self.ue.connection.config.reset_fault)
        self.wait("both see parked seat", lambda: both(lambda v: v.parking_brake))
        guest.window.close()
        self.wait("guest left", lambda: guest.connection is None)
        self.wait("AI took guest seat", lambda: host.window.simulation.ai_truck == "B")
        host.window.close()
        self.wait("host left", lambda: host.connection is None)

        def archived():
            rows = list_player_matches(self.profile, host._login)
            return rows and rows[0]["status"] == "finished" and rows[0]["closed_at"]

        self.wait("authoritative archive", archived)
        rows = list_player_matches(self.profile, host._login)
        self.assertEqual(rows, list_player_matches(self.profile, guest._login))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["members"], {"A": "alice", "B": "bob"})
        self.assertEqual(rows[0]["result"]["reason"], "both_left")
        self.assertTrue(old_driver.done.wait(7))
        self.assertIsNone(old_driver.error)
        if options.audio:
            log = self.script.audio_log.read_text(encoding="utf-8", errors="replace")
            # Three independent episodes, separated by successful returns to driving.
            episodes = log.split(f"TIANMEN_SHARED seat={seat} status=live")[1:4]
            self.assertEqual(len(episodes), 3)
            for episode in episodes:
                self.assertEqual(episode.count("TIANMEN_LINK_TONE samples=4800 volume=0.25"), 1)
            print("one mixer alert per disconnect, host outage and watchdog PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--output", type=Path, help="Where to keep UE logs and screenshots")
    parser.add_argument("--render", action="store_true", help="Render instead of NullRHI with --game")
    parser.add_argument("--invite-code", action="store_true", help="Use the six-digit invitation through the lobby UI")
    parser.add_argument("--audio", action="store_true", help="Enable the UE mixer for verification during --render")
    options, remaining = parser.parse_known_args()
    if options.audio and not (options.game and options.render):
        parser.error("--audio requires --game and --render")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    print("Win64 package" if options.game else "Simulated UE peer", flush=True)
    unittest.main(argv=[__file__, *remaining], verbosity=2)
