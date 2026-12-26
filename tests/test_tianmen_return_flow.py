"""Room return is scoped to one lobby process, account profile and driver."""

from dataclasses import replace
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QMessageBox

from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountProfile, TianmenLogin
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from tests.qt_fixture import dispose_widget


_UI = "rover.desktop.mountain_lan_session"


class TestReturnFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(dispose_widget, self.launcher)
        self.settings = Mock()
        self.settings.value.return_value = ""
        self.enterContext(patch(f"{_UI}.QSettings", return_value=self.settings))
        self.enterContext(patch(f"{_UI}.QStandardPaths.writableLocation", return_value=str(self.folder)))
        self.enterContext(patch(f"{_UI}.probe_tianmen_account", create=True))
        self.profile = Mock(host="127.0.0.1", port=19476)
        self.source = self.enterContext(patch(f"{_UI}.TianmenAccountProfile.from_environment", return_value=self.profile))
        self.enterContext(patch(f"{_UI}.local_ipv4_addresses", return_value=[]))
        self.driver = Mock(ready=True, done=Event(), acknowledged=False, error=None)
        self.enterContext(patch("rover.desktop.tianmen_ue_lan.DeliveryLanUE", return_value=self.driver))
        self.enterContext(patch("rover.desktop.tianmen_ue_process.resolve_ue_game", return_value=Path("test.exe")))
        self.connect = self.enterContext(patch(f"{_UI}.DeliveryLanConnection", side_effect=self._connection))
        self.session = DeliveryLanSession(self.launcher, "software")
        self.addCleanup(self.session.close, wait=True, notify=False)
        self.login = TianmenLogin("local_driver", "test-session")
        self.session._login = self.login
        self.session._profile = self.profile
        _, self.sim = build_delivery("short", ai_truck=None)
        self.sim.elapsed_s = 2.0

    def _connection(self, config, host=None, *, returning_room=None):
        room = Mock(can_resume=True, done=Event(), ca_file=self.folder / "ca.pem") if host else None
        peer = Mock(room=room, host=host, done=Event(), feedback=Queue(), left_voluntarily=Event(),
                    config=replace(config, login=None), login_expired=False, leave_snapshot=None)
        peer.consume_snapshot.side_effect = lambda: {
            "state": encode_delivery_snapshot(self.sim),
            "controls": {seat: {"connected": True, "receiving": True} for seat in "AB"},
        }
        return peer

    def _enter_ue(self, *, hosting=False):
        self.session.open()
        dialog = self.session.dialog
        self.assertEqual(dialog.renderer_input.currentData(), "pyside6")
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("ue5"))
        if hosting:
            dialog.host_address.setEditText("127.0.0.1")
            dialog.confirm_button.click()
        else:
            dialog.join_choice.click()
            path = self.folder / "guest.rover-room"
            invitation = DeliveryRoomInvite("127.0.0.1", 19477, "B", "test-invite",
                                            "-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----\n")
            invitation.save(path)
            with patch(f"{_UI}.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                dialog.invite_picker.click()
            self.assertFalse(dialog.findChildren(QCheckBox))
            dialog.confirm_button.click()
            path.unlink()
        self.session._poll()
        if hosting:
            self.app.processEvents()
            self.session.invite.accept()
            self.session._poll()
        self.driver.start.assert_called()

    def _leave(self):
        peer = self.session.connection
        self.session.window.close()
        peer.left_voluntarily.set()
        self.session._poll()
        self.assertIsNone(self.session.window)
        return peer

    def test_host_return_uses_the_existing_room_and_ue_renderer(self):
        self._enter_ue(hosting=True)
        peer = self._leave()
        self.session.open()
        dialog = self.session.dialog
        self.assertTrue(dialog.return_button.isVisible())
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")
        dialog.return_button.click()
        self.assertIs(self.session._current_host_room(), peer.room)
        self.assertIs(self.connect.call_args.kwargs["returning_room"], peer.room)
        self.assertIsNotNone(self.session._ue_game)
        self.assertEqual(self.session.connection.config.ca_file, peer.room.ca_file)
        self.assertIsNone(self.session.connection.host)

    def test_owner_can_confirm_close_from_lobby_after_leaving_an_interrupted_room(self):
        self._enter_ue(hosting=True)
        room = self._leave().room
        room.lan_available = False
        self.session.open()
        dialog = self.session.dialog
        self.assertTrue(dialog.close_room_button.isVisible())
        dialog.close_room_button.click()
        confirm = dialog.findChild(QMessageBox)
        self.assertIsNotNone(confirm)
        confirm.button(QMessageBox.StandardButton.Cancel).click()
        self.assertTrue(dialog.return_button.isVisible())
        room.close.assert_not_called()
        dialog.close_room_button.click()
        confirm = next(box for box in dialog.findChildren(QMessageBox) if box.isVisible())
        # The room stops accepting returns as soon as shutdown is requested.
        room.close.side_effect = lambda: setattr(room, "can_resume", False)
        confirm.button(QMessageBox.StandardButton.Yes).click()
        room.close.assert_called_once_with()
        self.assertFalse(dialog.return_button.isVisible())
        self.assertFalse(dialog.close_room_button.isVisible())
        self.assertIn(room, self.session._retired_rooms)
        room.done.set()
        room.archive_warning = None
        self.session._poll()
        self.assertNotIn(room, self.session._retired_rooms)
        self.assertIn("已关闭", dialog.error.text())

    def test_guest_and_stale_owner_confirmation_cannot_close_a_room(self):
        self._enter_ue()
        self._leave()
        self.session.open()
        dialog = self.session.dialog
        self.assertFalse(dialog.close_room_button.isVisible())
        dialog.create_choice.click()
        dialog.host_address.setEditText("127.0.0.1")
        dialog.confirm_button.click()
        self.session._poll()
        self.app.processEvents()
        self.session.invite.accept()
        self.session._poll()
        room = self._leave().room
        self.session.open()
        dialog = self.session.dialog
        dialog.close_room_button.click()
        confirm = dialog.findChild(QMessageBox)
        room.can_resume = False
        self.session._refresh_return_rooms()
        self.assertIsNone(dialog.selected_return().room)
        self.assertFalse(dialog.close_room_button.isVisible())
        confirm.button(QMessageBox.StandardButton.Yes).click()
        room.close.assert_not_called()

    def test_cancelling_pending_host_return_does_not_close_teammates_room(self):
        self._enter_ue(hosting=True)
        room = self._leave().room
        self.session.open()
        self.session.dialog.return_button.click()
        self.session.dialog.reject()
        room.close.assert_not_called()
        self.session.open()
        self.assertTrue(self.session.dialog.return_button.isVisible())
        self.assertEqual(self.session.dialog.renderer_input.currentData(), "ue5")

    def test_invitation_survives_a_leave_but_never_replays_login_or_reset(self):
        self._enter_ue()
        # A real latch was confirmed on the last transport. Its authorization
        # must not be remembered alongside the invitation for the next return.
        initial = self.session.connection
        initial.reset_required = True
        initial.done.set()
        initial.error = "本车已保护停车"
        self.session._poll()
        self.session.window.reconnect_button.click()
        self.session._poll()
        self.assertFalse(self.session.window.connection_error)
        previous = self._leave().config
        self.assertTrue(previous.reset_fault)
        login = TianmenLogin(self.login.username, "renewed")
        self.session._login = login
        self.session.open()
        dialog = self.session.dialog
        self.assertTrue(dialog.return_button.isVisible())
        self.assertTrue(dialog.join_choice.isChecked())
        self.assertIn("返回上次房间", dialog.details.text())
        self.assertIn("B 车", dialog.return_room.currentText())
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")
        self.assertFalse(dialog.findChildren(QCheckBox))
        self.assertIsNone(self.session.connection)
        self.assertFalse(any(previous.credential in label.text() for label in dialog.findChildren(QLabel)))
        self.settings.setValue.assert_not_called()
        dialog.return_button.click()
        self.connect.assert_called_with(replace(previous, reset_fault=False, login=login))
        self.assertIsNotNone(self.session._ue_game)
        self.session._poll()
        self.assertEqual(self.driver.start.call_count, 2)

    def test_multiple_rooms_keep_independent_renderer_without_a_reset_preference(self):
        self._enter_ue()
        self._leave()
        self.session.open()
        dialog = self.session.dialog
        dialog.create_choice.click()
        dialog.host_address.setEditText("127.0.0.1")
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("pyside6"))
        dialog.confirm_button.click()
        self.session._poll()
        self.app.processEvents()
        self.session.invite.accept()
        self.session._poll()
        room = self._leave().room
        self.session.open()
        dialog = self.session.dialog
        self.assertEqual(dialog.return_room.count(), 2)
        self.assertEqual(dialog.renderer_input.currentData(), "pyside6")
        dialog.return_room.setCurrentIndex(1)
        self.assertFalse(dialog.findChildren(QCheckBox))
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("pyside6"))
        room.done.set()
        self.session._refresh_return_rooms()
        self.assertEqual(dialog.return_room.count(), 1)
        self.assertEqual(dialog.renderer_input.currentData(), "pyside6")

    def test_guest_return_uses_lightweight_and_waits_for_confirmed_fault_before_offering_reset(self):
        self._enter_ue()
        self.session.connection.done.set()
        self.session._connection_failed("测试断网")
        self.session.window.close()
        self.app.processEvents()
        self.session.open()
        dialog = self.session.dialog
        self.assertTrue(dialog.return_button.isVisible())
        self.assertEqual(dialog.renderer_input.currentData(), "ue5")
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("pyside6"))
        dialog.return_button.click()
        first = self.session.connection
        self.assertFalse(first.config.reset_fault)
        self.assertIsNone(self.session._ue_game)
        first.consume_snapshot.side_effect = None
        first.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(self.sim),
            "controls": {"A": {"connected": True}, "B": {
                "connected": True, "receiving": False, "fault_latched": True,
            }},
        }
        self.session._poll()
        self.assertEqual(self.driver.start.call_count, 1)
        first.done.set()
        self.session._poll()
        window = self.session.window
        self.assertTrue(window.isVisible())
        self.assertEqual(window.reconnect_button.text(), "复位并重连")
        self.assertEqual(self.connect.call_count, 2)
        first.leave.assert_not_called()
        window.reconnect_button.click()
        self.assertTrue(self.session.connection.config.reset_fault)
        self.assertIs(self.session.window, window)
        self.assertEqual(self.connect.call_count, 3)

    def test_return_is_scoped_to_original_account_and_service_and_dropped_at_shutdown(self):
        self._enter_ue()
        self._leave()
        for profile, login in ((self.profile, TianmenLogin("another", "new")),
                               (Mock(host=self.profile.host, port=self.profile.port), self.login)):
            self.session._profile, self.session._login = profile, login
            self.session._show_room()
            self.assertFalse(self.session.dialog.return_button.isVisible())
            self.assertEqual(self.session.dialog.renderer_input.currentData(), "pyside6")
            self.session.close(notify=False)
        self.session._profile, self.session._login = self.profile, self.login
        self.session.open()
        self.assertTrue(self.session.dialog.return_button.isVisible())
        self.session.close(notify=False, wait=True)
        self.session._profile, self.session._login = self.profile, self.login
        self.session.open()
        self.assertFalse(self.session.dialog.return_button.isVisible())

    def test_settlement_drops_saved_guest_return(self):
        self._enter_ue()
        self._leave()
        self.session.open()
        self.assertTrue(self.session.dialog.return_button.isVisible())
        self.session.dialog.return_button.click()
        self.session._poll()
        self.sim.leave_delivery_seat("A")
        self.sim.leave_delivery_seat("B")
        self.session._poll()
        self.session.result.lobby_button.click()
        self.session.open()
        self.assertFalse(self.session.dialog.return_button.isVisible())
        self.assertEqual(self.session.dialog.renderer_input.currentData(), "pyside6")

    def test_selected_profile_survives_disappearing_import_file_but_not_a_changed_service(self):
        path = self.folder / "account.json"
        ca = (ensure_vehicle_certificate(self.folder / "tls", "127.0.0.1") / "ca.pem").read_text("ascii")
        profile = TianmenAccountProfile("127.0.0.1", 19476, ca)
        path.write_text(profile.to_json(), encoding="utf-8")
        self.session._login = None
        self.session.open()
        with patch(f"{_UI}.QFileDialog.getOpenFileName", return_value=(str(path), "")):
            self.session.login_dialog.profile_button.click()
        path.unlink()
        self.session.close(notify=False)
        self.session._login = self.login
        self.session.open()
        self.assertIsNotNone(self.session.dialog)
        self.assertIs(self.session._login, self.login)
        self.session.close(notify=False)
        other = replace(profile, port=19477)
        self.session._servers.remember(other)
        self.session.open()
        self.assertIsNone(self.session._login)
        self.assertEqual(self.session.login_dialog.profile, other)

    def test_legacy_profile_is_migrated_once_and_invalid_internal_edits_require_import(self):
        path = self.folder / "configured.json"
        ca = (ensure_vehicle_certificate(self.folder / "tls", "127.0.0.1") / "ca.pem").read_text("ascii")
        profile = TianmenAccountProfile("127.0.0.1", 19476, ca)
        path.write_text(profile.to_json(), encoding="utf-8")
        self.session._profile = profile
        self.source.return_value = None
        self.settings.value.return_value = str(path)
        self.session.open()
        self.assertEqual(self.session._servers.entries(), [profile])
        self.session.close(notify=False)
        path.unlink()
        self.session.open()
        self.assertIsNotNone(self.session.dialog)
        self.session.close(notify=False)
        next(self.folder.rglob("tianmen-servers.json")).write_text("{}", encoding="utf-8")
        self.session.open()
        self.assertIsNone(self.session._login)
        self.assertFalse(self.session.login_dialog.login_button.isEnabled())
        self.assertIn("重新导入", self.session.login_dialog.status.text())
