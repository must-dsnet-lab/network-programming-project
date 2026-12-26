import unittest
from dataclasses import replace
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QHostAddress, QNetworkInterface
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, _Driver
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.mountain_lan_session import DeliveryLanSession, _RoomDialog
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from tests.qt_fixture import dispose_widget


class TestMountainLanClient(unittest.TestCase):
    def test_authority_rejections_distinguish_host_pause_from_own_latch(self):
        for reason, host_paused, needs_reset in (
            ("host_network_unavailable", True, False),
            ("fault_latched", False, True),
            ("lease_expired", False, False),
        ):
            with self.subTest(reason=reason):
                config = DeliveryLanConfig("127.0.0.1", 19477, "B", Path("ca.pem"), "secret")
                connection = DeliveryLanConnection(config)
                with patch("rover.desktop.mountain_lan_client.connect_expert_management") as connect:
                    client = connect.return_value.__enter__.return_value
                    client.request_delivery_snapshot.return_value = {
                        "seat": "B", "controls": {"B": {"receiving": False}},
                    }
                    client.acquire_authority.return_value = {"accepted": False, "reason": reason}
                    connection.activate_input()
                    connection.start()
                    try:
                        self.assertTrue(connection.done.wait(2))
                        self.assertIs(connection.host_network_unavailable, host_paused)
                        self.assertIs(connection.reset_required, needs_reset)
                        client.reset_control.assert_not_called()
                    finally:
                        connection.close(wait=True)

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

    @staticmethod
    def _adapter(name, address, kind, *, running=True):
        flags = QNetworkInterface.InterfaceFlag
        state = flags.IsUp | flags.IsRunning if running else flags.IsUp
        return Mock(
            humanReadableName=Mock(return_value=name),
            type=Mock(return_value=kind),
            flags=Mock(return_value=state),
            addressEntries=Mock(return_value=[Mock(ip=Mock(return_value=QHostAddress(address)))]),
        )

    def test_create_refreshes_wifi_and_invite_uses_the_room_address(self):
        kinds = QNetworkInterface.InterfaceType
        vmnet = self._adapter("VMnet1", "192.168.20.1", kinds.Ethernet)
        wifi = self._adapter("WLAN", "192.168.1.53", kinds.Wifi)
        with patch.object(QNetworkInterface, "allInterfaces", return_value=[vmnet, wifi]) as interfaces:
            dialog = _RoomDialog(None)
            self.addCleanup(dispose_widget, dialog)
            self.assertIn("WLAN", dialog.host_address.currentText())
            self.assertEqual(dialog.host_address.currentData(), "192.168.1.53")
            stale_wifi = self._adapter("WLAN", "192.168.1.53", kinds.Wifi, running=False)
            hotspot = self._adapter("WLAN", "10.79.240.187", kinds.Wifi)
            interfaces.return_value = [vmnet, stale_wifi, hotspot]
            dialog.confirm_button.click()

        self.assertEqual(dialog.config.host, "10.79.240.187")
        self.assertEqual(dialog.host_address.findData("192.168.1.53"), -1)
        self.assertGreaterEqual(dialog.host_address.findData("192.168.20.1"), 0)
        folder = Path(self.enterContext(TemporaryDirectory()))
        ca = folder / "ca.pem"
        ca.write_text("-----BEGIN CERTIFICATE-----\nY2E=\n-----END CERTIFICATE-----\n", encoding="ascii")
        invite = folder / "guest.rover-room"
        session = DeliveryLanSession(dialog, "software")
        connection = Mock(config=dialog.config, host=dialog.host_options, ca_file=ca)
        dialog.host_address.setEditText("192.168.20.1")
        status = QLabel()
        self.addCleanup(dispose_widget, status)
        with patch("rover.desktop.mountain_lan_session.QFileDialog.getSaveFileName", return_value=(str(invite), "")):
            session._export_invite(connection, "B", status)
        exported = DeliveryRoomInvite.load(invite)
        self.assertEqual(exported.host, "10.79.240.187")
        self.assertEqual(exported.base_port, 19477)
        self.assertEqual(exported.seat, "B")

    def test_create_waits_for_a_choice_when_a_second_physical_network_appears(self):
        kinds = QNetworkInterface.InterfaceType
        wifi = self._adapter("WLAN", "10.79.240.187", kinds.Wifi)
        ethernet = self._adapter("Ethernet", "192.168.0.40", kinds.Ethernet)
        with patch.object(QNetworkInterface, "allInterfaces", return_value=[wifi]) as interfaces:
            dialog = _RoomDialog(None)
            self.addCleanup(dispose_widget, dialog)
            interfaces.return_value = [wifi, ethernet]
            dialog.confirm_button.click()
            self.assertIsNone(dialog.config)
            self.assertEqual(dialog.host_address.currentText(), "")
            self.assertIn("请选择", dialog.error.text())

            dialog.host_address.setCurrentIndex(dialog.host_address.findData("192.168.0.40"))
            dialog.confirm_button.click()
            self.assertEqual(dialog.config.host, "192.168.0.40")

    def test_create_keeps_a_wifi_address_the_host_already_confirmed(self):
        kinds = QNetworkInterface.InterfaceType
        wifi = self._adapter("WLAN", "10.79.240.187", kinds.Wifi)
        ethernet = self._adapter("Ethernet", "192.168.0.40", kinds.Ethernet)
        with patch.object(QNetworkInterface, "allInterfaces", return_value=[wifi]) as interfaces:
            dialog = _RoomDialog(None)
            self.addCleanup(dispose_widget, dialog)
            dialog.host_address.activated.emit(dialog.host_address.currentIndex())
            interfaces.return_value = [wifi, ethernet]
            dialog.confirm_button.click()

        self.assertEqual(dialog.config.host, "10.79.240.187")

    def test_create_rejects_a_manually_selected_ip_after_it_disappears(self):
        kinds = QNetworkInterface.InterfaceType
        vmnet = self._adapter("VMware VMnet1", "192.168.20.1", kinds.Ethernet)
        with patch.object(QNetworkInterface, "allInterfaces", return_value=[vmnet]) as interfaces:
            dialog = _RoomDialog(None)
            self.addCleanup(dispose_widget, dialog)
            self.assertEqual(dialog.host_address.currentText(), "")
            dialog.host_address.setEditText("192.168.20.1")
            interfaces.return_value = [self._adapter("WLAN", "10.79.240.187", kinds.Wifi)]
            dialog.confirm_button.click()
            self.assertIsNone(dialog.config)
            self.assertIn("重新确认", dialog.error.text())
            self.assertEqual(dialog.host_address.currentData(), "10.79.240.187")

            dialog.confirm_button.click()
            self.assertEqual(dialog.config.host, "10.79.240.187")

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
        session._login = Mock(username="driver-b")
        session._show_room()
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

    def _room_window(self, *, elapsed_s=1.0, hosted=False):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = elapsed_s
        room = Mock(can_resume=True, ca_file=Path("host-ca.pem"), done=Event()) if hosted else None
        config = DeliveryLanConfig("127.0.0.1", 19477, "A", None, "local room credential")
        peer = Mock(room=room, host=None, config=config, done=Event(), left_voluntarily=Event(), feedback=Queue())
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative), "controls": {"B": {"connected": bool(elapsed_s)}},
        }
        session.connection = peer
        session._poll()
        return session, peer, session.window

    def test_waiting_window_can_cancel_without_handing_off_a_truck(self):
        session, peer, window = self._room_window(elapsed_s=0.0, hosted=True)
        self.assertIn("正在等待队友加入", window._delivery_guidance(window.simulation, None, None, None)[0])
        self.assertTrue(window.close())
        self.app.processEvents()
        self.assertIsNone(session.window)
        peer.leave.assert_not_called()
        peer.close.assert_called_once_with(wait=False, keep_room=False)

    def test_active_host_close_waits_for_acknowledgement_and_retains_the_room(self):
        session, peer, window = self._room_window(hosted=True)
        returned = Mock()
        session.finished.connect(returned)
        peer.submit_input.reset_mock()
        self.assertFalse(window.close())
        self.assertIn("正在退出房间", window._delivery_guidance(window.simulation, None, None, None)[0])
        self.assertFalse(window.close())
        peer.leave.assert_called_once_with()
        QTest.keyClick(window, Qt.Key.Key_P)
        peer.request_action.assert_not_called()
        peer.submit_input.assert_called_once_with(MountainDriveInput(0, 1, 0))
        session._poll()
        self.assertTrue(window.isVisible())
        peer.close.assert_not_called()

        peer.left_voluntarily.set()
        session._poll()
        self.assertIsNone(session.window)
        returned.assert_called_once_with()
        peer.close.assert_called_once_with(wait=False, keep_room=True)
        self.assertIn(peer.room, session._retired_rooms)

    def test_host_can_return_to_the_retained_room_with_the_original_seat(self):
        session, peer, window = self._room_window(hosted=True)
        window.close()
        peer.left_voluntarily.set()
        session._poll()
        session._profile = Mock()
        session._login = Mock(username="driver-a")
        session._show_room()
        buttons = [button for button in session.dialog.findChildren(QPushButton)
                   if button.isVisible() and button.text() == "返回我的房间"]
        self.assertEqual(len(buttons), 1)
        self.assertTrue(session.dialog.create_choice.isChecked())
        self.assertFalse(session.dialog.findChildren(QCheckBox))
        self.assertFalse(any(peer.config.credential in label.text() for label in session.dialog.findChildren(QLabel)))

        rejoined = Mock(room=None, host=None, done=Event(), left_voluntarily=Event(), feedback=Queue())
        rejoined.config = replace(peer.config, ca_file=peer.room.ca_file, reset_fault=False,
                                  accounts=session._profile, username=session._login.username, login=session._login)
        rejoined.consume_snapshot.return_value = peer.consume_snapshot.return_value
        with patch("rover.desktop.mountain_lan_session.DeliveryLanConnection", return_value=rejoined) as connect:
            buttons[0].click()
            connect.assert_called_once_with(rejoined.config, returning_room=peer.room)
            rejoined.start.assert_called_once_with()
        session._poll()
        self.assertIsNotNone(session.window)
        self.assertIsNone(session.invite)

        session.window.close()
        rejoined.left_voluntarily.set()
        session._poll()
        self.assertIn(peer.room, session._retired_rooms)
        peer.room.close.assert_not_called()
        session.close(wait=True)
        peer.room.close.assert_called_once_with(wait=True)

    def test_return_to_room_disappears_after_its_task_has_ended(self):
        session, peer, window = self._room_window(hosted=True)
        window.close()
        peer.left_voluntarily.set()
        session._poll()
        session._login = Mock(username="driver-a")
        session._show_room()
        button = next(button for button in session.dialog.findChildren(QPushButton) if button.text() == "返回我的房间")
        self.assertTrue(button.isVisible())

        peer.room.can_resume = False
        session._poll()

        self.assertFalse(button.isVisible())
        peer.room.close.assert_not_called()

    def test_returning_driver_waits_for_ai_to_hand_back_the_seat(self):
        session, peer, window = self._room_window()
        peer.consume_snapshot.return_value["controls"]["A"] = {"connected": True, "left": True, "ai": True}
        session._poll()
        QTest.keyClick(window, Qt.Key.Key_P)
        peer.request_action.assert_not_called()
        self.assertEqual(window._delivery_guidance(window.simulation, None, None, None)[0], "正在交还驾驶权")
        self.assertEqual(peer.submit_input.call_args.args[0], MountainDriveInput(0, 1, 0))

        peer.consume_snapshot.return_value["controls"]["A"].update(left=False, ai=False)
        session._poll()
        QTest.keyClick(window, Qt.Key.Key_P)
        peer.request_action.assert_called_once_with("park")

    def test_unconfirmed_leave_times_out_and_returns_to_lobby(self):
        session, peer, window = self._room_window()
        returned = Mock()
        session.finished.connect(returned)
        with patch("rover.desktop.mountain_lan_session.monotonic", return_value=10.0) as clock:
            self.assertFalse(window.close())
            clock.return_value = 20.0
            with patch("rover.desktop.mountain_lan_session.QMessageBox") as warning:
                session._poll()
                warning.return_value.open.assert_called_once_with()
        returned.assert_called_once_with()
        peer.close.assert_called_once_with(wait=False, keep_room=False)
        self.assertIsNone(session.window)

    def test_interrupted_window_can_close_without_claiming_a_voluntary_exit(self):
        session, peer, window = self._room_window()
        peer.done.set()
        peer.error = "房间连接已中断。"
        peer.consume_snapshot.return_value = None
        session._poll()
        guidance = window._delivery_guidance(window.simulation, None, None, None)
        self.assertIn("连接已中断", guidance[0])
        self.assertNotIn("连接已中断", guidance[1])
        self.assertTrue(window.close())
        self.app.processEvents()
        peer.leave.assert_not_called()

    def test_interrupted_host_window_leaves_started_room_online_without_handoff(self):
        session, peer, window = self._room_window(hosted=True)
        peer.done.set()
        peer.error = "房间连接已中断。"
        peer.consume_snapshot.return_value = None
        session._poll()

        self.assertTrue(window.close())
        self.app.processEvents()

        self.assertIsNone(session.window)
        peer.leave.assert_not_called()
        peer.close.assert_called_once_with(wait=False, keep_room=True)
        self.assertIn(peer.room, session._retired_rooms)

    def test_peer_voluntary_exit_reports_ai_separately_from_disconnect(self):
        session, peer, window = self._room_window()
        control = peer.consume_snapshot.return_value["controls"]["B"]
        control.update(connected=False, ai=False, left=False)
        session._poll()
        self.assertIn("连接已中断", window.windowTitle())
        self.assertIsNone(window.simulation.ai_truck)

        control.update(ai=True, left=True)
        session._poll()
        self.assertIn("队友已退出", window.windowTitle())
        self.assertIn("AI 接管", window.notice)
        self.assertEqual(window.simulation.ai_truck, "B")

    @staticmethod
    def _hud_lines(window):
        with patch.object(window, "_text") as text:
            window._draw_transport_hud(Mock(), window.simulation)
        return [call.args[3] for call in text.call_args_list]

    def test_hud_distinguishes_waiting_disconnect_fault_and_recovery_over_parked_snapshot(self):
        session, link, window = self._room_window(elapsed_s=0)
        view = link.consume_snapshot.return_value
        self.assertIn("B 车未入场", self._hud_lines(window))
        view["state"]["elapsed_s"] = 1.0
        other = view["controls"]["B"]
        other.update(connected=True)
        session._poll()
        self.assertIn("B 车已驻车 · 待会车", self._hud_lines(window))
        other.update(connected=False, fault_latched=True)
        session._poll()
        window.notice_until = 0.0  # The permanent teammate row must survive the temporary notice.
        self.assertIn("B 车已断线", self._hud_lines(window))
        other.update(connected=True)
        session._poll()
        self.assertIn("B 车控制中断", self._hud_lines(window))
        other.update(connected=False, left=True, ai=True)
        session._poll()
        self.assertIn("B 车 AI 驾驶 · 待会车", self._hud_lines(window))
        other.update(connected=True, left=False, ai=False, fault_latched=False)
        session._poll()
        labels = self._hud_lines(window)
        self.assertIn("B 车已驻车 · 待会车", labels)
        self.assertFalse(any("已退出" in line for line in labels))
        self.assertFalse(window.reconnect_button.isVisible())

    def test_hud_own_interruption_hides_stale_motion_and_peer_until_recovered(self):
        session, link, window = self._room_window()
        link.done.set()
        link.error = "连接中断"
        link.consume_snapshot.return_value = None
        session._poll()
        labels = self._hud_lines(window)
        self.assertIn("暂无数据", labels)
        self.assertIn("控制中断", labels)
        self.assertNotIn("驻车制动", labels)
        self.assertNotIn("00.0", labels)
        self.assertNotIn("B 车已驻车 · 待会车", labels)
        self.assertEqual(window.reconnect_button.text(), "重连本局")
        link.reset_required = True
        session._poll()
        labels = self._hud_lines(window)
        self.assertIn("本车已保护停车", labels)
        self.assertIn("保护停车", labels)
        self.assertEqual(window.reconnect_button.text(), "复位并重连")

    def test_both_voluntary_exits_show_the_authoritative_failure_reason(self):
        session, peer, window = self._room_window()
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.leave_delivery_seat("A")
        authoritative.leave_delivery_seat("B")
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative),
            "controls": {"B": {"connected": False, "left": True, "ai": False}},
        }

        session._poll()

        self.assertFalse(window.simulation.delivery_result.succeeded)
        labels = [label.text() for label in session.result.findChildren(QLabel)]
        self.assertIn("运输失败", labels)
        self.assertIn("失败原因：两名驾驶员均已退出房间", labels)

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
