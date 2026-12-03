import unittest
from dataclasses import replace
from math import hypot, remainder, tau
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from rover.core.driving import DriveInput
from rover.core.mountain_road import prototype_road
from rover.core.mountain_simulation import MountainSimulation
from rover.core.mountain_traffic import BayPassingPhase, MountainTrafficSimulation
from rover.desktop.mountain_cab import wheel_bounds
from rover.desktop.mountain_view import MountainWindow, _road_scene, show_two_truck_windows
from tests.qt_fixture import dispose_widget


def raise_throttle_limit(window, steps=5):
    for _ in range(steps):
        QTest.keyClick(window, Qt.Key.Key_Shift)


def start_wheel_drag(window, dx):
    center = wheel_bounds(window.width(), window.height()).center().toPoint()
    end = center + QPoint(dx, 0)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(window, end)
    return end


class _TransportWindowTest(unittest.TestCase):
    round_trip = False

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.simulation = MountainTrafficSimulation(prototype_road(), transport_demo=True, round_trip=self.round_trip)
        self.session = show_two_truck_windows(self.simulation, animate=False)
        self.a, self.b = self.session.windows
        for window in self.session.windows:
            self.addCleanup(dispose_widget, window)
        self.app.processEvents()

    def advance(self, frames=1):
        for _ in range(frames):
            self.session.advance_frame()

    def labels(self, window):
        window.resize(760, 480)
        with patch.object(window, "_text", wraps=window._text) as draw_text:
            window.grab()
        return [call.args[3] for call in draw_text.call_args_list]

    def place(self, truck_id, station, *, parking_brake=None):
        vehicle = self.simulation.vehicle(truck_id)
        point = self.simulation.road.at(station)
        x_m, y_m = point.offset_xy(vehicle.truck.lateral_m)
        downhill = (truck_id == "B") != vehicle.turned_for_return
        truck = replace(vehicle.truck, x_m=x_m, y_m=y_m, z_m=point.z_m, s_m=point.s_m,
                        heading_rad=point.heading_rad + (tau / 2 if downhill else 0))
        self.simulation._vehicles[truck_id] = replace(
            vehicle, truck=truck, parking_brake=vehicle.parking_brake if parking_brake is None else parking_brake,
        )


class TestMountainTransportView(_TransportWindowTest):
    def test_releasing_parking_brake_needs_fresh_propulsion_input(self):
        parked = self.simulation.vehicle("A").truck
        raise_throttle_limit(self.a)
        QTest.keyPress(self.a, Qt.Key.Key_W)
        self.advance(30)
        self.assertEqual(self.simulation.vehicle("A").truck, parked)
        QTest.keyClick(self.a, Qt.Key.Key_P)
        self.assertFalse(self.simulation.vehicle("A").parking_brake)
        self.advance(30)
        self.assertEqual(self.simulation.vehicle("A").truck, parked)
        QTest.keyRelease(self.a, Qt.Key.Key_W)
        QTest.keyPress(self.a, Qt.Key.Key_W)
        self.advance(45)
        QTest.keyRelease(self.a, Qt.Key.Key_W)
        self.assertGreater(self.simulation.vehicle("A").truck.s_m, parked.s_m)

    def test_parking_and_service_keys_follow_local_truck_when_observing_peer(self):
        QTest.keyClick(self.b, Qt.Key.Key_Tab)
        QTest.keyClick(self.b, Qt.Key.Key_P)
        self.assertTrue(self.simulation.vehicle("A").parking_brake)
        self.assertFalse(self.simulation.vehicle("B").parking_brake)
        QTest.keyClick(self.b, Qt.Key.Key_L)
        self.assertFalse(self.simulation.vehicle("B").cargo_serviced)
        self.assertIn("整车入站后才能装卸", self.labels(self.b))

        start, end = self.simulation.destination_zone("B")
        point = self.simulation.road.at((start + end) / 2)
        vehicle = self.simulation.vehicle("B")
        x_m, y_m = point.offset_xy(vehicle.truck.lateral_m)
        self.simulation._vehicles["B"] = replace(vehicle, truck=replace(
            vehicle.truck, x_m=x_m, y_m=y_m, z_m=point.z_m, s_m=point.s_m,
            heading_rad=point.heading_rad + tau / 2,
        ))
        QTest.keyClick(self.b, Qt.Key.Key_P)
        QTest.keyClick(self.b, Qt.Key.Key_L)
        self.assertTrue(self.simulation.vehicle("B").cargo_serviced)
        self.assertFalse(self.simulation.vehicle("A").cargo_serviced)
        self.assertIn("✓ B 山脚仓库装货", self.labels(self.a))

    def test_hud_shows_both_destinations_and_local_action_keys(self):
        labels = self.labels(self.a)
        self.assertIn("○ A 山顶工点卸货", labels)
        self.assertIn("○ B 山脚仓库装货", labels)
        self.assertEqual(labels.count("km/h"), 1)
        self.assertTrue(any("P 驻车" in label and "L 装卸" in label for label in labels))

    def test_transport_hud_preserves_bay_pass_advice_while_a_is_parked(self):
        self.assertIn("保持驻车，等 A 车让行", self.labels(self.b))
        self.simulation.passing_phase = BayPassingPhase.READY_TO_PASS
        a_labels, b_labels = self.labels(self.a), self.labels(self.b)
        self.assertIn("会车 1 · 可以通过", a_labels)
        self.assertIn("保持停稳，等 B 车通过", a_labels)
        self.assertNotIn("按 P 解除驻车", a_labels)
        self.assertIn("按 P 解除驻车后通行", b_labels)
        QTest.keyClick(self.b, Qt.Key.Key_P)
        self.assertIn("沿主路低速通过", self.labels(self.b))

    def test_partial_station_arrival_shows_footprint_gap_and_correct_next_action(self):
        for name, window, station, expected_gap in (("A", self.a, 119.7, 2.9), ("B", self.b, 12.1, 0.7)):
            with self.subTest(truck=name):
                self.place(name, station)
                QTest.keyClick(window, Qt.Key.Key_L)
                self.assertFalse(self.simulation.vehicle(name).cargo_serviced)
                labels = self.labels(window)
                self.assertTrue(any(f"整车还差 {expected_gap:.1f} m" in label for label in labels))
                self.assertIn("按 P 解除驻车", labels)
                self.assertFalse(any("等待让行" in label for label in labels))

                QTest.keyClick(window, Qt.Key.Key_P)
                labels = self.labels(window)
                self.assertIn("按 W 继续进站", labels)
                self.assertNotIn("按 P 解除驻车", labels)

    def test_hud_advances_from_park_to_service_to_first_leg_complete(self):
        self.place("A", 126, parking_brake=False)
        self.place("B", 8)
        self.assertIn("按 P 驻车", self.labels(self.a))
        QTest.keyClick(self.a, Qt.Key.Key_P)
        self.assertIn("按 L 卸货", self.labels(self.a))
        QTest.keyClick(self.a, Qt.Key.Key_L)
        labels = self.labels(self.a)
        self.assertIn("等待另一车", labels)
        self.assertIn("✓ A 山顶工点卸货", labels)
        self.assertIn("按 L 装货", self.labels(self.b))
        QTest.keyClick(self.b, Qt.Key.Key_L)
        self.assertIn("首程完成", self.labels(self.a))
        self.assertIn("✓ B 山脚仓库装货", self.labels(self.b))

    def test_station_hud_does_not_round_a_positive_deficit_to_zero(self):
        self.place("A", 122.59)
        destination = self.simulation.destination_status("A")
        self.assertFalse(destination.ready)
        self.assertGreater(destination.remaining_m, 0.0)
        self.assertLess(destination.remaining_m, 0.1)
        self.assertIn("山顶工点 · 整车还差 <0.1 m", self.labels(self.a))

    def test_station_hud_requests_braking_only_to_change_travel_direction(self):
        for heading_offset, reversing, expected in (
            (0.0, False, "按 W 继续进站"),
            (0.0, True, "按空格停稳"),
            (tau / 2, False, "按空格停稳"),
            (tau / 2, True, "按 S 继续进站"),
        ):
            with self.subTest(heading_offset=heading_offset, reversing=reversing):
                self.place("A", 119.7, parking_brake=False)
                vehicle = self.simulation.vehicle("A")
                truck = replace(vehicle.truck, speed_mps=0.4, reversing=reversing,
                                heading_rad=vehicle.truck.heading_rad + heading_offset)
                self.simulation._vehicles["A"] = replace(vehicle, truck=truck)
                self.assertIn(expected, self.labels(self.a))


