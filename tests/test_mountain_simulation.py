import math
import unittest
from dataclasses import replace

from examples.demo_mountain_prototype import run_reference_drive
from rover.core.driving import DriveInput
from rover.core import mountain_simulation
from rover.core.mountain_road import MountainRoad, RoadPoint, prototype_road
from rover.core.mountain_simulation import MountainDriveInput, MountainGear, MountainSimulation, _footprint


class TestMountainSimulation(unittest.TestCase):
    def move(self, simulation, seconds, controls):
        for _ in range(round(seconds / 0.02)):
            simulation.step(controls, 0.02)

    def place(self, simulation, truck, s_m, lateral_m, heading_offset=0.0):
        point = simulation.road.at(s_m)
        x_m, y_m = point.offset_xy(lateral_m)
        return replace(
            truck,
            x_m=x_m,
            y_m=y_m,
            z_m=point.z_m,
            heading_rad=point.heading_rad + heading_offset,
            s_m=s_m,
            lateral_m=lateral_m,
        )

    def test_stationary_without_pedal_input(self):
        simulation = MountainSimulation(small_truck=True)
        before = simulation.truck
        oncoming = simulation.oncoming
        self.move(simulation, 1.0, DriveInput(0, 0, 0))
        self.assertEqual(simulation.truck, before)
        self.assertEqual(simulation.oncoming, oncoming)

    def test_loaded_truck_is_slower_and_brake_stops_it(self):
        empty = MountainSimulation(loaded=False, small_truck=False)
        loaded = MountainSimulation(loaded=True, small_truck=False)
        for simulation in (empty, loaded):
            self.move(simulation, 1.0, DriveInput(1, 0, 0))
            self.assertGreater(simulation.truck.s_m, 7.0)
            self.assertIsNone(simulation.collision)
        self.assertLess(loaded.truck.speed_mps, empty.truck.speed_mps)
        self.move(loaded, 2.0, DriveInput(1, 1, 0))
        self.assertEqual(loaded.truck.speed_mps, 0.0)

    def test_rock_and_guardrail_collisions_latch_until_reset(self):
        for sign, expected in ((1, "rock_wall"), (-1, "guardrail")):
            with self.subTest(expected=expected):
                simulation = MountainSimulation(small_truck=False)
                simulation.truck = self.place(simulation, simulation.truck, 10, sign * 0.55, sign * 0.09)
                self.move(simulation, 3.0, DriveInput(1, 0, sign))
                self.assertEqual(simulation.collision, expected)
                stopped = simulation.truck
                self.move(simulation, 1.0, DriveInput(1, 0, -sign))
                self.assertEqual(simulation.truck, stopped)
                simulation.reset()
                self.assertIsNone(simulation.collision)

    def test_oncoming_collision_checks_vehicle_footprints(self):
        simulation = MountainSimulation()
        simulation.truck = self.place(simulation, simulation.truck, 7.0, -1.0)
        simulation.oncoming = self.place(simulation, simulation.oncoming, 16.0, -1.0, math.pi)
        self.move(simulation, 2.0, DriveInput(1, 0, 0))
        self.assertEqual(simulation.collision, "oncoming")
        self.assertEqual(simulation.closest_clearance_m, 0.0)
        self.assertEqual(simulation.truck.speed_mps, 0.0)

    def test_practice_truck_stops_at_boundary_and_can_back_away(self):
        for side, expected in ((1, "rock_wall"), (-1, "guardrail")):
            with self.subTest(expected=expected):
                simulation = MountainSimulation(small_truck=False, recoverable_road_contacts=True)
                simulation.truck = self.place(simulation, simulation.truck, 16, side * 0.55, side * 0.09)
                self.move(simulation, 3.0, MountainDriveInput(1, 0, side))
                self.assertEqual(simulation.road_contact_notice, expected)
                self.assertIsNone(simulation.collision)
                at_contact = simulation.truck
                self.assertEqual(at_contact.speed_mps, 0)
                self.assertIsNone(simulation._road_contact(_footprint(at_contact), near_station_m=at_contact.s_m))
                self.move(simulation, 1.0, MountainDriveInput(1, 0, side, reverse=True))
                self.assertLess(simulation.truck.s_m, at_contact.s_m)
                self.assertIsNone(simulation.road_contact_notice)
                self.assertGreater(simulation.elapsed_s, 3.0)

    def test_axle_steering_moves_the_cab_out_first_on_a_low_speed_left_turn(self):
        road = self.flat_desktop_test_road()
        simulation = MountainSimulation(
            road, small_truck=False, turn_radius_m=7.4, wheelbase_m=5.275, rear_axle_to_center_m=2.1,
        )
        before = replace(self.place(simulation, simulation.truck, 30.0, 0.0), speed_mps=1.0)
        simulation.truck = before
        simulation.step(MountainDriveInput(1, 0, 1, forward_speed_limit_mps=1.0), 0.02)
        after = simulation.truck
        turn = math.remainder(after.heading_rad - before.heading_rad, math.tau)
        self.assertAlmostEqual(turn, 0.02 / 7.4, places=7)
        # The rear axle follows the arc. The chassis midpoint, ahead of the
        # axle, moves further towards the bend in the same simulation step.
        self.assertAlmostEqual(after.y_m, 7.4 * (1 - math.cos(turn)) + 2.1 * math.sin(turn), places=7)

    def test_automatic_low_range_can_start_a_loaded_truck_on_a_26_percent_grade(self):
        road = MountainRoad((RoadPoint(0, 0, 0, 0, 0, 8), RoadPoint(100, 100, 0, 26, 0, 8)), 0, 0)
        simulation = MountainSimulation(road, small_truck=False, automatic_low_range=True)
        controls = MountainDriveInput(1, 0, 0, forward_speed_limit_mps=6 / 3.6)
        self.move(simulation, 4.0, controls)
        self.assertGreater(simulation.truck.s_m, 8.0)
        self.assertGreater(simulation.truck.speed_mps, 0.8)
        self.assertLessEqual(simulation.truck.speed_mps, 6 / 3.6)

    def test_scripted_truck_stays_inside_the_road_through_the_widening_tapers(self):
        simulation = MountainSimulation()
        simulation.step(DriveInput(1, 0, 0), 0.02)
        for _ in range(500):
            simulation.step(DriveInput(0, 1, 0), 0.1)
            oncoming = simulation.oncoming
            self.assertIsNone(simulation._road_contact(_footprint(oncoming)), f"s={oncoming.s_m:.2f} m")
        self.assertAlmostEqual(simulation.oncoming.s_m, 3.0)

    def test_reverse_request_waits_until_stopped_and_brake_wins(self):
        simulation = MountainSimulation(small_truck=False)
        self.move(simulation, 1.0, DriveInput(1, 0, 0))
        forward = simulation.truck
        simulation.step(MountainDriveInput(1, 0, 0, reverse=True), 0.02)
        self.assertFalse(simulation.truck.reversing)
        self.assertGreater(simulation.truck.s_m, forward.s_m)
        self.assertLess(simulation.truck.speed_mps, forward.speed_mps)

        self.move(simulation, 1.0, MountainDriveInput(1, 1, 0, reverse=True))
        stopped = simulation.truck
        self.assertEqual(stopped.speed_mps, 0.0)
        self.assertTrue(stopped.reversing)
        simulation.step(MountainDriveInput(1, 1, 0, reverse=True), 0.02)
        self.assertEqual(simulation.truck, stopped)

        self.move(simulation, 1.0, MountainDriveInput(1, 0, 0, reverse=True))
        backward = simulation.truck
        self.assertTrue(backward.reversing)
        self.assertGreater(backward.speed_mps, 0.0)
        self.assertLess(backward.s_m, stopped.s_m)
        simulation.step(DriveInput(1, 0, 0), 0.02)
        self.assertTrue(simulation.truck.reversing)
        self.assertLess(simulation.truck.s_m, backward.s_m)

    def test_reverse_turn_uses_signed_travel_and_low_speed_cap(self):
        simulation = MountainSimulation(small_truck=False, loaded=False)
        simulation.truck = self.place(simulation, simulation.truck, 16.0, 0.0)
        start = simulation.truck
        self.move(simulation, 0.7, MountainDriveInput(1, 0, 1, reverse=True))
        turned = simulation.truck
        self.assertLess(turned.x_m, start.x_m)
        self.assertGreater(turned.y_m, start.y_m)
        self.assertLess(turned.heading_rad, start.heading_rad)
        self.assertGreater(turned.speed_mps, 0.0)

        simulation.truck = self.place(simulation, simulation.truck, 16.0, 0.0)
        self.move(simulation, 2.0, MountainDriveInput(1, 0, 0, reverse=True))
        self.assertAlmostEqual(simulation.truck.speed_mps, 1.25)

    def test_opposite_pedal_brakes_to_zero_then_changes_direction(self):
        for initially_reversing in (False, True):
            with self.subTest(initially_reversing=initially_reversing):
                simulation = MountainSimulation(self.flat_desktop_test_road(), small_truck=False)
                simulation.truck = replace(
                    self.place(simulation, simulation.truck, 30.0, 0.0),
                    reversing=initially_reversing, speed_mps=1.0,
                )
                new_direction = MountainDriveInput(1, 0, 0, reverse=not initially_reversing)
                simulation.step(new_direction, 0.02)
                self.assertEqual(simulation.truck.reversing, initially_reversing)
                self.assertGreater(simulation.truck.speed_mps, 0)
                while simulation.truck.speed_mps > 0 and simulation.elapsed_s < 1.0:
                    simulation.step(new_direction, 0.02)
                    self.assertEqual(simulation.truck.reversing, initially_reversing)
                self.assertEqual(simulation.truck.speed_mps, 0)
                self.assertLess(simulation.elapsed_s, 0.5)
                simulation.step(new_direction, 0.02)
                self.assertEqual(simulation.truck.reversing, not initially_reversing)
                self.assertGreater(simulation.truck.speed_mps, 0)

    def test_parked_single_truck_holds_on_a_slope_and_can_release(self):
        simulation = MountainSimulation(small_truck=False, start_station_m=45.0)
        stopped = simulation.truck
        throttle = MountainDriveInput(1, 0, 0, reverse=True)
        self.assertTrue(simulation.toggle_parking_brake())
        self.assertTrue(simulation.parking_brake)
        self.move(simulation, 0.5, throttle)
        self.assertEqual(simulation.truck, stopped)
        self.assertTrue(simulation.toggle_parking_brake())
        self.move(simulation, 0.5, throttle)
        moving = simulation.truck
        self.assertGreater(moving.speed_mps, 0)
        self.assertFalse(simulation.toggle_parking_brake())
        self.assertEqual(simulation.truck, moving)
        self.assertFalse(simulation.parking_brake)
        self.move(simulation, 0.5, MountainDriveInput(0, 1, 0))
        self.assertTrue(simulation.toggle_parking_brake())
        simulation.reset()
        self.assertFalse(simulation.parking_brake)

    def test_reversing_downhill_gains_speed_and_retains_body_pitch(self):
        speeds = {}
        for reverse in (False, True):
            simulation = MountainSimulation(small_truck=False)
            simulation.truck = self.place(simulation, simulation.truck, 45.0, 0.0)
            before = simulation.truck
            self.move(simulation, 0.4, MountainDriveInput(1, 0, 0, reverse=reverse))
            after = simulation.truck
            speeds[reverse] = after.speed_mps
            self.assertGreater(after.pitch_rad, 0.0)
            if reverse:
                self.assertLess(after.z_m, before.z_m)
            else:
                self.assertGreater(after.z_m, before.z_m)
        self.assertGreater(speeds[True], speeds[False])

    def test_reverse_stops_short_of_either_road_end_without_collision(self):
        for upper in (False, True):
            with self.subTest(upper=upper):
                simulation = MountainSimulation(small_truck=False)
                station = simulation.road.length_m - 7.0 if upper else 7.0
                simulation.truck = self.place(
                    simulation, simulation.truck, station, 0.0, math.pi if upper else 0.0,
                )
                self.move(simulation, 5.0, MountainDriveInput(1, 0, 0, reverse=True))
                point = simulation.road.at(simulation.road.length_m if upper else 0.0)
                inward = -1 if upper else 1
                for x_m, y_m in _footprint(simulation.truck):
                    distance = (x_m - point.x_m) * math.cos(point.heading_rad)
                    distance += (y_m - point.y_m) * math.sin(point.heading_rad)
                    self.assertGreaterEqual(distance * inward, -1e-6)
                self.assertGreater(abs(simulation.truck.s_m - station), 1.0)
                self.assertEqual(simulation.truck.speed_mps, 0.0)
                self.assertFalse(simulation.finished)
                self.assertIsNone(simulation.collision)

    def test_reverse_into_rock_wall_latches_collision(self):
        simulation = MountainSimulation(small_truck=False)
        simulation.truck = self.place(simulation, simulation.truck, 10.0, 0.55)
        self.move(simulation, 4.0, MountainDriveInput(1, 0, 1, reverse=True))
        self.assertEqual(simulation.collision, "rock_wall")
        self.assertEqual(simulation.truck.speed_mps, 0.0)
        stopped = simulation.truck
        simulation.step(DriveInput(1, 0, 0), 0.1)
        self.assertEqual(simulation.truck, stopped)

    def test_first_gear_launches_faster_and_third_has_a_higher_cruising_speed(self):
        first = MountainSimulation(small_truck=False, loaded=False)
        third = MountainSimulation(small_truck=False, loaded=False)
        first_controls = MountainDriveInput(1, 0, 0, gear=MountainGear.FIRST)
        third_controls = MountainDriveInput(1, 0, 0, gear=MountainGear.THIRD)
        self.move(first, 0.6, first_controls)
        self.move(third, 0.6, third_controls)
        self.assertGreater(first.truck.speed_mps, third.truck.speed_mps)

        self.move(first, 1.8, first_controls)
        self.move(third, 1.8, third_controls)
        self.assertGreater(third.truck.speed_mps, first.truck.speed_mps)
        self.assertIsNone(first.collision)
        self.assertIsNone(third.collision)

    def test_neutral_throttle_coasts_and_brake_still_stops(self):
        neutral = MountainSimulation(small_truck=False)
        coast = MountainSimulation(small_truck=False)
        neutral.truck = replace(neutral.truck, speed_mps=2.0)
        coast.truck = neutral.truck
        self.move(neutral, 0.4, MountainDriveInput(1, 0, 0, gear=MountainGear.NEUTRAL))
        self.move(coast, 0.4, DriveInput(0, 0, 0))
        self.assertEqual(neutral.truck, coast.truck)

        self.move(neutral, 1.0, MountainDriveInput(1, 1, 0, gear=MountainGear.NEUTRAL))
        self.assertEqual(neutral.truck.speed_mps, 0.0)
        stopped = neutral.truck
        self.move(neutral, 0.4, MountainDriveInput(1, 0, 0, gear=MountainGear.NEUTRAL))
        self.assertEqual(neutral.truck, stopped)

    def test_downshift_slows_over_time_without_clipping_momentum(self):
        simulation = MountainSimulation(small_truck=False)
        simulation.truck = replace(simulation.truck, speed_mps=4.2)
        controls = MountainDriveInput(1, 0, 0, gear=MountainGear.FIRST)
        initial = simulation.truck
        simulation.step(controls, 0.02)
        after_shift = simulation.truck
        self.assertGreater(after_shift.speed_mps, initial.speed_mps - 0.08)
        self.assertLess(after_shift.speed_mps, initial.speed_mps)
        self.assertGreater(after_shift.s_m - initial.s_m, 0.08)

        self.move(simulation, 0.4, controls)
        self.assertLess(simulation.truck.speed_mps, after_shift.speed_mps - 0.1)
        self.assertGreater(simulation.truck.speed_mps, 2.5)

    def test_reverse_shortcut_works_the_same_in_every_forward_gear_and_neutral(self):
        baseline = MountainSimulation(small_truck=False)
        self.move(baseline, 1.0, MountainDriveInput(1, 0, 0, reverse=True))
        self.assertTrue(baseline.truck.reversing)
        self.assertGreater(baseline.truck.speed_mps, 0.0)
        for gear in MountainGear:
            with self.subTest(gear=gear):
                simulation = MountainSimulation(small_truck=False)
                self.move(simulation, 1.0, MountainDriveInput(1, 0, 0, reverse=True, gear=gear))
                self.assertEqual(simulation.truck, baseline.truck)

    def test_automatic_gear_matches_legacy_driving_controls(self):
        automatic = MountainSimulation(small_truck=False)
        legacy = MountainSimulation(small_truck=False)
        for seconds, pedals in ((1.0, (0.65, 0, 0)), (0.7, (0, 0, 0)), (0.8, (0.8, 0.6, 0))):
            self.move(automatic, seconds, MountainDriveInput(*pedals))
            self.move(legacy, seconds, DriveInput(*pedals))
            self.assertEqual(automatic.truck, legacy.truck)

    def test_desktop_throttle_bands_and_optional_gear_limits(self):
        speed_limit = mountain_simulation.mountain_forward_speed_limit_mps
        for percent, kmh in zip(range(0, 101, 20), (0, 6, 14, 24, 36, 48), strict=True):
            with self.subTest(percent=percent):
                self.assertAlmostEqual(speed_limit(percent), kmh / 3.6)
        self.assertEqual(speed_limit(100, MountainGear.FIRST), 2.0)
        self.assertEqual(speed_limit(100, MountainGear.SECOND), 3.4)
        self.assertAlmostEqual(speed_limit(100, MountainGear.THIRD), 48 / 3.6)
        self.assertIsNone(speed_limit(100, MountainGear.NEUTRAL))

    def flat_desktop_test_road(self):
        return MountainRoad((RoadPoint(0, 0, 0, 0, 0, 6), RoadPoint(220, 220, 0, 0, 0, 6)), 140, 160)

    def test_loaded_desktop_truck_reaches_the_selected_band(self):
        road = self.flat_desktop_test_road()
        for percent, kmh in zip(range(20, 101, 20), (6, 14, 24, 36, 48), strict=True):
            with self.subTest(percent=percent):
                simulation = MountainSimulation(road, loaded=True, small_truck=False)
                controls = MountainDriveInput(percent / 100, 0, 0, forward_speed_limit_mps=kmh / 3.6)
                self.move(simulation, 8.0, controls)
                self.assertAlmostEqual(simulation.truck.speed_mps * 3.6, kmh)
                self.assertIsNone(simulation.collision)

        held = MountainSimulation(road, loaded=True, small_truck=False)
        self.move(held, 1.0, MountainDriveInput(1, 0, 0, forward_speed_limit_mps=0.0))
        self.assertEqual(held.truck.speed_mps, 0.0)

    def test_reducing_desktop_speed_band_is_gradual_and_neutral_keeps_momentum(self):
        simulation = MountainSimulation(self.flat_desktop_test_road(), small_truck=False)
        cruise = 48 / 3.6
        original = replace(simulation.truck, speed_mps=cruise)
        lower_limit = MountainDriveInput(0.2, 0, 0, forward_speed_limit_mps=6 / 3.6)
        simulation.truck = original
        simulation.step(lower_limit, 0.02)
        self.assertGreater(simulation.truck.speed_mps, cruise - 0.1)
        self.assertLess(simulation.truck.speed_mps, cruise)
        self.move(simulation, 1.0, lower_limit)
        self.assertLess(simulation.truck.speed_mps, cruise - 0.24)

        coast = MountainDriveInput(0, 0, 0, forward_speed_limit_mps=0.0)
        neutral = MountainDriveInput(1, 0, 0, gear=MountainGear.NEUTRAL)
        for controls in (coast, neutral):
            simulation.truck = original
            self.move(simulation, 1.0, controls)
            self.assertAlmostEqual(simulation.truck.speed_mps, cruise - 0.24)

    def test_desktop_speed_band_does_not_raise_the_reverse_limit(self):
        simulation = MountainSimulation(self.flat_desktop_test_road(), small_truck=False)
        simulation.truck = self.place(simulation, simulation.truck, 30.0, 0.0)
        controls = MountainDriveInput(1, 0, 0, reverse=True, forward_speed_limit_mps=48 / 3.6)
        self.move(simulation, 2.0, controls)
        self.assertAlmostEqual(simulation.truck.speed_mps * 3.6, 4.5)
        self.assertTrue(simulation.truck.reversing)
        self.assertLess(simulation.truck.s_m, 30.0)

    def test_rejects_invalid_time_step(self):
        simulation = MountainSimulation()
        for dt_s in (-0.1, math.nan, math.inf):
            with self.subTest(dt_s=dt_s), self.assertRaises(ValueError):
                simulation.step(DriveInput(0, 0, 0), dt_s)

    def test_reference_run_climbs_and_clears_an_oncoming_truck_in_the_bend(self):
        simulation = MountainSimulation()
        peak_z_m = run_reference_drive(simulation)
        self.assertTrue(simulation.finished, simulation.collision)
        self.assertGreater(peak_z_m, 2.0)
        self.assertGreater(peak_z_m, simulation.truck.z_m)
        self.assertGreater(simulation.closest_clearance_m, 0.50)
        self.assertLess(simulation.closest_clearance_m, 1.0)
        self.assertLess(simulation.closest_clearance_station_m, simulation.road.bay_start_m)

    def test_narrow_reference_run_retains_the_original_clearance(self):
        simulation = MountainSimulation(prototype_road(narrow=True))
        run_reference_drive(simulation)
        self.assertTrue(simulation.finished, simulation.collision)
        self.assertAlmostEqual(simulation.closest_clearance_m, 0.127, places=3)
