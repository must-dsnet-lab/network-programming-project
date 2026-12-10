import unittest
from dataclasses import replace

from PySide6.QtWidgets import QApplication

from rover.core.mountain_impacts import FallState
from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.mountain_traffic import MountainTrafficSimulation
from rover.core.tianmen_delivery import DeliveryRoute
from rover.desktop import mountain_view
from tests.qt_fixture import dispose_widget


class TestMountainGuardrailView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _straight_road():
        return MountainRoad((RoadPoint(0, 0, 0, 0, 0, 10), RoadPoint(50, 50, 0, 0, 0, 10)), 0, 0)

    def test_bent_guardrail_moves_outward_and_down_without_moving_the_deck(self):
        road = self._straight_road()
        sections, _ = mountain_view._road_scene(road, terrain_backed=True)
        _, faces = next(section for section in sections if section[0] == 20)
        moved = mountain_view._with_guardrail_deformation(road, faces, lambda station: 0.6 if station == 22.0 else 0.0)
        self.assertIs(moved[0], faces[0])
        rail = next(index for index, face in enumerate(faces) if face.guardrail_stations_m)
        self.assertEqual(moved[rail].vertices[0], faces[rail].vertices[0])
        point_before, point_after = faces[rail].vertices[-1], moved[rail].vertices[-1]
        self.assertLess(point_after[1], point_before[1] - 0.5)
        self.assertLess(point_after[2], point_before[2])

    def test_unprotected_span_has_pavement_but_no_rail_and_splits_at_exact_ends(self):
        road = replace(self._straight_road(), guardrail_gaps_m=((19.25, 23.75),))
        sections, _ = mountain_view._road_scene(road, terrain_backed=True)
        paved = dict(sections)
        for station in (19.25, 20, 22):
            self.assertTrue(paved[station])
            self.assertFalse(any(face.guardrail_stations_m for face in paved[station]))
        for station in (18, 23.75):
            self.assertTrue(any(face.guardrail_stations_m for face in paved[station]))

    def test_chase_camera_keeps_the_falling_truck_in_view(self):
        road = self._straight_road()
        route = DeliveryRoute("test", "测试", "测试站", 10.0, 25.0, 42.0)
        sim = MountainTrafficSimulation(road, transport_demo=True, delivery=route)
        vehicle = sim.vehicle("A")
        truck = replace(vehicle.truck, x_m=22.0, y_m=-10.0, z_m=-15.0, pitch_rad=-0.6)
        impact = replace(vehicle.impact, fall=FallState(0.0, (0.0, -4.0)))
        sim._vehicles["A"] = replace(vehicle, truck=truck, impact=impact)
        window = mountain_view.MountainWindow(sim, animate=False)
        self.addCleanup(dispose_widget, window)

        horizontal, vertical, depth = window._camera().to_camera_space((truck.x_m, truck.y_m, truck.z_m + 1.4))
        self.assertGreater(depth, 0.0)
        self.assertAlmostEqual(horizontal, 0.0)
        self.assertAlmostEqual(vertical, 0.0)
