"""Import local approved cockpit geometry and build its runtime materials."""

import os
from pathlib import Path
import struct
import zlib

import unreal as ue


BASE = "/Game/Tianmen/Cab/RuntimeDashboard"
EDIT = ue.MaterialEditingLibrary
ASSETS = ue.EditorAssetLibrary
PARTS = {
    "RuntimeDashboardPanels.glb": (
        "RebuiltUpperDeck", "RebuiltControlSlope", "RebuiltLowerFascia",
        "RebuiltWindshieldCowl", "RebuiltWindshieldSeal"),
    "RuntimeDashboardDisplays.glb": (
        "RuntimeTaskBezel", "RuntimeTaskDisplay", "RuntimeNavigationShell",
        "RuntimeNavigationDisplay", "RuntimeNavigationCassette"),
    "RuntimeBodyWithoutDash.glb": ("RuntimeBodyWithoutDash",),
}


def import_file(path, destination, factory=None, options=None):
    task = ue.AssetImportTask()
    settings = {"filename": str(path), "destination_path": destination,
                "automated": True, "replace_existing": True, "save": True}
    if options is not None:
        settings["options"] = options
    if factory is not None:
        settings["factory"] = factory
    for name, value in settings.items():
        task.set_editor_property(name, value)
    ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    return task.get_objects()


def import_panels(root):
    pipeline = ue.InterchangeGenericAssetsPipeline()
    pipeline.set_editor_property("asset_type_sub_folders", True)
    pipeline.get_editor_property("mesh_pipeline").set_editor_property("build_nanite", False)
    options = ue.InterchangePipelineStackOverride()
    options.add_pipeline(pipeline)
    options.add_pipeline(ue.load_asset("/Interchange/Pipelines/DefaultGLTFPipeline"))
    panels = {}
    input_parts = dict(PARTS)
    mirrors = "RuntimeBodyWithAdjustedMirrors"
    if (root / f"{mirrors}.glb").is_file():
        input_parts[f"{mirrors}.glb"] = (mirrors,)
    for filename, required in input_parts.items():
        imported = {item.get_name(): item for item in import_file(root / filename, BASE, options=options)
                    if isinstance(item, ue.StaticMesh)}
        assert set(required) == set(imported), (filename, list(imported))
        panels.update(imported)
    return panels


def save(asset):
    assert ASSETS.save_loaded_asset(asset, only_if_is_dirty=False), asset.get_path_name()


def connect(source, target, input_name):
    assert EDIT.connect_material_expressions(source, "", target, input_name), input_name


def assign(node, name):
    assert EDIT.connect_material_property(node, "", getattr(ue.MaterialProperty, name)), name


def scalar(material, name, value, x, y):
    node = EDIT.create_material_expression(material, ue.MaterialExpressionScalarParameter, x, y)
    node.set_editor_property("parameter_name", name)
    node.set_editor_property("default_value", value)
    return node


def color(material, name, values, x, y):
    node = EDIT.create_material_expression(material, ue.MaterialExpressionVectorParameter, x, y)
    node.set_editor_property("parameter_name", name)
    node.set_editor_property("default_value", ue.LinearColor(*values, 1.0))
    return node


def sample(material, name, texture, sampler, x, y):
    node = EDIT.create_material_expression(material, ue.MaterialExpressionTextureSampleParameter2D, x, y)
    node.set_editor_property("parameter_name", name)
    node.set_editor_property("texture", texture)
    node.set_editor_property("sampler_type", sampler)
    return node


def make_material(name):
    path = f"{BASE}/Materials"
    object_path = f"{path}/{name}"
    material = ue.load_asset(object_path) if ASSETS.does_asset_exist(object_path) else (
        ue.AssetToolsHelpers.get_asset_tools().create_asset(name, path, ue.Material, ue.MaterialFactoryNew()))
    assert isinstance(material, ue.Material), name
    EDIT.delete_all_material_expressions(material)
    material.set_editor_property("shading_model", ue.MaterialShadingModel.MSM_DEFAULT_LIT)
    material.set_editor_property("blend_mode", ue.BlendMode.BLEND_OPAQUE)
    material.set_editor_property("two_sided", False)
    return material


def finish(material):
    EDIT.recompile_material(material)
    save(material)
    return material


def exterior_finish(name, rgb, roughness, metallic=0.0):
    material = make_material(name)
    assign(color(material, "FinishColor", rgb, -360, -70), "MP_BASE_COLOR")
    assign(scalar(material, "Roughness", roughness, -360, 150), "MP_ROUGHNESS")
    assign(scalar(material, "Metallic", metallic, -360, 260), "MP_METALLIC")
    return finish(material)


