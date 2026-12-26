"""Assemble a standalone course player from three build outputs and their notices."""
from pathlib import Path
import argparse
import re
import zipfile
import hashlib

ROOT = Path(__file__).resolve().parent
NAME = "Rover-Windows-x64-0.4.2"
# Unused input and PDF plug-ins would bring in the complete QML / Quick stack.
EXTRA = {"qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll", "qpdf.dll", "qt6pdf.dll",
         "qt6quick.dll", "qt6qml.dll", "qt6qmlmodels.dll", "qt6qmlmeta.dll", "qt6qmlworkerscript.dll"}
GAME_EXCLUDE = {"Manifest_NonUFSFiles_Win64.txt", "Manifest_UFSFiles_Win64.txt"}


def build(desktop: Path, game: Path, notices: Path, output: Path) -> None:
    for entry in [desktop / "RoverMountainDelivery.exe", desktop / "_internal/rover-openssl/openssl.exe",
                  game / "TianmenGraybox/Binaries/Win64/TianmenGraybox.exe", game / "NOTICES.txt",
                  notices / "Rover-MIT.txt", notices / "Python.txt", notices / "LGPL-3.0.txt",
                  notices / "GPL-3.0.txt", notices / "PyInstaller.txt"]:
        if not entry.is_file():
            raise FileNotFoundError(entry)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = {}
    for folder, prefix in [(ROOT / "portable", ""), (desktop, "RoverMountainDelivery/"),
                           (game, "Game/"), (notices, "Notices/")]:
        for f in sorted(folder.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(folder).as_posix()
            if folder == game and (rel.startswith("TianmenGraybox/Saved/") or rel in GAME_EXCLUDE):
                continue
            if folder == desktop and (f.name.lower() in EXTRA or "/translations/" in rel):
                continue
            if folder == notices and f.suffix != ".txt":
                raise ValueError(f"Include only public notices in {folder}")
            if (f.is_symlink() or not f.resolve().is_relative_to(folder.resolve())
                    or re.search(r"(?i)(?:\.pdb|\.key|\.pem|\.p12|\.db|\.keystore|\.sqlite3?|\.log|\.dmp|\.pyc|\.uexp|\.uasset|\.umap|\.rover-room|\.env|accounts\.json)$", rel)
                    or "CrashReportClient" in rel or re.search(r"(?i)(?:^|/)(logs|certificates|tmp|__pycache__)/", rel)):
                raise ValueError(f"Unexpected file in distribution: {rel}")
            entries[prefix + rel] = f
    digest = []
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel, f in sorted(entries.items()):
            z.write(f, f"{NAME}/{rel}")
            with f.open("rb") as src:
                digest.append(f"{hashlib.file_digest(src, 'sha256').hexdigest()}  {rel}\n")
        z.writestr(f"{NAME}/SHA256SUMS.txt", "".join(digest))
    print(f"Packed {len(entries)} files into {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("desktop", "game", "notices", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    build(**vars(parser.parse_args()))
