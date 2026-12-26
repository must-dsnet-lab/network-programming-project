import copy
from dataclasses import replace
from math import radians
import unittest

from rover.core.mountain_impacts import FallState, ImpactState
from rover.core.mountain_simulation import MountainDriveInput, MountainGear, _at_road_point
from rover.core.mountain_traffic import BayPassingPhase
from rover.core.tianmen_delivery import build_delivery
from rover.protocol.control_codec import AuthorityGeneration, ControlCommand, decode_expert_command, encode_expert_command
from rover.protocol.expert_management_codec import decode_expert_management, encode_expert_management
from rover.protocol.mountain_delivery_codec import apply_delivery_snapshot, encode_delivery_snapshot


class TestMountainDeliveryCodec(unittest.TestCase):
    def test_roll_and_fall_progress_survive_management_round_trip_and_legacy_hosts(self):
        _, server = build_delivery("short", ai_truck=None)
        _, view = build_delivery("short", ai_truck=None)
        vehicle = server.vehicle("B")
        fall = FallState(400, (1.0, 2.0), 3.0, elapsed_s=1.25, grounded_s=.12, out_of_bounds=True)
        server._vehicles["B"] = replace(vehicle, truck=replace(vehicle.truck, roll_rad=radians(-70)),
                                        impact=ImpactState(fall=fall, contact="fall"))
        packet = encode_expert_management("mountain_snapshot_result", 1, state=encode_delivery_snapshot(server))
        state = decode_expert_management(packet)["state"]
        apply_delivery_snapshot(view, state)
        self.assertEqual(view.vehicle("B"), server.vehicle("B"))
        self.assertFalse(view.vehicle("B").fall.landed)

        old = state["vehicles"]["B"]
        del old["truck"]["roll_rad"]
        for key in ("elapsed_s", "grounded_s", "out_of_bounds"):
            del old["impact"]["fall"][key]
        apply_delivery_snapshot(view, state)
        self.assertEqual(view.vehicle("B").truck.roll_rad, 0.0)
        self.assertEqual(view.vehicle("B").fall, FallState(400, (1.0, 2.0), 3.0))

    def test_invalid_roll_or_fall_extension_is_rejected_before_updating_either_seat(self):
        _, view = build_delivery("short", ai_truck=None)
        original = encode_delivery_snapshot(view)
        state = copy.deepcopy(original)
        state["vehicles"]["A"]["parking_brake"] = False
        vehicle = state["vehicles"]["B"]
        fall = vehicle["impact"]["fall"] = dict(start_z_m=400, horizontal_velocity=[1, 2],
                                                downward_speed_mps=3, landed=False)
        for target, key, bad in ((vehicle["truck"], "roll_rad", float("nan")),
                                 (vehicle["truck"], "roll_rad", radians(71)),
                                 (fall, "elapsed_s", -1), (fall, "grounded_s", float("inf")),
                                 (fall, "out_of_bounds", 1)):
            with self.subTest(key=key, bad=bad):
                target[key] = bad
                with self.assertRaises(ValueError):
                    apply_delivery_snapshot(view, state)
                self.assertEqual(encode_delivery_snapshot(view), original)
                del target[key]

    def test_signed_expert_controls_preserve_direction_gear_and_speed_limit(self):
        key = b"mountain controls"
        command = ControlCommand("session", 12, MountainDriveInput(
            0.2, 0, -0.4, reverse=True, gear=MountainGear.SECOND, forward_speed_limit_mps=4,
        ), "window", AuthorityGeneration("epoch", 1))
        packet = encode_expert_command(command, key)
        self.assertEqual(decode_expert_command(packet, key, allow_mountain=True), command)
        with self.assertRaises(ValueError):
            decode_expert_command(packet, key)

    def test_authoritative_snapshot_carries_both_vehicles_and_completed_result(self):
        _, server = build_delivery("short", "hard", ai_truck=None)
        _, view = build_delivery("short", "hard", ai_truck=None)
        for seat in ("A", "B"):
            vehicle = server.vehicle(seat)
            region = server.destination_zone(seat)
            destination = server.road.at(sum(region) / 2)
            truck = _at_road_point(destination, 0, vehicle.truck.dimensions, reverse=seat == "B")
            server._vehicles[seat] = replace(vehicle, truck=truck)
            server.service_cargo(seat)
        self.assertIsNotNone(server.delivery_result)
        server.passing_phase = BayPassingPhase.COMPLETE
        server.yielding_truck = "B"
        server._deform_guardrail(5300, 8, 15000)

        state = encode_delivery_snapshot(server)
        encode_expert_management("mountain_snapshot_result", 7, state=state)
        apply_delivery_snapshot(view, state)
        self.assertEqual(view.vehicle("A"), server.vehicle("A"))
        self.assertEqual(view.vehicle("B"), server.vehicle("B"))
        self.assertEqual(view.delivery_result, server.delivery_result)
        self.assertEqual(view.passing_phase, BayPassingPhase.COMPLETE)
        self.assertEqual(view.yielding_truck, "B")
        self.assertEqual(view.guardrail_deflection_m(5300), server.guardrail_deflection_m(5300))

    def test_snapshot_fall_and_invalid_state_do_not_partially_replace_replica(self):
        _, server = build_delivery("short", ai_truck=None)
        _, view = build_delivery("short", ai_truck=None)
        vehicle = server.vehicle("B")
        fall = FallState(400, (1.0, 2.0), 3.0)
        server._vehicles["B"] = replace(vehicle, impact=ImpactState(
            health=73, fall=fall, contact="fall", collision_count=2,
        ))
        state = encode_delivery_snapshot(server)
        apply_delivery_snapshot(view, state)
        self.assertEqual(view.vehicle("B").fall, fall)
        self.assertEqual(view.vehicle("B").health, 73)
        before = encode_delivery_snapshot(view)
        broken = copy.deepcopy(state)
        broken["vehicles"]["A"]["parking_brake"] = False
        broken["vehicles"]["B"]["truck"]["z_m"] = float("nan")
        with self.assertRaises(ValueError):
            apply_delivery_snapshot(view, broken)
        self.assertEqual(encode_delivery_snapshot(view), before)

    def test_replica_preserves_old_and_new_host_dimensions_and_rejects_invalid_footprints(self):
        _, view = build_delivery("short", ai_truck=None)
        state = encode_delivery_snapshot(view)
        for length, width in ((9.243, 2.60), (8.557013511657715, 2.53940486907959)):
            for vehicle in state["vehicles"].values():
                vehicle["truck"]["dimensions"] = {"length_m": length, "width_m": width}
            apply_delivery_snapshot(view, state)
            for seat in ("A", "B"):
                body = view.vehicle(seat).truck.dimensions
                self.assertAlmostEqual(body.length_m, length)
                self.assertAlmostEqual(body.width_m, width)
        truck = state["vehicles"]["A"]["truck"]
        for invalid_width in (float("nan"), 7.0):
            truck["dimensions"]["width_m"] = invalid_width
            with self.assertRaises(ValueError):
                apply_delivery_snapshot(view, state)
        del truck["dimensions"]
        apply_delivery_snapshot(view, state)
        self.assertEqual(view.vehicle("A").truck.dimensions.length_m, 9.243)

    def test_finished_snapshot_fits_tls_record_after_many_shallow_guardrail_hits(self):
        _, sim = build_delivery("long", "easy", ai_truck=None)
        for i in range(65):
            sim._deform_guardrail(3800 + i * 2, 3.53123456789123456, 15000)
        for seat in ("A", "B"):
            vehicle = sim.vehicle(seat)
            impact = replace(vehicle.impact, health=0 if seat == "A" else 1.81712103789531,
                             collision_count=33, contact="guardrail",
                             last_collision_normal=(0.2534726120987601, 0.967341278167452),
                             last_collision_speed_mps=3.53123456789123456)
            sim._vehicles[seat] = replace(vehicle, impact=impact)
        sim._settle_delivery()
        self.assertIsNotNone(sim.delivery_result)
        encode_expert_management(
            "mountain_snapshot_result", 7, state=encode_delivery_snapshot(sim), seat="A",
            controls={seat: {"connected": True, "enabled": True, "fault_latched": False}
                      for seat in ("A", "B")},
        )
