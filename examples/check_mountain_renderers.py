"""Measure the mountain renderer on real Qt windows at fixed vehicle poses."""

import argparse
from dataclasses import dataclass, replace
import json
from math import atan, ceil, radians, sin, tau
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns
from typing import Literal

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, qVersion
from PySide6.QtWidgets import QApplication, QWidget

from rover.core.mountain_simulation import MountainDriveInput, _at_road_point, _road_grade
from rover.core.mountain_traffic import MountainTrafficSimulation
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.mountain_view import MountainWindow, show_two_truck_windows


_ROUTE = "medium"
_SCENES = {"layered-bend": (4396.0, 4560.0), "station": (4075.0, 4092.0)}
_VIEWS = ("cab", "chase", "overview")
_BACKENDS = ("software", "gpu")
_TIMEOUT_NS = 3_000_000_000
_NANOSECONDS_PER_MS = 1_000_000
type Backend = Literal["software", "gpu"]


def _summarize_frame_times(samples_ns: list[int]) -> dict[str, int | float]:
    sorted_samples = sorted(samples_ns)
    return {
        "frames": len(sorted_samples),
        "p50_ms": round(median(sorted_samples) / _NANOSECONDS_PER_MS, 3),
        "p95_ms": round(sorted_samples[ceil(len(sorted_samples) * 0.95) - 1] / _NANOSECONDS_PER_MS, 3),
    }


class _PresentationCounter(QObject):
    def __init__(self, window: MountainWindow, backend: Backend):
        super().__init__()
        self.paints = 0
        self.swaps = 0
        self.widget: QWidget = window
        self.gpu = window.gpu_view if backend == "gpu" else None
        if self.gpu is not None:
            self.widget = self.gpu
            self.gpu.frameSwapped.connect(self._record_swap)
        self.widget.installEventFilter(self)

    def _record_swap(self) -> None:
        self.swaps += 1

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.widget and event.type() == QEvent.Type.Paint:
            self.paints += 1
        return False

    def finished_since(self, paint: int, swap: int) -> bool:
        return self.paints > paint and (self.gpu is None or self.swaps > swap)

    def close(self) -> None:
        self.widget.removeEventFilter(self)
        if self.gpu is not None:
            self.gpu.frameSwapped.disconnect(self._record_swap)


def _place_vehicles(sim: MountainTrafficSimulation, name: str, *, parked: bool) -> None:
    sim.reset()
    station_a, station_b = _SCENES[name]
    for truck_id, station, lateral in (("A", station_a, -1.4), ("B", station_b, 1.4)):
        vehicle = sim.vehicle(truck_id)
        truck = _at_road_point(sim.road.at(station), lateral, vehicle.truck.dimensions, reverse=truck_id == "B")
        pitch = atan(_road_grade(sim.road, truck.s_m, truck.heading_rad))
        sim._vehicles[truck_id] = replace(vehicle, truck=replace(truck, pitch_rad=pitch), parking_brake=parked)


def _camera_frame(window: MountainWindow, view: str, index: int, count: int) -> None:
    swing = sin(tau * index / count)
    window._first_person = view == "cab"
    window._overhead = view == "overview"
    if view == "overview":
        window._overview_yaw = radians(-68 + 6 * swing)
        window._overview_drag_position = QPointF()
        window._clear_overview_rasters()
    elif view == "chase":
        window._orbit_yaw = radians(18 + 8 * swing)


def _present(app: QApplication, windows: tuple[MountainWindow, ...], counters: tuple[_PresentationCounter, ...]) -> int:
    before = [(counter.paints, counter.swaps) for counter in counters]
    started = perf_counter_ns()
    for counter in counters:
        counter.widget.update()
    while True:
        app.processEvents()
        if not all(window.isVisible() and window.windowHandle().isExposed() for window in windows):
            raise RuntimeError("The comparison windows must stay visible and exposed")
        if any(counter.gpu is not None and window.gpu_view is not counter.gpu
               for window, counter in zip(windows, counters, strict=True)):
            raise RuntimeError("The GPU renderer fell back to software during measurement")
        if all(counter.finished_since(*start) for counter, start in zip(counters, before, strict=True)):
            return perf_counter_ns() - started
        if perf_counter_ns() - started > _TIMEOUT_NS:
            raise RuntimeError("No fresh paint or buffer swap arrived within three seconds")


