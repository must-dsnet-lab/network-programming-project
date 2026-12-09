import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from rover.core.tianmen_delivery import build_delivery
from rover.core.mountain_traffic import BayPassingPhase, DestinationStatus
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

    def test_player_can_drive_either_truck_with_the_other_assigned_to_ai(self):
        for player, ai in (("A", "B"), ("B", "A")):
            with self.subTest(player=player):
                self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("medium"))
                self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
                self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData(player))
                self.dialog.continue_button.click()
                self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
                self.assertEqual(self.dialog.choice, DeliveryChoice("medium", "hard", ai, player))

    def test_creating_local_room_requires_other_seat_to_join(self):
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        self.dialog.host_input.setCurrentIndex(self.dialog.host_input.findData("B"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("easy"))
        self.dialog.continue_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Rejected)
        self.assertIsNone(self.dialog.choice)
        self.assertIn("短途", self.dialog.room_details.text())
        self.assertIn("简单", self.dialog.room_details.text())
        self.assertIn("B", self.dialog.room_details.text())
        self.assertIn("A", self.dialog.join_button.text())
        self.dialog.join_button.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.choice, DeliveryChoice("short", "easy", None, "B"))

    def test_back_from_room_allows_changing_route_before_a_new_launch(self):
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        self.dialog.continue_button.click()
        self.dialog.back_button.click()
        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("long"))
        self.dialog.continue_button.click()
        self.assertIn("长途", self.dialog.room_details.text())
        self.dialog.reject()
        self.assertIsNone(self.dialog.choice)

    def test_lobby_can_start_bay_practice_in_the_selected_route_and_seat(self):
        mode = getattr(self.dialog, "mode_input", None)
        self.assertIsNotNone(mode, "The lobby must offer training on the Tianmen bay")
        mode.setCurrentIndex(mode.findData(True))
        self.dialog.route_input.setCurrentIndex(self.dialog.route_input.findData("medium"))
        self.dialog.difficulty_input.setCurrentIndex(self.dialog.difficulty_input.findData("hard"))
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("B"))
        self.assertIn("会车湾", self.dialog.route_details.text())
        self.assertEqual(self.dialog.continue_button.text(), "开始练习")
        self.dialog.continue_button.click()
        self.assertTrue(self.dialog.choice.bay_practice)
        self.assertEqual((self.dialog.choice.route, self.dialog.choice.difficulty,
                          self.dialog.choice.ai_truck), ("medium", "hard", "A"))

    def test_local_room_preserves_practice_mode_after_returning_to_setup(self):
        mode = getattr(self.dialog, "mode_input", None)
        self.assertIsNotNone(mode, "The lobby must keep the practice mode in the room")
        mode.setCurrentIndex(mode.findData(True))
        self.dialog.role_input.setCurrentIndex(self.dialog.role_input.findData("AB"))
        self.dialog.continue_button.click()
        room_id = self.dialog.room_input.currentData()
        self.dialog.join_button.click()
        self.dialog.prepare_setup()
        self.assertIsNone(self.dialog.choice)
        self.assertTrue(self.dialog.join_room(room_id).bay_practice)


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
