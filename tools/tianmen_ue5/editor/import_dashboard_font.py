"""Import the optional OFL dashboard font into the Tianmen UE authoring project."""

import os
from pathlib import Path

import unreal


FONT_FOLDER = "/Game/Tianmen/Cab/RuntimeDashboard/Fonts"
FONT_PATH = f"{FONT_FOLDER}/DashboardChinese"
FACE_NAME = "DashboardChineseFace"


def _import_face(source, create_font):
    factory = unreal.FontFileImportFactory()
    factory.set_editor_property(
        "batch_create_font_asset",
        unreal.BatchCreateFontAsset.YES if create_font else unreal.BatchCreateFontAsset.NO,
    )
    task = unreal.AssetImportTask()
    for name, value in {
        "filename": str(source.resolve()),
        "destination_path": FONT_FOLDER,
        "destination_name": FACE_NAME,
        "factory": factory,
        "automated": True,
        "replace_existing": True,
        "replace_existing_settings": False,
        "save": False,
    }.items():
        task.set_editor_property(name, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    face = unreal.EditorAssetLibrary.load_asset(f"{FONT_FOLDER}/{FACE_NAME}")
    if not isinstance(face, unreal.FontFace):
        raise RuntimeError(f"UE did not import the dashboard Font Face from {source}")
    face.set_editor_property("loading_policy", unreal.FontLoadingPolicy.INLINE)
    if not unreal.EditorAssetLibrary.save_loaded_asset(face, only_if_is_dirty=False):
        raise RuntimeError(f"UE could not save {face.get_path_name()}")


def import_dashboard_font(source=None):
    """Return the saved UFont, or None so runtime continues with English."""
    if source is None:
        root = os.environ.get("ROVER_TIANMEN_CAB_DASHBOARD_INPUT")
        if not root:
            unreal.log_warning("No dashboard input directory provided, keeping the current font.")
            return None
        source = Path(root) / "RuntimeMaterials" / "DashboardChinese.ttf"
    source = Path(source)
    if not source.is_file():
        unreal.log_warning(f"Dashboard Chinese font source absent, English fallback remains available: {source}")
        return None

    library = unreal.EditorAssetLibrary
    try:
        existing = library.does_asset_exist(FONT_PATH)
        if existing and not isinstance(library.load_asset(FONT_PATH), unreal.Font):
            raise RuntimeError(f"Unexpected asset already occupies {FONT_PATH}")

        generated_path = f"{FONT_FOLDER}/{FACE_NAME}_Font"
        has_generated = library.does_asset_exist(generated_path)
        _import_face(source, create_font=not existing and not has_generated)
        if not existing:
            if not isinstance(library.load_asset(generated_path), unreal.Font):
                raise RuntimeError(f"Native font importer did not create {generated_path}")
            if not library.rename_asset(generated_path, FONT_PATH):
                raise RuntimeError(f"UE could not place the runtime font at {FONT_PATH}")

        font = library.load_asset(FONT_PATH)
        if not isinstance(font, unreal.Font):
            raise RuntimeError(f"Runtime font is unavailable at {FONT_PATH}")
        if font.get_editor_property("font_cache_type") != unreal.FontCacheType.RUNTIME:
            raise RuntimeError(f"Runtime font caching is disabled at {FONT_PATH}")
        font.set_editor_property("legacy_font_name", "Default")
        if not library.save_loaded_asset(font, only_if_is_dirty=False):
            raise RuntimeError(f"UE could not save {FONT_PATH}")
    except (AttributeError, RuntimeError) as error:
        unreal.log_warning(f"Dashboard Chinese font unavailable, retaining English fallback: {error}")
        return None

    unreal.log(f"Tianmen dashboard Chinese font ready: {font.get_path_name()}")
    return font


if __name__ == "__main__":
    import_dashboard_font()
