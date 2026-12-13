"""Build the Tianmen graybox level inside Unreal Editor's Python commandlet."""

import json
import math
import os
import struct
import sys
from pathlib import Path

import unreal


LEVEL = "/Game/Tianmen/Maps/Lvl_TianmenGraybox"
ASSETS = "/Game/Tianmen/Graybox"
INPUT_NAME = "Tianmen_FullGraybox"
GENERATED_TAG = "TianmenGrayboxGenerated"
REQUIRED_MARKERS = {"Start", "Middle", "Short", "BayTest", "BayParked", "Summit", "GuardrailTest", "ValleyEdgeTest"}
# glTF (X, Y, Z) metres becomes Unreal (X, Z, Y) centimetres.
UNREAL_AXES = (0, 2, 1)
BOUNDS_TOLERANCE_CM = 5.0
# Painted lines and the thin river surface receive shadows. Their full-length
# bounds should not submit shadow casters across the whole valley.
RECEIVERS_ONLY = {"Markings", "River"}


def vector_values(vector):
    return vector.x, vector.y, vector.z


def source_bounds(glb_path):
    """Read the baked vertex bounds so unit, axis and pivot errors stop the build."""
    with glb_path.open("rb") as stream:
        magic, version, _ = struct.unpack("<4sII", stream.read(12))
        size, chunk_type = struct.unpack("<I4s", stream.read(8))
        if magic != b"glTF" or version != 2 or chunk_type != b"JSON":
            raise RuntimeError(f"Expected a glTF 2.0 binary with a JSON chunk: {glb_path}")
        gltf = json.loads(stream.read(size))

    bounds = {}
    for mesh in gltf["meshes"]:
        positions = [
            gltf["accessors"][primitive["attributes"]["POSITION"]]
            for primitive in mesh["primitives"]
        ]
        low = [100.0 * min(position["min"][axis] for position in positions) for axis in UNREAL_AXES]
        high = [100.0 * max(position["max"][axis] for position in positions) for axis in UNREAL_AXES]
        name = mesh["name"]
        if name in bounds or not all(math.isfinite(value) for value in [*low, *high]):
            raise RuntimeError(f"Invalid or duplicate GLB mesh bounds: {name}")
        bounds[name] = (low, high)
    return bounds


def read_scene(import_dir):
    manifest = json.loads((import_dir / f"{INPUT_NAME}.json").read_text(encoding="utf-8-sig"))
    glb_path = import_dir / f"{INPUT_NAME}.glb"
    bounds = source_bounds(glb_path)
    meshes = {entry["name"]: entry["collision"] for entry in manifest["meshes"]}
    markers = {entry["tag"]: entry for entry in manifest["spawns"]}
    if len(meshes) != len(manifest["meshes"]) or set(meshes) != set(bounds):
        raise RuntimeError("Manifest mesh names must match the GLB's unique mesh names")
    if not meshes.get("Road") or not meshes.get("Terrain"):
        raise RuntimeError("Road and Terrain must provide collision")
    if len(markers) != len(manifest["spawns"]) or not REQUIRED_MARKERS <= markers.keys():
        raise RuntimeError("Manifest is missing required spawn tags or contains duplicate tags")
    for name, marker in markers.items():
        position = marker["position_cm"]
        if len(position) != 3 or not all(math.isfinite(v) for v in [*position, marker["yaw_deg"]]):
            raise RuntimeError(f"Invalid spawn transform: {name}")
    road_min, road_max = bounds["Road"]
    if max(road_max[axis] - road_min[axis] for axis in (0, 1)) < 30_000:
        raise RuntimeError("Expected the full Tianmen alignment, got a smaller road")
    return glb_path, meshes, markers, bounds, manifest