def _arrange(windows: tuple[MountainWindow, ...], width: int, height: int) -> bool:
    screen = windows[0].screen().availableGeometry()
    for window in windows:
        window.resize(width, height)
    extra_width = max(window.frameGeometry().width() - window.width() for window in windows)
    extra_height = max(window.frameGeometry().height() - window.height() for window in windows)
    step = width + extra_width + 12
    fits = width + extra_width + step * (len(windows) - 1) <= screen.width()
    total_width = min(screen.width(), width + extra_width + step * (len(windows) - 1))
    left = screen.left() + (screen.width() - total_width) // 2
    top = screen.top() + max(0, (screen.height() - height - extra_height) // 2)
    for index, window in enumerate(windows):
        offset = index * (step if fits else 28)
        window.move(left + offset, top + (0 if fits else index * 28))
    return fits and height + extra_height <= screen.height()


@dataclass(frozen=True)
class _Options:
    frames: int
    warmup: int
    rounds: int
    width: int
    height: int
    scenes: tuple[str, ...]
    views: tuple[str, ...]
    screenshots: Path | None


def _capture(window: MountainWindow, path: Path) -> None:
    if window.gpu_view is not None:
        image = window.gpu_view.grabFramebuffer()
    else:
        image = window.grab().toImage()
    path.parent.mkdir(parents=True, exist_ok=True)
    if image.isNull() or not image.save(str(path)):
        raise RuntimeError(f"Failed to save {path}")


def _measure_views(
    app: QApplication, backend: Backend, windows: tuple[MountainWindow, ...], options: _Options,
) -> list[dict]:
    sim = windows[0].simulation
    assert isinstance(sim, MountainTrafficSimulation)
    counters = tuple(_PresentationCounter(window, backend) for window in windows)
    results = []
    screenshot_view = "chase" if "chase" in options.views else options.views[0]
    try:
        for scene in options.scenes:
            _place_vehicles(sim, scene, parked=True)
            for view in options.views:
                samples, draw_ms, rounds = [], [], []
                for _ in range(options.rounds):
                    block = []
                    for index in range(-options.warmup, options.frames):
                        for window in windows:
                            _camera_frame(window, view, index, options.frames)
                        duration = _present(app, windows, counters)
                        if index >= 0:
                            block.append(duration)
                            if backend == "gpu":
                                draw_ms.append(sum(counter.gpu.draw_seconds for counter in counters) * 1_000)
                    samples.extend(block)
                    rounds.append(_summarize_frame_times(block))
                result = {
                    "scene": scene,
                    "view": view,
                    "together": _summarize_frame_times(samples),
                    "rounds": rounds,
                }
                if draw_ms:
                    result["gpu_submission_p50_ms"] = round(median(draw_ms), 3)
                results.append(result)
                if len(windows) == 1 and view == screenshot_view and options.screenshots is not None:
                    shot = f"{scene}-{view}-{backend}.png"
                    _capture(windows[0], options.screenshots / shot)
    finally:
        for window, counter in zip(windows, counters, strict=True):
            window._overview_drag_position = None
            counter.close()
    return results


def _measure_windows(app: QApplication, backend: Backend, seats: int, options: _Options) -> dict:
    scenery, simulation = build_delivery(_ROUTE, ai_truck=None)
    group = None
    if seats == 2:
        group = show_two_truck_windows(simulation, animate=False, tianmen=scenery, render_backend=backend)
        windows = group.windows
    else:
        window = MountainWindow(simulation, animate=False, tianmen=scenery, render_backend=backend)
        window.show()
        windows = (window,)
    try:
        app.processEvents()
        separate = _arrange(windows, options.width, options.height)
        app.processEvents()
        if any(window.render_backend != backend for window in windows):
            raise RuntimeError(f"Failed to initialize all {seats} windows with the {backend} renderer")
        measurements = _measure_views(app, backend, windows, options)
        return {
            "backend": backend,
            "windows": seats,
            "side_by_side_on_screen": separate,
            "surfaces": [{
                "logical_size": [window.width(), window.height()],
                "device_pixel_ratio": window.devicePixelRatioF(),
                "exposed": window.windowHandle().isExposed(),
                "renderer": window.gpu_view.renderer_info if window.gpu_view is not None else None,
            } for window in windows],
            "views": measurements,
        }
    finally:
        if group is not None:
            group.close()
        else:
            windows[0].close()
            windows[0].deleteLater()
        # The measurement pumps events without entering app.exec(). Deliver the
        # deferred deletes while the application can still destroy GL contexts.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


def _measure_simulation(options: _Options) -> list[dict]:
    _, sim = build_delivery(_ROUTE, ai_truck=None)
    throttle = MountainDriveInput(throttle=0.35, brake=0.0, steering=0.0)
    samples_by_scene = []
    for scene in options.scenes:
        samples = []
        for _ in range(options.rounds):
            _place_vehicles(sim, scene, parked=False)
            for index in range(-options.warmup, options.frames):
                started = perf_counter_ns()
                sim.step(throttle, throttle, 0.016)
                if index >= 0:
                    samples.append(perf_counter_ns() - started)
        samples_by_scene.append({"scene": scene, **_summarize_frame_times(samples)})
    return samples_by_scene


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=(*_BACKENDS, "both"), default="both")
    parser.add_argument("--windows", choices=("single", "double", "both"), default="both")
    parser.add_argument("--scene", choices=(*_SCENES, "all"), default="all")
    parser.add_argument("--view", choices=(*_VIEWS, "all"), default="all")
    parser.add_argument("--frames", type=int, default=24)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--width", type=int, default=816)
    parser.add_argument("--height", type=int, default=560)
    parser.add_argument("--screenshots", type=Path, help="Save one untimed image per scene and renderer")
    parser.add_argument("--output", type=Path, help="Also write the JSON report to this path")
    args = parser.parse_args(argv)
    if args.frames < 1 or args.rounds < 1 or args.warmup < 0:
        parser.error("frames and rounds must be positive and warmup must be nonnegative")
    if args.width < 760 or args.height < 480:
        parser.error("the driving window requires at least 760 × 480 logical pixels")
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    if app.platformName() in {"minimal", "offscreen"}:
        parser.error("use the native Qt window platform for the renderer comparison")
    options = _Options(
        args.frames, args.warmup, args.rounds, args.width, args.height,
        tuple(_SCENES) if args.scene == "all" else (args.scene,),
        _VIEWS if args.view == "all" else (args.view,), args.screenshots,
    )
    backends = _BACKENDS if args.backend == "both" else (args.backend,)
    counts = {"single": (1,), "double": (2,), "both": (1, 2)}[args.windows]
    report = {
        "environment": {"os": platform.system(), "python": platform.python_version(),
                        "qt": qVersion(), "qt_platform": app.platformName()},
        "method": "Request updates and wait for all fresh paints (software) or paints and buffer swaps (GPU). "
                  "Dual-window times cover both windows in the same sample. Overview rotates with drag preview enabled. "
                  "Frame timings exclude vehicle simulation and screenshot readback.",
        "simulation_method": "Separate 16 ms simulation steps with fixed throttle and both trucks under manual control.",
        "route": _ROUTE,
        "scene_stations_m": {name: _SCENES[name] for name in options.scenes},
        "warmup": options.warmup,
        "repeats": options.rounds,
        "rendering": [_measure_windows(app, backend, count, options) for count in counts for backend in backends],
        "simulation": _measure_simulation(options),
    }
    output = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
