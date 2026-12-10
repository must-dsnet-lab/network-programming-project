import unittest
from dataclasses import replace
from math import cos, pi, sin

from rover.core.mountain_impacts import Difficulty, ImpactState, resolve_impacts
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_simulation import (
    LARGE_TRUCK, MountainDriveInput, _at_road_point, _drive_truck, _footprint, _road_contact, _vehicle_clearance,
)


class TestMountainImpacts(unittest.TestCase):
    road = MountainRoad(
        (RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(100, 100, 0, 0, 0, 10)),
        0, 0, _bay_extra_width_m=0,
    )
    dt = 0.02

    def resolve(self, before, after, state=None, difficulty=Difficulty.NORMAL):
        return resolve_impacts(
            self.road, before, after, (ImpactState(), ImpactState()) if state is None else state, self.dt,
            difficulty=difficulty, masses_kg=(15_000, 15_000),
        )

    def edge_attempt(self, speed, heading=-0.30):
        side = -1 if heading < 0 else 1
        before = replace(_at_road_point(self.road.at(25), 0.0, LARGE_TRUCK),
                         heading_rad=heading, speed_mps=speed)
        half_width = max(y * side for _, y in _footprint(before))
        lateral = side * (5.0 - half_width - 0.002)
        before = replace(before, y_m=lateral, lateral_m=lateral)
        after = replace(before, x_m=before.x_m + speed * self.dt * cos(heading),
                        y_m=before.y_m + speed * self.dt * sin(heading))
        other = _at_road_point(self.road.at(80), 0, LARGE_TRUCK)
        return (before, other), (after, other)

    def test_hits_keep_tangential_motion_and_push_inward_without_crossing_guardrail(self):
        before, proposal = self.edge_attempt(9)
        trucks, states = self.resolve(before, proposal)
        self.assertEqual(states[0].contact, "guardrail")
        self.assertLess(states[0].health, 100)
        self.assertGreater(trucks[0].speed_mps, 0)
        self.assertGreater(states[0].rebound_y_mps, 0)
        self.assertIsNone(_road_contact(self.road, _footprint(trucks[0]), near_station_m=trucks[0].s_m))
        self.assertEqual(states[1].health, 100)

    def test_damage_scales_with_normal_impact_speed_and_difficulty(self):
        before, proposal = self.edge_attempt(9, -0.6)
        results = [self.resolve(before, proposal, difficulty=mode) for mode in Difficulty]
        easy, normal, hard = [states[0].health for _, states in results]
        self.assertGreater(easy, 92.0)
        self.assertAlmostEqual(normal, 85.537, delta=0.02)
        self.assertLess(hard, 67.0)
        self.assertTrue(all(trucks[0] == results[0][0][0] for trucks, _ in results))
        before, proposal = self.edge_attempt(5, -0.6)
        self.assertGreater(self.resolve(before, proposal)[1][0].health, normal)

    def test_boundary_recoil_creates_space_to_correct_after_an_oblique_hit(self):
        for side, contact in ((-1, "guardrail"), (1, "rock_wall")):
            with self.subTest(contact=contact):
                before, proposal = self.edge_attempt(9, heading=side * 0.6)
                trucks, states = self.resolve(before, proposal)
                self.assertEqual(states[0].contact, contact)
                self.assertLess(trucks[0].speed_mps, 4.0)
                for _ in range(15):
                    candidate = _drive_truck(
                        self.road, trucks[0], MountainDriveInput(0.0, 0.0, 0.0), self.dt, loaded=False,
                    )
                    trucks, states = self.resolve(trucks, (candidate, trucks[1]), states)
                gap = 5.0 - max(y * side for _, y in _footprint(trucks[0]))
                self.assertGreater(gap, 0.20)
                self.assertEqual(states[0].collision_count, 1)

    def test_light_scrape_keeps_the_truck_drivable(self):
        before, proposal = self.edge_attempt(5, -0.1)
        trucks, states = self.resolve(before, proposal, difficulty=Difficulty.HARD)
        self.assertEqual(states[0].contact, "guardrail")
        self.assertGreater(trucks[0].speed_mps, 4.4)
        self.assertGreater(states[0].health, 99.0)

    def test_contact_cannot_drain_health_every_physics_step(self):
        before, proposal = self.edge_attempt(9)
        _, states = self.resolve(before, proposal)
        held = (replace(states[0], rebound_x_mps=0.0, rebound_y_mps=0.0), states[1])
        before, proposal = self.edge_attempt(5)
        _, repeated = self.resolve(before, proposal, held)
        self.assertEqual(repeated[0].health, states[0].health)
        self.assertEqual(repeated[0].collision_count, states[0].collision_count)
        self.assertEqual(repeated[0].last_collision_speed_mps, states[0].last_collision_speed_mps)

    def test_another_contact_after_separation_applies_damage_again(self):
        before, proposal = self.edge_attempt(9)
        _, states = self.resolve(before, proposal)
        clear = (replace(before[0], y_m=-1.0), before[1])
        released = states
        for _ in range(70):
            clear, released = self.resolve(clear, clear, released)
        _, second_hit = self.resolve(before, proposal, released)
        self.assertLess(second_hit[0].health, states[0].health)

    def test_head_on_trucks_exchange_impulse_and_separate(self):
        a = replace(_at_road_point(self.road.at(25), 0, LARGE_TRUCK), speed_mps=10)
        b = replace(_at_road_point(self.road.at(34.38), 0, LARGE_TRUCK), heading_rad=pi, speed_mps=10)
        proposals = (replace(a, x_m=a.x_m + 0.2), replace(b, x_m=b.x_m - 0.2))
        trucks, states = self.resolve((a, b), proposals)
        self.assertTrue(all(truck.reversing and truck.speed_mps > 0 for truck in trucks))
        self.assertGreater(_vehicle_clearance(*(_footprint(truck) for truck in trucks)), 0)
        self.assertTrue(all(state.health < 100 and state.contact == "oncoming" for state in states))

    def test_crossing_trucks_on_distinct_decks_can_overlap_in_plan(self):
        a = _at_road_point(self.road.at(25), 0, LARGE_TRUCK)
        b = replace(a, z_m=27, heading_rad=pi)
        trucks, states = self.resolve((a, b), (a, b))
        self.assertEqual(trucks, (a, b))
        self.assertTrue(all(state.health == 100 and state.contact is None for state in states))

    def test_a_wreck_loses_drive_and_recoil(self):
        before, proposal = self.edge_attempt(9)
        trucks, states = self.resolve(before, proposal, (ImpactState(health=0.1), ImpactState()))
        self.assertEqual(states[0].health, 0)
        self.assertEqual(trucks[0].speed_mps, 0)
        self.assertEqual(states[0].rebound_y_mps, 0)
