"""The local game is a seat, never the authority for a room."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from rover.desktop.tianmen_ue_peer import UEPeer
from rover.desktop.tianmen_ue_process import _read_controls


class TestUEPeer(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        game = root / "game.exe"
        game.touch()
        launch = self.enterContext(patch("subprocess.Popen"))
        self.child = launch.return_value
        self.child.poll.return_value = None
        self.seat = self.enterContext(UEPeer("B", game=game, log_dir=root, route="medium", difficulty="hard", dual=True))
        self.args = launch.call_args.args[0]
        env = launch.call_args.kwargs["env"]
        self.address = ("127.0.0.1", int(env["ROVER_UE_BRIDGE_PORT"]))
        self.token = env["ROVER_UE_BRIDGE_TOKEN"]
        self.sock = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.sock.settimeout(.5)

    def send(self, seq=1, sock=None, *, defer=False, **overrides):
        packet = dict(v=2, kind="input", player="B", route="medium", difficulty="hard", shared=True,
                      token=self.token, seq=seq, focused=True, limit=14, steer=0, throttle=1, brake=False,
                      action_id=0, action="", finished_ack=False)
        packet.update(overrides)
        if packet["shared"] is None:
            del packet["shared"]
        (sock or self.sock).sendto(json.dumps(packet).encode(), self.address)
        if not defer:
            return self.seat.poll()

    def test_fast_switch_cannot_hide_a_focus_loss_in_the_same_batch(self):
        self.send()
        self.send(2, focused=False, defer=True)
        msg = self.send(3, action_id=1, action="park")
        self.assertFalse(msg["focused"])
        self.assertEqual((msg["throttle"], msg["brake"], msg["action"]), (0, True, ""))
        resumed = self.send(4, action_id=1, action="park")
        self.assertTrue(resumed["focused"])
        self.assertEqual(resumed["action"], "")

    def test_launch_matches_trip_and_does_not_pass_secret_on_command_line(self):
        self.assertIn("-TianmenDual", self.args)
        for arg in ("-TianmenShared", "-TianmenPlayerB", "-TianmenRoute=medium", "-TianmenDifficulty=hard", "-Windowed"):
            self.assertIn(arg, self.args)
        self.assertNotIn(self.token, " ".join(self.args))
        self.assertTrue(self.seat.stale)
        self.assertFalse(self.seat.started)

    def test_window_correction_waits_for_verified_first_frame_and_only_targets_our_pid_once(self):
        self.child.pid = 9381
        planned = self.seat._initial_frame
        self.assertIsNotNone(planned)
        with patch("rover.desktop.tianmen_ue_peer.place_game_window") as place:
            self.assertIsNone(self.send(token="unknown"))
            place.assert_not_called()
            self.send()
            self.send(2)
            place.assert_called_once_with(9381, planned)

    def test_restart_can_only_reach_a_local_simulation(self):
        msg = self.send(menu=True, action_id=1, action="restart")
        self.assertEqual(msg["action"], "restart")
        self.assertTrue(msg["menu"])
        data = json.dumps(dict(msg, shared=True)).encode()
        self.assertIsNone(_read_controls(data, self.token, shared=True))

    def test_wrong_token_role_stale_or_other_socket_cannot_claim_controls(self):
        self.assertIsNone(self.send(token="bad"))
        self.assertIsNone(self.send(route="short"))
        self.assertIsNone(self.send(finished_ack=True))
        self.assertFalse(self.seat.started)
        self.assertEqual(self.send()["seq"], 1)
        self.assertIsNone(self.send())
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
            self.assertIsNone(self.send(2, sock=stranger))
        self.assertIsNone(self.send(2, action_id=2, action="park"))
        self.assertEqual(self.send(2, action_id=1, action="park")["action"], "park")
        self.assertEqual(self.send(3, action_id=1, action="park")["action"], "")
        self.seat.reply({"done": False})
        reply = json.loads(self.sock.recv(4096))
        self.assertEqual((reply["seq"], reply["action_ack"], reply["status"]), (3, 1, ""))

    def test_reject_legacy_game_without_multiplayer_capability(self):
        with self.assertRaisesRegex(RuntimeError, "1.7"):
            self.send(shared=None)

    def test_reconnect_and_explicit_reset_are_separate_and_never_drive_or_replay(self):
        self.send()
        self.seat.reply({"done": False}, status="reconnecting")
        self.assertEqual(self.send(2, action_id=1, action="recover")["action"], "")
        key = self.send(3, action_id=2, action="reconnect")
        self.assertEqual((key["action"], key["throttle"], key["brake"]), ("reconnect", 0, True))
        self.assertFalse(self.send(4, action_id=2, action="reconnect")["action"])
        self.seat.reply({"done": False}, status="reset_required")
        self.assertEqual(self.send(5, action_id=3, action="recover")["action"], "recover")
        self.seat.reply({"done": False})
        self.assertFalse(self.send(6, action_id=4, action="reconnect")["action"])

    def test_pauses_filter_actions_and_record_only_room_transitions(self):
        self.send()
        seat = self.seat
        state = {"done": False, "peer": "untrusted text", "credential": "sensitive"}
        for seq, status in enumerate(("host_offline", "both_offline", "host_retry"), 2):
            seat.reply(state, status=status)
            packet = self.send(seq, action_id=seq-1, action="reconnect")
            self.assertEqual(packet["action"], "reconnect" if status == "host_retry" else "")
            self.assertEqual((packet["brake"], packet["throttle"]), (True, 0.0))
        seat.reply(state, status="retrying")
        seat.reply(state, status="retrying")
        log = seat.log.with_suffix(".room.log").read_text(encoding="utf-8")
        for forbidden in ("sensitive", "untrusted", self.token):
            self.assertNotIn(forbidden, log)
        for event in ("host_offline", "both_offline", "host_retry", "reconnect", "retrying"):
            self.assertEqual(log.count(event), 1)

    def test_blocked_actions_acknowledged_but_not_replayed_after_resume(self):
        self.send()
        self.seat.reply({"done": False}, status="paused")
        self.assertEqual(self.send(2, action_id=1, action="service")["action"], "")
        self.seat.reply({"done": False})
        self.assertEqual(self.send(3, action_id=1, action="service")["action"], "")
        self.assertEqual(self.send(4, action_id=2, action="park", focused=False)["action"], "")
        self.assertEqual(self.send(5, action_id=2, action="park")["action"], "")
        self.assertFalse(self.seat.acknowledged)
        self.seat.reply({"done": True})
        self.send(6, action_id=2, finished_ack=True)
        self.assertTrue(self.seat.acknowledged)

    def test_timeouts_and_exit_do_not_accept_old_inputs(self):
        now = monotonic()
        self.send()
        with patch("rover.desktop.tianmen_ue_peer.monotonic", return_value=now + .9):
            self.assertTrue(self.seat.stale)
            self.assertEqual(self.send(2, action_id=1, action="service")["action"], "")
        with patch("rover.desktop.tianmen_ue_peer.monotonic", return_value=now + 8):
            with self.assertRaises(RuntimeError):
                self.seat.poll()
        self.child.poll.return_value = 9
        self.assertEqual(self.seat.exit_code, 9)
        self.assertIsNone(self.seat.poll())
