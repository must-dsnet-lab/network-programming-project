"""Drive real lobby widgets with in-memory stand-ins for UE and room sockets."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
from queue import Queue
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel

from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_delivery_session import DeliverySession
from rover.desktop.mountain_lan_client import DeliveryLanConfig
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from tests.qt_fixture import dispose_widget


class TestUEMultiplayerUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _wait(self, condition):
        deadline = monotonic() + 3
        while not condition() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(condition())

    def _dual(self, runner):
        self.enterContext(patch("rover.desktop.tianmen_ue_dual.run_ue_dual", runner))
        self.history = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite3"
        self.session = DeliverySession(self.app, animate=False, history_path=self.history, ue_runner=Mock())
        self.addCleanup(self.session.dispose)
        lobby = self.session.launcher
        lobby.show()
        self.assertGreaterEqual(lobby.ue_role_input.findData("AB"), 0)
        lobby.ue_role_input.setCurrentIndex(lobby.ue_role_input.findData("AB"))
        lobby.ue_route_input.setCurrentIndex(lobby.ue_route_input.findData("medium"))
        lobby.ue_difficulty_input.setCurrentIndex(lobby.ue_difficulty_input.findData("hard"))
        self.assertIn("双窗", lobby.ue_button.text())
        lobby.ue_button.click()
        return lobby

    def test_dual_retries_share_settings_and_write_one_two_human_record_per_round(self):
        attempts = []

        def run(stop, *, route, difficulty):
            attempts.append((route, difficulty, get_ident(), stop))
            return DeliveryResult("中途", True, 90.0, 1.0, tuple(
                DeliveryVehicleResult(seat, True, 0, 100.0) for seat in "AB"
            ))

        lobby = self._dual(run)
        hints = " ".join(item.text() for item in lobby.findChildren(QLabel) if item.isVisible())
        for phrase in ("A 车", "B 车", "切换", "困难难度"):
            self.assertIn(phrase, hints)
        self.assertNotIn("AI", hints)
        for i in range(2):
            self._wait(lambda: self.session.result_dialog and self.session.history_status.startswith("已保存"))
            dialog = self.session.result_dialog
            summary = " ".join(item.text() for item in dialog.findChildren(QLabel))
            self.assertIn("双窗", summary)
            self.assertNotIn("AI", summary)
            (dialog.retry_button if not i else dialog.lobby_button).click()
        self.assertTrue(lobby.ue_button.isVisible())
        self.assertEqual(lobby.ue_role_input.currentData(), "AB")
        self.assertEqual([attempt[:2] for attempt in attempts], [("medium", "hard")] * 2)
        self.assertTrue(all(attempt[2] != get_ident() for attempt in attempts))
        self.assertIsNot(attempts[0][-1], attempts[1][-1])
        with closing(sqlite3.connect(self.history)) as db:
            self.assertEqual(db.execute(
                "SELECT seat, driver_kind, COUNT(*) FROM local_match_vehicles GROUP BY 1,2 ORDER BY 1"
            ).fetchall(), [("A", "human", 2), ("B", "human", 2)])

    def test_dual_launch_error_then_cancel_does_not_save_history(self):
        def run(stop, **_):
            if not stop.wait(2):
                raise AssertionError("Lobby did not signal stop")

        runner = Mock(side_effect=RuntimeError("双窗启动失败"))
        lobby = self._dual(runner)
        self._wait(lobby.ue_button.isVisible)
        self.assertIn("双窗启动失败", lobby.ue_error.text())
        runner.side_effect = run
        lobby.ue_button.click()
        lobby.ue_stop_button.click()
        self._wait(lobby.ue_button.isVisible)
        self.assertIsNone(self.session.result_dialog)
        self.assertFalse(self.history.exists())

    def _lan(self, *, immersive=False):
        self.driver = Mock(ready=False, done=Event(), acknowledged=False, error=None)
        self.factory = Mock(return_value=self.driver)
        self.enterContext(patch("rover.desktop.tianmen_ue_lan.DeliveryLanUE", self.factory))
        self.game = self.enterContext(patch("rover.desktop.tianmen_ue_process.resolve_ue_game",
                                            return_value=Path("test-game.exe")))
        self.connect = self.enterContext(patch("rover.desktop.mountain_lan_session.DeliveryLanConnection"))
        self.enterContext(patch("rover.desktop.mountain_lan_session._RemoteWindow.__init__",
                                side_effect=AssertionError("Unexpected second renderer")))
        if immersive:
            from rover.desktop.tianmen_menu import TransportMenu
            launcher = TransportMenu(DELIVERY_ROUTES, "ue5")
            self.enterContext(patch.object(launcher.backdrop, "start"))
            launcher.showFullScreen()
            launcher._finish_intro()
        else:
            launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        session = DeliveryLanSession(launcher, "software")
        self.addCleanup(dispose_widget, launcher)
        self.addCleanup(session.close, notify=False)
        session._login, session._profile = Mock(username="driver"), Mock()
        session._show_room()
        dialog = session.dialog
        self.assertEqual(dialog.renderer_input.currentData(), "ue5" if immersive else "pyside6")
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("ue5"))
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")
        self.config = DeliveryLanConfig("127.0.0.1", 19477, "B", None, "test")
        _, self.authority = build_delivery("medium", difficulty="hard", ai_truck=None)
        self.authority.elapsed_s = 2.5
        self.view = {"state": encode_delivery_snapshot(self.authority),
                     "controls": {"A": {"connected": True}, "B": {"connected": True, "receiving": True}}}
        self.connect.side_effect = lambda config, host=None, returning_room=None: Mock(
            room=None, host=host, config=config, done=Event(), left_voluntarily=Event(), feedback=Queue(),
            consume_snapshot=Mock(return_value=self.view),
        )
        return session

    def _disconnect_local_host(self, *, started=True):
        session = self._lan()
        self.driver.ready = True
        if not started:
            self.authority.elapsed_s = 0.0
            self.view["state"] = encode_delivery_snapshot(self.authority)
            self.view["controls"]["A"] = {"connected": False}
        config = replace(self.config, host="192.168.1.77")
        session._start_connection(config)
        link = session.connection
        binding = Mock(address=config.host)
        room = Mock(can_resume=True, ca_file=Path("test.pem"), done=Event(), lan_available=True,
                    host_reset_required=False)
        room.set_lan_available.side_effect = lambda value: setattr(room, "lan_available", value)
        session._active_room = room
        addresses = self.enterContext(patch("rover.desktop.mountain_lan_session.local_ipv4_addresses",
                                            return_value=[binding]))
        self.enterContext(patch.object(session, "_poll_host_lan"))
        session._poll()
        addresses.return_value = []
        session._check_host_lan()
        self.driver.set_room_prompt.assert_called_with("host_offline")
        self.assertFalse(session.window.reconnect_button.isEnabled())
        self.assertEqual(session.window.reconnect_button.text(), "重连本局")
        link.done.set()
        addresses.return_value = [binding]
        return session, room, link

    def test_host_losing_address_before_start_retries_without_reset(self):
        session, room, link = self._disconnect_local_host(started=False)
        session._check_host_lan()
        self.driver.set_room_prompt.assert_called_with("host_retry")
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        self.assertIs(session.connection, link)
        self.driver.take_room_action.return_value = "reconnect"
        session._poll()
        self.assertIsNot(session.connection, link)
        self.assertFalse(session.connection.config.reset_fault)
        self.assertIs(session._active_room, room)
        self.assertIs(self.connect.call_args.kwargs["returning_room"], room)

    def test_protected_host_gets_recovery_on_restoring_lan_without_first_retry(self):
        session, room, link = self._disconnect_local_host()
        room.host_reset_required = True
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        self.driver.set_room_prompt.assert_called_with("host_offline")
        self.assertFalse(session.window.reconnect_button.isEnabled())
        self.assertIs(session.connection, link)
        session._check_host_lan()
        self.driver.set_room_prompt.assert_called_with("reset_required")
        self.assertEqual(session.window.reconnect_button.text(), "复位并重连")
        self.driver.take_room_action.return_value = "reconnect"
        session._poll()
        self.assertIs(session.connection, link)
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        self.assertTrue(session.connection.config.reset_fault)
        self.assertIs(self.connect.call_args.kwargs["returning_room"], room)
        self.assertEqual(self.connect.call_count, 2)

    def test_host_rechecks_the_latch_at_confirmation_even_between_ui_polls(self):
        session, room, link = self._disconnect_local_host()
        session._check_host_lan()
        self.assertEqual(session.window.room_prompt, "host_retry")
        room.host_reset_required = True
        session._reconnect_current("reconnect")
        self.assertIs(session.connection, link)
        self.assertEqual(session.window.room_prompt, "reset_required")
        room.host_reset_required = False
        session._reconnect_current("recover")
        self.assertIs(session.connection, link)
        self.assertEqual(session.window.room_prompt, "host_retry")

    def test_host_pause_then_both_offline_arms_brakes_and_reuses_live_guest_window(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        self.view["pause_reason"] = "host_network_unavailable"
        self.view["controls"]["B"].update(receiving=False)
        self.view["controls"]["A"].update(receiving=False, fault_latched=True)
        session._poll()
        first.done.set()
        session._poll()
        self.driver.set_room_prompt.assert_called_with("host_retry")
        self.assertEqual(session.window.reconnect_button.text(), "重连本局")
        self.driver.take_room_action.return_value = "reconnect"
        session._poll()
        second = session.connection
        self.assertFalse(second.config.reset_fault)
        self.view["pause_reason"] = "drivers_disconnected"
        session._poll()
        self.driver.update.assert_called_with(session.window.simulation, second, status="both_offline", fresh=True)
        second.activate_input.assert_called_once()
        self.view["pause_reason"] = None
        self.view["controls"]["B"].update(receiving=True)
        session._poll()
        self.assertEqual(self.factory.call_count, 1)
        self.assertFalse(session.window.connection_error)
        self.driver.update.assert_called_with(session.window.simulation, second, status="", fresh=True)
        self.driver.set_peer_state.assert_called_with("protected")

    def test_host_rejection_without_a_snapshot_displays_retry_and_keeps_reset_hidden(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        first.consume_snapshot.return_value = None
        first.host_network_unavailable = True
        first.error = "房主网络已中断"
        first.done.set()
        session._poll()
        self.driver.set_room_prompt.assert_called_with("host_retry")
        self.assertEqual(session.window.reconnect_button.text(), "重连本局")

    def test_recovery_requires_actual_latch_and_fresh_consent_after_failed_attempt(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        self.view["controls"]["B"].update(receiving=False, fault_latched=True)
        session._poll()
        first.done.set()
        session._poll()
        self.driver.set_room_prompt.assert_called_with("reset_required")
        self.assertEqual(session.window.reconnect_button.text(), "复位并重连")
        self.assertTrue(session.window.reconnect_button.isEnabled())
        self.assertFalse(session.window.reconnect_panel.findChildren(QCheckBox))
        self.driver.take_room_action.return_value = "reconnect"
        session._poll()
        self.assertIs(session.connection, first)
        first.leave.assert_not_called()
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        second = session.connection
        self.assertTrue(second.config.reset_fault)
        self.assertFalse(session.window.reconnect_button.isEnabled())
        second.consume_snapshot.return_value = None
        second.done.set()
        second.error = "通信超时"
        session._poll()
        self.driver.set_room_prompt.assert_called_with("reconnecting")
        self.assertEqual(session.window.reconnect_button.text(), "重连本局")
        session.window.reconnect_button.click()
        self.assertFalse(session.connection.config.reset_fault)

    def test_first_join_drops_preset_and_recovery_cannot_authorize_another_prompt(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(replace(self.config, reset_fault=True))
        first = session.connection
        self.assertFalse(first.config.reset_fault)
        self.view["controls"]["B"].update(receiving=False, fault_latched=True)
        session._poll()
        first.done.set()
        session._poll()
        self.assertEqual(session.window.room_prompt, "reset_required")
        self.driver.set_room_prompt.assert_called_with("reset_required")
        first.activate_input.assert_not_called()
        self.assertIs(session.connection, first)
        session._reconnect_current()
        self.assertIs(session.connection, first)  # Invoking a routine retry never implies consent.
        session.window.reconnect_button.click()
        session.window.reconnect_button.click()
        self.assertEqual(self.connect.call_count, 2)
        self.assertTrue(session.connection.config.reset_fault)

    def test_host_pause_on_first_frame_retains_the_requested_cab_and_disallows_reset(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        first = session.connection
        self.view["controls"]["B"].update(receiving=False)
        self.view["pause_reason"] = "host_network_unavailable"
        session._poll()
        first.done.set()
        session._poll()
        self.assertIs(session.window.driver, self.driver)
        self.driver.set_room_prompt.assert_called_with("host_retry")
        first.activate_input.assert_not_called()
        first.leave.assert_not_called()
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        self.assertIs(session.connection, first)

    def test_reset_requires_new_confirmation_after_login(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        first.consume_snapshot.return_value = None
        first.reset_required = True
        first.done.set()
        first.error = "本车已保护停车"
        session._poll()
        login, session._login = session._login, None
        session.window.reconnect_button.click()
        session.login_dialog.login = login
        session.login_dialog.accept()
        self.assertIs(session.connection, first)
        self.assertEqual(session.window.room_prompt, "reset_required")
        session.window.reconnect_button.click()
        self.assertIsNot(session.connection, first)
        self.assertTrue(session.connection.config.reset_fault)

    def test_button_pressed_for_normal_retry_cannot_turn_into_a_reset_on_release(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        first.consume_snapshot.return_value = None
        first.error = "通信超时"
        first.done.set()
        session._poll()
        button = session.window.reconnect_button
        self.assertEqual(button.text(), "重连本局")
        button.pressed.emit()
        first.reset_required = True
        session._poll()
        self.assertEqual(button.text(), "复位并重连")
        button.clicked.emit()
        self.assertIs(session.connection, first)
        button.click()
        self.assertTrue(session.connection.config.reset_fault)

    def test_cab_reconnect_uses_the_same_game_and_only_resets_on_explicit_recovery(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        first = session.connection
        self.view["controls"]["A"].update(connected=False, fault_latched=True)
        session._poll()
        self.driver.set_peer_state.assert_called_with("offline")
        first.done.set()
        first.error = "连接中断"
        session._poll()
        self.driver.take_room_action.return_value = "reconnect"
        session._poll()
        second = session.connection
        self.assertIsNot(first, second)
        self.assertFalse(second.config.reset_fault)
        second.consume_snapshot.return_value = None
        second.done.set()
        second.error = "本车已保护停车。"
        second.reset_required = True
        session._poll()
        self.driver.take_room_action.return_value = "recover"
        session._poll()
        self.assertIsNot(session.connection, second)
        self.assertTrue(session.connection.config.reset_fault)
        session._poll()
        self.assertFalse(session.window.connection_error)
        self.assertEqual(self.factory.call_count, 1)

    def test_esc_while_offline_returns_without_turning_an_outage_into_a_leave(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        link = session.connection
        link.done.set()
        link.error = None
        session._poll()
        self.assertTrue(session.window.isVisible())
        self.assertNotIn("返回大厅", session.window.status.text())
        self.assertTrue(session.window.reconnect_button.isEnabled())
        link.leave.assert_not_called()
        self.driver.done.set()
        session._poll()
        self.app.processEvents()
        self.assertIsNone(session.window)
        link.leave.assert_not_called()

    def test_missing_game_does_not_open_room_and_preserves_join_form(self):
        session = self._lan()
        dialog = session.dialog
        dialog.join_choice.click()
        dialog.join_method.setCurrentIndex(dialog.join_method.findData("manual"))
        dialog.room_address.setText("127.0.0.1")
        self.game.side_effect = RuntimeError("请安装 UE5 联机包")
        session._start_connection(self.config)
        self.game.assert_called_once_with(shared=True)
        self.connect.assert_not_called()
        self.assertIn("联机包", dialog.error.text())
        self.assertTrue(dialog.confirm_button.isEnabled())
        self.assertEqual(dialog.room_address.text(), "127.0.0.1")
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")

    def test_guest_only_arms_when_ready_and_reuses_driver_after_network_reconnection(self):
        session = self._lan()
        session._start_connection(self.config)
        first = session.connection
        session._poll()
        self.driver.start.assert_called_once()
        first.activate_input.assert_not_called()
        self.assertEqual(self.factory.call_args.args, ("B",))
        self.assertEqual(self.factory.call_args.kwargs["route"], "medium")
        self.assertEqual(self.factory.call_args.kwargs["difficulty"], "hard")
        self.driver.ready = True
        session._poll()
        first.activate_input.assert_called_once()
        self.driver.update.assert_called_with(session.window.simulation, first, status="", fresh=True)
        first.consume_snapshot.return_value = None
        session._poll()
        self.driver.update.assert_called_with(session.window.simulation, first, status="", fresh=False)
        self.driver.pause.reset_mock()
        first.done.set()
        first.error = "测试断线"
        session._poll()
        self.driver.pause.assert_called()
        self.assertTrue(session.window.reconnect_button.isEnabled())
        self.assertEqual(session.window.reconnect_button.text(), "重连本局")
        session.window.reconnect_button.click()
        second = session.connection
        self.assertIsNot(first, second)
        self.assertFalse(second.config.reset_fault)
        session._poll()
        self.driver.update.assert_called_with(session.window.simulation, second, status="", fresh=True)
        self.assertEqual(self.factory.call_count, 1)
        self.assertFalse(session.window.reconnect_button.isVisible())
        self.driver.done.set()
        session._poll()
        second.leave.assert_called_once()
        second.left_voluntarily.set()
        session._poll()
        self.assertIsNone(session.window)
        self.driver.close.assert_called_once()

    def test_immersive_invite_stays_in_single_fullscreen_until_entering_cab(self):
        from PySide6.QtWidgets import QPushButton
        session = self._lan(immersive=True)
        session._start_connection(self.config, host=Mock(guest_credential="test-only"))
        session._poll()
        self.app.processEvents()
        self.assertTrue(session.launcher.isFullScreen() and session.launcher.isVisible())
        self.assertIs(session.invite.window(), session.launcher)
        self.assertFalse(session.window.isVisible())
        self.assertTrue(session.invite.isVisible())
        self.driver.start.assert_not_called()
        session.invite.findChild(QPushButton, "manualToggle").click()
        self.assertTrue(session.invite.findChild(QLabel, "manualDetails").isVisible())
        session.invite.findChild(QPushButton, "primary").click()
        session._poll()
        self.assertFalse(session.launcher.isVisible() or session.window.isVisible())
        self.driver.start.assert_called_once()
        self.driver.ready = True
        self.driver.done.set()
        session._poll()
        session.connection.leave.assert_called_once()

    def test_immersive_guest_has_visible_recovery_only_when_game_launch_fails(self):
        session = self._lan(immersive=True)
        session._start_connection(self.config)
        session._poll()
        self.assertFalse(session.launcher.isVisible() or session.window.isVisible())
        self.driver.error = "测试启动失败"
        self.driver.done.set()
        session._poll()
        self.assertTrue(session.window.restart_button.isVisible())
        self.driver.done.clear()
        self.driver.error = None
        session.window.restart_button.click()
        session._poll()
        self.assertFalse(session.window.isVisible())

    def test_host_invite_gates_arming_and_terminal_result_survives_closing_game(self):
        session = self._lan()
        session._start_connection(self.config, host=Mock(guest_credential="test-only"))
        peer = session.connection
        self.driver.ready = True
        session._poll()
        self.app.processEvents()
        peer.activate_input.assert_not_called()
        self.assertTrue(session.invite.isVisible())
        session.invite.accept()
        session._poll()
        peer.activate_input.assert_called()
        self.authority.leave_delivery_seat("A")
        self.authority.leave_delivery_seat("B")
        self.view["state"] = encode_delivery_snapshot(self.authority)
        self.view["controls"]["A"].update(connected=True, fault_latched=True)
        session._poll()
        dialog = session.result
        self.assertTrue(dialog.isVisible())
        self.assertEqual(session._result_peer_status.text(), "本局已结算")
        self.driver.acknowledged = True
        self.driver.done.set()
        session._poll()
        self.assertIs(session.result, dialog)
        peer.leave.assert_not_called()
        dialog.lobby_button.click()
        self.driver.close.assert_called_once()
        self.assertIsNone(session.connection)

    def test_failed_game_can_restart_without_opening_new_room(self):
        session = self._lan()
        session._start_connection(self.config)
        session._poll()
        peer = session.connection
        peer.submit_input.reset_mock()
        self.driver.error = "测试启动失败"
        self.driver.done.set()
        session._poll()
        self.assertIn("测试启动失败", session.window.status.text())
        self.assertTrue(session.window.restart_button.isVisible())
        peer.leave.assert_not_called()
        peer.submit_input.assert_called()
        self.factory.return_value = Mock(ready=True, done=Event(), acknowledged=False, error=None)
        session.window.restart_button.click()
        session._poll()
        self.assertIs(session.connection, peer)
        self.factory.return_value.start.assert_called_once()
        peer.activate_input.assert_called()
        self.assertFalse(session.window.restart_button.isVisible())

    def test_terminal_snapshot_is_delivered_to_ue_even_if_socket_closed_at_the_same_time(self):
        session = self._lan()
        self.driver.ready = True
        session._start_connection(self.config)
        session._poll()
        self.driver.update.reset_mock()
        self.authority.leave_delivery_seat("A")
        self.authority.leave_delivery_seat("B")
        self.view["state"] = encode_delivery_snapshot(self.authority)
        session.connection.error = "房间关闭"
        session.connection.done.set()
        session._poll()
        self.driver.update.assert_called_once_with(session.window.simulation, session.connection,
                                                   status="", fresh=True)
        self.assertTrue(session.result.isVisible())
        self.assertEqual(session._result_peer_status.text(), "本局已结算")

    def test_disconnect_and_game_crash_can_both_recover_before_new_seat_is_confirmed(self):
        session = self._lan()
        session._start_connection(self.config)
        self.driver.ready = True
        session._poll()
        peer = session.connection
        peer.error = "网络连接已中断。请确认网络恢复后，手动重连原房间。" * 3
        peer.done.set()
        session._poll()
        self.app.processEvents()
        status = session.window.status
        self.assertGreaterEqual(status.height(), status.heightForWidth(status.width()))
        self.driver.error = "断线时进程退出"
        self.driver.done.set()
        self.factory.return_value = replacement = Mock(ready=True, done=Event(), acknowledged=False, error=None)
        self.view["controls"]["B"]["receiving"] = False
        session.window.reconnect_button.click()
        session._poll()
        replacement.start.assert_called_once()
        session.connection.activate_input.assert_called()
        replacement.update.assert_called_with(session.window.simulation, session.connection,
                                              status="retrying", fresh=True)
        self.view["controls"]["B"]["receiving"] = True
        session._poll()
        self.assertEqual(session.window.connection_error, "")
        replacement.update.assert_called_with(session.window.simulation, session.connection, status="", fresh=True)

    def test_adapter_refusing_wrong_seat_pauses_and_offers_reconnect(self):
        session = self._lan()
        session._start_connection(self.config)
        self.driver.ready = True
        self.driver.update.side_effect = ValueError("座位与联机房间不一致")
        session._poll()
        self.assertIn("座位", session.window.status.text())
        self.assertTrue(session.window.reconnect_button.isVisible())
        self.driver.pause.assert_called()
        session.connection.close.assert_called()
