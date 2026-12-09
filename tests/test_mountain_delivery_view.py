import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import LARGE_TRUCK, _at_road_point, _footprint
from rover.core.mountain_traffic import BayPassingPhase, DestinationStatus, MountainTrafficSimulation
from rover.core.tianmen_delivery import DeliveryRoute, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryChoice, DeliveryLaunchDialog
from rover.desktop.mountain_view import MountainWindow, show_two_truck_windows
from tests.qt_fixture import dispose_widget


_ROUTES = (
    SimpleNamespace(key="short", label="短途", start_label="山腰上站", length_m=650.0, bay_center_m=5700.0),
    SimpleNamespace(key="medium", label="中途", start_label="山腰中站", length_m=1950.0, bay_center_m=5000.0),
    SimpleNamespace(key="long", label="长途", start_label="山脚总站", length_m=5960.0, bay_center_m=3000.0),
)


class TestMountainDeliveryLaunch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = DeliveryLaunchDialog(_ROUTES)
        self.addCleanup(dispose_widget, self.dialog)

    def test_home_separates_local_setup_from_lan_entry(self):
        self.dialog.show()
        self.assertTrue(self.dialog.local_button.isVisible())
        self.assertTrue(self.dialog.lan_button.isVisible())
        self.assertFalse(self.dialog.role_input.isVisible())
        self.assertFalse(self.dialog.route_input.isVisible())

        QTest.mouseClick(self.dialog.local_button, Qt.MouseButton.LeftButton)
        self.assertTrue(self.dialog.role_input.isVisible())
        self.assertTrue(self.dialog.route_input.isVisible())
        self.assertFalse(self.dialog.lan_button.isVisible())
        QTest.mouseClick(self.dialog.mode_back_button, Qt.MouseButton.LeftButton)
        self.assertTrue(self.dialog.lan_button.isVisible())
        self.assertFalse(self.dialog.route_input.isVisible())

    def _open_local(self):
        self.dialog.prepare_setup()
        self.dialog.show()
        QTest.mouseClick(self.dialog.local_button, Qt.MouseButton.LeftButton)

    def test_player_can_drive_either_truck_with_the_other_assigned_to_ai(self):
        for player, ai in (("A", "B"), ("B", "A")):
            with self.subTest(player=player):
                self._open_local()
                self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("medium"))
                self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
                self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData(player))
                self.dialog.continue_button.click()
                self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
                self.assertEqual(self.dialog.choice, DeliveryChoice("medium", "hard", ai, player))

    def test_same_machine_two_windows_start_directly_without_a_join_step(self):
        self._open_local()
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        self.dialog.host_input.setCurrentIndex(self.dialog.host_input.findData("B"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("easy"))
        self.assertEqual(self.dialog.continue_button.text(), "启动同机双窗")
        QTest.mouseClick(self.dialog.continue_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.choice, DeliveryChoice("short", "easy", None, "B"))

    def test_back_from_config_list_allows_changing_route_before_launch(self):
        self._open_local()
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        QTest.mouseClick(self.dialog.continue_button, Qt.MouseButton.LeftButton)
        self._open_local()
        QTest.mouseClick(self.dialog.room_list_button, Qt.MouseButton.LeftButton)
        QTest.mouseClick(self.dialog.back_button, Qt.MouseButton.LeftButton)
        self.assertTrue(self.dialog.route_input.isVisible())
        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("long"))
        QTest.mouseClick(self.dialog.continue_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.dialog.choice.route, "long")

    def test_lobby_starts_transport_directly_for_selected_route_and_seat(self):
        self._open_local()
        options = [
            combo.itemText(index)
            for combo in self.dialog.findChildren(QComboBox)
            for index in range(combo.count())
        ]
        self.assertNotIn("会车练习", options)
        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("medium"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("B"))
        self.assertIn("山腰中站 至山顶工点", self.dialog.route_details.text())
        self.assertEqual(self.dialog.continue_button.text(), "开始运输")
        self.dialog.continue_button.click()
        self.assertEqual(self.dialog.choice, DeliveryChoice("medium", "hard", "A", "B"))

    def test_local_room_preserves_transport_settings_after_returning_to_setup(self):
        self._open_local()
        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("long"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        self.dialog.continue_button.click()
        room_id = self.dialog.room_input.currentData()
        self.dialog.prepare_setup()
        self.assertIsNone(self.dialog.choice)
        self.assertEqual(self.dialog.join_room(room_id), DeliveryChoice("long", "hard", None))


class TestMountainDeliveryView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_single_player_b_sees_start_station_target_and_both_durability_readouts(self):
        scene, sim = build_delivery("short", ai_truck="A")
        window = MountainWindow(sim, tianmen=scene, animate=False)
        self.addCleanup(dispose_widget, window)
        self.assertIn("B 车驾驶", window.windowTitle())
        self.assertFalse(window._is_transport_key(Qt.Key.Key_H))
        self.assertFalse(window._is_transport_key(Qt.Key.Key_T))
        QTest.keyClick(window, Qt.Key.Key_F)
        self.assertTrue(window._in_cab())
        with patch.object(window, "_text", wraps=window._text) as draw:
            self.assertFalse(window.grab().isNull())
        rendered_labels = [call.args[3] for call in draw.call_args_list]
        self.assertTrue(any(sim.delivery.start_label in label for label in rendered_labels))
        self.assertEqual(rendered_labels.count("100%"), 2)
        self.assertTrue(any("A 卸货 · AI" in label for label in rendered_labels))

    def test_two_local_seats_on_delivery_share_the_tianmen_road_and_clock(self):
        scene, sim = build_delivery("short", ai_truck=None)
        group = show_two_truck_windows(sim, tianmen=scene, focus_truck="B", animate=False)
        for seat, window in zip(("A", "B"), group.windows):
            self.addCleanup(dispose_widget, window)
            self.assertIn(f"天门山运输 · {seat} 车驾驶", window.windowTitle())
            self.assertIs(window.simulation.road, scene.road)
        group.advance_frame()
        self.assertAlmostEqual(sim.elapsed_s, 0.016)
        self.assertTrue(all(window._world_faces for window in group.windows))

    @staticmethod
    def _guardrail_approach(speed_mps):
        road = MountainRoad((RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(160, 160, 0, 0, 0, 10)), 60, 100)
        route = DeliveryRoute("test", "测试", "测试站", 20.0, 80.0, 140.0)
        sim = MountainTrafficSimulation(road, transport_demo=True, delivery=route)
        truck = replace(_at_road_point(road.at(28), 0.0, LARGE_TRUCK), heading_rad=-0.6, speed_mps=speed_mps)
        lateral = -5.0 - min(y for _, y in _footprint(truck)) + 0.002
        sim._vehicles["A"] = replace(sim.vehicle("A"), truck=replace(truck, y_m=lateral, lateral_m=lateral),
                                     parking_brake=False)
        return sim

    def test_own_cab_camera_jolt_scales_with_collision_and_decays(self):
        displacements = []
        for speed_mps in (1.0, 9.0):
            sim = self._guardrail_approach(speed_mps)
            window = MountainWindow(sim, animate=False)
            self.addCleanup(dispose_widget, window)
            QTest.keyClick(window, Qt.Key.Key_F)
            center_y = window._camera().center_y
            with patch("rover.desktop.mountain_view.monotonic_ns", return_value=1_000_000_000) as now:
                window.advance_frame()
                self.assertEqual(sim.vehicle("A").impact.collision_count, 1)
                displacements.append(abs(window._camera().center_y - center_y))
                now.return_value += 350_000_000
                window.advance_frame()
                self.assertAlmostEqual(window._camera().center_y, center_y)
        self.assertGreater(displacements[0], 0.0)
        self.assertGreater(displacements[1], 3 * displacements[0])
        self.assertGreater(displacements[1], 10.0)

    def test_shared_clock_only_jolts_the_local_truck_window_and_retry_clears_it(self):
        sim = self._guardrail_approach(9.0)
        group = show_two_truck_windows(sim, animate=False)
        self.addCleanup(group.close)
        window_a, window_b = group.windows
        for window in group.windows:
            QTest.keyClick(window, Qt.Key.Key_F)
        centers = [window._camera().center_y for window in group.windows]
        group.advance_frame()
        self.assertNotEqual(window_a._camera().center_y, centers[0])
        self.assertEqual(window_b._camera().center_y, centers[1])
        group.reset()
        self.assertEqual(window_a._camera().center_y, centers[0])

    def test_station_action_and_completed_cargo_take_priority_over_bay_guidance(self):
        _, sim = build_delivery("short", ai_truck="A")
        window = MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)
        vehicle = sim.vehicle("B")
        station = DestinationStatus(ready=True, remaining_m=0.0)
        self.assertEqual(window._transport_guidance(sim, vehicle, station, BayPassingPhase.WAITING)[0], "按 L 装货")
        serviced = replace(vehicle, cargo_serviced=True)
        title, detail = window._transport_guidance(sim, serviced, station, BayPassingPhase.WAITING)
        self.assertEqual(title, "已装货")
        self.assertIn("等待 A 车", detail)

    def test_bay_guidance_assigns_b_to_enter_and_a_to_wait_when_b_arrives_first(self):
        _, sim = build_delivery("short", ai_truck=None)
        sim.yielding_truck = "B"
        approaching = DestinationStatus(ready=False, remaining_m=200.0)
        for seat, station, title in (("A", sim.road.bay_start_m - 12.0, "湾前等 B 车入湾"),
                                     ("B", sim.road.bay_end_m + 12.0, "驶入谷侧会车湾")):
            with self.subTest(seat=seat):
                window = MountainWindow(sim, animate=False, local_truck=seat)
                self.addCleanup(dispose_widget, window)
                vehicle = sim.vehicle(seat)
                vehicle = replace(vehicle, truck=replace(vehicle.truck, s_m=station), parking_brake=False)
                self.assertEqual(window._transport_guidance(sim, vehicle, approaching, BayPassingPhase.WAITING)[0],
                                 title)
