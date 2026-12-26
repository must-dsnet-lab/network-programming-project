"""Windows room entry, public profiles and the authenticated short invitation."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, current_thread
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from rover.desktop.mountain_lan_invite import DeliveryRoomInvite
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.desktop.tianmen_account_client import AccountUnreachable, register_tianmen_account
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile, TianmenLogin, TianmenLoginExpired
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener
from tests.qt_fixture import dispose_widget
from tests.test_mountain_lan_room import _available_base_port


_UI = "rover.desktop.mountain_lan_session"


class TestTianmenQuickJoin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.root = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.certs = ensure_vehicle_certificate(cls.root / "tls", "127.0.0.1")
        cls.profile = TianmenAccountProfile("127.0.0.1", 19476, (cls.certs / "ca.pem").read_text("ascii"))

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch(f"{_UI}.QStandardPaths.writableLocation", return_value=str(self.folder)))
        self.enterContext(patch(f"{_UI}.TianmenAccountProfile.from_environment", return_value=None))
        self.enterContext(patch(f"{_UI}.local_ipv4_addresses", return_value=[]))
        settings = QSettings(str(self.folder / "test.ini"), QSettings.Format.IniFormat)
        self.enterContext(patch(f"{_UI}.QSettings", return_value=settings))
        self.launcher = QWidget()
        self.addCleanup(dispose_widget, self.launcher)
        self.session = DeliveryLanSession(self.launcher, "software")
        self.addCleanup(self.session.close, wait=True, notify=False)
        self.login = TianmenLogin("driver", "test-login-token")

    def _wait(self, predicate, seconds=2):
        end = monotonic() + seconds
        while not predicate() and monotonic() < end:
            QTest.qWait(15)
        self.assertTrue(predicate())

    def test_autoprobe_switch_server_and_refresh_reject_outdated_reply(self):
        other = replace(self.profile, port=19500)
        self.session._servers.remember(other)
        self.session._servers.remember(self.profile)
        slow = Event()
        self.addCleanup(slow.set)
        threads = []

        def probe(profile):
            threads.append(current_thread())
            if profile == self.profile:
                slow.wait(2)
                raise AccountUnreachable("无法访问")

        with patch(f"{_UI}.probe_tianmen_account", side_effect=probe):
            self.session.open()
            dialog = self.session.login_dialog
            self._wait(lambda: bool(threads))
            self.assertEqual(dialog.servers.currentData(), self.profile)
            self.assertTrue(dialog.servers.isEnabled())
            self.assertNotIn(current_thread(), threads)
            dialog.password.setText("not-stored")
            dialog.servers.setCurrentIndex(1)
            self._wait(lambda: "可连接" in dialog.endpoint.text())
            slow.set()
            QTest.qWait(80)
            self.assertIn("可连接", dialog.endpoint.text())
            self.assertEqual(self.session._servers.entries(), [other, self.profile])
            self.assertEqual(dialog.servers.currentData(), other)
            self.assertFalse(dialog.password.text())
        for error, status in ((AccountUnreachable("无法访问"), "离线"), (TianmenAccountError("证书异常"), "异常")):
            with patch(f"{_UI}.probe_tianmen_account", side_effect=error) as check:
                dialog.refresh_button.click()
                self._wait(lambda: status in dialog.endpoint.text())
                check.assert_called_once_with(other)

    def _code_form(self):
        self.session._profile = self.profile
        self.session._login = self.login
        self.session._show_room()
        dialog = self.session.dialog
        dialog.join_choice.click()
        self.assertEqual({dialog.join_method.itemData(i) for i in range(dialog.join_method.count())},
                         {"file", "manual", "code"})
        dialog.join_method.setCurrentIndex(dialog.join_method.findData("code"))
        self.assertTrue(dialog.invite_code.isVisible())
        self.assertFalse(dialog.invite_picker.isVisible())
        self.assertFalse(dialog.room_address.isVisible())
        dialog.invite_code.setText("天门山运输 · 邀请口令 012345")
        return dialog

    def test_launcher_server_and_imported_servers_survive_relaunch_without_credentials(self):
        initial = replace(self.profile, port=19781)
        source = self.folder / "selected.json"
        source.write_text(self.profile.to_json(), encoding="utf-8")
        with (patch(f"{_UI}.TianmenAccountProfile.from_environment", return_value=initial),
              patch(f"{_UI}.probe_tianmen_account"),
              patch(f"{_UI}.login_tianmen_account", return_value=self.login),
              patch(f"{_UI}.QFileDialog.getOpenFileName", return_value=(str(source), ""))):
            self.session.open()
            gate = self.session.login_dialog
            gate.username.setText("driver")
            gate.password.setText("temporary-password")
            gate.login_button.click()
            self._wait(lambda: self.session.dialog is not None)
            self.assertEqual(self.session._servers.entries(), [initial])
            self.session.dialog.switch_account_button.click()
            gate = self.session.login_dialog
            gate.profile_button.click()
            self.assertEqual(gate.servers.currentData(), self.profile)
            self.assertEqual(gate.servers.count(), 2)
            self.session.close(wait=True, notify=False)
            source.unlink()
            other = DeliveryLanSession(self.launcher, "software")
            self.addCleanup(other.close, wait=True, notify=False)
            other.open()
            gate = other.login_dialog
            self.assertEqual(gate.servers.currentData(), initial)
            gate.servers.setCurrentIndex(1)
            self.assertEqual(gate.servers.currentData(), self.profile)
            self.assertFalse(gate.password.text())
            self.assertFalse(gate.username.text())
            payload = next(self.folder.rglob("tianmen-servers.json")).read_text(encoding="utf-8")
            self.assertNotIn(self.login.token, payload)
            self.assertNotIn("temporary-password", payload)

    def test_same_endpoint_with_different_launcher_ca_requires_explicit_selection(self):
        cert = ensure_vehicle_certificate(self.folder / "other-tls", "127.0.0.1")
        launcher = replace(self.profile, ca_pem=(cert / "ca.pem").read_text("ascii"))
        self.session._servers.remember(self.profile)
        with (patch(f"{_UI}.TianmenAccountProfile.from_environment", return_value=launcher),
              patch(f"{_UI}.probe_tianmen_account", side_effect=TianmenAccountError("证书异常"))):
            self.session.open()
            gate = self.session.login_dialog
            self._wait(lambda: gate.refresh_button.isEnabled())
            self.assertEqual(gate.servers.currentData(), launcher)
            self.assertEqual(gate.servers.count(), 2)
            self.assertNotEqual(gate.servers.itemText(0), gate.servers.itemText(1))
            self.assertEqual(self.session._servers.entries(), [self.profile])
            gate.servers.setCurrentIndex(1)
            self.assertEqual(gate.servers.currentData(), self.profile)

    def test_short_code_resolves_in_background_and_keeps_the_driver_renderer(self):
        dialog = self._code_form()
        dialog.renderer_input.setCurrentIndex(dialog.renderer_input.findData("ue5"))
        invite = DeliveryRoomInvite("127.0.0.1", 19700, "B", "seat-only", self.profile.ca_pem)
        calls = []

        def resolve(*args):
            calls.append((current_thread(), args))
            if len(calls) == 1:
                raise TianmenAccountError("口令已过期")
            return invite

        with (patch(f"{_UI}.resolve_invite_code", side_effect=resolve),
              patch("rover.desktop.tianmen_ue_process.resolve_ue_game", return_value=Path("test.exe")),
              patch(f"{_UI}.DeliveryLanConnection") as connect):
            dialog.confirm_button.click()
            self._wait(lambda: "已过期" in dialog.error.text())
            self.assertTrue(dialog.confirm_button.isEnabled())
            connect.assert_not_called()
            QTest.keyClick(dialog.invite_code, Qt.Key.Key_Return)
            self._wait(lambda: connect.called)
            self.assertEqual(calls[-1][1], (self.profile, self.login, "天门山运输 · 邀请口令 012345"))
            self.assertIsNot(calls[-1][0], current_thread())
            config = connect.call_args.args[0]
            self.assertEqual(config, replace(invite.connection_config(), accounts=self.profile,
                                             login=self.login, username=self.login.username))
            self.assertEqual(self.session._ue_game, Path("test.exe"))

    def test_expired_login_returns_to_account_gate_on_code_resolution(self):
        dialog = self._code_form()
        with (patch(f"{_UI}.resolve_invite_code", side_effect=TianmenLoginExpired("请重新登录")),
              patch(f"{_UI}.probe_tianmen_account")):
            dialog.confirm_button.click()
            self._wait(lambda: self.session.login_dialog is not None)
        self.assertIsNone(self.session._login)
        self.assertIn("重新登录", self.session.login_dialog.status.text())

    def test_late_code_reply_cannot_join_after_leaving_the_lobby(self):
        dialog = self._code_form()
        release = Event()
        self.addCleanup(release.set)
        reached = Event()

        def resolve(*_args):
            reached.set()
            release.wait(2)
            return DeliveryRoomInvite("127.0.0.1", 19477, "B", "seat", self.profile.ca_pem)

        with (patch(f"{_UI}.resolve_invite_code", side_effect=resolve),
              patch(f"{_UI}.DeliveryLanConnection") as connect):
            dialog.confirm_button.click()
            self._wait(reached.is_set)
            self.assertFalse(dialog.confirm_button.isEnabled())
            dialog.reject()
            self.session._show_room()
            release.set()
            QTest.qWait(90)
            connect.assert_not_called()
            self.assertTrue(self.session.dialog.confirm_button.isEnabled())

    def test_host_can_retry_and_copy_only_the_six_digit_invitation(self):
        session = self.session
        session.window = QWidget(self.launcher)
        session.connection = Mock(done=Event(), config=Mock(host="127.0.0.1", base_port=19555, seat="A"))
        session.connection.room.issue_invite_code.side_effect = [TianmenAccountError("签发失败"), "012345"]
        session._show_invite()
        try:
            panel = session.invite
            code = panel.findChild(QLabel, "roomCode")
            copy = panel.findChild(QPushButton, "copyCode")
            retry = panel.findChild(QPushButton, "refreshCode")
            self._wait(retry.isEnabled)
            self.assertFalse(copy.isEnabled())
            retry.click()
            self._wait(copy.isEnabled)
            self.assertEqual(code.text(), "012345")
            details = panel.findChild(QLabel, "manualDetails")
            self.assertFalse(details.isVisible())
            panel.findChild(QPushButton, "manualToggle").click()
            self.assertTrue(details.isVisible())
            with patch(f"{_UI}.QApplication.clipboard") as clipboard:
                copy.click()
                clipboard.return_value.setText.assert_called_once_with("天门山运输 · 邀请口令 012345")
                with patch(f"{_UI}.monotonic", return_value=monotonic() + 601):
                    copy.click()
                clipboard.return_value.setText.assert_called_once()
                self.assertFalse(copy.isEnabled())
        finally:
            session.invite.accept()
            session.window = session.connection = None

    def test_loopback_players_join_the_same_room_by_code_without_an_invitation_file(self):
        endpoint = self.enterContext(tianmen_account_listener(
            self.certs, ("127.0.0.1", 0), self.folder / "accounts.sqlite3",
        ))
        self.enterContext(patch.dict("os.environ", {"ROVER_TIANMEN_CERTIFICATE_STORE": str(self.folder / "room")}))
        profile = TianmenAccountProfile(*endpoint, self.profile.ca_pem)
        host = self.session
        host._servers.remember(profile)
        # Stop the room before shutting down the account listener.
        self.addCleanup(host.close, wait=True, notify=False)
        guest = DeliveryLanSession(self.launcher, "software")
        self.addCleanup(guest.close, wait=True, notify=False)
        for session, name in ((host, "driver-a"), (guest, "driver-b")):
            register_tianmen_account(profile, name, "test-only-password")
            session.open()
            gate = session.login_dialog
            self._wait(lambda: gate.refresh_button.isEnabled(), 6)
            self.assertIn("可连接", gate.endpoint.text())
            gate.username.setText(name)
            gate.password.setText("test-only-password")
            gate.login_button.click()
            self._wait(lambda: session.dialog is not None, 6)
        base = _available_base_port()
        host.dialog.host_address.setEditText("127.0.0.1")
        host.dialog.host_port.setValue(base)
        host.dialog.confirm_button.click()
        self._wait(lambda: host.invite is not None, 12)
        retry = host.invite.findChild(QPushButton, "refreshCode")
        self._wait(retry.isEnabled, 8)
        code = host.invite.findChild(QLabel, "roomCode").text()
        self.assertRegex(code, r"^[0-9]{6}$")
        host.invite.accept()
        form = guest.dialog
        form.join_choice.click()
        form.join_method.setCurrentIndex(form.join_method.findData("code"))
        form.invite_code.setText(code)
        form.confirm_button.click()
        self._wait(lambda: guest.window is not None or form.confirm_button.isEnabled(), 12)
        self.assertIsNotNone(guest.window, form.error.text() if guest.dialog else "")
        self.assertEqual(guest.connection.config.base_port, base)
        self.assertEqual(guest.connection.config.seat, "B")
        self.assertEqual(host.connection.config.seat, "A")
        self.assertFalse(list(self.folder.rglob("*.rover-room")))
