"""A UE LAN seat can only display snapshots and send its own controls."""

from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

from rover.core.mountain_simulation import MountainDriveInput
from rover.core.mountain_traffic import DeliveryResult
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_lan_client import DeliveryLanConfig, DeliveryLanConnection
from rover.desktop.tianmen_ue_lan import DeliveryLanUE


def connection(player="A"):
    return DeliveryLanConnection(DeliveryLanConfig("127.0.0.1", 19477, player, Path("test.pem"), "test"))


HOLD = MountainDriveInput(0.0, 1.0, 0.0)
DRIVE = dict(focused=True, throttle=1.0, steer=.5, brake=False, limit=24, action="")


def driver(player="A", **kwargs):
    return DeliveryLanUE(player, route="short", difficulty="normal", **kwargs)


class TestCancelInput(unittest.TestCase):
    def test_cancel_discards_pending_actions_and_holds_the_brake(self):
        seat = connection()
        seat.submit_input(MountainDriveInput(1.0, 0.0, 0.4))
        seat.request_action("park")
        seat.request_action("cargo")
        seat.cancel_input()
        self.assertEqual(seat._current_input(), HOLD)
        self.assertTrue(seat._actions.empty())
        self.assertFalse(seat.done.is_set())
        seat.request_action("park")
        self.assertEqual(seat._actions.get_nowait(), "park")


