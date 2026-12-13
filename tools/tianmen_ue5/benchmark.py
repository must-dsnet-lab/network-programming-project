"""Compare shipped Tianmen camera probes without changing saved user settings."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time


# Presets are (output width, output height, scene resolution percentage).
PRESETS = {
    "native": (2560, 1600, 100), "tsr": (2560, 1600, 75), "reference": (1920, 1080, 100),
    "mirrors": (2560, 1600, 100), "screens": (2560, 1600, 100),
}
VIEWS = ("DashboardDrive", "DriverStraight", "MirrorRight", "MirrorLeft", "DashboardHairpin", "DashboardBay")
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def validate(log: str, preset: str, size: tuple[int, int]) -> int:
    width, height, percent = PRESETS[preset]
    if size != (width, height) or "TIANMEN_RENDER_PROBE_OK" not in log:
        raise ValueError(f"missing render success or wrong PNG resolution {size}")
    for name, expected in (("ScreenPercentage", percent), ("AntiAliasingMethod", 4)):
        values = re.findall(rf'r\.{name} = "([\d.]+)"', log)
        if not values or float(values[-1]) != expected:
            raise ValueError(f"unverified r.{name} for {preset}")
    frozen = "mirrors" if preset == "mirrors" else "screens" if preset == "screens" else None
    marker = f"TIANMEN_DRIVE_PROBE freezeMirrors={int(frozen == 'mirrors')} freezeScreens={int(frozen == 'screens')}"
    if (frozen or "TIANMEN_DRIVE_PROBE" in log) and marker not in log:
        raise ValueError("unexpected or unsupported probe mode")
    return log.count("Non-Nanite Marking Job Queue overflow")


def vram_mib(gpu: int) -> int | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        return int(subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-i", str(gpu)],
            creationflags=HIDDEN, timeout=4, stderr=subprocess.DEVNULL,
        ))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def measure(game: Path, output: Path, view: str, preset: str, gpu: int) -> dict:
    width, height, percent = PRESETS[preset]
    stem = output / f"{view}-{preset}"
    log = stem.with_suffix(".log")
    commands = (
        f"r.DynamicRes.OperationMode 0,r.AntiAliasingMethod 4,r.ScreenPercentage {percent},"
        "r.ScreenPercentage,r.AntiAliasingMethod,r.SecondaryScreenPercentage.GameViewport"
    )
    args = [
        str(game), "/Game/Tianmen/Maps/Lvl_TianmenGraybox", "-d3d12", "-RenderOffscreen",
        "-Unattended", "-NoSound", "-ForceRes", f"-ResX={width}", f"-ResY={height}",
        f"-TianmenRenderProbe={view}", f"-TianmenRenderProbeOutput={stem.as_posix()}",
        f"-ABSLOG={log.as_posix()}", f"-ExecCmds={commands}",
    ]
    if preset in ("mirrors", "screens"):
        args.append("-TianmenProbeFreeze" + preset.title())

    idle = vram_mib(gpu)
    samples = []
    started = time.monotonic()
    with subprocess.Popen(args, creationflags=HIDDEN, env=dict(os.environ, TEMP=str(output), TMP=str(output))) as child:
        try:
            while child.poll() is None:
                elapsed = time.monotonic() - started
                if elapsed > 120:
                    raise TimeoutError(f"probe did not exit, see {log}")
                if idle is not None and (used := vram_mib(gpu)) is not None:
                    samples.append((round(elapsed, 3), used))
                time.sleep(0.36)
        finally:
            if child.poll() is None:
                child.kill()
    if child.returncode:
        raise RuntimeError(f"probe exited with {child.returncode}, see {log}")
    image = output / (stem.name + ("-000.png" if view == "DashboardDrive" else ".png"))
    with image.open("rb") as png:
        size = struct.unpack(">II", png.read(24)[16:24])
    overflow = validate(log.read_text(encoding="utf-8", errors="replace"), preset, size)
    stats = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8-sig"))
    stats.update(size=size, preset=preset, requested_pct=percent, idle_mib=idle, gpu_index=gpu,
                 peak_mib=max((used for _, used in samples), default=None), overflow=overflow)
    detailed = dict(stats, card_mib=samples)
    (output / f"{stem.name}-perf.json").write_text(json.dumps(detailed, indent=2), encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", required=True, type=Path, help="internal Binaries/Win64/TianmenGraybox.exe")
    parser.add_argument("--output", required=True, type=Path, help="new directory outside the source tree")
    parser.add_argument("--gpu", type=int, default=0)
    parser.add_argument("--views", nargs="+", choices=VIEWS, default=["DashboardDrive"])
    parser.add_argument("--presets", nargs="+", choices=PRESETS, default=["native", "tsr", "reference"])
    options = parser.parse_args()
    game, output = options.game.resolve(), options.output.resolve()
    if not game.is_file() or output.exists():
        parser.error("need an existing packaged game and a new output directory")
    if any(p in ("mirrors", "screens") for p in options.presets) and options.views != ["DashboardDrive"]:
        parser.error("freeze diagnostics are restricted to DashboardDrive")
    output.mkdir(parents=True)
    results = []
    for view in dict.fromkeys(options.views):
        for preset in dict.fromkeys(options.presets):
            stats = measure(game, output, view, preset, options.gpu)
            results.append(stats)
            (output / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
            print(view, preset, stats["frame_ms_p50"], stats["frame_ms_p95"], stats["peak_mib"], flush=True)


if __name__ == "__main__":
    main()