class TestMountainRoundTripView(_TransportWindowTest):
    round_trip = True

    def test_wide_station_ends_have_full_width_visible_barriers(self):
        road = prototype_road(turnaround_aprons=True)
        sections, _ = _road_scene(road)
        for station in (0.0, road.length_m):
            with self.subTest(station=station):
                point = road.at(station)
                barriers = [face for s_m, faces in sections if s_m == station for face in faces if
                            all(0.5 <= z - point.z_m <= 1.0 for _, _, z in face.vertices)]
                self.assertTrue(any(
                    hypot(x - vx, y - vy) >= point.width_m - 0.3
                    for face in barriers for x, y, _ in face.vertices for vx, vy, _ in face.vertices
                ))

    def test_follow_camera_turns_with_the_truck_on_a_wide_station(self):
        simulation = MountainTrafficSimulation(prototype_road(turnaround_aprons=True),
                                               transport_demo=True, round_trip=True)
        window = MountainWindow(simulation, local_truck="A", animate=False)
        self.addCleanup(dispose_widget, window)
        vehicle = simulation.vehicle("A")
        road = simulation.road
        taper = road.at(road.apron_extension_m - road.apron_taper_m / 2)
        for truck in (vehicle.truck, replace(vehicle.truck, s_m=taper.s_m, x_m=taper.x_m, y_m=taper.y_m)):
            with self.subTest(station=truck.s_m):
                simulation._vehicles["A"] = replace(vehicle, truck=truck)
                eye_before = window._camera().eye
                crosswise = replace(truck, heading_rad=truck.heading_rad + tau / 4)
                simulation._vehicles["A"] = replace(vehicle, truck=crosswise)
                eye_after = window._camera().eye
                self.assertGreater(hypot(eye_before[0] - eye_after[0], eye_before[1] - eye_after[1]), 10.0)

    def service_both(self):
        self.simulation.passing_phase = BayPassingPhase.COMPLETE
        self.place("A", 126)
        self.place("B", 8)
        QTest.keyClick(self.a, Qt.Key.Key_L)
        QTest.keyClick(self.b, Qt.Key.Key_L)

    def test_handoff_and_turnaround_keys_preserve_parking_until_both_are_ready(self):
        self.service_both()
        self.assertIn("按 H 交给 C", self.labels(self.a))
        self.assertIn("按 T 辅助掉头", self.labels(self.b))

        before = self.b._camera().forward
        QTest.keyClick(self.b, Qt.Key.Key_T)
        self.assertIn("保持驻车，等待 A 车", self.labels(self.b))
        self.assertLess(sum(a * b for a, b in zip(before, self.b._camera().forward)), 0.0)
        QTest.keyClick(self.b, Qt.Key.Key_P)
        self.assertTrue(self.simulation.vehicle("B").parking_brake)

        raise_throttle_limit(self.a)
        QTest.keyPress(self.a, Qt.Key.Key_W)
        QTest.keyClick(self.a, Qt.Key.Key_H)
        self.assertIn("C 接班", self.a.windowTitle())
        self.assertIn("油门上限 0%", self.a._pedal_hint())
        self.assertIn("按 T 辅助掉头", self.labels(self.a))
        QTest.keyClick(self.a, Qt.Key.Key_T)
        QTest.keyRelease(self.a, Qt.Key.Key_W)
        labels = self.labels(self.a)
        self.assertIn("会车 2 · 等待让行", labels)
        self.assertFalse(any("L 装卸" in label for label in labels))
        self.assertTrue(self.simulation.vehicle("A").parking_brake)

        before = self.simulation.vehicle("B").truck
        raise_throttle_limit(self.b)
        QTest.keyPress(self.b, Qt.Key.Key_W)
        QTest.keyClick(self.b, Qt.Key.Key_P)
        self.advance(20)
        self.assertFalse(self.simulation.vehicle("B").parking_brake)
        self.assertEqual(self.simulation.vehicle("B").truck, before)
        QTest.keyRelease(self.b, Qt.Key.Key_W)

        QTest.keyClick(self.b, Qt.Key.Key_R)
        self.assertNotIn("C 接班", self.a.windowTitle())
        self.assertIn("首程进度", self.labels(self.a))

    def test_return_guidance_switches_bay_roles_and_displays_independent_arrivals(self):
        self.service_both()
        QTest.keyClick(self.a, Qt.Key.Key_H)
        QTest.keyClick(self.a, Qt.Key.Key_T)
        QTest.keyClick(self.b, Qt.Key.Key_T)
        self.simulation.passing_phase = BayPassingPhase.READY_TO_PASS
        self.assertIn("保持停稳，等 C 车通过", self.labels(self.b))
        self.assertIn("按 P 解除驻车后通行", self.labels(self.a))

        self.simulation.passing_phase = BayPassingPhase.COMPLETE
        self.place("A", 8, parking_brake=False)
        self.place("B", 110, parking_brake=False)
        self.assertIn("山脚仓库 · 整车已入站", self.labels(self.a))
        self.assertIn("按 P 驻车", self.labels(self.a))
        QTest.keyClick(self.a, Qt.Key.Key_P)
        self.assertIn("整轮完成", self.labels(self.a))
        b_labels = self.labels(self.b)
        self.assertIn("✓ C 已回场", b_labels)
        self.assertIn("○ B 载货上山", b_labels)
        self.assertIn("按 W 继续进站", b_labels)

        self.place("B", 126, parking_brake=False)
        QTest.keyClick(self.b, Qt.Key.Key_P)
        self.assertIn("✓ B 到站待卸", self.labels(self.a))
        self.assertIn("整轮完成", self.labels(self.b))

        QTest.keyClick(self.a, Qt.Key.Key_P)
        self.assertFalse(self.simulation.vehicle("A").parking_brake)
        self.assertIn("C 已完成山脚回场", self.labels(self.a))

    def test_c_return_reports_a_b_collision_that_prevents_completion(self):
        self.service_both()
        QTest.keyClick(self.a, Qt.Key.Key_H)
        QTest.keyClick(self.a, Qt.Key.Key_T)
        QTest.keyClick(self.b, Qt.Key.Key_T)
        self.simulation.passing_phase = BayPassingPhase.COMPLETE
        self.place("A", 8, parking_brake=False)
        self.simulation._vehicles["B"] = replace(self.simulation.vehicle("B"), collision="guardrail")

        QTest.keyClick(self.a, Qt.Key.Key_P)
        labels = self.labels(self.a)
        self.assertIn("C 已回场", labels)
        self.assertIn("B 车发生碰撞，按 R 重开", labels)
        self.assertNotIn("整轮完成", labels)


class TestTwinMountainWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.simulation = MountainTrafficSimulation(bay_practice=True)
        self.session = show_two_truck_windows(self.simulation, animate=False)
        self.a, self.b = self.session.windows
        for window in self.session.windows:
            self.addCleanup(dispose_widget, window)
        self.app.processEvents()

    def advance(self, frames=1):
        for _ in range(frames):
            self.session.advance_frame()

    def test_shared_clock_catches_up_in_fixed_steps_after_a_delayed_paint(self):
        with patch("rover.desktop.mountain_view.monotonic_ns",
                   side_effect=(0, 41_000_000, 48_000_000, 1_048_000_000)):
            self.session._timer.reset_clock()
            self.session._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.032)
            self.session._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.048)
            self.session._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.128)

    def test_shared_clock_keeps_fractional_milliseconds_and_clears_them_on_restart(self):
        samples = [i * 16_800_000 for i in range(22)]
        samples.extend((5_000_000_000, 5_015_999_999, 5_016_000_000))
        with patch("rover.desktop.mountain_view.monotonic_ns", side_effect=samples):
            self.session._timer.reset_clock()
            for _ in range(21):
                self.session._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.352)
            QTest.keyClick(self.b, Qt.Key.Key_R)
            self.session._timer.timeout.emit()
            self.assertEqual(self.simulation.elapsed_s, 0.0)
            self.session._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.016)

    def test_shared_clock_catches_up_after_a_slow_frame_without_jumping(self):
        with patch("rover.desktop.mountain_view.monotonic_ns",
                   side_effect=(0, 180_000_000, 196_000_000, 212_000_000)):
            self.session._timer.reset_clock()
            for elapsed_s in (0.080, 0.160, 0.208):
                self.session._timer.timeout.emit()
                self.assertAlmostEqual(self.simulation.elapsed_s, elapsed_s)

    def test_both_windows_use_the_same_clock_and_independent_keys(self):
        self.assertTrue(self.a.isVisible() and self.b.isVisible())
        self.assertIs(self.a.simulation, self.b.simulation)
        self.assertIn("A 车", self.a.windowTitle())
        self.assertIn("B 车", self.b.windowTitle())
        first_a, first_b = (self.simulation.vehicle(name).truck for name in ("A", "B"))
        raise_throttle_limit(self.a)
        QTest.keyPress(self.a, Qt.Key.Key_W)
        with patch.object(self.simulation, "step", wraps=self.simulation.step) as step:
            self.advance(40)
            self.a.advance_frame()
            self.b.advance_frame()
            self.assertEqual(step.call_count, 40)
        QTest.keyRelease(self.a, Qt.Key.Key_W)
        self.assertGreater(self.simulation.vehicle("A").truck.s_m, first_a.s_m)
        self.assertEqual(self.simulation.vehicle("B").truck, first_b)

        raise_throttle_limit(self.b)
        QTest.keyPress(self.b, Qt.Key.Key_W)
        self.advance(40)
        QTest.keyRelease(self.b, Qt.Key.Key_W)
        self.assertLess(self.simulation.vehicle("B").truck.s_m, first_b.s_m)

    def test_reset_in_either_window_clears_both_controls(self):
        initial = tuple(self.simulation.vehicle(name) for name in ("A", "B"))
        for window in self.session.windows:
            raise_throttle_limit(window)
            QTest.keyPress(window, Qt.Key.Key_W)
        self.advance(40)
        for name, parked in zip(("A", "B"), initial):
            self.assertNotEqual(self.simulation.vehicle(name), parked)

        QTest.keyClick(self.b, Qt.Key.Key_R)
        self.assertEqual(self.simulation.elapsed_s, 0.0)
        for window in self.session.windows:
            self.assertIn("油门上限 0%", window._pedal_hint())
            raise_throttle_limit(window)
        self.advance(40)
        for window in self.session.windows:
            QTest.keyRelease(window, Qt.Key.Key_W)
        self.assertEqual(tuple(self.simulation.vehicle(name) for name in ("A", "B")), initial)

    def test_focus_loss_clears_only_that_windows_driving_input(self):
        for window in self.session.windows:
            raise_throttle_limit(window)
            QTest.keyPress(window, Qt.Key.Key_W)
        self.advance(10)
        self.app.sendEvent(self.a, QFocusEvent(QEvent.Type.FocusOut))
        with patch.object(self.simulation, "step", wraps=self.simulation.step) as step:
            self.advance()
        a, b, _ = step.call_args.args
        self.assertEqual(a.throttle, 0.0)
        self.assertGreater(b.throttle, 0.0)
        for window in self.session.windows:
            QTest.keyRelease(window, Qt.Key.Key_W)

    def test_window_deactivation_clears_input_even_without_a_focus_event(self):
        raise_throttle_limit(self.a)
        QTest.keyPress(self.a, Qt.Key.Key_W)
        self.advance(10)
        self.app.sendEvent(self.a, QEvent(QEvent.Type.WindowDeactivate))
        with patch.object(self.simulation, "step", wraps=self.simulation.step) as step:
            self.advance()
        QTest.keyRelease(self.a, Qt.Key.Key_W)
        self.assertEqual(step.call_args.args[0].throttle, 0.0)

    def test_closing_one_window_stops_its_truck_and_keeps_peer_drivable(self):
        for window in self.session.windows:
            raise_throttle_limit(window)
            QTest.keyPress(window, Qt.Key.Key_W)
        self.advance(40)
        self.assertGreater(self.simulation.vehicle("A").truck.speed_mps, 0.0)
        self.a.close()
        self.app.processEvents()
        QTest.keyRelease(self.b, Qt.Key.Key_W)
        QTest.keyPress(self.b, Qt.Key.Key_W)
        b_before = self.simulation.vehicle("B").truck.s_m
        self.advance(40)
        QTest.keyRelease(self.b, Qt.Key.Key_W)
        self.assertEqual(self.simulation.vehicle("A").truck.speed_mps, 0.0)
        self.assertLess(self.simulation.vehicle("B").truck.s_m, b_before)

    def test_bay_hud_shows_encounter_and_own_role_at_minimum_size(self):
        for window, instruction in ((self.a, "减速驶入会车湾"), (self.b, "停车等 A 车让行")):
            window.resize(760, 480)
            with patch.object(window, "_text", wraps=window._text) as draw_text:
                window.grab()
            labels = [call.args[3] for call in draw_text.call_args_list]
            self.assertIn("会车 1 · 等待让行", labels)
            self.assertIn(instruction, labels)
            self.assertTrue(any(label.startswith("沿路相距") for label in labels))


