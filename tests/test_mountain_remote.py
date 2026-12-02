import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from examples.demo_mountain_remote import main


class TestMountainRemote(unittest.TestCase):
    def test_two_tls_udp_clients_can_drive_and_stop_independently(self):
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            result = main(["--check"])

        self.assertEqual(result, 0, output.getvalue() + errors.getvalue())
        transcript = output.getvalue()
        self.assertIn("A advanced while B held the brake", transcript)
        self.assertIn("Both trucks moving", transcript)
        self.assertIn("A UDP watchdog latched and speed reached zero", transcript)
        self.assertIn("B continued while A was stopped", transcript)
        self.assertIn("A re-enabled with a new generation", transcript)
        self.assertIn("A TLS close stopped A while B continued", transcript)
        self.assertIn("Wrong-truck TLS credentials rejected", transcript)
        self.assertIn("Wrong-truck UDP commands rejected", transcript)
        self.assertIn("Mountain remote loopback: passed", transcript)
