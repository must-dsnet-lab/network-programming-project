import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from rover.desktop.tianmen_ue_process import DeliveryHost, run_ue_delivery


class TestTianmenUEProcess(unittest.TestCase):
    def setUp(self):
        self.sim = Mock(result=None)
        self.sim.snapshot.return_value = {"done": False}
        self.host = DeliveryHost(self.sim, "secret")
        self.peer = ("127.0.0.1", 15000)

    def send(self, seq, now, peer=None, **fields):
        packet = dict(v=2, kind="input", token="secret", seq=seq, focused=True, limit=14,
                      steer=-0.4, throttle=1, brake=False, action_id=0, action="", finished_ack=False)
        packet.update(fields)
        data = self.host.handle(json.dumps(packet).encode(), peer or self.peer, now)
        return json.loads(data) if data else None

    def test_only_valid_fresh_controls_from_the_same_process_can_progress(self):
        for bogus in ({"token": "old"}, {"seq": 0}, {"v": 1}, {"steer": 1.1}, {"limit": 49},
                      {"throttle": True}, {"action": "reset"}, {"limit": 1e20}, {"brake": 1},
                      {"steer": float("nan")}, {"autopilot": True}):
            seq = bogus.pop("seq", 1)
            self.assertIsNone(self.send(seq, 0, **bogus))
        self.assertIsNone(self.send(1, 0, ("192.0.2.1", 12345)))
        self.assertIsNone(self.host.handle(b"bad json", self.peer, 0))
        self.assertIsNone(self.host.handle(b"x" * 2048, self.peer, 0))
        self.assertEqual(self.send(1, 1)["kind"], "state")
        self.assertIsNone(self.send(3, 1.1, ("127.0.0.1", 15001)))
        self.assertIsNone(self.send(1, 1.2))
        self.assertEqual(self.host.last_input, 1)

    def test_button_retries_and_render_frames_faster_than_physics(self):
        self.send(1, 0)
        self.send(2, .001, action_id=1, action="park")
        response = self.send(3, .06, action_id=1, action="park")
        self.assertEqual(response["action_ack"], 1)
        self.assertEqual(response["seq"], 3)
        steps = self.sim.advance.call_args_list
        self.assertEqual(len(steps), 3)
        self.assertEqual([call.kwargs["action"] for call in steps], ["park", "", ""])
        self.assertTrue(all(call.kwargs["steer"] == -.4 for call in steps))
        self.assertIsNone(self.send(4, .07, action_id=3, action="service"))

    def test_losing_focus_or_heartbeat_discards_controls_and_elapsed_time(self):
        self.send(1, 0)
        self.send(2, .04, focused=False, action_id=1, action="park")
        self.sim.halt.assert_called_once()
        self.send(3, 1, action_id=1, action="")
        self.sim.advance.assert_not_called()
        self.send(4, 1.04, action_id=1)
        self.assertEqual(self.sim.advance.call_count, 2)
        self.assertTrue(all(not step.kwargs["action"] for step in self.sim.advance.call_args_list))
        self.host.watchdog(1.5)
        self.assertEqual(self.sim.halt.call_count, 2)
        self.send(5, 1.8, action_id=1)
        self.assertEqual(self.sim.advance.call_count, 2)
        with self.assertRaises(RuntimeError):
            self.host.watchdog(12)

    def test_final_result_needs_a_matching_acknowledgement(self):
        self.assertIsNone(self.send(1, 0, finished_ack=True))
        self.send(1, 0)
        self.sim.result = object()
        self.sim.snapshot.return_value = {"done": True}
        self.assertTrue(self.send(2, 1)["done"])
        self.assertFalse(self.host.acknowledged)
        self.send(3, 1.02, finished_ack=True)
        self.assertTrue(self.host.acknowledged)

    def test_stale_unlock_cannot_release_the_watchdog_brake(self):
        self.send(1, 0)
        self.send(2, .001, action_id=1, action="park")
        self.host.watchdog(.5)
        self.sim.halt.assert_called_once()
        self.send(3, .51, action_id=1, action="park")
        self.send(4, .54, action_id=1, action="park")
        self.assertEqual(self.sim.advance.call_args.kwargs["action"], "")
        self.send(5, .57, action_id=2, action="park")
        self.assertEqual(self.sim.advance.call_args_list[1].kwargs["action"], "park")

    def test_missing_package_and_cancel_before_launch(self):
        with TemporaryDirectory() as folder:
            stop = threading.Event()
            game = Path(folder) / "missing.exe"
            with self.assertRaises(RuntimeError):
                run_ue_delivery(stop, game=game)
            stop.set()
            self.assertIsNone(run_ue_delivery(stop, game=game))
