import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event, current_thread
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLineEdit, QTableWidget

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.local_network import LocalIPv4
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from tests.qt_fixture import dispose_widget


class TestTianmenAccountUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.root = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.ca = (ensure_vehicle_certificate(cls.root / "tls", "127.0.0.1") / "ca.pem").read_text("ascii")

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("rover.desktop.mountain_lan_session.QStandardPaths.writableLocation",
                                return_value=str(self.folder)))
        self.enterContext(patch("rover.desktop.mountain_lan_session.probe_tianmen_account", create=True))

    def _session(self, settings=None):
        launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(dispose_widget, launcher)
        if settings is None:
            settings = Mock()
            settings.value.return_value = ""
        with patch("rover.desktop.mountain_lan_session.QSettings", return_value=settings, create=True):
            session = DeliveryLanSession(launcher, "software")
        self.addCleanup(session.close, notify=False, wait=True)
        return session

    def _open_login(self, session, profile):
        with patch("rover.desktop.mountain_lan_session.TianmenAccountProfile.from_environment", return_value=profile):
            session.open()
        return session.login_dialog

    def test_managed_room_requires_login_before_displaying_room_options(self):
        profile = Mock()
        session = self._session()
        self._open_login(session, profile)
        self.assertIsNone(session.dialog)

    def test_logged_in_room_shows_username_and_uses_login_without_password_fields(self):
        from rover.protocol.tianmen_accounts import TianmenLogin

        profile = TianmenAccountProfile("127.0.0.1", 19476, self.ca)
        session = self._session()
        gate = self._open_login(session, profile)
        self.assertEqual(gate.password.echoMode(), QLineEdit.EchoMode.Password)
        gate.login_button.click()
        self.assertIn("用户名和密码", gate.status.text())
        gate.username.setText("  driver_a  ")
        gate.password.setText("correct password")
        login = TianmenLogin(username="driver_a", token="ticket-secret")
        with patch("rover.desktop.mountain_lan_session.login_tianmen_account", return_value=login) as login_call:
            gate.login_button.click()
            for _ in range(30):
                if session.dialog is not None:
                    break
                QTest.qWait(20)
        login_call.assert_called_once_with(profile, "driver_a", "correct password")
        self.assertIsNone(session.login_dialog)
        dialog = session.dialog
        self.assertIn("driver_a", dialog.account_label.text())
        self.assertFalse(hasattr(dialog, "account_password"))
        dialog.host_address.setEditText("127.0.0.1")
        with patch("rover.desktop.mountain_lan_session.DeliveryLanConnection") as connect:
            dialog.confirm_button.click()
            config = connect.call_args.args[0]
        self.assertIs(config.accounts, profile)
        self.assertEqual(config.login, login)
        self.assertIsNone(config.password)

    def test_missing_profile_can_be_imported_then_remembered_for_next_launch(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        ini_file = folder / "settings.ini"
        profile_file = folder / "tianmen-accounts.json"
        profile = TianmenAccountProfile("127.0.0.1", 19476, self.ca)
        profile_file.write_text(profile.to_json(), encoding="utf-8")
        session = self._session(QSettings(str(ini_file), QSettings.Format.IniFormat))
        gate = self._open_login(session, None)
        self.assertIsNone(session.dialog)
        self.assertIsNotNone(gate)
        self.assertFalse(gate.login_button.isEnabled())
        self.assertIn("tianmen-accounts.json", gate.status.text())
        with (
            patch("rover.desktop.mountain_lan_session.QFileDialog.getOpenFileName",
                  return_value=(str(profile_file), "")),
        ):
            gate.profile_button.click()
            self.assertEqual(gate.profile, profile)
            self.assertTrue(gate.login_button.isEnabled())
            profile_file.unlink()
            relaunched = self._session(QSettings(str(ini_file), QSettings.Format.IniFormat))
            next_gate = self._open_login(relaunched, None)
        self.assertEqual(next_gate.profile, profile)
        self.assertTrue(next_gate.login_button.isEnabled())

    def test_cancel_and_bad_import_keep_gate_disabled_and_do_not_replace_settings(self):
        settings = Mock()
        settings.value.return_value = ""
        session = self._session(settings)
        gate = self._open_login(session, None)
        with (
            patch("rover.desktop.mountain_lan_session.QFileDialog.getOpenFileName",
                  side_effect=[("", ""), (str(Path.cwd() / "invalid.json"), "")]),
            patch("rover.desktop.mountain_lan_session.TianmenAccountProfile.load",
                  side_effect=TianmenAccountError("账号配置无效。")) as load,
        ):
            gate.profile_button.click()
            load.assert_not_called()
            gate.profile_button.click()
        load.assert_called_once()
        settings.setValue.assert_not_called()
        self.assertFalse(gate.login_button.isEnabled())
        self.assertIn("配置无效", gate.status.text())

    def test_explicit_import_replaces_environment_profile_for_current_process(self):
        initial = Mock(host="127.0.0.1", port=19476)
        selected = TianmenAccountProfile("192.168.1.3", 19476, self.ca)
        folder = Path(self.enterContext(TemporaryDirectory()))
        profile_file = folder / "tianmen-accounts.json"
        session = self._session()
        gate = self._open_login(session, initial)
        gate.username.setText("user-at-old-service")
        gate.password.setText("only-a-test-password")
        with (
            patch("rover.desktop.mountain_lan_session.QFileDialog.getOpenFileName",
                  return_value=(str(profile_file), "")),
            patch("rover.desktop.mountain_lan_session.TianmenAccountProfile.load", return_value=selected),
        ):
            gate.profile_button.click()
            self.assertEqual(gate.username.text(), "")
            self.assertEqual(gate.password.text(), "")
            self.assertIs(gate.profile, selected)
            session.close(notify=False)
            next_gate = self._open_login(session, initial)
        self.assertEqual(next_gate.profile, selected)

    def test_expired_login_returns_to_login_gate(self):
        from rover.protocol.tianmen_accounts import TianmenLogin

        session = self._session()
        session._profile = Mock()
        session._login = TianmenLogin(username="driver_a", token="expired")
        session._show_room()
        peer = Mock(login_expired=True)
        session.connection = peer
        session._connection_failed("登录已过期，请重新登录。")
        peer.close.assert_called_once_with()
        self.assertIsNone(session._login)
        self.assertIsNone(session.dialog)
        self.assertEqual(session.login_dialog.username.text(), "driver_a")
        self.assertIn("登录已过期", session.login_dialog.status.text())

    def test_registration_calls_account_service_off_the_qt_thread(self):
        profile = Mock()
        session = self._session()
        dialog = self._open_login(session, profile)
        dialog.username.setText("driver_b")
        dialog.password.setText("correct password")
        entered = Event()
        release = Event()
        self.addCleanup(release.set)
        calling_thread = current_thread()
        worker_threads = []

        def register(*_args):
            worker_threads.append(current_thread())
            entered.set()
            self.assertTrue(release.wait(2))

        with patch("rover.desktop.mountain_lan_session.register_tianmen_account", side_effect=register) as register_call:
            dialog.register_button.click()
            self.assertTrue(entered.wait(2))
            self.assertFalse(dialog.login_button.isEnabled())
            self.assertEqual(dialog.password.text(), "")
            self.assertIsNot(worker_threads[0], calling_thread)
            release.set()
            for _ in range(30):
                if dialog.login_button.isEnabled():
                    break
                QTest.qWait(20)

        register_call.assert_called_once_with(profile, "driver_b", "correct password")
        self.assertTrue(dialog.login_button.isEnabled())
        self.assertIn("注册成功", dialog.status.text())
        self.assertEqual(dialog.password.text(), "")
        self.assertIsNone(session.dialog)

    def test_room_renders_server_names_and_drops_retired_host_credentials(self):
        from rover.protocol.tianmen_accounts import TianmenLogin

        session = self._session()
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        room = Mock(can_resume=True, ca_file=Path("host-ca.pem"), done=Event())
        profile = Mock()
        login = TianmenLogin(username="actual_a", token="ticket-secret")
        config = DeliveryLanConfig("127.0.0.1", 19477, "A", None, "room credential",
                                   accounts=profile, username=login.username, login=login)
        peer = Mock(config=config, host=None, room=room, done=Event(), feedback=Queue())
        peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(authoritative),
            "controls": {"A": {"connected": True, "driver_name": "actual_a"},
                         "B": {"connected": True, "driver_name": "actual_b"}},
        }
        session.connection = peer
        session._poll()
        self.assertIn("A 车 actual_a", session.window.windowTitle())
        self.assertIn("B 车 actual_b", session.window.windowTitle())
        peer.consume_snapshot.return_value["controls"]["B"].update(connected=False, left=True, ai=True)
        session._poll()
        self.assertNotIn("B 车 actual_b", session.window.windowTitle())

        session.close(notify=False, keep_host_room=True)
        self.assertIsNone(session._retired_rooms[room].password)
        self.assertIsNone(session._retired_rooms[room].login)
        session._profile = profile
        session._login = TianmenLogin(username="different_driver", token="different-ticket")
        session._show_room()
        self.assertFalse(session.dialog.return_button.isVisible())
        session._dismiss_form()
        session._login = login
        with patch("rover.desktop.mountain_lan_session.TianmenAccountProfile.from_environment", return_value=profile):
            session.open()
        with patch("rover.desktop.mountain_lan_session.DeliveryLanConnection") as connect:
            session.dialog.return_button.click()
            restored = connect.call_args.args[0]
        self.assertEqual(restored.login, login)
        self.assertIsNone(restored.password)

    def test_started_local_driver_keeps_control_when_only_teammate_disconnects(self):
        session = self._session()
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        config = DeliveryLanConfig("127.0.0.1", 19477, "A", Path("ca.pem"), "room credential")
        connection = Mock(config=config, host=None, room=None, done=Event(), feedback=Queue())
        controls = {"A": {"connected": True, "receiving": True}, "B": {"connected": True, "receiving": True}}
        connection.consume_snapshot.return_value = {"state": encode_delivery_snapshot(authoritative), "controls": controls}
        session.connection = connection
        session._poll()
        local_input = MountainDriveInput(0.5, 0.0, 0.0)
        controls["B"] = {"connected": False, "receiving": False, "fault_latched": True}
        with patch.object(session.window, "_driver_input", return_value=local_input):
            session._poll()

        self.assertEqual(connection.submit_input.call_args.args[0], local_input)
        self.assertFalse(session.window.connection_error)

    def test_lost_guest_link_has_direct_reconnect_with_same_invite_and_explicit_reset(self):
        from rover.protocol.tianmen_accounts import TianmenLogin

        session = self._session()
        session._profile = profile = Mock()
        session._login = login = TianmenLogin(username="driver_b", token="test-token")
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        config = DeliveryLanConfig("127.0.0.1", 19477, "B", Path("guest-ca.pem"), "room credential",
                                   accounts=profile, username=login.username)
        connection = Mock(config=config, host=None, room=None, done=Event(), feedback=Queue(), login_expired=False)
        snapshot = {"state": encode_delivery_snapshot(authoritative),
                    "controls": {seat: {"connected": True, "receiving": True} for seat in ("A", "B")}}
        connection.consume_snapshot.return_value = snapshot
        session.connection = connection
        session._poll()
        window = session.window
        connection.done.set()
        connection.consume_snapshot.return_value = None
        connection.reset_required = True
        connection.error = "本车已保护停车。"
        session._poll()

        self.assertTrue(window.reconnect_button.isVisible())
        self.assertFalse(window.reconnect_panel.findChildren(QCheckBox))
        self.assertEqual(window.reconnect_button.text(), "复位并重连")
        self.assertTrue(window.reconnect_button.isEnabled())
        with patch("rover.desktop.mountain_lan_session.DeliveryLanConnection") as connect:
            window.reconnect_button.click()
        self.assertIs(session.window, window)
        restored = connect.call_args.args[0]
        self.assertEqual((restored.ca_file, restored.host, restored.seat, restored.credential, restored.login),
                         (config.ca_file, config.host, config.seat, config.credential, login))
        self.assertTrue(restored.reset_fault)
        connect.return_value.start.assert_called_once()
        self.assertFalse(window.reconnect_button.isEnabled())
        connect.return_value.done = Event()
        connect.return_value.feedback = Queue()
        connect.return_value.config = restored
        connect.return_value.room = None
        protected = {"state": snapshot["state"],
                     "controls": {**snapshot["controls"],
                                  "B": {"connected": True, "receiving": False, "fault_latched": True}}}
        connect.return_value.consume_snapshot.return_value = protected
        session._poll()
        connect.return_value.close.assert_not_called()
        connect.return_value.activate_input.assert_called_once()
        connect.return_value.consume_snapshot.return_value = snapshot
        session._poll()
        self.assertFalse(window.reconnect_button.isVisible())
        self.assertFalse(window.connection_error)

    def test_live_guest_transport_requires_reconnect_when_host_reports_its_network_unavailable(self):
        self._assert_live_guest_must_reconnect(pause_reason="host_network_unavailable")

    def test_live_guest_transport_requires_reconnect_when_own_udp_protection_latches(self):
        self._assert_live_guest_must_reconnect(own_fault=True)

    def _assert_live_guest_must_reconnect(self, *, pause_reason=None, own_fault=False):
        session = self._session()
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        config = DeliveryLanConfig("127.0.0.1", 19477, "B", Path("guest-ca.pem"), "room credential")
        connection = Mock(config=config, host=None, room=None, done=Event(), feedback=Queue(), login_expired=False)
        controls = {seat: {"connected": True, "receiving": True} for seat in ("A", "B")}
        snapshot = {"state": encode_delivery_snapshot(authoritative), "controls": controls}
        connection.consume_snapshot.return_value = snapshot
        session.connection = connection
        session._poll()

        snapshot["pause_reason"] = pause_reason
        controls["B"].update(receiving=False, fault_latched=own_fault)
        session._poll()
        connection.close.assert_called_once_with(keep_room=False)
        self.assertTrue(session.window.reconnect_button.isVisible())
        self.assertFalse(session.window.reconnect_button.isEnabled())
        connection.done.set()
        session._poll()
        self.assertEqual(session.window.reconnect_button.text(), "复位并重连" if own_fault else "重连本局")
        self.assertNotIn("勾选", str(session.window._room_message()))
        self.assertFalse(session.window.reconnect_panel.findChildren(QCheckBox))
        connection.leave.assert_not_called()
        self.assertTrue(session.window.reconnect_button.isEnabled())

    def test_host_probe_is_single_flight_and_stale_outage_is_rechecked_on_recovery(self):
        session = self._session()
        config = DeliveryLanConfig("192.168.1.50", 19477, "A", None, "test")
        room = Mock(done=Event(), lan_available=True)
        session._retired_rooms[room] = config
        with (
            patch("rover.desktop.mountain_lan_session.QThreadPool") as pool,
            patch("rover.desktop.mountain_lan_session.local_ipv4_addresses",
                  side_effect=[[], [Mock(address=config.host)], []]) as read,
        ):
            submit = pool.globalInstance.return_value.start
            session._poll_host_lan(1.)
            session._poll_host_lan(2.)
            submit.assert_called_once()
            submit.call_args.args[0]()
            session._poll_host_lan(3.)
            self.assertEqual(read.call_count, 2)  # Confirm the transition against the current address list.
            room.set_lan_available.assert_not_called()
            self.assertEqual(submit.call_count, 2)
            # The worker has only a result handle. Closing the UI before its
            # completion cannot signal a stale loss to this or another room.
            session.close(notify=False, wait=True)
            submit.call_args.args[0]()
            session._poll_host_lan(4.)
            room.set_lan_available.assert_not_called()

    def test_disappearing_host_bind_address_pauses_room_and_requires_manual_reconnect(self):
        from ipaddress import IPv4Address
        from rover.protocol.tianmen_accounts import TianmenLogin

        session = self._session()
        session._profile = profile = Mock()
        session._login = login = TianmenLogin(username="driver_a", token="test-token")
        room = Mock(can_resume=True, ca_file=Path("host-ca.pem"), done=Event(), lan_available=True,
                    host_reset_required=False)
        room.set_lan_available.side_effect = lambda available: setattr(room, "lan_available", available)
        config = DeliveryLanConfig("192.168.1.50", 19477, "A", None, "room credential",
                                   accounts=profile, username=login.username)
        connection = Mock(config=config, host=None, room=room, done=Event(), feedback=Queue(), login_expired=False)
        _, authoritative = build_delivery("short", ai_truck=None)
        authoritative.elapsed_s = 1.0
        connection.consume_snapshot.return_value = {"state": encode_delivery_snapshot(authoritative),
                    "controls": {seat: {"connected": True, "receiving": True} for seat in ("A", "B")}}
        session.connection = connection
        lan = LocalIPv4("WLAN", IPv4Address(config.host), True)
        with patch("rover.desktop.mountain_lan_session.local_ipv4_addresses", return_value=[lan]) as addresses:
            session._poll()
            window = session.window
            addresses.return_value = []
            session._check_host_lan()
            room.set_lan_available.assert_called_once_with(False)
            self.assertTrue(window.reconnect_button.isVisible())
            self.assertFalse(window.reconnect_button.isEnabled())
            connection.close.assert_called_once_with(keep_room=True)
            connection.done.set()
            addresses.return_value = [lan]
            session._check_host_lan()
            room.set_lan_available.assert_called_with(True)
            self.assertTrue(window.reconnect_button.isEnabled())
            self.assertIs(session.connection, connection)
        with patch("rover.desktop.mountain_lan_session.DeliveryLanConnection") as connect:
            self.assertEqual(window.reconnect_button.text(), "重连本局")
            window._begin_retry()
            # The local authority can report the latch after the network probe.
            room.host_reset_required = True
            session._poll()
            window._submit_retry()
            connect.assert_not_called()
            self.assertEqual(window.reconnect_button.text(), "复位并重连")
            window.reconnect_button.click()
        self.assertIs(session.window, window)
        self.assertTrue(connect.call_args.args[0].reset_fault)
        self.assertEqual(connect.call_args.args[0].ca_file, room.ca_file)
        self.assertIs(connect.call_args.kwargs["returning_room"], room)
        self.assertEqual(len(connect.call_args.args), 1)  # Reuse the room and its listener.
        connect.return_value.config = connect.call_args.args[0]
        connect.return_value.room = None
        session.close(notify=False, keep_host_room=True)
        self.assertIn(room, session._retired_rooms)
        room.close.assert_not_called()

    def test_history_queries_central_service_for_logged_in_user(self):
        from rover.protocol.tianmen_accounts import TianmenLogin

        profile = Mock()
        login = TianmenLogin(username="driver_a", token="ticket-secret")
        session = self._session()
        session._profile, session._login = profile, login
        session._show_room()
        rows = [{
            "room_id": "room", "route": "short", "difficulty": "normal", "status": "finished",
            "finished_at": "2026-12-10T12:15:00+00:00", "result": {"elapsed_s": 123.0, "succeeded": True},
        }]
        with patch("rover.desktop.mountain_lan_session.list_player_matches", return_value=rows) as lookup:
            session.dialog.history_button.click()
            history = session.dialog.findChild(QTableWidget)
            for _ in range(30):
                if history.rowCount():
                    break
                QTest.qWait(20)
        lookup.assert_called_once_with(profile, login)
        values = [history.item(0, column).text() for column in range(history.columnCount())]
        self.assertTrue(any("短" in value for value in values))
        self.assertIn("完成", values)

    def test_expired_history_login_reopens_gate_with_service_message(self):
        from rover.protocol.tianmen_accounts import TianmenLogin, TianmenLoginExpired

        profile = Mock()
        login = TianmenLogin(username="driver_a", token="expired")
        session = self._session()
        session._profile, session._login = profile, login
        session._show_room()
        with patch("rover.desktop.mountain_lan_session.list_player_matches",
                   side_effect=TianmenLoginExpired("登录已过期，请重新登录。")) as lookup:
            session.dialog.history_button.click()
            for _ in range(30):
                if session.login_dialog is not None:
                    break
                QTest.qWait(20)
        lookup.assert_called_once_with(profile, login)
        self.assertIsNone(session.dialog)
        self.assertIsNone(session._login)
        self.assertEqual(session.login_dialog.username.text(), "driver_a")
        self.assertIn("登录已过期", session.login_dialog.status.text())