class TestMountainView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.simulation = MountainSimulation(loaded=True, small_truck=True)
        self.window = MountainWindow(self.simulation, animate=False)
        self.window.resize(960, 600)
        self.window.show()
        self.addCleanup(dispose_widget, self.window)

    def test_single_clock_catches_up_and_retains_remainder_within_catchup_limit(self):
        with patch("rover.desktop.mountain_view.monotonic_ns",
                   side_effect=(0, 8_000_000, 88_000_000, 96_000_000)):
            self.window._timer.reset_clock()
            self.window._timer.timeout.emit()
            self.assertEqual(self.simulation.elapsed_s, 0.0)
            self.window._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.08)
            self.window._timer.timeout.emit()
            self.assertAlmostEqual(self.simulation.elapsed_s, 0.096)

    def test_startup_throttle_limit_requires_a_shift_tap_before_driving(self):
        start = self.simulation.truck
        for key in (Qt.Key.Key_W, Qt.Key.Key_S):
            with self.subTest(key=key):
                QTest.keyPress(self.window, key)
                for _ in range(60):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, key)
                self.assertEqual(self.simulation.truck.s_m, start.s_m)
                self.assertEqual(self.simulation.truck.speed_mps, 0.0)

        raise_throttle_limit(self.window, steps=1)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(60):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertGreater(self.simulation.truck.s_m, start.s_m)

    def test_pedal_keys_drive_and_brake_the_simulation(self):
        raise_throttle_limit(self.window)
        start = self.simulation.truck.s_m
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(60):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertGreater(self.simulation.truck.s_m, start)
        self.assertGreater(self.simulation.truck.speed_mps, 0.0)

        QTest.keyPress(self.window, Qt.Key.Key_Space)
        for _ in range(60):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Space)
        self.assertEqual(self.simulation.truck.speed_mps, 0.0)

    def test_stopped_truck_reverses_with_s(self):
        raise_throttle_limit(self.window)
        start = self.simulation.truck.s_m
        QTest.keyPress(self.window, Qt.Key.Key_S)
        for _ in range(40):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_S)
        self.assertLess(self.simulation.truck.s_m, start)
        self.assertTrue(self.simulation.truck.reversing)
        self.assertGreater(self.simulation.truck.speed_mps, 0)

    def test_direction_change_waits_for_the_truck_to_stop(self):
        raise_throttle_limit(self.window)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(40):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        forward = self.simulation.truck
        self.assertGreater(forward.speed_mps, 0)

        QTest.keyPress(self.window, Qt.Key.Key_S)
        for _ in range(10):
            self.window.advance_frame()
        self.assertGreater(self.simulation.truck.s_m, forward.s_m)
        self.assertGreater(self.simulation.truck.speed_mps, 0)
        self.assertFalse(self.simulation.truck.reversing)

        for _ in range(70):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_S)
        self.assertLess(self.simulation.truck.s_m, forward.s_m)
        self.assertGreater(self.simulation.truck.speed_mps, 0.0)
        self.assertTrue(self.simulation.truck.reversing)

    def test_both_pedal_keys_brake_and_hold_until_one_is_released(self):
        raise_throttle_limit(self.window)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(40):
            self.window.advance_frame()
        self.assertGreater(self.simulation.truck.speed_mps, 0)
        QTest.keyPress(self.window, Qt.Key.Key_S)
        for _ in range(70):
            self.window.advance_frame()
        stopped = self.simulation.truck
        self.assertEqual(stopped.speed_mps, 0)
        self.window.advance_frame()
        self.assertEqual(self.simulation.truck, stopped)
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.window.advance_frame()
        self.assertTrue(self.simulation.truck.reversing)
        QTest.keyRelease(self.window, Qt.Key.Key_S)

    def test_single_parking_key_clears_held_pedal_and_updates_hud(self):
        raise_throttle_limit(self.window)
        QTest.keyClick(self.window, Qt.Key.Key_P)
        self.assertTrue(self.simulation.parking_brake)
        with patch.object(self.window, "_text", wraps=self.window._text) as draw_text:
            self.window.grab()
        self.assertIn("驻车制动", [call.args[3] for call in draw_text.call_args_list])
        QTest.keyPress(self.window, Qt.Key.Key_W)
        self.window.advance_frame()
        QTest.keyClick(self.window, Qt.Key.Key_P)
        self.assertFalse(self.simulation.parking_brake)
        parked = self.simulation.truck
        self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertEqual(self.simulation.truck, parked)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(40):
            self.window.advance_frame()
        self.assertGreater(self.simulation.truck.s_m, parked.s_m)
        QTest.keyRelease(self.window, Qt.Key.Key_W)

    def test_up_with_left_and_right_turn_in_opposite_directions(self):
        before = self.simulation.truck.heading_rad
        for key, direction in ((Qt.Key.Key_Left, 1), (Qt.Key.Key_Right, -1)):
            with self.subTest(key=key):
                raise_throttle_limit(self.window)
                QTest.keyPress(self.window, Qt.Key.Key_W)
                QTest.keyPress(self.window, Qt.Key.Key_Up)
                QTest.keyPress(self.window, key)
                for _ in range(20):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, key)
                QTest.keyRelease(self.window, Qt.Key.Key_Up)
                QTest.keyRelease(self.window, Qt.Key.Key_W)
                self.assertGreater(direction * (self.simulation.truck.heading_rad - before), 0)
                QTest.keyClick(self.window, Qt.Key.Key_R)

    def test_fast_steering_tap_keeps_the_heading_change_small(self):
        truck = self.simulation.truck
        x, y = self.simulation.road.at(truck.s_m).offset_xy(-0.35)
        self.simulation.truck = replace(truck, x_m=x, y_m=y, lateral_m=-0.35, speed_mps=5.0)
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        QTest.keyPress(self.window, Qt.Key.Key_Left)
        for _ in range(10):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Left)
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
        self.assertIsNone(self.simulation.collision)
        turn = self.simulation.truck.heading_rad - truck.heading_rad
        self.assertGreater(turn, 0.0)
        self.assertLess(turn, 0.04)

    def test_reset_restores_start_and_clears_held_input(self):
        raise_throttle_limit(self.window)
        start = self.simulation.truck
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(30):
            self.window.advance_frame()
        self.assertNotEqual(self.simulation.truck, start)
        QTest.keyClick(self.window, Qt.Key.Key_R)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier, "", True)
        self.app.sendEvent(self.window, repeat)
        for _ in range(30):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertEqual(self.simulation.truck, start)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        for _ in range(30):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertEqual(self.simulation.truck, start)
        self.assertTrue(self.simulation.loaded)
        self.assertIsNotNone(self.simulation.oncoming)

    def test_view_key_switches_the_3d_scene(self):
        chase = self._scene()
        QTest.keyClick(self.window, Qt.Key.Key_V)
        overview = self._scene()
        for image in (chase, overview):
            sample_colors = {
                image.pixel(x, y)
                for y in range(0, image.height(), 8)
                for x in range(0, image.width(), 8)
            }
            self.assertGreater(len(sample_colors), 12)
        self.assertNotEqual(chase, overview)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self._scene(), chase)

    def _orbit(self, dx, dy):
        start = QPoint(480, 270)
        end = start + QPoint(dx, dy)
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(self.window, end)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)

    def _scene(self):
        return self.window.grab().toImage().copy(200, 160, 560, 320)

    def test_mouse_drag_orbits_without_changing_vehicle_or_throttle(self):
        raise_throttle_limit(self.window)
        before = self._scene()
        truck = self.simulation.truck
        QTest.keyPress(self.window, Qt.Key.Key_W)
        self._orbit(-180, 0)
        turned = self._scene()
        self.assertNotEqual(turned, before)
        self._orbit(0, -100)
        self.assertNotEqual(self._scene(), turned)
        self.assertEqual(self.simulation.truck, truck)
        for _ in range(12):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertGreater(self.simulation.truck.s_m, truck.s_m)

    def test_view_can_orbit_and_recenter_after_collision(self):
        self.simulation.collision = "guardrail"
        truck = self.simulation.truck
        before = self._scene()
        self._orbit(-240, -100)
        self.assertNotEqual(self._scene(), before)
        QTest.keyClick(self.window, Qt.Key.Key_C)
        self.assertEqual(self._scene(), before)
        self.assertEqual(self.simulation.truck, truck)
        self.assertEqual(self.simulation.collision, "guardrail")

    def test_overview_toggle_preserves_the_orbit_angle(self):
        self._orbit(-230, -60)
        orbit = self._scene()
        QTest.keyClick(self.window, Qt.Key.Key_V)
        overview = self._scene()
        self.assertNotEqual(orbit, overview)
        self._orbit(-180, -100)
        self.assertEqual(self._scene(), overview)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self._scene(), orbit)

    def test_repeated_upward_drag_stops_at_safe_pitch_limit(self):
        before = self._scene()
        for _ in range(5):
            self._orbit(0, -160)
        high = self._scene()
        self.assertNotEqual(high, before)
        self._orbit(0, -160)
        self.assertEqual(self._scene(), high)

    def test_uphill_orbit_keeps_truck_visible_above_rock_wall(self):
        point = self.simulation.road.at(54.0)
        x, y = point.offset_xy(-0.95)
        self.simulation.truck = replace(self.simulation.truck, s_m=point.s_m, x_m=x, y_m=y, z_m=point.z_m,
                                        heading_rad=point.heading_rad, lateral_m=-0.95)
        self._orbit(262, 0)
        loaded = self._scene()
        self.simulation.loaded = False
        self.assertNotEqual(loaded, self._scene(), "cargo must be visible from uphill")

    def test_up_arrow_holds_chord_angle_then_springs_back_on_release(self):
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_Left)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)
            QTest.keyPress(self.window, Qt.Key.Key_Up)
            for _ in range(50):
                self.window.advance_frame()
            angle = step.call_args.args[0].steering
            QTest.keyRelease(self.window, Qt.Key.Key_Left)
            for _ in range(25):
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].steering, angle)
            QTest.keyPress(self.window, Qt.Key.Key_Left)
            QTest.keyRelease(self.window, Qt.Key.Key_Up)
            angles = [angle]
            for _ in range(110):
                self.window.advance_frame()
                angles.append(step.call_args.args[0].steering)
            QTest.keyRelease(self.window, Qt.Key.Key_Left)
            self.assertGreater(angles[0], 0.5)
            self.assertGreater(angles[1], 0)
            self.assertGreater(angles[0] - angles[1], angles[16] - angles[17])
            self.assertEqual(angles[-1], 0)
            self.assertEqual(angles, sorted(angles, reverse=True))

    def test_large_angle_recenters_with_a_speed_limit(self):
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_Up)
            QTest.keyPress(self.window, Qt.Key.Key_Right)
            for _ in range(80):
                self.window.advance_frame()
            QTest.keyRelease(self.window, Qt.Key.Key_Right)
            QTest.keyRelease(self.window, Qt.Key.Key_Up)
            self.assertEqual(step.call_args.args[0].steering, -1)
            self.window.advance_frame()
            # The first 16 ms should unwind at most 2% of a half-range.
            self.assertGreaterEqual(abs(step.call_args.args[0].steering), 0.98)
            for _ in range(30):
                self.window.advance_frame()
            self.assertGreater(abs(step.call_args.args[0].steering), 0.35)
            # A full turn should settle within 82 simulation frames (1.312 s).
            for _ in range(51):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)

    def test_chase_hud_shows_throttle_and_speed_limits_after_shift_tap(self):
        with patch.object(self.window, "_text", wraps=self.window._text) as draw:
            for percent, speed in ((0, 0), (20, 6), (40, 14), (60, 24), (80, 36), (100, 48)):
                with self.subTest(percent=percent):
                    if percent:
                        raise_throttle_limit(self.window, steps=1)
                    self.window.grab()
                    labels = [call.args[3] for call in draw.call_args_list]
                    self.assertTrue(any(f"油门上限 {percent}%" in label for label in labels), labels)
                    self.assertTrue(any(f"限速 {speed} km/h" in label for label in labels), labels)
                    draw.reset_mock()

    def test_selected_speed_limit_reaches_the_simulation(self):
        with patch.object(self.simulation, "step") as step:
            for speed in (6, 14, 24, 36, 48):
                raise_throttle_limit(self.window, steps=1)
                self.window.advance_frame()
                self.assertAlmostEqual(step.call_args.args[0].forward_speed_limit_mps, speed / 3.6)

            for key, cap in ((Qt.Key.Key_1, 2.0), (Qt.Key.Key_2, 3.4), (Qt.Key.Key_N, None)):
                QTest.keyClick(self.window, key)
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].forward_speed_limit_mps, cap)

    def test_cab_displays_the_speed_limit_for_the_active_drive_mode(self):
        raise_throttle_limit(self.window, steps=4)
        QTest.keyClick(self.window, Qt.Key.Key_F)
        with patch("rover.desktop.mountain_view.draw_cab") as draw:
            self.window.grab()
            self.assertEqual(draw.call_args.kwargs["speed_limit_label"], "限速 36 km/h")
            self.assertNotIn("限速", self.window._pedal_hint())

            QTest.keyClick(self.window, Qt.Key.Key_N)
            self.window.grab()
            self.assertEqual(draw.call_args.kwargs["speed_limit_label"], "空挡滑行")

            self.simulation.truck = replace(self.simulation.truck, reversing=True)
            self.window.grab()
            self.assertEqual(draw.call_args.kwargs["speed_limit_label"], "限速 4.5 km/h")

    def test_high_speed_steering_keeps_enough_range_to_follow_the_bend(self):
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        self.window._controls.steering = 1.0
        truck = self.simulation.truck
        normal = self.window._driver_input("A", replace(truck, speed_mps=5.0)).steering
        fast = self.window._driver_input("A", replace(truck, speed_mps=48 / 3.6)).steering
        self.assertAlmostEqual(normal, 2.2 / 5.0)
        self.assertGreaterEqual(fast, 12 / 42)
        self.assertLess(fast, normal)

    def test_unused_arrow_chords_do_not_drive_or_turn(self):
        left, right, up, down = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)
        with patch.object(self.simulation, "step") as step:
            for chord in ((up,), (down,), (left, right), (left, right, up), (left, right, down),
                          (left, down), (right, down)):
                with self.subTest(chord=chord):
                    for key in chord:
                        QTest.keyPress(self.window, key)
                    self.window.advance_frame()
                    intent = step.call_args.args[0]
                    self.assertEqual((intent.throttle, intent.brake, intent.steering), (0, 0, 0))
                    self.assertFalse(intent.reverse)
                    for key in reversed(chord):
                        QTest.keyRelease(self.window, key)

    def test_control_shortcut_does_not_press_the_pedal(self):
        raise_throttle_limit(self.window)
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0)
            QTest.keyRelease(self.window, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)

    def test_shift_taps_raise_five_powered_levels_and_one_hold_lowers_to_zero(self):
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for target in (0.2, 0.4, 0.6, 0.8, 1.0, 1.0):
                raise_throttle_limit(self.window, steps=1)
                for _ in range(15):
                    self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].throttle, target)

            repeat_timeouts = QSignalSpy(self.window._shift_timer.timeout)
            QTest.keyPress(self.window, Qt.Key.Key_Shift)
            for target in (0.8, 0.6, 0.4, 0.2, 0.0):
                self.assertTrue(repeat_timeouts.wait(1500), f"No Shift timeout for throttle {target}")
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].throttle, target)
            QTest.qWait(350)
            self.assertEqual(repeat_timeouts.count(), 5)
            QTest.keyRelease(self.window, Qt.Key.Key_Shift)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.0)

            QTest.keyClick(self.window, Qt.Key.Key_Shift)
            for _ in range(15):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.2)
            QTest.keyPress(self.window, Qt.Key.Key_Space)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0)
            self.assertEqual(step.call_args.args[0].brake, 1)
            QTest.keyRelease(self.window, Qt.Key.Key_Space)
            self.window.advance_frame()
            self.assertGreater(step.call_args.args[0].throttle, 0)
            QTest.keyRelease(self.window, Qt.Key.Key_W)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0)

    def test_releasing_shift_mid_hold_stops_repeating_without_raising_limit(self):
        raise_throttle_limit(self.window)
        QTest.keyPress(self.window, Qt.Key.Key_Shift)
        QTest.qWait(550)
        QTest.keyRelease(self.window, Qt.Key.Key_Shift)
        QTest.qWait(350)
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.8)
            QTest.keyRelease(self.window, Qt.Key.Key_W)

    def test_d_is_default_and_experimental_gears_remain_available(self):
        with patch.object(self.simulation, "step") as step:
            for key, gear in ((None, "D"), (Qt.Key.Key_1, "1"), (Qt.Key.Key_N, "N"), (Qt.Key.Key_G, "D")):
                if key is not None:
                    QTest.keyClick(self.window, key)
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].gear, gear)

    def test_shift_repeat_and_focus_loss_do_not_make_extra_changes(self):
        raise_throttle_limit(self.window)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier, "", True)
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_Shift)
            self.app.sendEvent(self.window, repeat)
            QTest.qWait(550)
            self.app.sendEvent(self.window, repeat)
            self.app.sendEvent(self.window, QFocusEvent(QEvent.Type.FocusOut))
            QTest.qWait(350)
            QTest.keyRelease(self.window, Qt.Key.Key_Shift)
            self.app.sendEvent(self.window, repeat)
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.8)

            QTest.keyPress(self.window, Qt.Key.Key_Shift)
            self.app.sendEvent(self.window, QFocusEvent(QEvent.Type.FocusOut))
            QTest.qWait(550)
            QTest.keyRelease(self.window, Qt.Key.Key_Shift)
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.8)

            QTest.keyPress(self.window, Qt.Key.Key_Shift)
            QTest.keyClick(self.window, Qt.Key.Key_R)
            QTest.qWait(550)
            QTest.keyRelease(self.window, Qt.Key.Key_Shift)
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 0.0)
        QTest.keyRelease(self.window, Qt.Key.Key_W)

    def test_cab_uses_truck_heading_and_hides_own_exterior(self):
        chase = self._scene()
        state = self.simulation.truck
        QTest.keyClick(self.window, Qt.Key.Key_F)
        cab = self._scene()
        self.assertNotEqual(cab, chase)
        self.assertEqual(self.simulation.truck, state)
        self.simulation.loaded = False
        self.assertEqual(self._scene(), cab)
        _, before_y, before_z = self.window._camera().eye
        self.simulation.truck = replace(state, heading_rad=state.heading_rad + 0.3, pitch_rad=0.12)
        self.assertGreater(self.window._camera().eye[1], before_y)
        self.assertGreater(self.window._camera().eye[2], before_z)
        self.assertNotEqual(self._scene(), cab)

    def test_cab_view_and_wheel_share_the_left_seat_sight_line(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        for width, height in ((760, 480), (1280, 860)):
            with self.subTest(width=width, height=height):
                self.window.resize(width, height)
                camera = self.window._camera()
                wheel_x = wheel_bounds(width, height).center().x()
                self.assertAlmostEqual(camera.center_x, wheel_x)
                self.assertLess(camera.center_x, width * 0.5)
                for heading, pitch in ((0.0, 0.0), (1.0, -0.16), (2.0, 0.18)):
                    self.simulation.truck = replace(self.simulation.truck, heading_rad=heading, pitch_rad=pitch)
                    with patch("rover.desktop.mountain_view.draw_cab") as draw:
                        self.window.grab()
                    centerline_x = draw.call_args.kwargs["centerline_x"]
                    self.assertGreater(centerline_x, wheel_x + width * 0.12)
                    self.assertLess(centerline_x, width - 25)

    def test_cab_returns_from_overview_and_c_recenters_outside(self):
        outside = self._scene()
        QTest.keyClick(self.window, Qt.Key.Key_F)
        inside = self._scene()
        self.assertNotEqual(inside, outside)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertNotEqual(self._scene(), inside)
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self._scene(), inside)
        QTest.keyClick(self.window, Qt.Key.Key_C)
        self.assertEqual(self._scene(), outside)

    def test_heading_responds_continuously_to_cab_wheel_drag(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        turns = []
        for dx in (-20, -52, 52):
            QTest.keyClick(self.window, Qt.Key.Key_R)
            raise_throttle_limit(self.window)
            before = self.simulation.truck.heading_rad
            end = start_wheel_drag(self.window, dx)
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(26):
                self.window.advance_frame()
            QTest.keyRelease(self.window, Qt.Key.Key_W)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)
            turns.append(self.simulation.truck.heading_rad - before)
        slight_left, stronger_left, right = turns
        self.assertGreater(slight_left, 0)
        self.assertGreater(stronger_left, slight_left)
        self.assertLess(right, 0)

    def test_mouse_steering_holds_while_dragging_then_springs_back(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        end = start_wheel_drag(self.window, -50)
        with patch.object(self.simulation, "step") as step:
            self.window.advance_frame()
            angle = step.call_args.args[0].steering
            self.assertGreater(angle, 0.1)
            for _ in range(10):
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].steering, angle)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)
            self.window.advance_frame()
            self.assertGreater(step.call_args.args[0].steering, 0)
            self.assertLess(step.call_args.args[0].steering, angle)
            for _ in range(70):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)

    def test_lost_mouse_capture_ends_drag_and_starts_recentering(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        end = start_wheel_drag(self.window, -42)
        with patch.object(self.simulation, "step") as step:
            self.window.advance_frame()
            angle = step.call_args.args[0].steering
            self.assertGreater(angle, 0)
            self.app.sendEvent(self.window, QEvent(QEvent.Type.UngrabMouse))
            QTest.mouseMove(self.window, end + QPoint(170, 0))
            self.window.advance_frame()
            self.assertGreater(step.call_args.args[0].steering, 0)
            self.assertLess(step.call_args.args[0].steering, angle)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)

    def test_focus_loss_reset_and_center_clear_steering_during_drag(self):
        for action in ("focus", "reset", "center"):
            with self.subTest(action=action):
                QTest.keyClick(self.window, Qt.Key.Key_C)
                QTest.keyClick(self.window, Qt.Key.Key_F)
                QTest.keyClick(self.window, Qt.Key.Key_R)
                end = start_wheel_drag(self.window, -60)
                if action == "focus":
                    self.app.sendEvent(self.window, QFocusEvent(QEvent.Type.FocusOut))
                elif action == "center":
                    QTest.keyClick(self.window, Qt.Key.Key_X)
                    QTest.mouseMove(self.window, end - QPoint(20, 0))
                else:
                    QTest.keyClick(self.window, Qt.Key.Key_R)
                before = self.simulation.truck
                raise_throttle_limit(self.window)
                QTest.keyPress(self.window, Qt.Key.Key_W)
                for _ in range(26):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, Qt.Key.Key_W)
                QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)
                self.assertGreater(self.simulation.truck.s_m, before.s_m)
                self.assertEqual(self.simulation.truck.heading_rad, before.heading_rad)


