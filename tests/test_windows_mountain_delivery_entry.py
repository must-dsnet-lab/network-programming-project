import unittest
from unittest.mock import patch

from scripts.run_rover_mountain_delivery import main


class TestWindowsMountainDeliveryEntry(unittest.TestCase):
    @patch("rover.desktop.mountain_delivery_session.run_delivery_app", return_value=0)
    def test_default_uses_automatic_renderer_and_returns_the_application_exit_code(self, run_delivery):
        run_delivery.return_value = 7

        self.assertEqual(main([]), 7)

        run_delivery.assert_called_once_with(render_backend="auto")

    @patch("rover.desktop.mountain_delivery_session.run_delivery_app", return_value=0)
    def test_explicit_renderer_selection_is_forwarded(self, run_delivery):
        for renderer in ("gpu", "software"):
            with self.subTest(renderer=renderer):
                self.assertEqual(main(["--renderer", renderer]), 0)
                run_delivery.assert_called_once_with(render_backend=renderer)
                run_delivery.reset_mock()

    @patch("rover.desktop.mountain_delivery_session.run_delivery_app")
    def test_unrecognized_renderer_is_rejected_before_launch(self, run_delivery):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            main(["--renderer", "bogus"])

        self.assertEqual(error.exception.code, 2)
        run_delivery.assert_not_called()

    @patch("rover.vehicle.tianmen_accounts.main", return_value=3)
    def test_account_service_reuses_existing_cli(self, run_service):
        args = ["--data-dir", "example", "--bind", "127.0.0.1"]
        self.assertEqual(main(["--accounts", *args]), 3)
        run_service.assert_called_once_with(args)

    @patch("rover.desktop.mountain_delivery_session.run_delivery_app", return_value=0)
    def test_windows_edition_selects_the_expected_menu(self, run_delivery):
        self.assertEqual(main(["--edition", "ue5"]), 0)
        run_delivery.assert_called_once_with(render_backend="auto", edition="ue5")
