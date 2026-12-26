from dataclasses import replace
from math import degrees, nan, remainder
import unittest

from rover.core.mountain_simulation import REVERSE_SPEED_MPS, _at_road_point
from rover.core.tianmen_ue_session import TianmenUESession


_STEP = 1 / 60
_IDLE = dict(throttle=0, steer=0, brake=False, limit=14)


def advance(session, frames=1, **controls):
    for _ in range(frames):
        session.advance(_STEP, **(_IDLE | controls))


def place(session, role, station, *, lateral=0.0, parked=False):
    sim = session.simulation
    vehicle = sim.vehicle(role)
    truck = _at_road_point(sim.road.at(station), lateral, vehicle.truck.dimensions, reverse=role == "B")
    sim._vehicles[role] = replace(vehicle, truck=truck, parking_brake=parked)


class TestTianmenUESession(unittest.TestCase):
    def test_all_routes_and_difficulties_keep_their_stations_and_settle_both_roles(self):
        for route, label, start, bay in (("short", "短途", 5175, 5645), ("medium", "中途", 4075, 4800),
                                          ("long", "长途", 50, 3050)):
            for difficulty in ("easy", "normal", "hard"):
                for player in ("A", "B"):
                    with self.subTest(route=route, difficulty=difficulty, player=player):
                        session = TianmenUESession(player, route=route, difficulty=difficulty)
                        sim = session.simulation
                        self.assertEqual(sim.ai_truck, "B" if player == "A" else "A")
                        self.assertEqual(sim.difficulty.value, difficulty)
                        self.assertEqual((sim.road.bay_start_m + sim.road.bay_end_m) / 2, bay)
                        state = session.snapshot()
                        for role in ("A", "B"):
                            self.assertEqual(state[role.lower()]["collisions"], sim.vehicle(role).impact.collision_count)
                        self.assertEqual((state["route"], state["difficulty"]), (route, difficulty))
                        self.assertEqual((state["start_m"], state["end_m"], state["bay_center_m"]),
                                         (start, 5950, bay))
                        self.assertEqual((state["a"]["s_m"], state["b"]["s_m"]), (start, 5950))
                        self.assertEqual((state["reason"], state["falling_truck"]), ("", ""))
                        advance(session, action="park", throttle=1)
                        self.assertFalse(session.snapshot()[player.lower()]["parked"])
                        place(session, "A", 5950, parked=True)
                        place(session, "B", start, parked=True)
                        advance(session, action="service")
                        final = session.snapshot()
                        self.assertTrue(final["done"] and final["success"])
                        self.assertEqual(session.result.route_label, label)
                        self.assertEqual((final["reason"], final["falling_truck"]), ("", ""))
                        self.assertFalse(final["a"]["loaded"])
                        self.assertTrue(final["b"]["loaded"])
                        self.assertEqual((final["a"]["health"], final["b"]["health"]), (100, 100))

    def test_invalid_route_or_difficulty_is_not_replaced_with_a_default(self):
        for options in (dict(route=""), dict(route="bad"), dict(route=None), dict(difficulty="medium"),
                        dict(difficulty=None), dict(difficulty="HARD")):
            with self.subTest(options=options), self.assertRaises(ValueError):
                TianmenUESession(**options)

    def test_player_is_fixed_for_a_round_and_does_not_swap_snapshot_slots(self):
        default = TianmenUESession()
        self.assertEqual(default.player, "A")
        session = TianmenUESession(player="B")
        self.assertEqual(session.player, "B")
        self.assertEqual(session.simulation.ai_truck, "A")
        self.assertEqual(session.snapshot(), default.snapshot())
        with self.assertRaises(AttributeError):
            session.player = "A"
        for invalid in ("", "a", "AB", None):
            with self.subTest(player=invalid), self.assertRaises(ValueError):
                TianmenUESession(player=invalid)

    def test_short_delivery_starts_parked_in_the_level_coordinate_system(self):
        session = TianmenUESession()
        sim = session.simulation
        self.assertEqual(sim.ai_truck, "B")
        state = session.snapshot()
        self.assertEqual(state["elapsed_s"], 0)
        self.assertEqual((state["route"], state["difficulty"]), ("short", "normal"))
        self.assertFalse(state["done"])
        self.assertFalse(state["success"])
        self.assertEqual(state["phase"], "waiting")
        origin = sim.road.samples[0]
        for role, station in (("A", 5175), ("B", 5950)):
            truck, pose = sim.vehicle(role).truck, state[role.lower()]
            self.assertEqual(pose["s_m"], station)
            self.assertEqual(pose["loaded"], role == "A")
            self.assertTrue(pose["parked"])
            self.assertFalse(pose["serviced"] or pose["in_zone"] or pose["reversing"])
            self.assertEqual((pose["speed_mps"], pose["steer"], pose["health"]), (0, 0, 100))
            self.assertAlmostEqual(pose["x_cm"], 100 * (truck.x_m - origin.x_m))
            self.assertAlmostEqual(pose["y_cm"], 100 * (origin.y_m - truck.y_m))
            self.assertAlmostEqual(pose["z_cm"], 100 * (truck.z_m - origin.z_m))
            self.assertAlmostEqual(pose["pitch_deg"], degrees(truck.pitch_rad))
            self.assertLessEqual(abs(pose["yaw_deg"]), 180)
            self.assertAlmostEqual(remainder(pose["yaw_deg"] + degrees(truck.heading_rad), 360), 0)
        self.assertEqual(session.snapshot(), state)

    def test_pedal_speed_band_forward_reverse_and_steering(self):
        session = TianmenUESession()
        initial = session.snapshot()["a"]
        advance(session, 4, throttle=1)
        self.assertEqual(session.snapshot()["a"], initial)
        advance(session, action="park")
        advance(session, 10, limit=0, throttle=1)
        self.assertEqual(session.snapshot()["a"]["speed_mps"], 0)
        advance(session, 110, limit=6, throttle=1, steer=.3)
        forward = session.snapshot()["a"]
        self.assertEqual(forward["steer"], .3)
        self.assertGreater(forward["yaw_deg"], initial["yaw_deg"])
        self.assertAlmostEqual(forward["speed_mps"], 6 / 3.6)
        advance(session, throttle=-1, action="park")
        braking = session.snapshot()["a"]
        self.assertFalse(braking["parked"] or braking["reversing"])
        self.assertLess(braking["speed_mps"], forward["speed_mps"])
        advance(session, 90, throttle=-1)
        reversing = session.snapshot()["a"]
        self.assertTrue(reversing["reversing"])
        self.assertAlmostEqual(reversing["speed_mps"], REVERSE_SPEED_MPS)
        advance(session, brake=True, throttle=-1)
        self.assertLess(session.snapshot()["a"]["speed_mps"], REVERSE_SPEED_MPS)

    def test_raising_the_speed_band_under_power_preserves_the_desktop_pedal_ramp(self):
        # A 20% pedal press is full drive in the first band and half drive
        # immediately after switching to the 40% band, until the pedal catches up.
        session = TianmenUESession()
        advance(session, action="park")
        advance(session, 44, throttle=1, limit=6)
        before = session.snapshot()["a"]["speed_mps"]
        advance(session, throttle=1, limit=6)
        middle = session.snapshot()["a"]["speed_mps"]
        advance(session, throttle=1, limit=14)
        after = session.snapshot()["a"]["speed_mps"]
        self.assertGreater(after, middle)
        self.assertLess(after - middle, .8 * (middle - before))

    def test_player_b_drives_downhill_and_halt_only_parks_b(self):
        session = TianmenUESession(player="B")
        initial = session.snapshot()
        advance(session, 60, throttle=1)
        self.assertEqual(session.snapshot()["b"], initial["b"])
        advance(session, action="park")
        advance(session, 60, throttle=1, steer=.3)
        moving = session.snapshot()
        self.assertGreater(moving["a"]["s_m"], initial["a"]["s_m"])
        self.assertLess(moving["b"]["s_m"], initial["b"]["s_m"])
        self.assertFalse(moving["b"]["reversing"])
        self.assertEqual(moving["b"]["steer"], .3)
        session.halt()
        stopped = session.snapshot()
        self.assertEqual(stopped["a"], moving["a"])
        self.assertEqual(stopped["b"], moving["b"] | dict(parked=True, speed_mps=0, steer=0))
        advance(session, 10, throttle=1)
        self.assertEqual(session.snapshot()["b"], stopped["b"])

    def test_halt_neutralizes_pedals_and_steering_and_requires_park_release(self):
        session = TianmenUESession()
        advance(session, action="park")
        advance(session, 60, throttle=1, steer=-.3)
        a = session.snapshot()["a"]
        self.assertGreater(a["speed_mps"], 0)
        session.halt()
        session.halt()
        stopped = session.snapshot()["a"]
        self.assertEqual(stopped, a | dict(steer=0, speed_mps=0, parked=True))
        advance(session, 10, throttle=1)
        self.assertEqual(session.snapshot()["a"], stopped)
        advance(session, action="park", throttle=1)
        self.assertLess(session.snapshot()["a"]["speed_mps"], .01)

    def test_manual_service_needs_full_truck_and_parking_then_settles_once(self):
        session = TianmenUESession()
        sim = session.simulation
        place(session, "A", sim.destination_zone("A")[0] + 1, parked=True)
        advance(session, action="service")
        self.assertFalse(session.snapshot()["a"]["in_zone"])
        self.assertFalse(session.snapshot()["a"]["serviced"])
        place(session, "A", 5950)
        place(session, "B", 5175, parked=True)
        advance(session, action="service")
        self.assertTrue(session.snapshot()["a"]["in_zone"])
        self.assertFalse(session.snapshot()["a"]["serviced"])
        self.assertTrue(session.snapshot()["b"]["serviced"])
        advance(session, action="park")
        advance(session, action="service")
        result, final = session.result, session.snapshot()
        self.assertTrue(result.succeeded and final["done"] and final["success"])
        self.assertFalse(final["a"]["loaded"])
        self.assertTrue(final["b"]["loaded"])
        advance(session, action="park", throttle=1, steer=1)
        session.halt()
        self.assertIs(session.result, result)
        self.assertEqual(session.snapshot(), final)

    def test_an_open_valley_fall_ends_only_its_own_round(self):
        for role in ("A", "B"):
            session = TianmenUESession(role)
            self.assertIsNone(session.result)
            place(session, role, 5410, lateral=session.simulation.road.bounds(5410)[0] - .5)
            advance(session, 300)
            result, final = session.result, session.snapshot()
            self.assertEqual(result.falling_truck, role)
            self.assertEqual((final["reason"], final["falling_truck"]), ("fall", role))
            self.assertTrue(final["done"])
            self.assertFalse(final["success"])
            self.assertLess(final[role.lower()]["health"], 100)
            self.assertLessEqual(abs(final[role.lower()]["pitch_deg"]), 90)
            advance(session, 10, throttle=1, action="service")
            self.assertIs(session.result, result)
            self.assertEqual(session.snapshot(), final)

    def test_zero_durability_is_distinct_from_a_fall_and_settles_only_once(self):
        session = TianmenUESession("B", route="long", difficulty="hard")
        sim = session.simulation
        a = sim.vehicle("A")
        sim._vehicles["A"] = replace(a, impact=replace(a.impact, health=0.0))
        advance(session)
        final = session.snapshot()
        self.assertTrue(final["done"])
        self.assertFalse(final["success"])
        self.assertEqual((final["reason"], final["falling_truck"]), ("damage", ""))
        self.assertEqual((final["a"]["health"], final["b"]["health"]), (0, 100))
        advance(session, 10, action="service")
        self.assertEqual(session.snapshot(), final)

    def test_player_b_must_park_to_load_then_wait_for_ai_a_to_unload(self):
        session = TianmenUESession(player="B")
        place(session, "B", 5175)
        place(session, "A", 5800)
        advance(session, action="service")
        self.assertFalse(session.snapshot()["b"]["serviced"])
        advance(session, action="park")
        advance(session, action="service")
        loaded = session.snapshot()
        self.assertTrue(loaded["b"]["loaded"] and loaded["b"]["serviced"])
        self.assertFalse(loaded["a"]["serviced"] or loaded["done"])
        place(session, "A", 5950, parked=True)
        advance(session)
        final = session.snapshot()
        self.assertTrue(final["success"] and final["a"]["serviced"])
        self.assertFalse(final["a"]["loaded"])
        self.assertEqual(final["b"], loaded["b"])
        self.assertEqual([vehicle.truck_id for vehicle in session.result.vehicles], ["A", "B"])

    def test_first_truck_on_the_approach_has_to_yield(self):
        for player in ("A", "B"):
            for first in ("A", "B"):
                with self.subTest(player=player, first=first):
                    session = TianmenUESession(player=player)
                    self.assertEqual(session.snapshot()["yielding_truck"], "")
                    road = session.simulation.road
                    approach = road.bay_start_m - 19 if first == "A" else road.bay_end_m + 19
                    place(session, first, approach, parked=True)
                    advance(session)
                    self.assertEqual(session.snapshot()["yielding_truck"], first)

    def test_early_cargo_releases_any_stale_meeting_instruction(self):
        session = TianmenUESession()
        place(session, "A", 5941, parked=True)
        advance(session, action="service")
        self.assertIsNone(session.simulation.passing_phase)
        state = session.snapshot()
        self.assertTrue(state["a"]["serviced"])
        self.assertFalse(state["done"])
        self.assertEqual(state["phase"], "complete")
        self.assertEqual(state["yielding_truck"], "")

    def test_invalid_input_cannot_trigger_an_action_or_tick(self):
        session = TianmenUESession()
        old = session.snapshot()
        for bad in (dict(steer=2), dict(throttle=nan), dict(throttle=-2), dict(limit=30),
                    dict(brake=2), dict(action="reset")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                advance(session, **(dict(action="park") | bad))
        with self.assertRaises(ValueError):
            session.advance(nan, action="park", **_IDLE)
        self.assertEqual(session.snapshot(), old)

    def test_autopilot_traverses_the_meeting_bay_and_both_stations_at_60_hz(self):
        for player in ("A", "B"):
            with self.subTest(player=player):
                self._check_short_delivery(TianmenUESession(player=player))

    def _check_short_delivery(self, session):
        phases = set()
        seen_steering = set()
        for _ in range(300):
            advance(session, 60, autopilot=True)
            state = session.snapshot()
            phases.add(state["phase"])
            if state["phase"] == "ready_to_pass":
                self.assertEqual(state["yielding_truck"], "B")
            for role in ("a", "b"):
                self.assertLessEqual(abs(state[role]["steer"]), 1)
                self.assertLessEqual(abs(state[role]["yaw_deg"]), 180)
                self.assertLessEqual(abs(state[role]["pitch_deg"]), 90)
                self.assertGreaterEqual(state[role]["speed_mps"], 0)
                self.assertTrue(0 <= state[role]["s_m"] <= 6000)
                if abs(state[role]["steer"]) > .01:
                    seen_steering.add(role)
            if state["done"]:
                break
        self.assertEqual(seen_steering, {"a", "b"})
        self.assertTrue({"ready_to_pass", "passing", "ready_to_merge", "complete"} <= phases)
        self.assertTrue(state["success"])
        self.assertGreater(session.result.bay_wait_s, 0)
        self.assertFalse(state["a"]["loaded"])
        self.assertTrue(state["b"]["loaded"])
        self.assertEqual([v.collision_count for v in session.result.vehicles], [0, 0])
        for role in ("a", "b"):
            self.assertTrue(state[role]["in_zone"] and state[role]["parked"] and state[role]["serviced"])
            self.assertEqual(state[role]["health"], 100)
            self.assertEqual(state[role]["speed_mps"], 0)
