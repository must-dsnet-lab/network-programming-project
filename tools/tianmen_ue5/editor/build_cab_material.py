"""Generate the cab's mirror, glazing, display and control materials."""

import unreal


def _material(name):
    folder = "/Game/Tianmen/Cab"
    object_path = f"{folder}/{name}.{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(object_path):
        material = unreal.EditorAssetLibrary.load_asset(object_path)
    else:
        material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew()
        )
    if not isinstance(material, unreal.Material):
        raise RuntimeError(f"Could not create the cabin material: {object_path}")
    unreal.MaterialEditingLibrary.delete_all_material_expressions(material)
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    return material


def _save(material):
    errors = unreal.MaterialEditingLibrary.recompile_material(material)
    if errors:
        raise RuntimeError(f"{material.get_name()} material compilation failed: {'; '.join(errors)}")
    if not unreal.EditorAssetLibrary.save_loaded_asset(material, only_if_is_dirty=False):
        raise RuntimeError(f"Could not save the cabin material: {material.get_path_name()}")


def _build_twin_controls():
    material = _material("M_TwinCabControls")
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
    edit = unreal.MaterialEditingLibrary
    color = edit.create_material_expression(material, unreal.MaterialExpressionVectorParameter, -300, -85)
    color.set_editor_property("parameter_name", "Color")
    color.set_editor_property("default_value", unreal.LinearColor(0.045, 0.047, 0.049, 1.0))
    roughness = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, -300, 35)
    roughness.set_editor_property("parameter_name", "Roughness")
    roughness.set_editor_property("default_value", 0.6)
    metal = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, -300, 130)
    metal.set_editor_property("parameter_name", "Metallic")
    metal.set_editor_property("default_value", 0.0)
    backlight = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, -300, 220)
    backlight.set_editor_property("parameter_name", "Backlight")
    backlight.set_editor_property("default_value", 0.0)
    lit_face = edit.create_material_expression(material, unreal.MaterialExpressionMultiply, -70, 190)
    if (not edit.connect_material_expressions(color, "", lit_face, "A")
            or not edit.connect_material_expressions(backlight, "", lit_face, "B")):
        raise RuntimeError("Could not connect the powered instrument surfaces")
    for node, prop in (
        (color, unreal.MaterialProperty.MP_BASE_COLOR),
        (roughness, unreal.MaterialProperty.MP_ROUGHNESS),
        (metal, unreal.MaterialProperty.MP_METALLIC),
        (lit_face, unreal.MaterialProperty.MP_EMISSIVE_COLOR),
    ):
        if not edit.connect_material_property(node, "", prop):
            raise RuntimeError(f"Could not connect the Twinmotion control surface's {prop}")
    _save(material)


def build_cab_material():
    material = _material("M_GrayboxMirror")
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    material.set_editor_property("two_sided", True)
    edit = unreal.MaterialEditingLibrary
    texture = edit.create_material_expression(material, unreal.MaterialExpressionTextureSampleParameter2D, 0, 0)
    texture.set_editor_property("parameter_name", "RearImage")
    fallback = unreal.load_asset("/Engine/EngineResources/Black.Black")
    if fallback is None:
        raise RuntimeError("Could not load the mirror's default texture")
    texture.set_editor_property("texture", fallback)
    texture.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR
                                if fallback.get_editor_property("srgb")
                                else unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    coordinates = edit.create_material_expression(material, unreal.MaterialExpressionTextureCoordinate, -680, 0)
    horizontal = edit.create_material_expression(material, unreal.MaterialExpressionComponentMask, -540, -70)
    horizontal.set_editor_property("r", True)
    horizontal.set_editor_property("g", False)
    vertical = edit.create_material_expression(material, unreal.MaterialExpressionComponentMask, -540, 110)
    vertical.set_editor_property("r", False)
    vertical.set_editor_property("g", True)
    flip = edit.create_material_expression(material, unreal.MaterialExpressionOneMinus, -390, -70)
    flip_amount = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, -520, -200)
    flip_amount.set_editor_property("parameter_name", "FlipHorizontal")
    flip_amount.set_editor_property("default_value", 1.0)
    oriented = edit.create_material_expression(material, unreal.MaterialExpressionLinearInterpolate, -250, -130)
    uv = edit.create_material_expression(material, unreal.MaterialExpressionAppendVector, -100, 0)
    chroma = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, 0, 160)
    chroma.set_editor_property("parameter_name", "ChromaReduction")
    chroma.set_editor_property("default_value", 0.0)
    reflection = edit.create_material_expression(material, unreal.MaterialExpressionDesaturation, 250, 0)
    reflection.set_editor_property("luminance_factors", unreal.LinearColor(0.2126, 0.7152, 0.0722, 0.0))
    reflectance = edit.create_material_expression(material, unreal.MaterialExpressionMultiply, 475, 0)
    reflectance.set_editor_property("const_b", 0.82)
    connections = (
        (coordinates, horizontal, ""),
        (coordinates, vertical, ""),
        (horizontal, flip, ""),
        (horizontal, oriented, "A"),
        (flip, oriented, "B"),
        (flip_amount, oriented, "Alpha"),
        (oriented, uv, ""),
        (vertical, uv, "B"),
        (uv, texture, ""),
        (texture, reflection, ""),
        (chroma, reflection, "Fraction"),
        (reflection, reflectance, "A"),
    )
    for source, target, input_name in connections:
        if not edit.connect_material_expressions(source, "", target, input_name):
            raise RuntimeError(f"Could not connect the mirror's {input_name} input on {target.get_class().get_name()}")
    # The unlit output carries the attenuated reflected light to the driver's view.
    if not edit.connect_material_property(reflectance, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError("Could not connect the cabin mirror image")
    _save(material)

    glass = _material("M_GrayboxCabGlass")
    glass.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    glass.set_editor_property("two_sided", True)
    tint = edit.create_material_expression(glass, unreal.MaterialExpressionConstant3Vector, -220, -60)
    tint.set_editor_property("constant", unreal.LinearColor(0.40, 0.62, 0.70, 1.0))
    opacity = edit.create_material_expression(glass, unreal.MaterialExpressionConstant, -220, 90)
    opacity.set_editor_property("r", 0.024)
    if not edit.connect_material_property(tint, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError("Could not connect the cabin glass tint")
    if not edit.connect_material_property(opacity, "", unreal.MaterialProperty.MP_OPACITY):
        raise RuntimeError("Could not connect the cabin glass transparency")
    _save(glass)

    text = _material("M_GrayboxCabText")
    text.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    text.set_editor_property("opacity_mask_clip_value", 0.5)
    glyph = edit.create_material_expression(text, unreal.MaterialExpressionFontSampleParameter, -260, 90)
    glyph.set_editor_property("parameter_name", "Font")
    font = unreal.load_asset("/Engine/EngineFonts/RobotoDistanceField.RobotoDistanceField")
    if not isinstance(font, unreal.Font):
        raise RuntimeError("Could not load the text render component's default distance-field font")
    glyph.set_editor_property("font", font)
    glyph.set_editor_property("font_texture_page", 0)
    tint = edit.create_material_expression(text, unreal.MaterialExpressionVertexColor, -260, -80)
    if not edit.connect_material_property(tint, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError("Could not preserve the cabin display text color")
    if not edit.connect_material_property(glyph, "A", unreal.MaterialProperty.MP_OPACITY_MASK):
        raise RuntimeError("Could not connect the cabin display glyph mask")
    _save(text)
    _build_twin_controls()
