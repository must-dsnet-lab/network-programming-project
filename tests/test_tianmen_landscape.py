import unittest

from rover.core.mountain_road import MountainRoad, RoadPoint
from rover.core.tianmen_delivery import _terrain_height_at, build_delivery
from rover.core.tianmen_scene import TianmenTerrain, tianmen_scene
from rover.desktop.mountain_stations import delivery_station_terraces
from rover.desktop.mountain_view import _terrain_faces, _terrain_mesh_height


def _ground_height(faces, x, y):
    for face in faces:
        if len(face.vertices) != 3:
            continue
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = face.vertices
        if not min(ax, bx, cx) <= x <= max(ax, bx, cx) or not min(ay, by, cy) <= y <= max(ay, by, cy):
            continue
        determinant = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        u = ((x - ax) * (cy - ay) - (y - ay) * (cx - ax)) / determinant
        v = ((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / determinant
        if min(u, v, 1 - u - v) >= -1e-8:
            return az + u * (bz - az) + v * (cz - az)
    raise AssertionError(f"Terrain has no surface at ({x}, {y})")


class TestTianmenLandscape(unittest.TestCase):
    def test_station_cut_clears_its_padded_physical_footprint_only(self):
        road = MountainRoad(
            (RoadPoint(0, 0, 0, 8, 0, 8), RoadPoint(120, 120, 0, 8, 0, 8)),
            0.0, 0.0, _bay_extra_width_m=0.0,
        )
        terrain = TianmenTerrain(-10, -40, 12, ((20,) * 13,) * 8)
        faces = _terrain_faces(terrain, road, (), station_terraces=((50, 70, 1, 10),))
        self.assertLess(_ground_height(faces, 60, 14), 8.0)
        self.assertGreater(_ground_height(faces, 60, -14), 12.0)
        self.assertGreater(_ground_height(faces, 24, 14), 12.0)

    def test_unprotected_valley_edge_has_no_graded_shelf(self):
        road = MountainRoad(
            (RoadPoint(0, 0, 0, 20, 0, 8), RoadPoint(120, 120, 0, 20, 0, 8)),
            0.0, 0.0, _bay_extra_width_m=0.0, guardrail_gaps_m=((50, 70),),
        )
        terrain = TianmenTerrain(-10, -40, 12, ((0,) * 13,) * 8)
        faces = _terrain_faces(terrain, road, ())
        self.assertLess(_ground_height(faces, 60, -8), 3.0)
        self.assertGreater(_ground_height(faces, 60, 8), 10.0)
        self.assertGreater(_ground_height(faces, 24, -8), 10.0)

    def test_tianmen_exposed_slope_meets_the_simulation_ground(self):
        scene, simulation = build_delivery("short")
        mesh = {}
        _terrain_faces(scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m, mesh=mesh)

        # A truck has just left the road at these positions. A filled shelf above
        # the floor used for the fall would let it pass through the visible slope.
        for station in (5405.0, 5410.0, 5415.0, 5419.0):
            right_edge, _ = simulation.road.bounds(station)
            x, y = simulation.road.at(station).offset_xy(right_edge - 0.75)
            with self.subTest(station=station):
                ground = _terrain_height_at(scene.terrain, x, y)
                visible_ground = _terrain_mesh_height(scene.terrain, mesh, x, y)
                self.assertIsNotNone(ground)
                self.assertIsNotNone(visible_ground)
                self.assertAlmostEqual(visible_ground, ground, delta=1.0)

    def test_tianmen_left_cliff_shows_a_boundary_at_the_physical_road_edge(self):
        scene, simulation = build_delivery("short")
        faces = _terrain_faces(
            scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m,
            show_left_cliff_barriers=True,
        )

        for station, expects_barrier in ((5230.0, False), (5500.0, True), (5550.0, True)):
            _, left_edge = simulation.road.bounds(station)
            point = simulation.road.at(station)
            x, y = point.offset_xy(left_edge)
            with self.subTest(station=station):
                touches_deck = (x, y, point.z_m)
                protective_face = any(touches_deck in face.vertices and any(
                    vx == x and vy == y and z >= point.z_m + 0.65 for vx, vy, z in face.vertices
                ) for face in faces)
                self.assertEqual(protective_face, expects_barrier)

    def test_tianmen_practice_keeps_original_left_cliff(self):
        scene = tianmen_scene(scaled_truck=True)
        point = scene.road.at(5550.0)
        _, left_edge = scene.road.bounds(point.s_m)
        x, y = point.offset_xy(left_edge)
        faces = _terrain_faces(scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m)

        self.assertFalse(any((x, y, point.z_m) in face.vertices and any(
            vx == x and vy == y and z >= point.z_m + 0.65 for vx, vy, z in face.vertices
        ) for face in faces))

    def test_upper_road_retaining_wall_does_not_cross_the_pickup_terrace(self):
        scene, simulation = build_delivery("short")
        faces = _terrain_faces(
            scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m,
            station_terraces=delivery_station_terraces(simulation.delivery),
        )

        # This upper section passes 30m above the store. Its fascia must not
        # extend all the way down into the depot, even outside the lower lane.
        point = scene.road.at(5548.0)
        _, left_edge = scene.road.bounds(point.s_m)
        corner = (*point.offset_xy(left_edge), point.z_m)
        road_edge = next(face for face in faces if len(face.vertices) == 4 and face.vertices[0] == corner)
        self.assertGreater(min(vertex[2] for vertex in road_edge.vertices), point.z_m - 1.0)

    def test_tianmen_worksite_deck_is_clear_at_its_outer_edge(self):
        scene, simulation = build_delivery("short")
        mesh = {}
        _terrain_faces(
            scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m,
            station_terraces=delivery_station_terraces(simulation.delivery), mesh=mesh,
        )

        # The station platform's outside edge is 9.6m beyond the roadway.
        point = scene.road.at(5943.56)
        _, left_edge = scene.road.bounds(point.s_m)
        x, y = point.offset_xy(left_edge + 9.6)
        ground = _terrain_mesh_height(scene.terrain, mesh, x, y)
        self.assertIsNotNone(ground)
        self.assertLess(ground, point.z_m + 0.08)

    def test_extended_landscape_meets_the_original_grid_without_a_border_gap(self):
        scene = tianmen_scene()
        terrain = scene.terrain
        row = len(terrain.heights_m) // 2
        y = terrain.y0_m + row * terrain.spacing_m
        faces = _terrain_faces(terrain, scene.road, scene.watercourse, scene.stream_crossings_m)
        boundary = (terrain.x0_m, y, terrain.heights_m[row][0])
        joined = [face for face in faces if boundary in face.vertices]
        self.assertTrue(any(min(p[0] for p in face.vertices) < terrain.x0_m for face in joined))
        self.assertTrue(any(max(p[0] for p in face.vertices) > terrain.x0_m for face in joined))
        for distance in (0.01, 75.0, 300.0, 1_000.0, 2_500.0):
            height = _ground_height(faces, terrain.x0_m - distance, y)
            self.assertTrue(-1_000.0 < height < 1_100.0)
        outside = _ground_height(faces, terrain.x0_m - 0.01, y)
        self.assertAlmostEqual(outside, boundary[2], delta=0.05)

    def test_roadbed_rises_to_support_a_high_road_without_filling_the_stream(self):
        road = MountainRoad(
            (RoadPoint(0, 0, 0, 8, 0, 8), RoadPoint(120, 120, 0, 8, 0, 8)),
            0.0, 0.0, _bay_extra_width_m=0.0,
        )
        terrain = TianmenTerrain(-20, -30, 10, ((0,) * 17,) * 7)
        watercourse = tuple((60, y, 1.0) for y in range(-25, 26, 5))
        faces = _terrain_faces(terrain, road, watercourse, (60,))

        for station in (30, 90):
            for lateral in (-4, 4):
                with self.subTest(station=station, lateral=lateral):
                    self.assertGreater(_ground_height(faces, station, lateral), 6.0)
                    self.assertLess(_ground_height(faces, station, lateral), 8.0)
        self.assertLess(_ground_height(faces, 60, 0), 1.0)
        retaining_wall = next(
            face for face in faces if face.vertices[:2] == ((30, -4, 8), (32, -4, 8))
        )
        for x, y, z in retaining_wall.vertices[2:]:
            self.assertLess(z, _ground_height(faces, x, y))
        self.assertFalse(any(
            len(face.vertices) == 4 and all(55 <= x <= 65 for x, _, _ in face.vertices)
            for face in faces
        ))

    def test_tianmen_apron_and_lower_deck_remain_above_the_ground(self):
        scene = tianmen_scene()
        faces = _terrain_faces(scene.terrain, scene.road, scene.watercourse, scene.stream_crossings_m)
        for station in (3200, 3240, 4360, 4374, 4390):
            for lateral in scene.road.bounds(station):
                with self.subTest(station=station, lateral=lateral):
                    point = scene.road.at(station)
                    self.assertLess(_ground_height(faces, *point.offset_xy(lateral)), point.z_m)

        lower = scene.road.at(3278.938)
        upper = scene.road.at(3402)
        self.assertLess(_ground_height(faces, lower.x_m, lower.y_m), lower.z_m)
        for lateral in scene.road.bounds(upper.s_m):
            x, y = upper.offset_xy(lateral)
            ground = _ground_height(faces, x, y)
            self.assertLess(ground, upper.z_m - 12)
            fascia = next(face for face in faces if face.vertices[0] == (x, y, upper.z_m))
            self.assertGreater(min(vertex[2] for vertex in fascia.vertices), upper.z_m - 1)
