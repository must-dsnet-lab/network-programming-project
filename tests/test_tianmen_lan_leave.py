"""Leaving a seat, losing the link and ending a match are separate events."""

from contextlib import ExitStack, nullcontext
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery
from rover.desktop.mountain_delivery_launch import DeliveryLaunchDialog
from rover.desktop.mountain_delivery_result import DeliveryResultDialog
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection, DeliveryLanHost
from rover.desktop.mountain_lan_session import DeliveryLanSession, _PlayerHistoryDialog
from rover.protocol.mountain_delivery_codec import encode_delivery_snapshot
from rover.protocol.tianmen_accounts import TianmenLogin
from tests.qt_fixture import dispose_widget
from tests.test_mountain_lan_room import _available_base_port


_UI = "rover.desktop.mountain_lan_session"


class TestLanLeaveSnapshot(unittest.TestCase):
    def test_lost_last_frame_does_not_undo_ack_or_repeat_leave(self):
        client = Mock()
        client.open_session.return_value = "temporary"
        client.request_delivery_leave.return_value = {"accepted": True}
        client.request_delivery_snapshot.side_effect = TimeoutError()
        peer = DeliveryLanConnection(DeliveryLanConfig("127.0.0.1", 19477, "B", Path("fake.pem"), "invite"))
        self.addCleanup(peer.close, wait=True)
        with patch("rover.desktop.mountain_lan_client.connect_expert_management", return_value=nullcontext(client)):
            peer.leave()
            peer.start()
            self.assertTrue(peer.done.wait(2))
        client.request_delivery_leave.assert_called_once_with("temporary")
        client.request_delivery_snapshot.assert_called_once_with("temporary")
        self.assertTrue(peer.left_voluntarily.is_set())
        self.assertIsNone(peer.error)
        self.assertIsNone(peer.leave_snapshot)

    def test_either_departure_order_reads_host_result_before_disconnecting(self):
        for first, last in ("AB", "BA"):
            with self.subTest(first=first), TemporaryDirectory() as folder, ExitStack() as stack:
                port = _available_base_port()
                host = DeliveryLanConnection(
                    DeliveryLanConfig("127.0.0.1", port, "A", None, "owner"),
                    DeliveryLanHost("short", "normal", Path(folder), "invite"),
                )
                stack.callback(host.room.close, wait=True)
                stack.callback(host.close, wait=True)
                host.start()
                self.assertTrue(host.room.ready.wait(4))
                guest = DeliveryLanConnection(DeliveryLanConfig("127.0.0.1", port, "B", host.room.ca_file, "invite"))
                stack.callback(guest.close, wait=True)
                guest.start()
                peers = {"A": host, "B": guest}
                for peer in peers.values():
                    peer.activate_input()
                deadline = monotonic() + 4
                while monotonic() < deadline:
                    view = guest.consume_snapshot()
                    if view and all(c["receiving"] for c in view["controls"].values()):
                        break
                    sleep(0.02)
                else:
                    self.fail(host.error or guest.error or "room never started")
                for seat in (first, last):
                    peer = peers[seat]
                    peer.leave()
                    self.assertTrue(peer.done.wait(2))
                    self.assertTrue(peer.left_voluntarily.is_set(), peer.error)
                    self.assertEqual(peer.leave_snapshot["seat"], seat)
                    self.assertTrue(peer.leave_snapshot["controls"][seat]["left"])
                    result = peer.leave_snapshot["state"]["result"]
                    if seat == first:
                        self.assertTrue(peer.leave_snapshot["controls"][seat]["ai"])
                        self.assertIsNone(result)
                    else:
                        self.assertEqual(result["reason"], "both_left")
                        self.assertFalse(result["succeeded"])


class TestLanLeaveUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.launcher = DeliveryLaunchDialog(DELIVERY_ROUTES)
        self.addCleanup(dispose_widget, self.launcher)
        self.session = DeliveryLanSession(self.launcher, "software")
        self.addCleanup(self.session.close, wait=True, notify=False)

    def _join(self):
        _, self.sim = build_delivery("short", ai_truck=None)
        self.sim.elapsed_s = 8.0
        self.peer = Mock(
            config=DeliveryLanConfig("127.0.0.1", 19477, "A", None, "owner"),
            done=Event(), left_voluntarily=Event(), feedback=Queue(), room=None, host=None,
        )
        self.peer.consume_snapshot.return_value = {
            "state": encode_delivery_snapshot(self.sim), "controls": {"B": {"connected": True}},
        }
        self.session.connection = self.peer
        self.session._poll()

    def _ack(self, view):
        self.session.window.close()
        self.peer.leave_snapshot = view
        self.peer.left_voluntarily.set()
        self.session._poll()
        self.assertIsNone(self.session.window)
        self.peer.close.assert_called_once()

    def test_second_voluntary_exit_presents_one_authoritative_failure(self):
        self._join()
        for seat in "BA":
            self.sim.leave_delivery_seat(seat)
        self._ack({"seat": "A", "state": encode_delivery_snapshot(self.sim), "controls": {}})
        dialogs = self.launcher.findChildren(DeliveryResultDialog)
        self.assertEqual(len(dialogs), 1)
        labels = " ".join(label.text() for label in dialogs[0].findChildren(QLabel))
        self.assertIn("运输失败", labels)
        self.assertIn("两名驾驶员均已退出", labels)
        self.assertIn("我的联机记录", labels)
        self.assertTrue(dialogs[0].retry_button.isHidden())

    def test_first_exit_shows_takeover_not_a_result(self):
        self._join()
        self.sim.leave_delivery_seat("A")
        self._ack({"seat": "A", "state": encode_delivery_snapshot(self.sim),
                   "controls": {"A": {"left": True, "ai": True}}})
        self.assertFalse(self.launcher.findChildren(DeliveryResultDialog))
        text = self.launcher.findChild(QMessageBox).text()
        self.assertIn("AI", text)
        self.assertIn("我的联机记录", text)
        self.assertIn("本机记录", text)

    def test_ack_without_final_frame_never_infers_a_result_or_ai(self):
        self._join()
        self._ack(None)
        self.assertFalse(self.launcher.findChildren(DeliveryResultDialog))
        text = self.launcher.findChild(QMessageBox).text()
        self.assertNotIn("AI", text)
        self.assertIn("我的联机记录", text)

    def test_unrelated_route_is_not_a_settlement_for_this_room(self):
        self._join()
        for seat in "BA":
            self.sim.leave_delivery_seat(seat)
        mismatch = dict(encode_delivery_snapshot(self.sim), route="different")
        self._ack({"seat": "A", "state": mismatch, "controls": {}})
        self.assertFalse(self.launcher.findChildren(DeliveryResultDialog))
        self.assertIn("暂未收到", self.launcher.findChild(QMessageBox).text())

    def test_link_loss_followed_by_close_is_not_a_voluntary_exit(self):
        self._join()
        self.session.window.connection_error = "断线"
        self.session.window.close()
        self.app.processEvents()
        self.peer.leave.assert_not_called()
        self.assertFalse(self.launcher.findChildren(DeliveryResultDialog))
        self.assertIn("我的联机记录", self.launcher.findChild(QMessageBox).text())

    def test_refresh_distinguishes_closed_without_result_from_double_departure(self):
        profile, login = Mock(), TianmenLogin("player", "temporary")
        one = {"route": "short", "difficulty": "normal", "status": "running"}
        ended = [dict(one, status="aborted"),
                 dict(one, status="finished", result={"succeeded": False, "reason": "both_left"})]
        with patch(f"{_UI}.list_player_matches", side_effect=[[one], ended]) as lookup:
            dialog = _PlayerHistoryDialog(self.launcher, profile, login)
            dialog.show()
            for expected in (1, 2):
                deadline = monotonic() + 2
                while dialog.table.rowCount() != expected and monotonic() < deadline:
                    QTest.qWait(10)
                self.assertEqual(dialog.table.rowCount(), expected)
                lookup.assert_called_with(profile, login)
                if expected == 1:
                    dialog.refresh_button.click()
            self.assertIn("未结算", dialog.table.item(0, 3).text())
            self.assertIn("双方", dialog.table.item(1, 3).text())
            self.assertIn("失败", dialog.table.item(1, 3).text())
