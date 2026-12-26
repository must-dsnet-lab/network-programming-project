"""Exercise the opt-in UE probe without an engine install or an active room."""

from contextlib import redirect_stdout
import io
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples import tianmen_ue_bridge as bridge
from rover.core.tianmen_delivery import build_delivery


_TOKEN = "a" * 32
_PROBE = {"kind": "probe", "v": 1, "token": _TOKEN, "seq": 1}


class TestBridgeProtocol(unittest.TestCase):
    def test_only_the_session_probe_is_accepted(self):
        self.assertEqual(bridge.probe_sequence(json.dumps(_PROBE).encode(), _TOKEN), 1)
        invalid = (
            {"token": "b" * 32}, {"token": "ü"}, {"token": None}, {"kind": "drive"},
            {"v": 2}, {"v": True}, {"seq": 1.5}, {"seq": False}, {"seq": -1},
            {"seq": 2**31}, {"seq": 0}, {"throttle": 1},
        )
        for changes in invalid:
            with self.subTest(changes=changes):
                packet = json.dumps(_PROBE | changes).encode()
                self.assertIsNone(bridge.probe_sequence(packet, _TOKEN))
        for packet in (b"\xff", b"null", b"[]", b"{", b"[" * 1024, json.dumps(_PROBE).encode() + b" " * 2048):
            self.assertIsNone(bridge.probe_sequence(packet, _TOKEN))

    def test_vehicle_snapshot_matches_delivery_and_ue_axes(self):
        scene, sim = build_delivery("short")
        first = scene.road.samples[0]
        snapshot = bridge.short_snapshot()
        self.assertEqual(snapshot["route"], "short")
        self.assertNotIn("token", snapshot)
        for role, task in (("A", "unload"), ("B", "load")):
            packet = snapshot[role.lower()]
            vehicle = sim.vehicle(role)
            truck = vehicle.truck
            self.assertAlmostEqual(packet["x_cm"], (truck.x_m - first.x_m) * 100)
            self.assertAlmostEqual(packet["y_cm"], (first.y_m - truck.y_m) * 100)
            self.assertAlmostEqual(packet["z_cm"], (truck.z_m - first.z_m) * 100)
            self.assertAlmostEqual(math.remainder(packet["yaw_deg"] + math.degrees(truck.heading_rad), 360), 0)
            self.assertEqual(packet["s_m"], truck.s_m)
            self.assertEqual(packet["task"], task)
            self.assertEqual(packet["speed_mps"], truck.speed_mps)
            self.assertEqual(packet["loaded"], vehicle.loaded)
            self.assertEqual(packet["parking_brake"], vehicle.parking_brake)
            self.assertEqual(packet["length_m"], truck.dimensions.length_m)
            self.assertEqual(packet["width_m"], truck.dimensions.width_m)


class TestBridgeRunner(unittest.TestCase):
    # A real loopback peer in a separate process stands in for UE only in these tests.
    _PEER = """
import json, os, pathlib, socket, sys
token = os.environ['ROVER_UE_BRIDGE_TOKEN']
assert token not in ' '.join(sys.argv)
port = int(os.environ['ROVER_UE_BRIDGE_PORT'])
log = pathlib.Path(next(a for a in sys.argv if a.startswith('-ABSLOG='))[8:])
assert log.is_absolute()
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.settimeout(2)
    sock.connect(('127.0.0.1', port))
    sock.send(b'not json')
    for seq in (1, 1):
        sock.send(json.dumps(dict(kind='probe', v=1, token=token, seq=seq)).encode())
        reply = json.loads(sock.recv(2048))
        assert reply['seq'] == seq and reply['token'] == token and reply['v'] == 1
        assert reply['kind'] == 'snapshot' and reply['route'] == 'short'
        assert reply['a']['task'] == 'unload' and reply['b']['task'] == 'load'
log.write_text('TIANMEN_BRIDGE_OK', encoding='utf-8')
"""

    def run_peer(self, code, timeout=5):
        directory = self.enterContext(TemporaryDirectory())
        report = Path(directory) / "probe output" / "result.json"
        launch = subprocess.Popen
        children = []

        def substitute(command, **kwargs):
            self.assertIn("-NullRHI", command)
            self.assertIn("-TianmenBridgeProbe", command)
            child = launch([sys.executable, "-c", code, *command[1:]], **kwargs)
            children.append(child)
            return child

        with (
            patch.object(bridge.subprocess, "Popen", side_effect=substitute),
            patch.object(bridge.secrets, "token_hex", return_value=_TOKEN),
            redirect_stdout(io.StringIO()) as output,
        ):
            status = bridge.main(["--game", sys.executable, "--report", str(report), "--timeout", str(timeout)])
        self.assertNotIn(_TOKEN, output.getvalue())
        self.assertIsNotNone(children[0].poll())
        text = report.read_text(encoding="utf-8")
        self.assertNotIn(_TOKEN, text)
        data = json.loads(text)
        self.assertEqual(data["ok"], status == 0)
        return data

    def test_probe_subprocess_and_retries(self):
        data = self.run_peer(self._PEER)
        self.assertTrue(data["ok"])
        self.assertEqual(data["replies"], 2)
        self.assertEqual(data["snapshot"]["a"]["s_m"], 5175)
        self.assertEqual(data["snapshot"]["b"]["s_m"], 5950)
        self.assertTrue(Path(data["log"]).is_file())

    def test_ue_marker_and_successful_exit_are_both_required(self):
        self.assertFalse(self.run_peer(self._PEER.replace("TIANMEN_BRIDGE_OK", "TIANMEN_BRIDGE_FAILED"))["ok"])
        self.assertFalse(self.run_peer(self._PEER + "sys.exit(1)")["ok"])
        self.assertFalse(self.run_peer("pass")["ok"])

    def test_silent_process_times_out_and_is_reaped(self):
        data = self.run_peer("import time; time.sleep(20)", timeout=0.25)
        self.assertFalse(data["ok"])
        self.assertTrue(data["timed_out"])


if __name__ == "__main__":
    unittest.main()