def import_meshes(glb_path, mesh_specs):
    # Interchange defaults to Nanite. DX11 and tri-mesh collision can use its
    # simplified fallback, which raises terrain back into the authored road cut.
    pipeline = unreal.InterchangeGenericAssetsPipeline()
    pipeline.set_editor_property("asset_type_sub_folders", True)
    pipeline.set_editor_property("scene_name_sub_folder", True)
    pipeline.set_editor_property("reimport_strategy", unreal.ReimportStrategyFlags.APPLY_PIPELINE_PROPERTIES)
    pipeline.get_editor_property("mesh_pipeline").set_editor_property("build_nanite", False)
    overrides = unreal.InterchangePipelineStackOverride()
    overrides.add_pipeline(pipeline)
    gltf_pipeline = unreal.load_asset("/Interchange/Pipelines/DefaultGLTFPipeline")
    if gltf_pipeline is None:
        raise RuntimeError("Could not locate the GLB translator pipeline")
    overrides.add_pipeline(gltf_pipeline)

    task = unreal.AssetImportTask()
    task.set_editor_property("filename", str(glb_path))
    task.set_editor_property("destination_path", ASSETS)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("replace_existing_settings", True)
    task.set_editor_property("automated", True)
    task.set_editor_property("save", False)
    task.set_editor_property("options", overrides)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    imported = [asset for asset in task.get_objects() if isinstance(asset, unreal.StaticMesh)]

    meshes = {}
    for name, collides in mesh_specs.items():
        matches = [asset for asset in imported if asset.get_name() == name or asset.get_name().endswith("_" + name)]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one imported mesh for {name}, got {[asset.get_name() for asset in imported]}")
        mesh = matches[0]
        meshes[name] = mesh
        if mesh.get_editor_property("nanite_settings").enabled:
            raise RuntimeError(f"Import unexpectedly enabled Nanite on {name}")
        if collides:
            body = mesh.get_editor_property("body_setup")
            if body is None:
                raise RuntimeError(f"Imported collision mesh has no body setup: {name}")
            body.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
            body.set_editor_property("double_sided_geometry", True)

    if not unreal.EditorAssetLibrary.save_directory(ASSETS, only_if_is_dirty=False):
        raise RuntimeError("Could not save imported meshes and material dependencies")
    return meshes


def spawn(actors, actor_type, label, folder, position=None, rotation=None, tags=()):
    actor = actors.spawn_actor_from_class(
        actor_type,
        position if position is not None else unreal.Vector(),
        rotation if rotation is not None else unreal.Rotator(),
    )
    if actor is None:
        raise RuntimeError(f"Could not spawn {label}")
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    actor.set_editor_property("tags", [GENERATED_TAG, *tags])
    return actor


def create_scene(actors, meshes, mesh_specs, markers):
    for name, mesh in meshes.items():
        tags = (name,)
        if name == "Road":
            tags += ("RoadSupport",)
        elif name in {"Terrain", "InboardShoulder"}:
            tags += ("GroundSupport",)
        actor = spawn(actors, unreal.StaticMeshActor, name, "Graybox/Geometry", tags=tags)
        component = actor.static_mesh_component
        if not component.set_static_mesh(mesh):
            raise RuntimeError(f"Could not assign static mesh for {name}")
        component.set_collision_profile_name("BlockAll" if mesh_specs[name] else "NoCollision")
        component.set_cast_shadow(name not in RECEIVERS_ONLY)

    for name, marker in markers.items():
        position = unreal.Vector(*marker["position_cm"])
        rotation = unreal.Rotator(yaw=marker["yaw_deg"])
        tags = (name, f"Chainage_{marker['station_m']}")
        spawn(actors, unreal.TargetPoint, name, "Graybox/DrivingMarkers", position, rotation, tags=tags)
        if name == "Start":
            start_position = unreal.Vector(position.x, position.y, position.z + 125.0)
            spawn(actors, unreal.PlayerStart, "Player Start", "Graybox/DrivingMarkers", start_position, rotation)

    light = spawn(
        actors, unreal.DirectionalLight, "Sun", "Graybox/Lighting",
        rotation=unreal.Rotator(pitch=-42.0, yaw=-30.0),
    )
    sun = light.get_component_by_class(unreal.DirectionalLightComponent)
    sun.set_mobility(unreal.ComponentMobility.MOVABLE)
    sun.set_editor_property("intensity", 5.0)
    sun.set_editor_property("atmosphere_sun_light", True)
    sky = spawn(actors, unreal.SkyLight, "Sky Light", "Graybox/Lighting")
    skylight = sky.get_component_by_class(unreal.SkyLightComponent)
    skylight.set_mobility(unreal.ComponentMobility.MOVABLE)
    skylight.set_editor_property("real_time_capture", True)
    spawn(actors, unreal.SkyAtmosphere, "Sky Atmosphere", "Graybox/Lighting")
    spawn(actors, unreal.ExponentialHeightFog, "Valley Fog", "Graybox/Lighting")


