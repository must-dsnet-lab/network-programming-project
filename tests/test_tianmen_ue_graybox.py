from bisect import bisect_right
from dataclasses import replace
import json
from math import cos, degrees, dist, isfinite, radians, remainder, sin, tan
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from rover.core.mountain_simulation import _at_road_point, _footprint, _road_contact
from rover.core.tianmen_delivery import DELIVERY_ROUTES, build_delivery


class TestTianmenUEGraybox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from examples.export_tianmen_ue_graybox import main

        directory = cls.enterClassContext(TemporaryDirectory())
        target = Path(directory)
        if main([str(target)]) != 0:
            raise AssertionError("graybox export failed")
        cls.manifest = json.loads((target / "Tianmen_FullGraybox.json").read_text(encoding="utf-8"))
        binary = (target / "Tianmen_FullGraybox.glb").read_bytes()
        header, version, size = struct.unpack_from("<4sII", binary)
        json_size, json_tag = struct.unpack_from("<I4s", binary, 12)
        binary_size, binary_tag = struct.unpack_from("<I4s", binary, 20 + json_size)
        if (header, version, size, json_tag, binary_tag) != (b"glTF", 2, len(binary), b"JSON", b"BIN\0"):
            raise AssertionError("invalid GLB header or chunks")
        cls.gltf = json.loads(binary[20:20 + json_size])
        cls.geometry = binary[28 + json_size:]
        if len(cls.geometry) != binary_size:
            raise AssertionError("invalid GLB binary chunk length")

    def test_full_road_preserves_every_delivery_bay_and_departure_width(self):
        samples = self.manifest["road_samples"]
        by_station = {sample["s_m"]: sample for sample in samples}
        bays = {bay["route"]: bay for bay in self.manifest["bays"]}
        pads = {pad["id"]: pad for pad in self.manifest["stations"]}
        self.assertEqual(set(pads), {"long", "medium", "short", "worksite"})
        self.assertEqual(samples[0]["s_m"], 0.0)
        self.assertGreater(samples[-1]["s_m"], 5900.0)
        self.assertTrue(all(0 < b["s_m"] - a["s_m"] <= 2.01 for a, b in zip(samples, samples[1:])))
        for route in DELIVERY_ROUTES:
            with self.subTest(route=route.key):
                scene, sim = build_delivery(route.key)
                self.assertEqual(tuple(by_station), scene.road.pavement_stations_m)
                self.assertEqual(bays[route.key]["zone_m"], [scene.road.bay_start_m, scene.road.bay_end_m])
                self.assertEqual(pads[route.key]["zone_m"], list(sim.destination_zone("B")))
                self.assertEqual(pads["worksite"]["zone_m"], list(sim.destination_zone("A")))
                self.assertAlmostEqual(scene.road.at(route.start_m).width_m, 18.0)
                bay_right, bay_left = scene.road.bounds(route.bay_center_m)
                self.assertAlmostEqual(-bay_right - bay_left, 4.4)
                for s_m, sample in by_station.items():
                    right_m, left_m = scene.road.bounds(s_m)
                    self.assertAlmostEqual(dist(sample["center_m"], sample["right_m"]), -right_m, places=5)
                    self.assertAlmostEqual(dist(sample["center_m"], sample["left_m"]), left_m, places=5)

    def test_ue_clearance_uses_the_actual_delivery_body_and_bogie(self):
        qa = self.manifest["qa"]
        scene, delivery = build_delivery("short")
        sim = scene.driving_simulation()
        self.assertAlmostEqual(qa["truck_length_m"], 8.557013511657715)
        self.assertAlmostEqual(qa["truck_width_m"], 2.53940486907959)
        self.assertEqual(qa["truck_length_m"], delivery.vehicle("B").truck.dimensions.length_m)
        self.assertEqual(qa["truck_width_m"], delivery.vehicle("A").truck.dimensions.width_m)
        self.assertEqual(qa["truck_wheelbase_m"], sim.wheelbase_m)
        self.assertEqual(qa["truck_rear_axle_to_center_m"], sim.rear_axle_to_center_m)
        self.assertEqual(qa["truck_turn_radius_m"], sim.turn_radius_m)
        self.assertAlmostEqual(qa["truck_wheel_radius_m"], 0.55915)

    def test_glb_meshes_are_standalone_and_collision_roles_match(self):
        expected = {
            "Road": True, "Terrain": True, "Guardrails": True, "RoadsideWalls": True,
            "InboardShoulder": True,
            "River": False, "Markings": False, "DistantTerrain": False,
        }
        manifest_meshes = {mesh["name"]: mesh for mesh in self.manifest["meshes"]}
        self.assertEqual({name: mesh["collision"] for name, mesh in manifest_meshes.items()}, expected)
        self.assertEqual({mesh["name"] for mesh in self.gltf["meshes"]}, expected.keys())
        self.assertEqual({node["name"] for node in self.gltf["nodes"]}, expected.keys())
        self.assertTrue(all("matrix" not in node and "translation" not in node for node in self.gltf["nodes"]))
        self.assertEqual(self.gltf["buffers"][0]["byteLength"], len(self.geometry))
        accessors = self.gltf["accessors"]
        for mesh in self.gltf["meshes"]:
            with self.subTest(mesh=mesh["name"]):
                primitive, = mesh["primitives"]
                vertices = accessors[primitive["attributes"]["POSITION"]]
                normals = accessors[primitive["attributes"]["NORMAL"]]
                indices = accessors[primitive["indices"]]
                self.assertEqual(vertices["count"], normals["count"])
                self.assertEqual(indices["count"], manifest_meshes[mesh["name"]]["triangles"] * 3)
                self.assertGreater(vertices["count"], 0)
                self.assertTrue(all(isfinite(value) for value in vertices["min"] + vertices["max"]))
        for view in self.gltf["bufferViews"]:
            self.assertEqual(view["byteOffset"] % 4, 0)
            self.assertLessEqual(view["byteOffset"] + view["byteLength"], len(self.geometry))

    def test_overview_support_points_frame_the_paved_road_and_river(self):
        support = self.manifest["overview_points_cm"]
        self.assertGreaterEqual(len(support), 8)
        self.assertLessEqual(len(support), 98)
        geometry = set()
        for mesh in self.gltf["meshes"]:
            if mesh["name"] in {"Road", "River"}:
                accessor = self.gltf["accessors"][mesh["primitives"][0]["attributes"]["POSITION"]]
                view = self.gltf["bufferViews"][accessor["bufferView"]]
                begin = view["byteOffset"]
                data = self.geometry[begin:begin + 12 * accessor["count"]]
                geometry.update((100 * x, 100 * y, 100 * z) for x, z, y in struct.iter_unpack("<fff", data))
        pitch, yaw = radians(66), radians(-110)
        forward = cos(pitch) * cos(yaw), cos(pitch) * sin(yaw), -sin(pitch)
        right = -sin(yaw), cos(yaw), 0.0
        up = sin(pitch) * cos(yaw), sin(pitch) * sin(yaw), cos(pitch)

        def coordinates(point):
            return tuple(sum(a * b for a, b in zip(point, axis)) for axis in (forward, right, up))

        projected = [coordinates(point) for point in support]
        horizontal, vertical = 0.83 * tan(radians(26)), 0.83 * tan(radians(26)) * 1080 / 1920
        lower_x = max(x - d * horizontal for d, x, _ in projected)
        upper_x = min(x + d * horizontal for d, x, _ in projected)
        lower_y = max(y - d * vertical for d, _, y in projected)
        upper_y = min(y + d * vertical for d, _, y in projected)
        distance = max((lower_x - upper_x) / (2 * horizontal), (lower_y - upper_y) / (2 * vertical))
        x_offset, y_offset = (lower_x + upper_x) / 2, (lower_y + upper_y) / 2
        self.assertTrue(all(d + distance > 0.0
                            and abs(x - x_offset) < (d + distance) * horizontal / 0.83
                            and abs(y - y_offset) < (d + distance) * vertical / 0.83
                            for d, x, y in map(coordinates, geometry)))

    def test_spawns_clearance_and_water_crossings_are_exported(self):
        spawns = {spawn["tag"]: spawn for spawn in self.manifest["spawns"]}
        self.assertTrue({"Start", "Middle", "Short", "Hairpin", "BayTest", "BayParked", "Summit",
                         "BayEntry", "BayPass", "BayExit"} <= spawns.keys())
        by_station = {sample["s_m"]: sample for sample in self.manifest["road_samples"]}
        origin = self.manifest["origin_rover_m"]
        for spawn in spawns.values():
            self.assertTrue(isfinite(spawn["yaw_deg"]))
            road_z = by_station[spawn["station_m"]]["center_m"][2]
            self.assertAlmostEqual(spawn["position_cm"][2], 100 * (road_z - origin[2]), places=5)
        self.assertLess(spawns["BayTest"]["station_m"], spawns["BayParked"]["station_m"])
        self.assertEqual(spawns["BayParked"]["station_m"], 5645)
        self.assertEqual(self.manifest["guardrail_gaps_m"], [[5400.0, 5420.0]])
        self.assertEqual(self.manifest["guardrail_intervals_m"], [[0.0, 5400.0], [5420.0, self.manifest["length_m"]]])
        self.assertEqual(len(self.manifest["stream_crossings_m"]), 3)
        qa = self.manifest["qa"]
        self.assertGreater(qa["min_road_terrain_clearance_m"], 0.25)
        self.assertGreater(qa["min_bridge_water_clearance_m"], 2.0)
        crossing, = qa["stacked_crossings"]
        self.assertAlmostEqual(crossing["lower_station_m"], 4395.57, delta=0.1)
        self.assertAlmostEqual(crossing["upper_station_m"], 4560.02, delta=0.1)
        self.assertGreater(crossing["centerline_clearance_m"], 25.0)
        self.assertGreater(qa["bay_min_truck_clearance_m"], 0.5)
        self.assertGreater(qa["bay_min_road_edge_margin_m"], 0.0)
        self.assertLess(spawns["BayParked"]["lateral_m"], -4.0)
        self.assertAlmostEqual(abs(remainder(spawns["BayPass"]["yaw_deg"] - spawns["BayParked"]["yaw_deg"], 360)), 180)

    def test_hairpin_has_a_continuous_collision_sweep_path(self):
        spawns = {spawn["tag"]: spawn for spawn in self.manifest["spawns"]}
        stations = [5334.0, 5339.0, 5344.0, 5349.0, 5354.0, 5359.0, 5364.0, 5369.0, 5375.0]
        path = [spawns[f"HairpinSweep{index:02d}"] for index in range(1, len(stations) + 1)]
        self.assertEqual([sample["station_m"] for sample in path], stations)
        self.assertTrue(all(sample["lateral_m"] == spawns["Hairpin"]["lateral_m"] for sample in path))
        self.assertGreater(sum(abs(remainder(b["yaw_deg"] - a["yaw_deg"], 360))
                               for a, b in zip(path, path[1:])), 25.0)

    def test_driver_has_approaches_to_guarded_and_open_valley_edges(self):
        scene, delivery = build_delivery("short")
        road = scene.road
        starts = {spawn["tag"]: spawn for spawn in self.manifest["spawns"]}
        for tag, guarded in (("GuardrailTest", True), ("ValleyEdgeTest", False)):
            with self.subTest(tag=tag):
                start = starts[tag]
                station = start["station_m"]
                self.assertEqual(road.has_guardrail(station), guarded)
                truck = _at_road_point(road.at(station), start["lateral_m"], delivery.vehicle("A").truck.dimensions)
                aimed = replace(truck, heading_rad=-radians(start["yaw_deg"]))
                self.assertIsNone(_road_contact(road, _footprint(aimed), near_station_m=station))
                self.assertLess(start["lateral_m"], 0)
                toward_valley = remainder(start["yaw_deg"] + degrees(road.at(station).heading_rad), 360)
                self.assertGreater(toward_valley, 10)
                self.assertLess(toward_valley, 25)

    def test_barrier_faces_meet_pavement_and_only_mark_protected_edges(self):
        mesh = next(mesh for mesh in self.gltf["meshes"] if mesh["name"] == "Guardrails")
        primitive, = mesh["primitives"]
        positions = self.gltf["accessors"][primitive["attributes"]["POSITION"]]
        view = self.gltf["bufferViews"][positions["bufferView"]]
        start = view["byteOffset"]
        vertices = set(struct.iter_unpack("<3f", self.geometry[start:start + positions["count"] * 12]))
        origin = self.manifest["origin_rover_m"]
        samples = {sample["s_m"]: sample for sample in self.manifest["road_samples"]}

        def has_vertex(station, side, height):
            x, y, z = (p - shift for p, shift in zip(samples[station][side], origin))
            return struct.unpack("<3f", struct.pack("<3f", x, z + height, -y)) in vertices

        for station in samples:
            self.assertEqual(has_vertex(station, "right_m", 0.82), not 5400 < station < 5420, station)
        for station in (4560, 5500, 5550):
            self.assertTrue(has_vertex(station, "left_m", 0.74), station)
        self.assertFalse(has_vertex(5230, "left_m", 0.74))
        for start, end in self.manifest["inboard_barrier_intervals_m"]:
            self.assertGreaterEqual(end - start, 8.0)
            for pad in self.manifest["stations"]:
                lower, upper = pad["zone_m"]
                self.assertTrue(end <= lower or start >= upper, (start, end, pad))

    def test_packed_road_and_simulation_share_every_edge_segment(self):
        _, simulation = build_delivery("long")
        road = simulation.road
        mesh = next(mesh for mesh in self.gltf["meshes"] if mesh["name"] == "Road")
        positions = self.gltf["accessors"][mesh["primitives"][0]["attributes"]["POSITION"]]
        view = self.gltf["bufferViews"][positions["bufferView"]]
        x0, y0, _ = self.manifest["origin_rover_m"]
        offset = view["byteOffset"]
        vertices = [(x0 + x, y0 - y) for x, _, y in struct.iter_unpack(
            "<fff", self.geometry[offset:offset + view["byteLength"]],
        )]
        stations = road.pavement_stations_m
        self.assertEqual(len(vertices), 4 * (len(stations) - 1))
        for i, (start, end) in enumerate(zip(stations, stations[1:])):
            a, b, c, d = vertices[4 * i:4 * i + 4]
            station = (start + end) / 2
            for first, last in ((a, b), (d, c)):
                middle = tuple((u + v) / 2 for u, v in zip(first, last))
                hit = road.pavement_boundary((middle,), station, include_open=True)
                self.assertLess(abs(hit.gap_m), 0.0001, station)
                self.assertAlmostEqual(hit.station_m, station, delta=0.001)

    def test_open_valley_edge_has_no_artificial_side_wall(self):
        wall = next(mesh for mesh in self.gltf["meshes"] if mesh["name"] == "RoadsideWalls")
        primitive, = wall["primitives"]
        positions = self.gltf["accessors"][primitive["attributes"]["POSITION"]]
        view = self.gltf["bufferViews"][positions["bufferView"]]
        start = view["byteOffset"]
        vertices = set(struct.iter_unpack("<3f", self.geometry[start:start + positions["count"] * 12]))
        origin = self.manifest["origin_rover_m"]
        samples = {sample["s_m"]: sample for sample in self.manifest["road_samples"]}

        def gltf_edge(station, side):
            x, y, z = (p - shift for p, shift in zip(samples[station][side], origin))
            return struct.unpack("<3f", struct.pack("<3f", x, z, -y))

        self.assertNotIn(gltf_edge(5410, "right_m"), vertices)
        self.assertIn(gltf_edge(5410, "left_m"), vertices)
        self.assertIn(gltf_edge(5380, "right_m"), vertices)

    def test_inboard_soil_shares_paved_edge_but_leaves_valley_and_bridges_open(self):
        spans = self.manifest["inboard_shoulder_intervals_m"]
        qa = self.manifest["qa"]
        self.assertGreater(sum(end - start for start, end in spans), 0.90 * self.manifest["length_m"])
        self.assertTrue(any(start <= 5400 and end >= 5420 for start, end in spans))
        for s_m in self.manifest["stream_crossings_m"] + [4560.018538736596]:
            self.assertFalse(any(start < s_m < end for start, end in spans), s_m)
        self.assertGreater(qa["inboard_shoulder_min_terrain_embed_m"], 0.05)
        self.assertEqual(qa["inboard_shoulder_pavement_overlaps"], 0)

        mesh = next(mesh for mesh in self.gltf["meshes"] if mesh["name"] == "InboardShoulder")
        primitive, = mesh["primitives"]
        positions = self.gltf["accessors"][primitive["attributes"]["POSITION"]]
        view = self.gltf["bufferViews"][positions["bufferView"]]
        offset = view["byteOffset"]
        vertices = list(struct.iter_unpack("<fff", self.geometry[offset:offset + view["byteLength"]]))
        origin = self.manifest["origin_rover_m"]

        def glb_vertex(point):
            x, y, z = (component - offset for component, offset in zip(point, origin))
            return struct.unpack("<fff", struct.pack("<fff", x, z, -y))

        samples = self.manifest["road_samples"]
        strips = [vertices[i:i + 8] for i in range(0, len(vertices), 8)]
        road_sections = [(a, b) for a, b in zip(samples, samples[1:])
                         if any(start <= a["s_m"] < b["s_m"] <= end for start, end in spans)]
        self.assertEqual(len(strips), len(road_sections))
        for strip, (first, last) in zip(strips, road_sections):
            self.assertEqual(strip[:2], [glb_vertex(sample["left_m"]) for sample in (first, last)])
            for sample, (edge, bench, toe) in zip((first, last), ((0, 3, 7), (1, 2, 6))):
                right, left = (glb_vertex(sample[key]) for key in ("right_m", "left_m"))
                outward = left[0] - right[0], left[2] - right[2]

                def lateral(vertex):
                    return sum((vertex[axis] - left[axis]) * direction for axis, direction in zip((0, 2), outward))

                self.assertEqual(lateral(strip[edge]), 0)
                self.assertGreater(lateral(strip[bench]), 0, sample["s_m"])
                self.assertGreater(lateral(strip[toe]), lateral(strip[bench]), sample["s_m"])

    def test_packed_road_stays_above_terrain_between_samples_and_at_both_shoulders(self):
        def mesh_primitive(name):
            mesh = next(mesh for mesh in self.gltf["meshes"] if mesh["name"] == name)
            item, = mesh["primitives"]
            return item

        def unpack(accessor_index, record_format):
            accessor = self.gltf["accessors"][accessor_index]
            view = self.gltf["bufferViews"][accessor["bufferView"]]
            offset = view["byteOffset"] + accessor.get("byteOffset", 0)
            end = view["byteOffset"] + view["byteLength"]
            return struct.iter_unpack(record_format, self.geometry[offset:end])

        def vectors(item):
            return [(x, -y, z) for x, z, y in unpack(item["attributes"]["POSITION"], "<fff")]

        terrain = vectors(mesh_primitive("Terrain"))
        columns = next(i for i, point in enumerate(terrain) if point[1] != terrain[0][1])
        xs = [point[0] for point in terrain[:columns]]
        ys = [point[1] for point in terrain[::columns]]

        def terrain_z(x, y):
            col = bisect_right(xs, x) - 1
            row = bisect_right(ys, y) - 1
            offset = row * columns + col
            sw, se, nw, ne = (terrain[offset + i] for i in (0, 1, columns, columns + 1))
            fx = (x - sw[0]) / (se[0] - sw[0])
            fy = (y - sw[1]) / (nw[1] - sw[1])
            if fy <= fx:
                return (1 - fx) * sw[2] + (fx - fy) * se[2] + fy * ne[2]
            return (1 - fy) * sw[2] + (fy - fx) * nw[2] + fx * ne[2]

        road_primitive = mesh_primitive("Road")
        road = vectors(road_primitive)
        closest = float("inf")
        probes = 0
        road_indices = self.gltf["accessors"][road_primitive["indices"]]
        self.assertEqual(road_indices["componentType"], 5125)
        for indices_in_triangle in unpack(road_primitive["indices"], "<III"):
            triangle = [road[i] for i in indices_in_triangle]
            for weights in ((0.5, 0.5, 0), (0, 0.5, 0.5), (0.5, 0, 0.5), (0.25, 0.25, 0.5)):
                x, y, z = (sum(weight * point[axis] for weight, point in zip(weights, triangle))
                           for axis in range(3))
                closest = min(closest, z - terrain_z(x, y))
                probes += 1
        self.assertGreater(probes, 30_000)
        self.assertGreater(closest, 0.25)
