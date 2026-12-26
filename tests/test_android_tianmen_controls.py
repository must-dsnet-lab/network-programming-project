"""Exercise the touchscreen state machine on a JVM, without installing an APK."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "A JDK is required for touch tests")
class AndroidTouchTest(unittest.TestCase):
    def test_hud_uses_actual_initial_bays_and_waits_for_seat_assignment(self):
        from rover.core.tianmen_delivery import build_delivery
        from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot

        root = Path(__file__).resolve().parents[1]
        source = (root / "examples/android_tianmen_preflight/app/src/main/java"
                  / "org/rover/tianmen/preflight/DriveGuidance.java")
        self.assertTrue(source.is_file(), "The HUD must distinguish waiting from a bay assignment")
        starts = []
        for route in ("short", "medium", "long"):
            _, sim = build_delivery(route, "normal", None)
            state = encode_delivery_snapshot(sim)
            for seat in ("A", "B"):
                car = state["vehicles"][seat]
                starts.extend((seat, str(sim.road.bay_start_m), str(sim.road.bay_end_m),
                               str(car["truck"]["s_m"]), str(car["parking_brake"]),
                               state["passing_phase"], state["yielding_truck"] or ""))
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", tmp, str(source),
                            str(root / "tests/android/DriveGuidanceTest.java")], check=True)
            subprocess.run(["java", "-ea", "-cp", tmp,
                            "org.rover.tianmen.preflight.DriveGuidanceTest", *starts], check=True)

    def test_two_panes_steer_hold_shift_and_release_independently(self):
        from rover.core.mountain_simulation import REVERSE_SPEED_MPS, mountain_forward_speed_limit_mps

        root = Path(__file__).resolve().parents[1]
        source = (root / "examples/android_tianmen_preflight/app/src/main/java"
                  / "org/rover/tianmen/preflight/TouchDrive.java")
        self.assertTrue(source.is_file(), "Android driver panes need independent control state")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", tmp, str(source),
                            str(root / "tests/android/TouchDriveTest.java")], check=True)
            caps = [f"{mountain_forward_speed_limit_mps(pct) * 3.6:g}" for pct in range(0, 101, 20)]
            subprocess.run(["java", "-ea", "-cp", tmp,
                            "org.rover.tianmen.preflight.TouchDriveTest", *caps,
                            f"{REVERSE_SPEED_MPS * 3.6:g}"], check=True)