def verify_scene(actors, mesh_specs, bounds, markers):
    """Read the loaded level, verifying the saved mesh, collision and spawn transforms."""
    generated = [actor for actor in actors.get_all_level_actors() if actor.actor_has_tag(GENERATED_TAG)]
    mesh_actors = [actor for actor in generated if isinstance(actor, unreal.StaticMeshActor)]
    marker_actors = [actor for actor in generated if isinstance(actor, unreal.TargetPoint)]
    if len(mesh_actors) != len(mesh_specs) or len(marker_actors) != len(markers):
        raise RuntimeError("Saved graybox does not contain all expected geometry and markers")
    if sum(isinstance(actor, unreal.PlayerStart) for actor in generated) != 1:
        raise RuntimeError("Saved graybox does not contain exactly one generated Player Start")

    verification = {"level": LEVEL, "meshes": {}, "markers": {}}
    for name, collides in mesh_specs.items():
        matches = [actor for actor in mesh_actors if actor.actor_has_tag(name)]
        if len(matches) != 1:
            raise RuntimeError(f"Missing or duplicate geometry tag: {name}")
        actor = matches[0]
        component = actor.static_mesh_component
        expected_profile = "BlockAll" if collides else "NoCollision"
        if str(component.get_collision_profile_name()) != expected_profile:
            raise RuntimeError(f"Incorrect collision profile on {name}")
        casts_shadow = component.get_editor_property("cast_shadow")
        if casts_shadow != (name not in RECEIVERS_ONLY):
            raise RuntimeError(f"Incorrect shadow caster on {name}")
        if collides:
            body = component.static_mesh.get_editor_property("body_setup")
            if body.get_editor_property("collision_trace_flag") != unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE:
                raise RuntimeError(f"Missing triangle collision on {name}")

        origin, extent = actor.get_actor_bounds(False)
        low = [center - half for center, half in zip(vector_values(origin), vector_values(extent))]
        high = [center + half for center, half in zip(vector_values(origin), vector_values(extent))]
        expected_low, expected_high = bounds[name]
        if any(abs(actual - expected) > BOUNDS_TOLERANCE_CM for actual, expected in zip(
            [*low, *high], [*expected_low, *expected_high],
        )):
            raise RuntimeError(f"{name} bounds moved or scaled: got {low}, {high}; expected {bounds[name]}")
        verification["meshes"][name] = {
            "min_cm": low, "max_cm": high, "collision": expected_profile, "casts_shadow": casts_shadow,
        }

    for name, marker in markers.items():
        matches = [actor for actor in marker_actors if actor.actor_has_tag(name)]
        if len(matches) != 1:
            raise RuntimeError(f"Missing or duplicate driving marker: {name}")
        position = vector_values(matches[0].get_actor_location())
        yaw = matches[0].get_actor_rotation().yaw
        if math.dist(position, marker["position_cm"]) > 0.1 or abs(math.remainder(yaw - marker["yaw_deg"], 360.0)) > 0.1:
            raise RuntimeError(f"Incorrect saved marker transform: {name}")
        verification["markers"][name] = {"position_cm": position, "yaw_deg": yaw, "station_m": marker["station_m"]}
    return verification


