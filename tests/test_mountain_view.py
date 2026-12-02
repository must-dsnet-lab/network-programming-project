import unittest
from dataclasses import replace
from math import hypot, remainder, tau
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.driving import DriveInput
from rover.core.mountain_simulation import MountainSimulation
from rover.core.mountain_traffic import MountainTrafficSimulation
from rover.desktop.mountain_cab import wheel_bounds
from rover.desktop.mountain_view import MountainWindow
from tests.qt_fixture import dispose_widget


def start_wheel_drag(window, dx):
    center = wheel_bounds(window.width(), window.height()).center().toPoint()
    end = center + QPoint(dx, 0)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(window, end)
    return end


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

    def test_pedal_keys_drive_and_brake_the_simulation(self):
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

    def test_stopped_truck_reverses_with_either_key(self):
        start = self.simulation.truck.s_m
        for key in (Qt.Key.Key_S, Qt.Key.Key_Down):
            with self.subTest(key=key):
                QTest.keyPress(self.window, key)
                for _ in range(40):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, key)
                self.assertLess(self.simulation.truck.s_m, start)
                self.assertTrue(self.simulation.truck.reversing)
                self.assertGreater(self.simulation.truck.speed_mps, 0)
                QTest.keyClick(self.window, Qt.Key.Key_R)

    def test_direction_change_waits_for_the_truck_to_stop(self):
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

        QTest.keyPress(self.window, Qt.Key.Key_Space)
        for _ in range(40):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Space)
        stopped = self.simulation.truck.s_m
        self.assertEqual(self.simulation.truck.speed_mps, 0.0)
        for _ in range(40):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_S)
        self.assertLess(self.simulation.truck.s_m, stopped)
        self.assertTrue(self.simulation.truck.reversing)

    def test_left_and_right_keys_turn_in_opposite_directions(self):
        before = self.simulation.truck.heading_rad
        for key, direction in ((Qt.Key.Key_A, 1), (Qt.Key.Key_Right, -1)):
            with self.subTest(key=key):
                QTest.keyPress(self.window, Qt.Key.Key_Up)
                QTest.keyPress(self.window, key)
                for _ in range(20):
                    self.window.advance_frame()
                QTest.keyRelease(self.window, key)
                QTest.keyRelease(self.window, Qt.Key.Key_Up)
                self.assertGreater(direction * (self.simulation.truck.heading_rad - before), 0)
                QTest.keyClick(self.window, Qt.Key.Key_R)

    def test_fast_steering_tap_keeps_the_heading_change_small(self):
        truck = self.simulation.truck
        x, y = self.simulation.road.at(truck.s_m).offset_xy(-0.35)
        self.simulation.truck = replace(truck, x_m=x, y_m=y, lateral_m=-0.35, speed_mps=5.0)
        QTest.keyPress(self.window, Qt.Key.Key_A)
        for _ in range(10):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_A)
        self.assertIsNone(self.simulation.collision)
        turn = self.simulation.truck.heading_rad - truck.heading_rad
        self.assertGreater(turn, 0.0)
        self.assertLess(turn, 0.04)

    def test_reset_restores_start_and_clears_held_input(self):
        start = self.simulation.truck
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        for _ in range(30):
            self.window.advance_frame()
        self.assertNotEqual(self.simulation.truck, start)
        QTest.keyClick(self.window, Qt.Key.Key_R)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier, "", True)
        self.app.sendEvent(self.window, repeat)
        for _ in range(30):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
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

    def test_keyboard_steering_holds_at_partial_angle_until_centered(self):
        with patch.object(self.simulation, "step") as step:
            QTest.keyClick(self.window, Qt.Key.Key_A)
            self.window.advance_frame()
            tapped = step.call_args.args[0].steering
            self.assertGreater(tapped, 0)
            self.assertLess(tapped, 0.1)
            QTest.keyPress(self.window, Qt.Key.Key_A)
            for _ in range(20):
                self.window.advance_frame()
            angle = step.call_args.args[0].steering
            self.assertLess(tapped, angle)
            self.assertLess(angle, 1.0)
            QTest.keyRelease(self.window, Qt.Key.Key_A)
            for _ in range(30):
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].steering, angle)
            QTest.keyClick(self.window, Qt.Key.Key_X)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)

    def test_throttle_trim_holds_partial_pedal_and_brake_overrides_it(self):
        for _ in range(12):
            QTest.keyClick(self.window, Qt.Key.Key_Q)
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_W)
            self.window.advance_frame()
            self.assertGreater(step.call_args.args[0].throttle, 0)
            self.assertLess(step.call_args.args[0].throttle, 0.1)
            for _ in range(60):
                self.window.advance_frame()
            self.assertAlmostEqual(step.call_args.args[0].throttle, 0.4)
            for _ in range(10):
                self.window.advance_frame()
                self.assertAlmostEqual(step.call_args.args[0].throttle, 0.4)
            QTest.keyClick(self.window, Qt.Key.Key_E)
            for _ in range(5):
                self.window.advance_frame()
            self.assertAlmostEqual(step.call_args.args[0].throttle, 0.45)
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

    def test_d_is_default_and_experimental_gears_remain_available(self):
        with patch.object(self.simulation, "step") as step:
            for key, gear in ((None, "D"), (Qt.Key.Key_1, "1"), (Qt.Key.Key_N, "N"), (Qt.Key.Key_G, "D")):
                if key is not None:
                    QTest.keyClick(self.window, key)
                self.window.advance_frame()
                self.assertEqual(step.call_args.args[0].gear, gear)

    def test_throttle_trim_repeats_only_while_the_key_is_held(self):
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Q, Qt.KeyboardModifier.NoModifier, "", True)
        QTest.keyPress(self.window, Qt.Key.Key_Q)
        self.app.sendEvent(self.window, repeat)
        with patch.object(self.simulation, "step") as step:
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertAlmostEqual(step.call_args.args[0].throttle, 0.9)

            QTest.keyClick(self.window, Qt.Key.Key_R)
            self.app.sendEvent(self.window, repeat)
            QTest.keyPress(self.window, Qt.Key.Key_W)
            for _ in range(60):
                self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].throttle, 1.0)
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        QTest.keyRelease(self.window, Qt.Key.Key_Q)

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

    def test_mouse_steering_holds_after_release_and_view_switch(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        end = start_wheel_drag(self.window, -42)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)
        QTest.keyClick(self.window, Qt.Key.Key_C)
        with patch.object(self.simulation, "step") as step:
            self.window.advance_frame()
            self.assertGreater(step.call_args.args[0].steering, 0.1)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, 0)

    def test_lost_mouse_capture_ends_drag_and_preserves_last_wheel_angle(self):
        QTest.keyClick(self.window, Qt.Key.Key_F)
        end = start_wheel_drag(self.window, -42)
        with patch.object(self.simulation, "step") as step:
            self.window.advance_frame()
            angle = step.call_args.args[0].steering
            self.assertGreater(angle, 0)
            self.app.sendEvent(self.window, QEvent(QEvent.Type.UngrabMouse))
            QTest.mouseMove(self.window, end + QPoint(170, 0))
            self.window.advance_frame()
            self.assertEqual(step.call_args.args[0].steering, angle)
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

    def test_each_pedal_set_drives_its_own_truck_even_when_following_the_other(self):
        a = self.simulation.vehicle("A").truck
        b = self.simulation.vehicle("B").truck
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        self._drive(self.window, Qt.Key.Key_W)
        a_after = self.simulation.vehicle("A").truck
        self.assertGreater(a_after.s_m, a.s_m)
        self.assertEqual(self.simulation.vehicle("B").truck, b)
        self._drive(self.window, Qt.Key.Key_Up)
        self.assertLess(self.simulation.vehicle("B").truck.s_m, b.s_m)
        self.assertLessEqual(self.simulation.vehicle("A").truck.speed_mps, a_after.speed_mps)

    def test_solo_player_can_use_wasd_or_arrows_without_controlling_the_ai(self):
        for ai_truck, player in (("A", "B"), ("B", "A")):
            for key in (Qt.Key.Key_W, Qt.Key.Key_Up):
                with self.subTest(ai_truck=ai_truck, throttle=key):
                    sim = MountainTrafficSimulation(ai_truck=ai_truck)
                    window = MountainWindow(sim, animate=False)
                    self.addCleanup(dispose_widget, window)
                    start = sim.vehicle(player).truck
                    self._drive(window, key)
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
        self._drive(window, Qt.Key.Key_Up)
        QTest.keyRelease(window, Qt.Key.Key_Left)
        driving = sim.vehicle("B").truck
        self.assertLess(driving.s_m, parked.s_m)
        self.assertGreater(remainder(driving.heading_rad - parked.heading_rad, tau), 0)
        self._drive(window, Qt.Key.Key_Space)
        self.assertEqual(sim.vehicle("B").truck.speed_mps, 0)

    def test_dual_reverse_and_brakes_are_independent(self):
        a_start = self.simulation.vehicle("A").truck.s_m
        b_start = self.simulation.vehicle("B").truck.s_m
        QTest.keyPress(self.window, Qt.Key.Key_S)
        self._drive(self.window, Qt.Key.Key_Down)
        a, b = self.simulation.vehicle("A").truck, self.simulation.vehicle("B").truck
        self.assertLess(a.s_m, a_start)
        self.assertGreater(b.s_m, b_start)
        self.assertTrue(a.reversing)
        self.assertTrue(b.reversing)

        self._drive(self.window, Qt.Key.Key_Return)
        b_stopped = self.simulation.vehicle("B").truck
        self.assertEqual(b_stopped.speed_mps, 0.0)
        self.assertGreater(self.simulation.vehicle("A").truck.speed_mps, 0.0)
        QTest.keyRelease(self.window, Qt.Key.Key_S)

        QTest.keyPress(self.window, Qt.Key.Key_Down)
        self._drive(self.window, Qt.Key.Key_Space)
        self.assertEqual(self.simulation.vehicle("A").truck.speed_mps, 0.0)
        self.assertGreater(self.simulation.vehicle("B").truck.s_m, b_stopped.s_m)
        self._drive(self.window, Qt.Key.Key_Enter)
        QTest.keyRelease(self.window, Qt.Key.Key_Down)
        self.assertEqual(self.simulation.vehicle("B").truck.speed_mps, 0.0)

    def test_trim_and_center_follow_the_driver_keys_not_the_camera(self):
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        QTest.keyClick(self.window, Qt.Key.Key_2)
        for _ in range(8):
            QTest.keyClick(self.window, Qt.Key.Key_Q)
        QTest.keyClick(self.window, Qt.Key.Key_A)
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        for _ in range(12):
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
        QTest.keyClick(self.window, Qt.Key.Key_Right)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        with patch.object(self.simulation, "step") as step:
            for _ in range(70):
                self.window.advance_frame()
            a, b, _ = step.call_args.args
            self.assertGreater(a.steering, 0)
            self.assertLess(b.steering, 0)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.window.advance_frame()
            next_a, next_b, _ = step.call_args.args
            self.assertEqual(next_a.steering, a.steering)
            self.assertEqual(next_b.steering, 0)
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        self.assertEqual((a.gear, b.gear), ("D", "2"))
        self.assertEqual((a.throttle, b.throttle), (0.6, 0.4))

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
        self._drive(window, Qt.Key.Key_W)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=end)
        after = sim.vehicle("B").truck
        self.assertLess(after.s_m, b.s_m)
        self.assertAlmostEqual(remainder(after.heading_rad - b.heading_rad, tau), 0)

    def test_cab_wheel_steers_the_followed_manual_truck_only(self):
        self.window.show()
        QTest.keyClick(self.window, Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        a, b = self.simulation.vehicle("A").truck, self.simulation.vehicle("B").truck
        end = start_wheel_drag(self.window, -40)
        QTest.keyPress(self.window, Qt.Key.Key_W)
        QTest.keyPress(self.window, Qt.Key.Key_Up)
        for _ in range(26):
            self.window.advance_frame()
        QTest.keyRelease(self.window, Qt.Key.Key_Up)
        QTest.keyRelease(self.window, Qt.Key.Key_W)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=end)
        next_a, next_b = self.simulation.vehicle("A").truck, self.simulation.vehicle("B").truck
        self.assertGreater(next_a.s_m, a.s_m)
        self.assertLess(next_b.s_m, b.s_m)
        self.assertEqual(next_a.heading_rad, a.heading_rad)
        self.assertGreater(remainder(next_b.heading_rad - b.heading_rad, tau), 0)

    def test_reset_returns_both_trucks_to_the_start(self):
        start = tuple(self.simulation.vehicle(name) for name in ("A", "B"))
        self._drive(self.window, Qt.Key.Key_W)
        self._drive(self.window, Qt.Key.Key_Up)
        for name, initial in zip(("A", "B"), start):
            self.assertNotEqual(self.simulation.vehicle(name), initial)
        QTest.keyClick(self.window, Qt.Key.Key_R)
        self.assertEqual(tuple(self.simulation.vehicle(name) for name in ("A", "B")), start)
        self.assertEqual(self.simulation.elapsed_s, 0.0)
