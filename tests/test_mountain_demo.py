import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from examples.demo_mountain_prototype import main


class TestMountainDemo(unittest.TestCase):
    def test_tianmen_check_loads_the_full_scene_without_qt(self):
        output = StringIO()
        with (
            patch("sys.argv", ["demo_mountain_prototype", "--tianmen", "--check"]),
            redirect_stdout(output), redirect_stderr(StringIO()),
        ):
            self.assertEqual(main(), 0)
        self.assertIn("Water crossings: 3", output.getvalue())
        self.assertIn("Tianmen scene: passed", output.getvalue())

    def test_dual_check_runs_with_either_vehicle_driven_by_ai(self):
        for ai_options in (["--ai", "A"], ["--ai", "B"]):
            with self.subTest(ai=ai_options):
                output = StringIO()
                argv = ["demo_mountain_prototype", "--dual", "--check", *ai_options]
                with patch("sys.argv", argv), redirect_stdout(output), redirect_stderr(StringIO()):
                    self.assertEqual(main(), 0)
                self.assertIn("Dual drive: passed", output.getvalue())

    def test_dual_gui_assigns_ai_to_b_by_default_and_honors_explicit_choice(self):
        for options, expected_ai in (
            (["--dual"], "B"),
            (["--dual", "--ai", "A"], "A"),
            (["--dual", "--ai", "B"], "B"),
            (["--bay-practice"], "B"),
        ):
            with (
                self.subTest(options=options),
                patch("sys.argv", ["demo_mountain_prototype", *options]),
                patch("PySide6.QtWidgets.QApplication") as application,
                patch("rover.desktop.mountain_view.MountainWindow") as window,
            ):
                application.return_value.exec.return_value = 0
                self.assertEqual(main(), 0)
                simulation = window.call_args.args[0]
                self.assertEqual(simulation.ai_truck, expected_ai)
                window.return_value.show.assert_called_once_with()

    def test_dual_check_without_ai_retains_two_scripted_driving_inputs(self):
        output = StringIO()
        argv = ["demo_mountain_prototype", "--dual", "--check"]
        with patch("sys.argv", argv), redirect_stdout(output):
            self.assertEqual(main(), 0)
        self.assertIn("Truck A: station 7.00 -> 9.65 m after 2 s", output.getvalue())
        self.assertIn("Truck B: station 127.00 -> 122.68 m after 2 s", output.getvalue())
        self.assertIn("Truck A: 0.00 m/s; truck B: still moving at 5.00 m/s", output.getvalue())

    def test_two_windows_launches_one_shared_bay_without_ai(self):
        with (
            patch("sys.argv", ["demo_mountain_prototype", "--two-windows"]),
            patch("PySide6.QtWidgets.QApplication") as application,
            patch("rover.desktop.mountain_view.show_two_truck_windows") as show_pair,
            redirect_stderr(StringIO()),
        ):
            application.return_value.exec.return_value = 0
            self.assertEqual(main(), 0)
        show_pair.assert_called_once()
        simulation = show_pair.call_args.args[0]
        self.assertTrue(simulation.bay_practice)
        self.assertIsNone(simulation.ai_truck)

    def test_transport_demo_launches_both_local_seats_from_the_stations(self):
        with (
            patch("sys.argv", ["demo_mountain_prototype", "--transport-demo"]),
            patch("PySide6.QtWidgets.QApplication") as application,
            patch("rover.desktop.mountain_view.show_two_truck_windows") as show_pair,
            redirect_stderr(StringIO()),
        ):
            application.return_value.exec.return_value = 0
            self.assertEqual(main(), 0)
        simulation = show_pair.call_args.args[0]
        self.assertIsNone(simulation.ai_truck)
        self.assertTrue(simulation.transport_demo)
        self.assertEqual(simulation.vehicle("A").truck.s_m, 7.0)
        self.assertEqual(simulation.vehicle("B").truck.s_m, 127.0)

    def test_transport_check_runs_passing_and_both_station_operations(self):
        output = StringIO()
        argv = ["demo_mountain_prototype", "--transport-demo", "--check"]
        with patch("sys.argv", argv), redirect_stdout(output), redirect_stderr(StringIO()):
            self.assertEqual(main(), 0)
        self.assertIn("Passing phases: waiting -> ready_to_pass -> passing -> ready_to_merge -> complete", output.getvalue())
        self.assertIn("Truck A unloaded", output.getvalue())
        self.assertIn("Truck B loaded", output.getvalue())
        self.assertIn("Transport practice: passed", output.getvalue())

    def test_round_trip_check_replays_handoff_second_pass_and_return(self):
        output = StringIO()
        argv = ["demo_mountain_prototype", "--transport-demo", "--round-trip", "--check"]
        with patch("sys.argv", argv), redirect_stdout(output):
            self.assertEqual(main(), 0, output.getvalue())
        result = output.getvalue()
        self.assertEqual(result.count("Bay practice: passed"), 2)
        self.assertIn("Handoff: A -> C", result)
        self.assertIn("Truck A drove a U-turn on the upper apron", result)
        self.assertIn("Truck B drove a U-turn on the lower apron", result)
        self.assertIn("Truck B parked at s=", result)
        self.assertIn("Driver C returned to warehouse", result)
        self.assertIn("Truck B reached worksite loaded", result)
        self.assertIn("Round trip: passed", result)

    def test_round_trip_requires_transport_demo(self):
        error = StringIO()
        argv = ["demo_mountain_prototype", "--round-trip"]
        with patch("sys.argv", argv), redirect_stderr(error), self.assertRaises(SystemExit) as exc:
            main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("--round-trip requires --transport-demo", error.getvalue())

    def test_ai_requires_dual_mode(self):
        error = StringIO()
        argv = ["demo_mountain_prototype", "--check", "--ai", "B"]
        with patch("sys.argv", argv), redirect_stderr(error), self.assertRaises(SystemExit) as exc:
            main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("--ai requires --dual", error.getvalue())

    def test_bay_practice_check_uses_the_playable_scene(self):
        for mode in ("--bay-practice", "--two-windows"):
            with self.subTest(mode=mode):
                output = StringIO()
                argv = ["demo_mountain_prototype", mode, "--check"]
                with patch("sys.argv", argv), redirect_stdout(output), redirect_stderr(StringIO()):
                    self.assertEqual(main(), 0)
                self.assertIn("Bay practice: passed", output.getvalue())
                self.assertIn(
                    "Passing phases: waiting -> ready_to_pass -> passing -> ready_to_merge -> complete",
                    output.getvalue(),
                )