def verify_road_collision(world, manifest, actors):
    """Probe saved road collision at driving markers and every ~20 metres of full alignment."""
    samples = manifest["road_samples"]
    probes = [(marker["station_m"], marker["position_cm"]) for marker in manifest["spawns"]]
    next_station = 0.0
    if samples:
        origin = manifest["origin_rover_m"]
        for first, second in zip(samples, samples[1:]):
            midway = (first["s_m"] + second["s_m"]) / 2.0
            if midway < next_station:
                continue
            x, y, z = [(a + b) / 2.0 - offset for a, b, offset in zip(
                first["center_m"], second["center_m"], origin,
            )]
            probes.append((midway, (x * 100.0, -y * 100.0, z * 100.0)))
            next_station = midway + 20.0

    other_collision_actors = [actor for actor in actors.get_all_level_actors() if not actor.actor_has_tag("RoadSupport")]
    largest_error_cm = 0.0
    failures = []
    for station, (x, y, z) in probes:
        # Limit the probe to this level of a stacked road.
        hit = unreal.SystemLibrary.line_trace_single_by_profile(
            world, unreal.Vector(x, y, z + 80.0), unreal.Vector(x, y, z - 80.0),
            "BlockAll", True, [], unreal.DrawDebugTrace.NONE, False,
        )
        label, impact, face_index = None, None, None
        if hit is not None:
            # to_tuple uses FHitResult's native Blueprint Break function, including the actor.
            _, _, _, _, _, impact_point, _, _, _, actor, _, _, _, _, _, face_index, *_ = hit.to_tuple()
            label = actor.get_actor_label() if actor is not None else None
            impact = vector_values(impact_point)
            if actor is not None and actor.actor_has_tag("RoadSupport") and abs(impact_point.z - z) <= 10.0:
                largest_error_cm = max(largest_error_cm, abs(impact_point.z - z))
                continue

        road_hit = unreal.SystemLibrary.line_trace_single_by_profile(
            world, unreal.Vector(x, y, z + 80.0), unreal.Vector(x, y, z - 80.0),
            "BlockAll", True, other_collision_actors, unreal.DrawDebugTrace.NONE, False,
        )
        road_impact = None
        if road_hit is not None:
            road_impact = vector_values(road_hit.to_tuple()[5])
        failures.append({"station_m": station, "expected_position_cm": [x, y, z],
                         "hit": label, "hit_position_cm": impact, "face_index": face_index,
                         "road_only_position_cm": road_impact})
    return {"probes": len(probes), "max_error_cm": largest_error_cm, "failures": failures}


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_cab_material import build_cab_material

    import_dir = Path(os.environ["ROVER_TIANMEN_GRAYBOX_IMPORT"]).resolve(strict=True)
    glb_path, mesh_specs, markers, bounds, manifest = read_scene(import_dir)
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    meshes = import_meshes(glb_path, mesh_specs)
    build_cab_material()

    if unreal.EditorAssetLibrary.does_asset_exist(LEVEL):
        if not levels.load_level(LEVEL):
            raise RuntimeError(f"Could not open {LEVEL}")
        previous = [actor for actor in actors.get_all_level_actors() if actor.actor_has_tag(GENERATED_TAG)]
        if previous and not actors.destroy_actors(previous):
            raise RuntimeError("Could not replace the old generated graybox actors")
    elif not levels.new_level(LEVEL):
        raise RuntimeError(f"Could not create {LEVEL}")

    create_scene(actors, meshes, mesh_specs, markers)
    verify_scene(actors, mesh_specs, bounds, markers)
    if not levels.save_current_level() or not levels.load_level(LEVEL):
        raise RuntimeError(f"Could not save and reopen {LEVEL}")
    verification = verify_scene(actors, mesh_specs, bounds, markers)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    verification["collision_probes"] = verify_road_collision(world, manifest, actors)
    saved_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir())
    report = Path(saved_dir) / "TianmenGraybox" / "SceneValidation.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(verification, indent=2) + "\n", encoding="utf-8")
    failures = verification["collision_probes"]["failures"]
    if failures:
        raise RuntimeError(f"{len(failures)} road collision probes failed. First: {failures[0]}. All failures: {report}")
    unreal.log(f"TIANMEN_GRAYBOX_BUILD_OK {LEVEL} {report}")


if __name__ == "__main__":
    main()