class TestDeliveryLanUE(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("rover.desktop.tianmen_ue_lan.monotonic", return_value=1.0))
        _, self.sim = build_delivery("short", ai_truck=None)
        self.sim.toggle_parking_brake("A")
        self.link = connection()
        self.ue = driver()
        self.ue.update(self.sim, self.link)

    def test_seat_controls_use_host_snapshot_without_running_a_second_simulation(self):
        before = self.sim.vehicle("A")
        self.ue._exchange(DRIVE | {"action": "park"})
        self.clock.return_value += .05
        frame, status = self.ue._exchange(DRIVE)
        self.assertEqual(status, "")
        self.assertEqual(frame["a"]["steer"], .5)
        self.assertEqual(frame["b"]["steer"], 0)
        self.assertFalse(frame["a"]["parked"])
        self.assertEqual(self.link._actions.get_nowait(), "park")
        self.assertTrue(self.link._actions.empty())
        sent = self.link._current_input()
        self.assertGreater(sent.throttle, 0)
        self.assertEqual(sent.steering, -.5)
        self.assertAlmostEqual(sent.forward_speed_limit_mps, 24 / 3.6)
        self.assertEqual(self.sim.elapsed_s, 0)
        self.assertIs(self.sim.vehicle("A"), before)
        self.assertFalse(self.link._drive_ready.is_set())

    def test_guest_uses_b_slot_and_preserves_park_and_cargo_at_host(self):
        guest, link = driver("B"), connection("B")
        guest.update(self.sim, link)
        frame, _ = guest._exchange(DRIVE | {"action": "service"})
        self.assertTrue(frame["b"]["parked"])
        self.assertFalse(frame["b"]["serviced"])
        self.assertEqual(frame["b"]["steer"], .5)
        self.assertEqual(link._current_input().throttle, 0)
        self.assertEqual(link._actions.get_nowait(), "cargo")
        with self.assertRaises(ValueError):
            guest.update(self.sim, self.link)

    def test_menu_brakes_and_requests_park_once_after_fresh_stopped_snapshots(self):
        self.ue._exchange(DRIVE)
        menu = DRIVE | {"menu": True, "action": "service"}
        self.ue._exchange(menu)
        self.assertEqual(self.link._current_input(), HOLD)
        self.assertTrue(self.link._actions.empty())
        self.ue.update(self.sim, self.link)  # First snapshot could predate braking.
        self.assertTrue(self.link._actions.empty())
        self.clock.return_value += .15
        self.ue.update(self.sim, self.link)
        for _ in range(3):
            frame, status = self.ue._exchange(menu)
            self.assertEqual(status, "")
            self.assertEqual(frame["a"]["steer"], 0)
        self.assertEqual(self.link._actions.get_nowait(), "park")
        self.assertTrue(self.link._actions.empty())
        self.assertFalse(self.sim.vehicle("A").parking_brake)
        self.sim.toggle_parking_brake("A")
        self.ue.update(self.sim, self.link)
        self.ue._exchange(menu)
        self.assertTrue(self.link._actions.empty())

    def test_menu_does_not_request_park_while_moving_or_reconnecting(self):
        self.ue._exchange(DRIVE | {"menu": True})
        for _ in range(4):
            self.sim.step(MountainDriveInput(1.0, 0, 0), HOLD, 1 / 60)
            self.assertGreater(self.sim.vehicle("A").truck.speed_mps, 0)
            self.ue.update(self.sim, self.link)
        self.assertTrue(self.link._actions.empty())
        self.ue.update(self.sim, self.link, status="reset_required")
        self.ue._exchange(DRIVE | {"menu": True})
        self.assertIsNone(self.ue.take_room_action())
        self.assertTrue(self.link._actions.empty())
        self.ue._exchange(DRIVE | {"action": "recover"})
        self.assertEqual(self.ue.take_room_action(), "recover")

    def test_disconnect_cancels_pending_menu_park_and_never_treats_menu_enter_as_reset(self):
        menu = DRIVE | {"menu": True}
        self.ue._exchange(menu)
        self.ue.update(self.sim, self.link)
        self.ue.update(self.sim, self.link)
        self.assertFalse(self.link._actions.empty())
        self.ue.set_room_prompt("reset_required")
        self.assertTrue(self.link._actions.empty())
        self.ue._exchange(menu)
        self.ue._exchange(menu | {"action": "recover"})
        self.assertIsNone(self.ue.take_room_action())
        self.ue._exchange(DRIVE | {"action": "recover"})
        self.assertEqual(self.ue.take_room_action(), "recover")

    def test_menu_survives_an_ongoing_trip_without_freezing_the_room(self):
        menu = DRIVE | {"menu": True}
        self.ue._exchange(menu)
        self.sim.toggle_parking_brake("B")
        initial = self.sim.vehicle("B").truck.s_m
        for _ in range(5):
            self.sim.step(HOLD, MountainDriveInput(1, 0, 0), 1 / 60)
            self.clock.return_value += 1 / 60
            self.ue.update(self.sim, self.link)
            frame, status = self.ue._exchange(menu)
            self.assertEqual(status, "")
            self.assertEqual(frame["elapsed_s"], self.sim.elapsed_s)
        self.assertLess(self.sim.vehicle("B").truck.s_m, initial)
        self.ue._exchange(menu | {"focused": False})
        self.assertTrue(self.link._actions.empty())
        self.assertEqual(self.link._current_input(), HOLD)

    def test_wait_pause_lost_focus_and_stale_input_drop_edges_and_brake(self):
        for event in ("waiting", "paused", "reconnecting", "both_offline", "host_offline",
                      "host_retry", "unfocused", "stale", "network"):
            with self.subTest(event=event):
                self.ue.update(self.sim, self.link)
                self.ue._exchange(DRIVE | {"action": "park"})
                self.assertGreater(self.link._current_input().throttle, 0)
                if event == "unfocused":
                    self.ue._exchange(DRIVE | {"focused": False, "action": "service"})
                elif event == "stale":
                    self.ue._exchange(None, stale=True)
                elif event == "network":
                    self.clock.return_value += .4
                    self.ue.update(self.sim, self.link, fresh=False)
                    _, status = self.ue._exchange(DRIVE | {"action": "service"})
                    self.assertEqual(status, "retrying")  # Wait for Qt to confirm the link is closed.
                else:
                    self.ue.update(self.sim, self.link, status=event)
                    _, status = self.ue._exchange(DRIVE | {"action": "service"})
                    self.assertEqual(status, event)
                self.assertEqual(self.link._current_input(), HOLD)
                self.assertTrue(self.link._actions.empty())

    def test_reconnect_requires_fresh_same_trip_and_leaves_authority_with_qt(self):
        self.ue._exchange(DRIVE | {"action": "park"})
        self.ue.pause()
        self.assertEqual(self.link._current_input(), HOLD)
        self.assertTrue(self.link._actions.empty())
        new = connection()
        self.ue.update(self.sim, new, fresh=False)
        _, status = self.ue._exchange(DRIVE | {"action": "service"})
        self.assertEqual(status, "retrying")
        self.assertTrue(new._actions.empty())
        self.assertEqual(new._current_input(), HOLD)
        self.ue.update(self.sim, new)
        self.ue._exchange(DRIVE)
        self.assertGreater(new._current_input().throttle, 0)
        self.assertEqual(self.link._current_input(), HOLD)
        self.assertFalse(new.config.reset_fault)
        new.done.set()
        _, status = self.ue._exchange(DRIVE | {"action": "park"})
        self.assertEqual(status, "retrying")
        self.assertTrue(new._actions.empty())
        self.assertEqual(new._current_input(), HOLD)
        with self.assertRaises(ValueError):
            self.ue.update(build_delivery("long", ai_truck=None)[1], connection())

    def test_recovery_edge_does_not_survive_focus_loss_or_resume(self):
        self.ue.set_room_prompt("reset_required")
        self.ue._exchange(DRIVE)
        self.ue._exchange(DRIVE | {"action": "recover"})
        self.ue._exchange(DRIVE | {"focused": False})
        self.assertIsNone(self.ue.take_room_action())
        self.ue._exchange(DRIVE | {"action": "recover"})
        self.ue.update(self.sim, self.link)
        self.assertIsNone(self.ue.take_room_action())

    def test_reconnect_between_two_ue_packets_discards_old_seat_input(self):
        self.ue._exchange(DRIVE)
        self.ue.pause()
        new = connection()
        self.ue.update(self.sim, new)
        # The worker did not have a chance to send a paused reply before reconnection.
        self.ue._exchange(DRIVE | {"action": "park"})
        self.assertEqual(new._current_input(), HOLD)
        self.assertTrue(new._actions.empty())
        self.ue._exchange(DRIVE | {"action": "service"})
        self.assertGreater(new._current_input().throttle, 0)
        self.assertEqual(new._actions.get_nowait(), "cargo")

    def test_render_at_ten_and_twenty_hz_interpolates_only_pose_and_snaps_teleports(self):
        for step in (.1, .05):
            with self.subTest(step=step):
                ue = driver()
                a = self.sim.vehicle("A")
                self.sim._vehicles["A"] = replace(a, truck=replace(a.truck, speed_mps=5))
                ue.update(self.sim, self.link)
                first, _ = ue._exchange(DRIVE)
                for move, fraction in ((5 * step, .5), (50.0, 1.0)):
                    a = self.sim.vehicle("A")
                    self.sim._vehicles["A"] = replace(
                        a, truck=replace(a.truck, x_m=a.truck.x_m + move), loaded=not a.loaded,
                    )
                    self.sim.elapsed_s += step
                    self.clock.return_value += step
                    ue.update(self.sim, self.link)
                    self.clock.return_value += step / 2
                    middle, _ = ue._exchange(DRIVE)
                    self.assertAlmostEqual(middle["a"]["x_cm"], first["a"]["x_cm"] + 100 * move * fraction)
                    self.assertEqual(middle["a"]["loaded"], not a.loaded)
                    self.clock.return_value += step / 2
                    first, _ = ue._exchange(DRIVE)

    def test_terminal_state_is_forwarded_even_if_connection_has_ended(self):
        self.ue._exchange(DRIVE | {"action": "park"})
        result = DeliveryResult("短途", True, 3.0, 0.2, ())
        self.sim._delivery_result = result
        self.link.done.set()
        self.ue.update(self.sim, self.link)
        frame, status = self.ue._exchange(DRIVE | {"action": "service"})
        self.assertEqual(status, "")
        self.assertTrue(frame["done"] and frame["success"])
        self.assertIs(self.sim.delivery_result, result)
        self.assertEqual(self.link._current_input(), HOLD)
        self.assertTrue(self.link._actions.empty())
        self.ue.update(build_delivery("short", ai_truck=None)[1], connection())
        self.assertTrue(self.ue._exchange(DRIVE)[0]["done"])

    def test_worker_distinguishes_voluntary_exit_abnormal_exit_and_final_ack(self):
        for code, ack in ((0, False), (7, False), (0, True)):
            with self.subTest(code=code, ack=ack), patch("rover.desktop.tianmen_ue_lan.UEPeer") as factory:
                peer = factory.return_value.__enter__.return_value
                peer.exit_code = None
                peer.acknowledged = ack
                peer.stale = False
                peer.poll.return_value = DRIVE
                peer.reply.side_effect = lambda *args, **kwargs: setattr(peer, "exit_code", code)
                ue = driver(check="render")
                ue.update(self.sim, self.link)
                ue.start()
                self.assertTrue(ue.done.wait(2))
                ue.close(wait=True)
                self.assertTrue(ue.ready)
                self.assertEqual(ue.acknowledged, ack)
                self.assertEqual(bool(ue.error), bool(code))
                self.assertEqual(factory.call_args.kwargs["check"], "render")
                self.assertEqual(self.link._current_input(), HOLD)
                self.assertFalse(self.link._leave_requested.is_set())
