import unittest
from dataclasses import replace
from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import MagicMock, Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, _Driver
from rover.desktop.mountain_lan_session import DeliveryLanSession, _RoomDialog
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from tests.qt_fixture import dispose_widget


class TestMountainLanClient(unittest.TestCase):
    def test_room_ports_group_the_same_seat_without_touching_the_other(self):
        config = DeliveryLanConfig("127.0.0.1", 19477, "B", Path("ca.pem"), "secret")
        self.assertEqual(config.management_address, ("127.0.0.1", 19478))
        self.assertEqual(config.control_address, ("127.0.0.1", 19480))
        with self.assertRaises(ValueError):
            DeliveryLanConfig("127.0.0.1", 65533, "A", Path("ca.pem"), "secret")

    def test_login_can_receive_a_snapshot_before_the_driving_window_arms(self):
        snapshot_requested, udp_sent, action_sent = Event(), Event(), Event()
        client = Mock()
        client.open_session.return_value = "seat-session"
        client.acquire_authority.return_value = {"accepted": True, "generation": {"epoch": "room", "number": 1}}
        client.set_authority_enabled.return_value = {"accepted": True, "control_key": "ab" * 32}
        client.issue_control_window.return_value = {"accepted": True, "window_id": "recent-window", "lifetime_s": 0.2}

        def snapshot(_session):
            snapshot_requested.set()
            return {"seat": "A", "controls": {"A": {"receiving": udp_sent.is_set()}}}

        client.request_delivery_snapshot.side_effect = snapshot

        def action(_session, _action):
            action_sent.set()
            return {"accepted": True, "outcome": "parked"}

        client.request_delivery_action.side_effect = action
        connection = DeliveryLanConnection(DeliveryLanConfig("127.0.0.1", 19477, "A", Path("ca.pem"), "secret"))
        tls = MagicMock()
        tls.__enter__.return_value = client
        with (
            patch("rover.desktop.mountain_lan_client.connect_expert_management", return_value=tls),
            patch("rover.desktop.mountain_lan_client.send_expert_control_command",
                  side_effect=lambda *_args, **_kwargs: udp_sent.set()),
        ):
            connection.start()
            try:
                self.assertTrue(snapshot_requested.wait(2))
                client.acquire_authority.assert_not_called()
                self.assertFalse(udp_sent.is_set())
                connection.request_action("park")
                client.request_delivery_action.assert_not_called()
                connection.activate_input()
                self.assertTrue(udp_sent.wait(2))
                self.assertTrue(action_sent.wait(2))
            finally:
                connection.close(wait=True)
        client.open_session.assert_called_once()

    def test_first_drive_signs_the_requested_reverse_without_changing_seats(self):
        client = Mock()
        client.open_session.return_value = "seat-session"
        client.acquire_authority.return_value = {"accepted": True, "generation": {"epoch": "room", "number": 1}}
        client.set_authority_enabled.return_value = {"accepted": True, "control_key": "ab" * 32}
        client.issue_control_window.return_value = {"accepted": True, "window_id": "recent-window", "lifetime_s": 0.2}
        reverse = MountainDriveInput(0.45, 0.0, -0.1, reverse=True, forward_speed_limit_mps=2.0)
        with patch("rover.desktop.mountain_lan_client.send_expert_control_command") as send:
            driver = _Driver(client, Mock(), ("127.0.0.1", 19480))
            driver.send(reverse)
        _, command, address = send.call_args.args
        self.assertEqual((command.session_id, command.seq, command.target, command.window_id),
                         ("seat-session", 0, reverse, "recent-window"))
        self.assertEqual(address, ("127.0.0.1", 19480))
        self.assertEqual(send.call_args.kwargs["key"], bytes.fromhex("ab" * 32))




class TestMountainLanWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_lan_host_settings_are_independent_and_hidden_for_joiners(self):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(dispose_widget, launcher)
        launcher.route_input.setCurrentIndex(launcher.route_input.findData("long"))
        launcher.difficulty_input.setCurrentIndex(launcher.difficulty_input.findData("hard"))

        dialog = _RoomDialog(launcher)
        self.addCleanup(dispose_widget, dialog)
        dialog.show()
        self.assertTrue(dialog.create_choice.isChecked())
        self.assertTrue(dialog.route_input.isVisible())
        self.assertEqual(dialog.route_input.currentData(), "short")
        self.assertEqual(dialog.difficulty_input.currentData(), "normal")
        self.assertFalse(dialog.credential.isVisible())

        dialog.route_input.setCurrentIndex(dialog.route_input.findData("medium"))
        QTest.mouseClick(dialog.join_choice, Qt.MouseButton.LeftButton)
        self.assertTrue(dialog.join_choice.isChecked())
        self.assertFalse(dialog.route_input.isVisible())
        self.assertFalse(dialog.difficulty_input.isVisible())
        self.assertFalse(dialog.host_address.isVisible())
        self.assertTrue(dialog.invite_picker.isVisible())
        self.assertFalse(dialog.room_address.isVisible())
        dialog.join_method.setCurrentIndex(dialog.join_method.findData("manual"))
        self.assertFalse(dialog.invite_picker.isVisible())
        self.assertTrue(dialog.room_address.isVisible())
        self.assertTrue(dialog.credential.isVisible())
        self.assertTrue(dialog.ca.isVisible())

        QTest.mouseClick(dialog.create_choice, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.route_input.currentData(), "medium")
        self.assertEqual(launcher.route_input.currentData(), "long")
        dialog.host_address.setEditText("127.0.0.1")
        QTest.mouseClick(dialog.confirm_button, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.config.host, "127.0.0.1")
        self.assertEqual(dialog.host_options.route, "medium")
        self.assertEqual(dialog.host_options.difficulty, "normal")

    def test_window_requests_parking_and_waits_for_host_to_change_replica(self):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        peer = Mock()
        peer.config.seat = "B"
        peer.host = None
        peer.done = Event()
        peer.feedback = Queue()
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative), "controls": {"A": {"connected": True, "receiving": True}},
        }
        session.connection = peer
        session._poll()
        window = session.window
        self.assertIn("局域网联机", window.windowTitle())
        QTest.keyClick(window, Qt.Key.Key_P)
        peer.request_action.assert_called_once_with("park")
        self.assertTrue(window.simulation.vehicle("B").parking_brake)

        authoritative.toggle_parking_brake("B")
        peer.consume_snapshot.return_value["state"] = encode_delivery_snapshot(authoritative)
        session._poll()
        self.assertFalse(window.simulation.vehicle("B").parking_brake)
        self.assertTrue(window.simulation.vehicle("A").parking_brake)

    def test_join_failure_keeps_manual_form_open_for_retry(self):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        session.open()
        dialog = session.dialog
        dialog.join_choice.click()
        dialog.join_method.setCurrentIndex(dialog.join_method.findData("manual"))
        dialog.room_address.setText("127.0.0.1")
        dialog.credential.setText("test credential")
        peer = Mock()
        peer.done = Event()
        peer.done.set()
        peer.error = "驾驶座位或凭据不正确。"
        peer.consume_snapshot.return_value = None
        session.connection = peer
        dialog.set_busy(True)

        session._poll()

        self.assertIs(session.dialog, dialog)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(dialog.confirm_button.isEnabled())
        self.assertIn("座位", dialog.error.text())
        self.assertEqual(dialog.room_address.text(), "127.0.0.1")
        self.assertEqual(dialog.credential.text(), "test credential")
        peer.close.assert_called_once()

    def test_only_an_active_unsettled_round_blocks_window_close(self):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        _, authoritative = build_delivery("short", ai_truck=None)
        peer = Mock(room=None, host=None, done=Event(), feedback=Queue())
        peer.config.seat = "A"
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative), "controls": {"B": {"connected": False}},
        }
        session.connection = peer
        session._poll()
        window = session.window

        self.assertIn("正在等待队友加入", window._delivery_guidance(window.simulation, None, None, None)[0])
        self.assertTrue(window.can_leave_room)
        authoritative.elapsed_s = 1.0
        peer.consume_snapshot.return_value["state"] = encode_delivery_snapshot(authoritative)
        session._poll()
        self.assertFalse(window.can_leave_room)
        self.assertFalse(window.close())
        self.assertTrue(window.isVisible())
        peer.close.assert_not_called()

        peer.done.set()
        peer.error = "房间连接已中断。"
        peer.consume_snapshot.return_value = None
        session._poll()
        self.assertIn("连接已中断", window._delivery_guidance(window.simulation, None, None, None)[0])
        self.assertTrue(window.close())

    def test_peer_exit_keeps_settlement_open_until_local_driver_exits(self):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        _, authoritative = build_delivery("short", ai_truck=None)
        for seat, is_worksite in (("A", True), ("B", False)):
            vehicle = authoritative.vehicle(seat)
            end = authoritative.delivery.end_m if is_worksite else authoritative.delivery.start_m
            truck = _at_road_point(authoritative.road.at(end), 0.0, vehicle.truck.dimensions, reverse=not is_worksite)
            authoritative._vehicles[seat] = replace(vehicle, truck=truck, parking_brake=True)
            authoritative.service_cargo(seat)

        peer = Mock(room=None, host=None, done=Event(), feedback=Queue())
        peer.config.seat = "B"
        host_status = {"connected": True}
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative), "controls": {"A": host_status},
        }
        session.connection = peer
        session._poll()
        result = session.result
        self.assertIsNotNone(result)
        self.assertTrue(result.isVisible())
        self.assertEqual(result.lobby_button.text(), "退出房间")

        host_status.update(connected=False, fault_latched=True)
        session._poll()
        self.assertIs(session.result, result)
        self.assertTrue(result.isVisible())
        self.assertEqual(session._result_peer_status.text(), "队友已退出房间")
        peer.close.assert_not_called()
        result.lobby_button.click()
        self.assertIsNone(session.window)
        peer.close.assert_called_once_with(wait=False, keep_room=False)