def default_screen_texture(root):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    black = root / "RuntimeMaterials/DashboardScreenBlack.png"
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(4 * 13))) + chunk(b"IEND", b""))
    black.write_bytes(png)
    texture = next(item for item in import_file(black, f"{BASE}/Textures", factory=ue.TextureFactory())
                   if isinstance(item, ue.Texture2D))
    texture.set_editor_property("srgb", False)
    save(texture)
    return texture


def display_finish(default_texture):
    material = make_material("M_CabScreenGlass")
    image = sample(material, "ScreenImage", default_texture, ue.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR,
                   -500, 160)
    image.set_editor_property("mip_value_mode", ue.TextureMipValueMode.TMVM_MIP_BIAS)
    connect(scalar(material, "ScreenMipBias", 0.0, -750, 300), image, "Bias")
    luminance = scalar(material, "ScreenBrightness", 1.05, -500, 340)
    output = EDIT.create_material_expression(material, ue.MaterialExpressionMultiply, -100, 160)
    connect(image, output, "A")
    connect(luminance, output, "B")
    assign(output, "MP_EMISSIVE_COLOR")
    assign(color(material, "GlassTint", (.007, .010, .013), -500, -270), "MP_BASE_COLOR")
    assign(scalar(material, "GlassRoughness", .26, -500, -110), "MP_ROUGHNESS")
    assign(scalar(material, "GlassSpecular", .23, -500, -10), "MP_SPECULAR")
    return finish(material)


def import_oem_maps(source):
    maps = {}
    for suffix, compression, srgb in (
        ("BC", ue.TextureCompressionSettings.TC_DEFAULT, True),
        ("N", ue.TextureCompressionSettings.TC_NORMALMAP, False),
        ("R", ue.TextureCompressionSettings.TC_GRAYSCALE, False),
    ):
        file = source / f"TwinDashboardPlastic_{suffix}.png"
        assert file.is_file(), file
        items = import_file(file, f"{BASE}/Textures", factory=ue.TextureFactory())
        texture = next((asset for asset in items if isinstance(asset, ue.Texture2D)), None)
        assert texture is not None, file
        texture.set_editor_property("compression_settings", compression)
        texture.set_editor_property("srgb", srgb)
        texture.set_editor_property("address_x", ue.TextureAddress.TA_WRAP)
        texture.set_editor_property("address_y", ue.TextureAddress.TA_WRAP)
        save(texture)
        maps[suffix] = texture
    return maps


def dash_finish(maps):
    material = make_material("M_TwinCab04Dashboard")
    for i, (suffix, sampler, prop) in enumerate((
        ("BC", ue.MaterialSamplerType.SAMPLERTYPE_COLOR, "MP_BASE_COLOR"),
        ("N", ue.MaterialSamplerType.SAMPLERTYPE_NORMAL, "MP_NORMAL"),
        ("R", ue.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE, "MP_ROUGHNESS"),
    )):
        assign(sample(material, suffix, maps[suffix], sampler, -450, i * 180), prop)
    return finish(material)


def build_runtime_dashboard(root):
    meshes = import_panels(root)
    stock = dash_finish(import_oem_maps(root / "RuntimeMaterials"))
    rubber = exterior_finish("M_CabWindshieldRubber", (.016, .018, .019), .72)
    task_frame = exterior_finish("M_CabTaskBezel", (.026, .030, .033), .52)
    nav_frame = exterior_finish("M_CabNavigationShell", (.035, .041, .046), .43)
    hinge = exterior_finish("M_CabNavigationHinge", (.075, .088, .100), .39, .72)
    display = display_finish(default_screen_texture(root))
    for key in PARTS["RuntimeDashboardPanels.glb"]:
        meshes[key].set_material(0, rubber if key == "RebuiltWindshieldSeal" else stock)
        save(meshes[key])
    for key, material in (
        ("RuntimeTaskBezel", task_frame), ("RuntimeNavigationShell", nav_frame),
        ("RuntimeTaskDisplay", display), ("RuntimeNavigationDisplay", display),
    ):
        for slot in range(len(meshes[key].get_editor_property("static_materials"))):
            meshes[key].set_material(slot, material)
        save(meshes[key])
    cassette = meshes["RuntimeNavigationCassette"]
    for slot in range(len(cassette.get_editor_property("static_materials"))):
        cassette.set_material(slot, hinge if slot < 2 else nav_frame)
    save(cassette)
    ue.log("TIANMEN_RUNTIME_DASHBOARD_ASSETS_OK")


if __name__ == "__main__":
    build_runtime_dashboard(Path(os.environ["ROVER_TIANMEN_CAB_DASHBOARD_INPUT"]))
