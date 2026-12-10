import unittest

from examples.check_mountain_renderers import _summarize_frame_times


class MountainRendererBenchmarkTests(unittest.TestCase):
    def test_p95_counts_slow_frames_instead_of_averaging_them_away(self) -> None:
        summary = _summarize_frame_times([10_000_000] * 18 + [80_000_000, 110_000_000])

        self.assertEqual(summary, {"frames": 20, "p50_ms": 10.0, "p95_ms": 80.0})
