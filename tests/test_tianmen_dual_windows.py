"""Window geometry independent of the test runner's real display and scaling."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rover.desktop.tianmen_dual_windows import Rect, dual_windows
from rover.desktop.tianmen_ue_peer import UEPeer


class DualWindowTests(unittest.TestCase):
    def test_two_frames_fit_inside_primary_work_area_at_each_scale(self):
        for work, scale in ((Rect(0, 0, 2560, 1528), 1.5), (Rect(0, 74, 1920, 1006), 1.25),
                            (Rect(70, 0, 1296, 768), 1), (Rect(0, 0, 1440, 2464), 2),
                            (Rect(-20, 32, 800, 568), 1), (Rect(0, 0, 3840, 2056), 2)):
            with self.subTest(work=work, scale=scale):
                border = tuple(round(edge*scale) for edge in (8, 31, 8, 8))
                a, b = dual_windows(work, border, gap=round(6*scale))
                for plan in (a, b):
                    outer, client = plan.outer, plan.client
                    self.assertGreaterEqual(outer.x, work.x)
                    self.assertGreaterEqual(outer.y, work.y)
                    self.assertLessEqual(outer.x+outer.width, work.x+work.width)
                    self.assertLessEqual(outer.y+outer.height, work.y+work.height)
                    self.assertEqual((client.x, client.y), (outer.x+border[0], outer.y+border[1]))
                    self.assertEqual(outer.width, client.width+border[0]+border[2])
                    self.assertEqual(outer.height, client.height+border[1]+border[3])
                    self.assertAlmostEqual(client.width/client.height, 1.6, delta=.015)
                self.assertTrue(a.outer.x+a.outer.width < b.outer.x or a.outer.y+a.outer.height < b.outer.y)
                self.assertEqual(a.client.width, b.client.width)
                if work.width==2560:
                    self.assertGreater(a.client.width, 1200)
                    self.assertEqual(a.outer.y, b.outer.y)

    def test_only_visible_dual_seats_request_physical_pixels(self):
        with TemporaryDirectory() as folder:
            game = Path(folder) / "game.exe"
            game.touch()
            plans = dual_windows(Rect(72, 0, 2488, 1600), (12, 47, 12, 12), gap=9)
            options = dict(route="medium", difficulty="hard", game=game)
            with patch("rover.desktop.tianmen_ue_peer.primary_windows", return_value=plans) as layout:
                for seat, plan in zip("AB", plans):
                    args = UEPeer(seat, dual=True, **options)._args
                    self.assertIn("-ini:Engine:[/Script/Engine.UserInterfaceSettings]:bAllowHighDPIInGameMode=True", args)
                    self.assertIn(f"-ResX={plan.client.width}", args)
                    self.assertIn(f"-ResY={plan.client.height}", args)
                    self.assertIn(f"-WinX={plan.client.x}", args)
                    self.assertIn(f"-WinY={plan.client.y}", args)
                self.assertIn("-ResX=1280", UEPeer("A", dual=True, check="render", **options)._args)
                self.assertIn("-WindowedFullscreen", UEPeer("A", **options)._args)
                self.assertEqual(layout.call_count, 2)
