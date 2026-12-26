"""Desktop LAN entry, identity and driver-menu contracts."""

from dataclasses import replace
from ipaddress import IPv4Address
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from rover.core.tianmen_delivery import build_delivery
from rover.desktop.local_network import LocalIPv4
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig
from rover.desktop.mountain_lan_session import DeliveryLanSession
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenAccountProfile, TianmenLogin
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from tests.qt_fixture import dispose_widget


_UI = "rover.desktop.mountain_lan_session"


class TestMenuBrake(unittest.TestCase):
    def test_do_not_toggle_off_or_send_a_second_park_command_while_waiting(self):
        from rover.desktop.tianmen_menu_brake import MenuBrake

        _, simulation = build_delivery("short", "normal", ai_truck=None)
        parked = simulation.vehicle("A")
        stopped = replace(parked, parking_brake=False)
        moving = replace(stopped, truck=replace(stopped.truck, speed_mps=1.0))
        brake = MenuBrake()
        self.assertFalse(brake.update(stopped))
        self.assertFalse(brake.update(parked))
        brake.reset()
        self.assertFalse(brake.update(moving))
        self.assertFalse(brake.update(moving))
        self.assertTrue(brake.update(stopped))
        self.assertFalse(brake.update(stopped))
        self.assertFalse(brake.update(parked))
        brake.reset()
        self.assertFalse(brake.update(stopped))
        self.assertTrue(brake.update(stopped))


class _Launcher(QWidget):
    edition = "ue5"

    def show_lan_page(self, dialog):
        self.page = dialog
        dialog.setWindowFlags(Qt.WindowType.Widget)
        dialog.show()


