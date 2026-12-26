import json
import math
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from rover.core.tianmen_ue_session import TianmenUESession
from rover.desktop.tianmen_ue_process import DeliveryHost, run_ue_delivery


class TestTianmenUEProcess(unittest.TestCase):
    def setUp(self):
        self.sim = Mock(result=None, player="A", route="short", difficulty="normal")
        self.sim.snapshot.return_value = {"done": False, "a": {"parked": True}, "b": {"parked": True}}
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
                      {"steer": float("nan")}, {"autopilot": True}, {"player": "A"}, {"route": "short"},
                      {"route": "medium"}, {"route": []}, {"difficulty": "normal"}, {"difficulty": "easy"},
                      {"difficulty": {}}, {"difficulty": "unknown"}):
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

    def test_constant_speed_pose_tracks_render_time_at_multiple_frame_rates(self):
        for hz in (48, 60, 75):
            with self.subTest(hz=hz):
                session = TianmenUESession()
                self.host = DeliveryHost(session, "secret")
                last = None
                for i in range(3 * hz):
                    state = self.send(i + 1, i / hz, steer=0, limit=6, action_id=1, action="park")
                    if i < 2 * hz:
                        continue
                    pose = state["a"]
                    self.assertAlmostEqual(pose["speed_mps"], 6 / 3.6)
                    self.assertEqual(state["elapsed_s"], session.simulation.elapsed_s)
                    if last:
                        distance = math.hypot(pose["x_cm"] - last["x_cm"], pose["y_cm"] - last["y_cm"])
                        self.assertAlmostEqual(distance, pose["speed_mps"] * 100 / hz, places=5)
                    last = pose

    def test_display_pose_uses_last_physics_step_and_shortest_yaw_without_mutating_state(self):
        tick = 0

        def advance(*args, **kwargs):
            nonlocal tick
            tick += 1

        def snapshot():
            pose = dict(x_cm=5 * tick, y_cm=0, z_cm=tick, yaw_deg=179 if tick < 2 else -179,
                        pitch_deg=tick, speed_mps=3, steer=0, parked=False, reversing=False)
            return dict(a=pose, b=dict(pose), elapsed_s=tick / 60, phase=str(tick), done=False)

        self.sim.advance.side_effect = advance
        self.sim.snapshot.side_effect = snapshot
        self.send(1, 0)
        state = self.send(2, 2.5 / 60)
        for key in ("a", "b"):
            self.assertAlmostEqual(state[key]["x_cm"], 7.5)
            self.assertAlmostEqual(state[key]["z_cm"], 1.5)
            self.assertAlmostEqual(state[key]["pitch_deg"], 1.5)
            self.assertAlmostEqual(abs(state[key]["yaw_deg"]), 180)
        self.assertEqual(state["phase"], "2")
        self.assertAlmostEqual(self.send(3, 2.75 / 60)["a"]["x_cm"], 8.75)
        self.assertEqual(self.send(4, 2.8 / 60, focused=False)["a"], snapshot()["a"])
        self.assertEqual(self.send(5, 2.9 / 60)["b"], snapshot()["b"])

    def test_stopping_switching_direction_teleport_and_final_result_are_immediate(self):
        for change in (dict(speed_mps=0), dict(parked=True), dict(reversing=True), dict(x_cm=500), dict(done=True)):
            with self.subTest(change=change):
                self.host = DeliveryHost(self.sim, "secret")
                before = dict(x_cm=0, y_cm=0, z_cm=0, yaw_deg=0, pitch_deg=0, speed_mps=3,
                              steer=0, parked=False, reversing=False)
                after = dict(before, x_cm=5)
                after.update({k: v for k, v in change.items() if k != "done"})
                self.sim.snapshot.return_value = dict(a=before, b=before, done=False)

                def advance(*args, **kwargs):
                    self.sim.snapshot.return_value = dict(a=after, b=after, done=change.get("done", False))

                self.sim.advance.side_effect = advance
                self.send(1, 0)
                self.assertEqual(self.send(2, 1.5 / 60)["a"], after)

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

    def test_menu_freezes_physics_and_input_without_stopping_a_moving_truck(self):
        self.send(1, 0)
        self.send(2, .04)
        for seq in range(3, 21):
            frame = self.send(seq, seq * .05, menu=True, action_id=1, action="park")
            self.assertEqual(frame["action_ack"], 1)
        self.send(21, 1.08, action_id=1)
        self.sim.halt.assert_not_called()
        self.assertEqual(self.sim.advance.call_count, 2)
        self.send(22, 1.1, action_id=1)
        self.assertEqual(self.sim.advance.call_count, 3)
        self.assertEqual(self.sim.advance.call_args.kwargs["action"], "")
        self.send(23, 1.12, menu=True, action_id=1, focused=False)
        self.sim.halt.assert_called_once()

    def test_restart_requires_open_menu_and_runs_only_once(self):
        self.send(1, 0)
        self.assertIsNone(self.send(2, .01, menu=1))
        self.assertIsNone(self.send(2, .01, action_id=1, action="restart"))
        for seq in (2, 3):
            self.assertEqual(self.send(seq, seq / 60, menu=True, action_id=1, action="restart")["action_ack"], 1)
        self.sim.simulation.reset.assert_called_once()
        self.sim.advance.assert_not_called()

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

    def test_only_a_matching_client_can_drive_the_selected_downhill_seat(self):
        args = self._check_launch("realtime", player="B")
        self.assertIn("-TianmenPlayerB", args)
        self.assertIn("-TianmenDeliveryRealtime", args)
        self.assertEqual(self.host.session.player, "B")
        # An old A-only build must fail before it can control the downhill truck.
        with self.assertRaisesRegex(RuntimeError, "B 车"):
            self.send(1, 0)
        self.assertIsNone(self.host.last_input)
        self.assertIsNone(self.send(1, 0, player="C"))
        state = self.send(1, 0, player="B")
        self.assertGreater(state["b"]["s_m"], state["a"]["s_m"])
        self.assertFalse(state["b"]["loaded"])
        self.assertIsNone(self.send(2, .02))
        self.assertIsNotNone(self.send(2, .02, player="B"))
        args = self._check_launch(None)
        self.assertNotIn("-TianmenPlayerB", args)
        self.assertIsNone(self.send(1, 0, player="B"))
        self.assertTrue(self.send(1, 0)["a"]["loaded"])
        with self.assertRaises(ValueError):
            self._check_launch("render", player="AB")

    def test_route_and_difficulty_options_are_acknowledged_on_every_input(self):
        for route in ("short", "medium", "long"):
            for difficulty in ("easy", "normal", "hard"):
                for player in ("A", "B"):
                    with self.subTest(route=route, difficulty=difficulty, player=player):
                        args = self._check_launch(None, player=player, route=route, difficulty=difficulty)
                        fields = {"player": "B"} if player == "B" else {}
                        self.assertEqual("-TianmenPlayerB" in args, player == "B")
                        for name, value, default in (("route", route, "short"), ("difficulty", difficulty, "normal")):
                            prefix = f"-Tianmen{name.title()}="
                            flags = [arg for arg in args if arg.startswith(prefix)]
                            self.assertEqual(flags, [] if value == default else [prefix + value])
                            if value != default:
                                fields[name] = value
                        state = self.send(1, 0, **fields)
                        self.assertEqual((state["v"], state["route"], state["difficulty"]), (2, route, difficulty))
                        self.assertEqual(state["start_m"], state["a"]["s_m"])
                        self.assertEqual(state["end_m"], state["b"]["s_m"])
                        self.assertTrue(state["start_m"] < state["bay_center_m"] < state["end_m"])
                        self.assertEqual((state["reason"], state["falling_truck"]), ("", ""))
                        self.assertEqual((state["a"]["health"], state["b"]["health"]), (100, 100))
                        for key in fields:
                            incomplete = fields.copy()
                            del incomplete[key]
                            self.assertIsNone(self.send(2, .01, **incomplete))
                        self.assertEqual(self.host.last_input, 0)
                        self.assertIsNotNone(self.send(2, .02, **fields))

    def test_old_clients_cannot_silently_start_an_unsupported_trip(self):
        for options, fields in ((dict(route="long"), {}), (dict(route="long", player="B"), {}),
                                (dict(difficulty="hard", player="B"), dict(player="B")),
                                (dict(route="medium", difficulty="easy"), dict(route="medium"))):
            with self.subTest(options=options):
                self._check_launch("route", **options)
                self.assertIsNone(self.send(1, 0, token="old"))
                with self.assertRaisesRegex(RuntimeError, r"1\.4"):
                    self.send(1, 0, **fields)
                self.assertIsNone(self.host.last_input)
                self.assertEqual(self.host.session.snapshot()["elapsed_s"], 0)

    def test_wrong_trip_cannot_advance_or_acknowledge_a_result(self):
        self._check_launch("input", route="long", difficulty="hard")
        wrong = dict(route="medium", difficulty="easy")
        selected = dict(route="long", difficulty="hard")
        self.assertIsNone(self.send(1, 0, **wrong))
        self.assertIsNotNone(self.send(1, 0, **selected))
        self.assertIsNone(self.send(2, .02, **wrong))
        self.assertEqual(self.host.last_input, 0)
        sim = self.host.session.simulation
        sim.leave_delivery_seat("A")
        sim.leave_delivery_seat("B")
        state = self.send(2, .02, **selected)
        self.assertTrue(state["done"])
        self.assertFalse(state["success"])
        self.assertEqual((state["reason"], state["falling_truck"]), ("both_left", ""))
        self.assertIsNone(self.send(3, .03, finished_ack=True, **wrong))
        self.assertFalse(self.host.acknowledged)
        self.send(3, .03, finished_ack=True, **selected)
        self.assertTrue(self.host.acknowledged)

    def test_invalid_route_and_difficulty_are_rejected_before_launch(self):
        for options in (dict(route="medium -NullRHI"), dict(difficulty="difficult")):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self._check_launch(None, **options)

    def _check_launch(self, check, player="A", **trip):
        def capture_host(session, token, **options):
            self.host = DeliveryHost(session, "secret", **options)
            return self.host

        with (
            patch("rover.desktop.tianmen_ue_process.DeliveryHost", side_effect=capture_host),
            patch.object(Path, "mkdir"),
            patch("subprocess.Popen", side_effect=FileNotFoundError) as launch,
            self.assertRaises(FileNotFoundError),
        ):
            run_ue_delivery(threading.Event(), game=Path(__file__), check=check, player=player, **trip)
        return launch.call_args.args[0]

    def test_realtime_check_drives_offscreen_at_wall_clock_speed_from_the_default_cab(self):
        args = self._check_launch("realtime")
        for flag in ("-TianmenDeliveryCheck", "-RenderOffscreen", "-ForceRes", "-ResX=2560", "-ResY=1600"):
            self.assertIn(flag, args)
        self.assertNotIn("-NullRHI", args)
        self.assertFalse(any(arg.startswith("-TianmenDeliveryScreenshot") for arg in args))
        self.assertEqual(self.send(1, 0)["elapsed_s"], 0)
        first = self.send(2, 1.25 / 60, throttle=0)
        second = self.send(3, 2.5 / 60, throttle=0)
        self.assertGreater(first["a"]["speed_mps"], 0)
        self.assertAlmostEqual(second["elapsed_s"], 2 / 60)
        current = self.host.session.snapshot()["a"]
        for axis in ("x_cm", "y_cm"):
            self.assertAlmostEqual(second["a"][axis], (first["a"][axis] + current[axis]) / 2)
        self.host.watchdog(1)
        self.assertTrue(self.host.session.snapshot()["a"]["parked"])

    def test_route_and_render_stay_accelerated_while_input_check_remains_manual(self):
        for check in ("route", "render", "input"):
            with self.subTest(check=check):
                args = self._check_launch(check)
                self.assertEqual("-NullRHI" in args, check != "render")
                self.assertEqual(any(a.startswith("-TianmenDeliveryScreenshot=") for a in args), check == "render")
                first = self.send(1, 0)
                self.assertAlmostEqual(first["elapsed_s"], 0 if check == "input" else 12 / 60)
                self.assertEqual(self.send(2, .05)["a"]["parked"], check == "input")

    def test_escape_menu_probe_runs_offscreen_and_stops_on_pause(self):
        args = self._check_launch("menu")
        self.assertIn("-TianmenPauseCheck", args)
        self.assertIn("-RenderOffscreen", args)
        self.assertAlmostEqual(self.send(1, 0)["elapsed_s"], .2)
        self.assertAlmostEqual(self.send(2, .02, menu=True)["elapsed_s"], .2)
        self.assertAlmostEqual(self.send(3, .04)["elapsed_s"], .4)

    def test_delivery_selects_the_daily_package_and_keeps_each_builds_logs_separate(self):
        preflight = Path("F:/RoverUE5/TianmenGraybox/Preflight")
        daily = Path("D:/RoverUE5/Checks/Stage17")
        previous = daily.with_name("Stage141")
        prior = preflight / "Engine59/Twin"
        fallback = preflight / "CabLayout"
        binary = Path("Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe")
        custom = preflight / "CabLayout/Other/game.exe"
        for override, game, logs, expected_game, expected_logs in (
            ("", None, None, daily / binary, daily / "Logs"),
            (str(previous / binary), None, None, previous / binary, previous / "Logs"),
            (str(prior / binary), None, None, prior / binary, prior / "Logs"),
            (str(fallback / binary), None, None, fallback / binary, fallback / "Logs"),
            (str(custom), None, None, custom, custom.parent / "Logs"),
            (str(custom), daily / binary, preflight / "Review", daily / binary, preflight / "Review"),
        ):
            with self.subTest(override=override, game=game):
                # Inspect the actual launch command without writing to a build or starting UE.
                with (
                    patch.dict(os.environ, {"ROVER_TIANMEN_UE_GAME": override}),
                    patch.object(Path, "is_file", return_value=True),
                    patch.object(Path, "mkdir"),
                    patch("subprocess.Popen", side_effect=FileNotFoundError) as launch,
                    self.assertRaises(FileNotFoundError),
                ):
                    run_ue_delivery(threading.Event(), game=game, log_dir=logs)
                args = launch.call_args.args[0]
                self.assertEqual(Path(args[0]), expected_game.resolve())
                log = next(arg.removeprefix("-ABSLOG=") for arg in args if arg.startswith("-ABSLOG="))
                self.assertEqual(Path(log).parent, expected_logs.resolve())
                self.assertEqual(Path(launch.call_args.kwargs["env"]["TEMP"]), expected_logs.resolve().parent / "Temp")

    def test_missing_daily_package_can_use_older_single_player_builds(self):
        stable = Path("D:/RoverUE5/Checks/Stage14")
        previous = Path("D:/RoverUE5/Checks/Stage13")
        prior = Path("F:/RoverUE5/TianmenGraybox/Preflight/Engine59/Twin")
        binary = Path("Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe")
        candidates = (stable.with_name("Stage141"), stable, previous, prior)
        for index, root in enumerate(candidates):
            installed = {base / binary for base in candidates[index:]}
            with (
                self.subTest(root=root),
                patch.dict(os.environ, {"ROVER_TIANMEN_UE_GAME": ""}),
                patch.object(Path, "is_file", lambda path: path in installed),
                patch.object(Path, "mkdir"),
                patch("subprocess.Popen", side_effect=FileNotFoundError) as launch,
                self.assertRaises(FileNotFoundError),
            ):
                run_ue_delivery(threading.Event())
            self.assertEqual(Path(launch.call_args.args[0][0]), (root / binary).resolve())

    def test_nonzero_process_exit_after_ack_retains_failure_and_reports_status(self):
        with TemporaryDirectory() as temp, patch("subprocess.Popen") as launch, \
                patch("rover.desktop.tianmen_ue_process.DeliveryHost") as host:
            game = Path(temp) / "game.exe"
            game.touch()
            child = launch.return_value.__enter__.return_value
            child.returncode = child.poll.return_value = 0xC0000005
            host.return_value.last_input = 1.0
            host.return_value.sent_result = host.return_value.acknowledged = True
            with self.assertRaisesRegex(RuntimeError, r"0xC0000005.*已确认结算.*delivery-"):
                run_ue_delivery(threading.Event(), game=game)

    def test_missing_package_and_cancel_before_launch(self):
        with TemporaryDirectory() as folder:
            stop = threading.Event()
            game = Path(folder) / "missing.exe"
            with self.assertRaises(RuntimeError):
                run_ue_delivery(stop, game=game)
            stop.set()
            self.assertIsNone(run_ue_delivery(stop, game=game))
