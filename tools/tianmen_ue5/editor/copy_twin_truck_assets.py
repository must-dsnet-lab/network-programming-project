"""Copy the locally licensed Twinmotion truck's hard dependencies between UE projects.

Run in the donor editor with ROVER_TIANMEN_TWIN_ASSET_DEST set to the destination
Content folder. Keep the resulting content and manifest on this machine.
"""
from collections import deque
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil

import unreal as ue


BLUEPRINT = "/Game/Tianmen/VehicleComparison/TwinTruck/BP_TwinmotionTruck_Local"
SIDECARS = (".uexp", ".ubulk", ".uptnl", ".m.ubulk")


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_truck():
    project = Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()
    source = project / "Content"
    destination = Path(os.environ["ROVER_TIANMEN_TWIN_ASSET_DEST"]).resolve(strict=True)
    if destination.name != "Content" or destination == source:
        raise RuntimeError("Choose a different existing UE project Content folder")
    registry = ue.AssetRegistryHelpers.get_asset_registry()
    registry.search_all_assets(True)
    if ue.load_asset(BLUEPRINT) is None:
        raise RuntimeError("The donor project has no Twinmotion truck Blueprint")
    options = ue.AssetRegistryDependencyOptions(
        include_soft_package_references=False,
        include_hard_package_references=True,
        include_searchable_names=False,
        include_soft_management_references=False,
        include_hard_management_references=False,
    )
    pending = deque([BLUEPRINT])
    packages = set()
    files = {}
    while pending:
        package = pending.popleft()
        if package in packages:
            continue
        relative = PurePosixPath(package.removeprefix("/Game/"))
        if not package.startswith("/Game/") or relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError(f"Invalid local package {package}")
        packages.add(package)
        path = source / relative
        asset = path.with_suffix(".uasset")
        if not asset.is_file():
            raise RuntimeError(f"Missing donor dependency: {package}")
        for file in [asset, *(path.with_suffix(ext) for ext in SIDECARS)]:
            if file.is_file():
                files[file.relative_to(source)] = fingerprint(file)

        for dependency in registry.get_dependencies(package, options) or []:
            dependency = str(dependency)
            if dependency.startswith("/Game/"):
                pending.append(dependency)

    # Check the entire manifest before writing any files so an unrelated existing
    # asset is never replaced by a partial or incompatible set.
    for path, digest in files.items():
        existing = destination / path
        if existing.exists() and fingerprint(existing) != digest:
            raise RuntimeError(f"Conflicting destination asset: {existing}")
    for path in sorted(files):
        target = destination / path
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / path, target)
    if any(fingerprint(destination / path) != digest for path, digest in files.items()):
        raise RuntimeError("Local truck asset copy does not match the donor")

    report = {
        "blueprint": BLUEPRINT,
        "source_project": str(project),
        "destination_content": str(destination),
        "packages": len(packages),
        "sha256": {path.as_posix(): files[path] for path in sorted(files)},
    }
    report_path = destination.parent / "Saved" / "TwinTruckAssetMigration.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    ue.log(f"TIANMEN_TWIN_ASSET_COPY_OK {len(packages)} packages and {len(files)} files")


if __name__ == "__main__":
    copy_truck()