class TestLanMenus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.root = Path(cls.enterClassContext(TemporaryDirectory()))
        tls = ensure_vehicle_certificate(cls.root / "tls", "127.0.0.1")
        cls.profile = TianmenAccountProfile("127.0.0.1", 19476, (tls / "ca.pem").read_text("ascii"))

    def setUp(self):
        self.enterContext(patch(f"{_UI}.QStandardPaths.writableLocation", return_value=str(self.root)))
        self.enterContext(patch(f"{_UI}.QSettings"))
        self.enterContext(patch(f"{_UI}.probe_tianmen_account"))
        self.enterContext(patch(f"{_UI}.local_ipv4_addresses",
                                return_value=[LocalIPv4("WLAN", IPv4Address("192.0.2.43"), True)]))
        self.launcher = _Launcher()
        self.launcher.show()
        self.addCleanup(dispose_widget, self.launcher)
        self.session = DeliveryLanSession(self.launcher, "software")
        self.addCleanup(self.session.close, wait=True, notify=False)
        self.enterContext(patch.object(self.session, "_load_profile", return_value=self.profile))
        self.finished = Mock()
        self.session.finished.connect(self.finished)

    def login(self):
        gate = self.session.login_dialog
        self.assertIs(self.launcher.page, gate)
        self.assertIsNone(self.session.dialog)
        gate.login = TianmenLogin("driver", "example")
        gate.accept()
        self.assertEqual(self.session.account_name, "driver")

    def test_code_first_and_no_second_renderer_choice_on_both_entries(self):
        for edition in ("ue5", "pyside6"):
            self.launcher.edition = edition
            self.session.open(target="room")
            if not self.session.account_name:
                self.login()
            room = self.session.dialog
            self.assertIs(self.launcher.page, room)
            self.assertEqual(room.renderer_input.currentData(), edition)
            self.assertFalse(room.renderer_input.isVisible())
            self.assertTrue(room.join_choice.isChecked())
            self.assertEqual(room.join_method.currentData(), "code")
            self.assertTrue(room.invite_code.isVisible())
            for method, field in (("manual", room.credential), ("file", room.invite_picker)):
                room.methods[method].click()
                self.assertTrue(field.isVisible())
                self.assertFalse(room.invite_code.isVisible())
            room.create_choice.click()
            self.assertFalse(room.host_port.isVisible())
            self.assertIn("WLAN", room.network_button.text())
            room.network_button.click()
            self.assertTrue(room.host_port.isVisible())
            room.reject()
            self.assertTrue(room.join_choice.isChecked())
            room.reject()
            self.assertIsNone(self.session.dialog)
        self.assertEqual(self.finished.call_count, 2)

    def test_ue_lan_typography_follows_the_same_setup_scale_and_keeps_primary_actions_visible(self):
        from rover.core.tianmen_delivery import DELIVERY_ROUTES
        from rover.desktop.tianmen_menu import TransportMenu
        from rover.desktop.tianmen_ue_style import MenuScale

        menu = TransportMenu(DELIVERY_ROUTES, "ue5")
        self.addCleanup(dispose_widget, menu)
        self.enterContext(patch.object(menu.backdrop, "start"))
        menu.resize(2560, 1600)
        menu.show()
        menu._finish_intro()
        session = DeliveryLanSession(menu, "software")
        self.addCleanup(session.close, wait=True, notify=False)
        self.enterContext(patch.object(session, "_load_profile", return_value=self.profile))
        session.open(target="room")
        self.app.processEvents()
        gate = session.login_dialog
        self.assertEqual(gate.heading.font().pixelSize(), 52)
        self.assertEqual(gate.login_button.font().pixelSize(), 40)
        self.assertEqual(gate.username.font().pixelSize(), MenuScale(2560, 1600).body)
        submit_code = self.enterContext(patch.object(session, "_join_by_code"))
        gate.login = TianmenLogin("driver", "example")
        gate.accept()
        form = session.dialog
        self.app.processEvents()
        self.assertEqual(form.heading.font().pixelSize(), 52)
        self.assertEqual(form.confirm_button.font().pixelSize(), 40)
        self.assertEqual(form.methods["code"].font().pixelSize(), 34)
        self.assertEqual(form.details.font().pixelSize(), 23)
        self.assertGreaterEqual(form.confirm_button.width(), form.width() * .9)
        self.assertEqual(form.invite_code.font().pixelSize(), MenuScale(2560, 1600).body)
        form.invite_code.setText("012345")
        self.assertEqual(form.invite_code.font().pixelSize(), 52)
        QTest.keyClick(form.invite_code, Qt.Key.Key_Return)
        submit_code.assert_called_once_with("012345")
        form.invite_code.setText("天门山运输 · 邀请口令 012345")
        self.assertEqual(form.invite_code.font().pixelSize(), MenuScale(2560, 1600).body)
        for width, height in ((2560, 1600), (1707, 1067), (1280, 720), (1024, 640)):
            with self.subTest(size=(width, height)):
                menu.resize(width, height)
                for action in (form.methods["file"], form.methods["code"], form.create_choice, form.network_button):
                    action.click()
                    self.app.processEvents()
                    self.assertEqual(menu._lan.horizontalScrollBar().maximum(), 0)
                    self.assertEqual(menu._lan.verticalScrollBar().maximum(), 0)
                    self.assertTrue(form.confirm_button.isVisibleTo(menu))
                    self.assertEqual(form.confirm_button.font().pixelSize(), menu.continue_button.font().pixelSize())
                    size = MenuScale(width, height)
                    expected = size.body if form.create_choice.isChecked() else size.hint
                    self.assertEqual(form.details.font().pixelSize(), expected)
                form.reject()

    def test_account_switch_logout_and_expiry_gate(self):
        self.session.open(target="account")
        self.login()
        self.assertIsNone(self.session.dialog)
        account = self.launcher.page
        account.switch_account_button.click()
        self.assertIsNotNone(self.session.login_dialog)
        self.session.login_dialog.login = TianmenLogin("driver_two", "other")
        self.session.login_dialog.accept()
        self.assertEqual(self.session.account_name, "driver_two")
        self.launcher.page.logout_button.click()
        self.assertFalse(self.session.account_name)
        self.finished.assert_called_once()
        self.session._login = TianmenLogin("old", "expired", monotonic() - 1)
        self.assertFalse(self.session.account_name)
        self.session.open(target="room")
        self.assertIsNotNone(self.session.login_dialog)

    def test_history_login_opens_records_and_returns_without_entering_room(self):
        self.session.open(target="history")
        with patch(f"{_UI}.list_player_matches", return_value=[]) as lookup:
            self.login()
            for _ in range(40):
                if lookup.called:
                    break
                QTest.qWait(10)
            lookup.assert_called_once_with(self.profile, self.session._login)
        self.assertIsNone(self.session.dialog)
        self.session.history_dialog.reject()
        self.finished.assert_called_once()

    def test_actual_launcher_embeds_login_then_navigates_both_history_tabs(self):
        from rover.desktop.mountain_delivery_session import DeliverySession

        self.enterContext(patch(f"{_UI}.TianmenAccountProfile.from_environment", return_value=self.profile))
        self.enterContext(patch(f"{_UI}.list_player_matches", return_value=[]))
        app = DeliverySession(self.app, edition="pyside6", animate=False, history_path=self.root / "history.db")
        self.addCleanup(app.dispose)
        menu = app.launcher
        menu.resize(1024, 640)
        menu.show()
        menu.lan_button.click()
        gate = app._lan.login_dialog
        self.assertFalse(gate.isWindow())
        QTest.keyClick(gate.password, Qt.Key.Key_Escape)
        self.assertTrue(menu.lan_button.isVisible())
        menu.history_button.click()
        app.history_dialog.online_button.click()
        gate = app._lan.login_dialog
        gate.login = TianmenLogin("driver", "example")
        gate.accept()
        self.assertIsNone(app.history_dialog)
        self.assertIsNone(app._lan.dialog)
        self.assertTrue(app._lan.history_dialog.local_button.isVisible())
        app._lan.history_dialog.local_button.click()
        self.assertIsNone(app._lan.history_dialog)
        self.assertTrue(app.history_dialog.isVisible())
        app.history_dialog.reject()
        self.assertIn("driver", menu.account_button.text())
        menu.lan_button.click()
        app._lan.dialog.create_choice.click()
        QTest.keyClick(app._lan.dialog, Qt.Key.Key_Escape)
        self.assertTrue(app._lan.dialog.invite_code.isVisible())
        QTest.keyClick(app._lan.dialog.invite_code, Qt.Key.Key_Escape)
        self.assertTrue(menu.lan_button.isVisible())

    def test_cancel_switch_preserves_previous_account_but_never_across_servers(self):
        self.session.open(target="account")
        self.login()
        self.launcher.page.switch_account_button.click()
        self.session.login_dialog.reject()
        self.assertEqual(self.session.account_name, "driver")
        self.finished.assert_not_called()
        self.launcher.page.switch_account_button.click()
        self.session._use_server(replace(self.profile, port=19555))
        self.session.login_dialog.reject()
        self.assertFalse(self.session.account_name)
        self.finished.assert_called_once()

    def test_host_network_expansion_keeps_manual_edit_until_authoritative_validation(self):
        self.session.open(target="room")
        self.login()
        room = self.session.dialog
        room.create_choice.click()
        room.network_button.click()
        room.host_address.setEditText("192.0.2.10")
        room.network_button.click()
        self.assertIn("192.0.2.10", room.network_button.text())
        with patch(f"{_UI}.DeliveryLanConnection") as connect:
            room.confirm_button.click()
            connect.assert_not_called()
        self.assertTrue(room.host_address.isVisible())
        self.assertIn("不可用", room.error.text())

    def test_registration_verifies_password_confirmation(self):
        self.session.open()
        gate = self.session.login_dialog
        gate.register_button.click()
        gate.username.setText("driver")
        gate.password.setText("example")
        self.assertTrue(gate.confirm_password.isVisible())
        with patch(f"{_UI}.register_tianmen_account") as register:
            gate.login_button.click()
            register.assert_not_called()
        self.assertIn("一致", gate.status.text())
        gate.reject()
        self.assertFalse(gate.confirm_password.isVisible())
        self.assertIs(self.session.login_dialog, gate)

    def test_history_detail_uses_only_valid_complete_online_records(self):
        self.session.open(target="history")
        record = {
            "route": "short", "difficulty": "normal", "status": "finished",
            "members": {"A": "driver", "B": "peer"},
            "result": {
                "route_label": "短途", "succeeded": True, "elapsed_s": 123.0, "bay_wait_s": 1.0,
                "vehicles": [
                    {"truck_id": seat, "cargo_serviced": True, "collision_count": 1, "health": 94}
                    for seat in ("A", "B")
                ],
            },
        }
        rows = [record, dict(record, status="aborted", result=None), dict(record, result={"partial": True})]
        with patch(f"{_UI}.list_player_matches", return_value=rows):
            self.login()
            history = self.session.history_dialog
            for _ in range(40):
                if history.table.rowCount():
                    break
                QTest.qWait(10)
        self.assertIn("peer", history.table.item(0, 6).text())
        history.detail_button.click()
        detail = history.findChild(DeliveryResultDialog)
        self.assertIsNotNone(detail)
        self.assertFalse(detail.retry_button.isVisible())
        self.assertEqual(detail.lobby_button.text(), "返回记录")
        detail.lobby_button.click()
        for row in (1, 2):
            history.table.selectRow(row)
            self.assertFalse(history.detail_button.isEnabled())

    def test_lan_menu_brakes_only_local_uses_fresh_snapshots_and_yields_to_disconnect(self):
        _, simulation = build_delivery("short", ai_truck=None)
        simulation.elapsed_s = 2.0
        simulation.toggle_parking_brake("A")
        view = {"state": encode_delivery_snapshot(simulation), "controls": {
            seat: {"connected": True, "receiving": True} for seat in ("A", "B")
        }}
        config = DeliveryLanConfig("127.0.0.1", 19477, "A", Path("ca.pem"), "credential")
        link = Mock(config=config, host=None, room=None, done=Event(), feedback=Queue())
        self.session.connection = link
        link.consume_snapshot.return_value = view
        self.launcher.stop_backdrop = Mock()
        self.session._poll()
        self.launcher.stop_backdrop.assert_called_once()
        window = self.session.window
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertTrue(window.pause_menu_open)
        self.session._poll()
        link.cancel_input.assert_called_once()
        link.consume_snapshot.return_value = None
        self.session._poll()
        link.request_action.assert_not_called()
        self.assertEqual(link.submit_input.call_args.args[0].brake, 1.0)
        link.consume_snapshot.return_value = view
        self.session._poll()
        self.session._poll()
        link.request_action.assert_called_once_with("park")
        link.leave.assert_not_called()
        link.done.set()
        link.error = "网络中断"
        self.session._poll()
        self.assertFalse(window.pause_menu_open)
        self.assertTrue(window.connection_error)
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertFalse(window.pause_menu_open)
        link.leave.assert_not_called()