class TestMountainTrafficView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.simulation = MountainTrafficSimulation()
        self.window = MountainWindow(self.simulation, animate=False)
        self.window.resize(960, 600)
        self.addCleanup(dispose_widget, self.window)

    def _drive(self, window, key):
        QTest.keyPress(window, key)
        for _ in range(40):
            window.advance_frame()
        QTest.keyRelease(window, key)

    def test_keyboard_drives_only_local_truck_while_viewing_b(self):
        a = self.simulation.vehicle("A").truck
        b = self.simulation.vehicle("B").truck
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        raise_throttle_limit(self.window)
        self._drive(self.window, Qt.Key.Key_W)
        a_after = self.simulation.vehicle("A").truck
        self.assertGreater(a_after.s_m, a.s_m)
        self.assertEqual(self.simulation.vehicle("B").truck, b)

    def test_solo_player_drives_either_truck_without_controlling_the_ai(self):
        for ai_truck, player in (("A", "B"), ("B", "A")):
            with self.subTest(ai_truck=ai_truck):
                sim = MountainTrafficSimulation(ai_truck=ai_truck)
                window = MountainWindow(sim, animate=False)
                self.addCleanup(dispose_widget, window)
                start = sim.vehicle(player).truck
                raise_throttle_limit(window)
                self._drive(window, Qt.Key.Key_W)
                self.assertGreater(sim.vehicle(player).truck.speed_mps, 0)
                self.assertNotEqual(sim.vehicle(player).truck.s_m, start.s_m)

                baseline = MountainTrafficSimulation(ai_truck=ai_truck)
                idle = DriveInput(0, 0, 0)
                for _ in range(40):
                    baseline.step(idle, idle, 0.016)
                self.assertEqual(sim.vehicle(ai_truck), baseline.vehicle(ai_truck))

    def test_ai_a_leaves_b_arrow_steering_and_braking_available(self):
        sim = MountainTrafficSimulation(ai_truck="A")
        window = MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)
        parked = sim.vehicle("B").truck
        self._drive(window, Qt.Key.Key_Left)
        self.assertEqual(sim.vehicle("B").truck, parked)

        QTest.keyPress(window, Qt.Key.Key_Left)
        QTest.keyPress(window, Qt.Key.Key_Up)
        raise_throttle_limit(window)
        self._drive(window, Qt.Key.Key_W)
        QTest.keyRelease(window, Qt.Key.Key_Up)
        QTest.keyRelease(window, Qt.Key.Key_Left)
        driving = sim.vehicle("B").truck
        self.assertLess(driving.s_m, parked.s_m)
        self.assertGreater(remainder(driving.heading_rad - parked.heading_rad, tau), 0)
        self._drive(window, Qt.Key.Key_Space)
        self.assertEqual(sim.vehicle("B").truck.speed_mps, 0)

    def test_throttle_center_and_gear_use_same_local_truck_across_views(self):
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        QTest.keyClick(self.window, Qt.Key.Key_2)
        raise_throttle_limit(self.window, steps=4)
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        QTest.keyPress(self.window, Qt.Key.Key_Right)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        with patch.object(self.simulation, "step") as step:
            for _ in range(60):
                self.window.advance_frame()
            local, other, _ = step.call_args.args
            self.assertEqual((local.gear, other.gear), ("2", "D"))
            self.assertEqual((local.throttle, other.throttle), (0.8, 0))
            self.assertLess(local.steering, 0)
            self.assertEqual(other.steering, 0)
            QTest.keyClick(self.window, Qt.Key.Key_X)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)
        QTest.keyRelease(self.window, Qt.Key.Key_Right)
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
        QTest.keyRelease(self.window, Qt.Key.Key_W)

    def test_tab_enters_chase_and_switches_the_followed_truck(self):
        self.window.show()
        overview = self.window.grab().toImage()
        distances = []
        for _ in range(2):
            QTest.keyClick(self.window, Qt.Key.Key_Tab)
            eye_x, eye_y, _ = self.window._camera().eye
            distances.append(tuple(hypot(eye_x - truck.x_m, eye_y - truck.y_m) for truck in (
                self.simulation.vehicle("A").truck, self.simulation.vehicle("B").truck,
            )))
            self.assertNotEqual(self.window.grab().toImage(), overview)
        b_camera, a_camera = distances
        self.assertLess(b_camera[1], b_camera[0])
        self.assertLess(a_camera[0], a_camera[1])
        QTest.keyClick(self.window, Qt.Key.Key_V)
        self.assertEqual(self.window.grab().toImage(), overview)

    def test_leaving_overview_follows_local_player_when_a_is_ai(self):
        sim = MountainTrafficSimulation(ai_truck="A")
        window = MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)
        QTest.keyClick(window, Qt.Key.Key_V)
        eye_x, eye_y, _ = window._camera().eye
        a, b = sim.vehicle("A").truck, sim.vehicle("B").truck
        self.assertLess(hypot(eye_x - b.x_m, eye_y - b.y_m), hypot(eye_x - a.x_m, eye_y - a.y_m))

    def test_dragging_wheel_while_viewing_ai_does_not_steer_player(self):
        sim = MountainTrafficSimulation(ai_truck="A")
        window = MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)
        window.show()
        QTest.keyClick(window, Qt.Key.Key_F)
        QTest.keyClick(window, Qt.Key.Key_Tab)
        a, b = sim.vehicle("A").truck, sim.vehicle("B").truck
        x, y, _ = window._camera().eye
        self.assertLess(hypot(x - a.x_m, y - a.y_m), a.dimensions.length_m / 2)
        end = start_wheel_drag(window, -60)
        raise_throttle_limit(window)
        self._drive(window, Qt.Key.Key_W)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=end)
        after = sim.vehicle("B").truck
        self.assertLess(after.s_m, b.s_m)
        self.assertAlmostEqual(remainder(after.heading_rad - b.heading_rad, tau), 0)

    def test_b_cab_wheel_drives_b_when_a_is_ai(self):
        sim = MountainTrafficSimulation(ai_truck="A")
        window = MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)
        window.show()
        QTest.keyClick(window, Qt.Key.Key_F)
        before = sim.vehicle("B").truck
        end = start_wheel_drag(window, -40)
        raise_throttle_limit(window)
        self._drive(window, Qt.Key.Key_W)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=end)
        after = sim.vehicle("B").truck
        self.assertLess(after.s_m, before.s_m)
        self.assertGreater(remainder(after.heading_rad - before.heading_rad, tau), 0)

    def test_reset_returns_both_trucks_to_the_start(self):
        start = tuple(self.simulation.vehicle(name) for name in ("A", "B"))
        raise_throttle_limit(self.window)
        self._drive(self.window, Qt.Key.Key_W)
        self.assertNotEqual(self.simulation.vehicle("A"), start[0])
        QTest.keyClick(self.window, Qt.Key.Key_R)
        self.assertEqual(tuple(self.simulation.vehicle(name) for name in ("A", "B")), start)
        self.assertEqual(self.simulation.elapsed_s, 0.0)
