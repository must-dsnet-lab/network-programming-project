import unittest

from tools.tianmen_ue5 import benchmark


class TestTianmenBenchmark(unittest.TestCase):
    def test_native_and_tsr_need_matching_render_and_output_evidence(self):
        log = ('r.ScreenPercentage = "75"\n'
               'r.AntiAliasingMethod = "4"\n'
               'TIANMEN_RENDER_PROBE_OK\n[VSM] Non-Nanite Marking Job Queue overflow.')
        self.assertEqual(benchmark.validate(log, "tsr", (2560, 1600)), 1)
        with self.assertRaises(ValueError):
            benchmark.validate(log, "native", (2560, 1600))
        with self.assertRaises(ValueError):
            benchmark.validate(log, "tsr", (1920, 1080))
        with self.assertRaises(ValueError):
            benchmark.validate(log.replace("PROBE_OK", "PROBE_FAILED"), "tsr", (2560, 1600))

    def test_diagnostics_must_actually_run_and_never_change_normal_preset(self):
        log = 'r.ScreenPercentage = "100"\nr.AntiAliasingMethod = "4"\nTIANMEN_RENDER_PROBE_OK'
        with self.assertRaises(ValueError):
            benchmark.validate(log, "mirrors", (2560, 1600))
        frozen = log + "\nTIANMEN_DRIVE_PROBE freezeMirrors=1 freezeScreens=0"
        self.assertEqual(benchmark.validate(frozen, "mirrors", (2560, 1600)), 0)
        with self.assertRaises(ValueError):
            benchmark.validate(frozen, "native", (2560, 1600))
