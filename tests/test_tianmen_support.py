"""Support and failure timing on the actual delivery route, independent of renderer."""
import unittest
from dataclasses import replace
from math import atan, hypot, radians

from rover.core.mountain_impacts import FallState, ImpactState, _advance_fall
from rover.core.mountain_simulation import _at_road_point, _road_grade
from rover.core.tianmen_ue_session import TianmenUESession
from tests.check_tianmen_fall import _place


class TestTianmenSupport(unittest.TestCase):
    def test_parked_overhang_does_not_accumulate_suspension_pitch(self):
        session = TianmenUESession("A")
        sim = session.simulation
        vehicle = sim.vehicle("A")
        road, station = sim.road, 5410
        truck = _at_road_point(road.at(station), road.bounds(station)[0] + 1.5, vehicle.truck.dimensions)
        yaw = truck.heading_rad - radians(20)
        grade = atan(_road_grade(road, station, yaw))
        sim._vehicles["A"] = replace(vehicle, truck=replace(truck, heading_rad=yaw, pitch_rad=grade),
                                      parking_brake=True)
        poses = []
        for _ in range(300):
            session.advance(0.02, throttle=0, brake=False, steer=0, limit=14)
            poses.append(sim.vehicle("A").truck)
        self.assertIsNone(sim.vehicle("A").fall)
        self.assertNotEqual(poses[-1].roll_rad, 0)
        self.assertAlmostEqual(poses[-1].pitch_rad, poses[60].pitch_rad)
        self.assertLess(abs(poses[-1].pitch_rad - grade), radians(10))

    def test_axle_droop_then_departure_then_slope_contact_then_one_result(self):
        for role, sign in (("A", 1), ("B", -1)):
            with self.subTest(role=role):
                session = TianmenUESession(role)
                _place(session, 24)
                sim = session.simulation
                tilt_before = False
                last_slide_speed = float("inf")
                start = None
                touch = None
                for _ in range(8 * 60):
                    session.advance(1 / 60, throttle=1, brake=False, steer=0, limit=24)
                    car = sim.vehicle(role)
                    t, fall = car.truck, car.fall
                    if fall is None:
                        tilt_before |= sign * t.roll_rad > radians(0.5)
                        continue
                    if start is None:
                        start = fall.start_z_m
                    if fall.grounded_s and not touch:
                        touch = t
                        self.assertIsNone(session.result)
                    if not session.result:
                        self.assertEqual(car.health, 100)
                        self.assertFalse(fall.landed)
                    else:
                        break
                    if fall.grounded_s:
                        last_slide_speed = hypot(*fall.horizontal_velocity, fall.downward_speed_mps)
                self.assertTrue(tilt_before)
                self.assertIsNotNone(touch)
                self.assertLess(last_slide_speed, 1.0)
                self.assertGreater(start - touch.z_m, 24)
                self.assertGreater(hypot(t.x_m - touch.x_m, t.y_m - touch.y_m), 0.1)
                self.assertAlmostEqual(t.z_m, sim.road.terrain_height_at(t.x_m, t.y_m), places=5)
                self.assertTrue(fall.landed)
                self.assertFalse(fall.out_of_bounds)
                self.assertEqual(session.result.failure_reason, "fall")
                result = session.result
                session.advance(1 / 60, throttle=1, brake=False, steer=0, limit=24)
                self.assertIs(session.result, result)

    def test_missing_surface_protection_is_not_a_fake_landing(self):
        session = TianmenUESession()
        t = replace(session.simulation.vehicle("A").truck, z_m=100)
        state = ImpactState(fall=FallState(100, (0, 0)))
        for i in range(601):
            t, state, _ = _advance_fall(t, state, 0.02, lambda x, y: None)
            if state.fall.out_of_bounds:
                break
        self.assertFalse(state.fall.landed)
        self.assertTrue(state.fall.out_of_bounds)
        self.assertLess(t.z_m, 76)
        self.assertEqual(state.health, 0)

    def test_deep_flat_ground_is_reached_before_damage(self):
        session = TianmenUESession()
        t = replace(session.simulation.vehicle("A").truck, z_m=100)
        state = ImpactState(fall=FallState(100, (0, 0)))
        for _ in range(300):
            t, state, _ = _advance_fall(t, state, 0.02, lambda x, y: 30.0)
            if state.fall.landed:
                break
            self.assertEqual(state.health, 100)
        self.assertEqual(t.z_m, 30)
        self.assertTrue(state.fall.landed)
        self.assertEqual(state.health, 0)
