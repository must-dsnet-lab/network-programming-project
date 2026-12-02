import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from examples.demo_mountain_prototype import main


class TestMountainDemo(unittest.TestCase):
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

    def test_ai_requires_dual_mode(self):
        error = StringIO()
        argv = ["demo_mountain_prototype", "--check", "--ai", "B"]
        with patch("sys.argv", argv), redirect_stderr(error), self.assertRaises(SystemExit) as exc:
            main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("--ai requires --dual", error.getvalue())

    def test_bay_practice_check_uses_the_playable_scene(self):
        output = StringIO()
        argv = ["demo_mountain_prototype", "--bay-practice", "--check"]
        with patch("sys.argv", argv), redirect_stdout(output), redirect_stderr(StringIO()):
            self.assertEqual(main(), 0)
        self.assertIn("Bay practice: passed", output.getvalue())
