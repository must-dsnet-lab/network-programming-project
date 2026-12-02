import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from examples.demo_mountain_prototype import main


class TestMountainDemo(unittest.TestCase):
    def test_dual_check_runs_with_either_vehicle_driven_by_ai(self):
        for ai_options in ([], ["--ai", "A"], ["--ai", "B"]):
            with self.subTest(ai=ai_options):
                output = StringIO()
                argv = ["demo_mountain_prototype", "--dual", "--check", *ai_options]
                with patch("sys.argv", argv), redirect_stdout(output), redirect_stderr(StringIO()):
                    self.assertEqual(main(), 0)
                self.assertIn("Dual drive: passed", output.getvalue())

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
