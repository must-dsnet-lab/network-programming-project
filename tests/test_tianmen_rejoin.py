"""Room UI intents are separate from driving input and require a matching state."""
import unittest
from unittest.mock import Mock
from threading import Event

from rover.core.tianmen_delivery import build_delivery
from rover.desktop.tianmen_ue_lan import DeliveryLanUE


class RoomInputTest(unittest.TestCase):
    def test_disconnected_keys_are_consumed_once_and_cannot_toggle_parking(self):
        _, sim = build_delivery("short", ai_truck=None)
        link = Mock(done=Event())
        link.config.seat = "A"
        driver = DeliveryLanUE("A", route="short", difficulty="normal")
        driver.update(sim, link)
        driver.set_peer_state("offline")
        key = dict(focused=True, brake=True, throttle=0, steer=0, limit=14, action="reconnect")
        self.assertEqual(driver._exchange(key)[0]["peer"], "offline")
        self.assertIsNone(driver.take_room_action())
        driver.pause()
        driver._exchange(dict(key, action=""))
        driver._exchange(key)
        self.assertIsNone(driver.take_room_action())  # Qt has not yet released the original link.
        driver.set_room_prompt("reconnecting")
        driver._exchange(key)
        self.assertEqual(driver.take_room_action(), "reconnect")
        self.assertIsNone(driver.take_room_action())
        driver.set_room_prompt("reset_required")
        driver._exchange(dict(key, action="recover", focused=False))
        self.assertIsNone(driver.take_room_action())
        driver._exchange(dict(key, action="recover"))
        self.assertEqual(driver.take_room_action(), "recover")
        link.request_action.assert_not_called()
