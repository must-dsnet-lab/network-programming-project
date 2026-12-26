"""Offscreen UE menu renderer. One read-only picture in the GUI, one in-flight frame in UE."""
import mmap
import os
from pathlib import Path
import struct
import subprocess
import sys
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

# FTianmen menu surface. Python publishes heartbeat, stop, camera and load;
# UE publishes the dimensions and frame number after the pixel buffer.
_HEADER = struct.Struct("<9i")
_PIXELS = 2560 * 1600
_PRESETS = {"前侧": (133., 14.), "侧面": (90., 12.), "车尾": (39., 15.)}


class MenuBackdrop(QObject):
    frame_ready = Signal(QImage)
    status = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle = _PRESETS["前侧"]
        self.empty = False
        self._game = self._surface = None
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._read)
        self._received = self._pulse = 0

    def start(self, width: int, height: int) -> None:
        if self._game is not None:
            return
        from rover.desktop.tianmen_ue_process import resolve_ue_game
        try:
            if sys.platform != "win32":
                raise RuntimeError("UE5 入口需要 Windows 试驾包。")
            game = resolve_ue_game(shared=True)
            scale = min(1., 2560 / max(width, 1), 1600 / max(height, 1))
            w, h = max(2, round(width * scale)), max(2, round(height * scale))
            channel = "{" + str(uuid4()).upper() + "}"
            self._surface = mmap.mmap(-1, _HEADER.size + 4 * _PIXELS, tagname=channel)
            self._pulse = self._received = 0
            self._write()
            folder = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "Rover" / "Tianmen" / "Logs"
            folder.mkdir(parents=True, exist_ok=True)
            self._game = subprocess.Popen([
                str(game), "/Game/Tianmen/Maps/Lvl_TianmenGraybox", "-TianmenMenu",
                f"-TianmenSurface={channel}", "-Unattended", "-NoSound", "-NoSplash",
                "-NoPause", "-RenderOffscreen", "-ForceRes", f"-ResX={w}", f"-ResY={h}",
                f"-ABSLOG={folder / 'menu.log'}",
            ], cwd=game.parent, creationflags=subprocess.CREATE_NO_WINDOW)
            self.status.emit("正在载入车辆场景…")
            self._timer.start()
        except (OSError, RuntimeError) as exc:
            self.stop()
            self.failed.emit(str(exc))

    def stop(self):
        self._timer.stop()
        if self._surface is not None:
            struct.pack_into("<i", self._surface, 4, 1)
            self._surface.close()
            self._surface = None
        if self._game is not None:
            game, self._game = self._game, None
            try:
                game.wait(timeout=1.8)
            except subprocess.TimeoutExpired:
                game.terminate()
                game.wait(timeout=5)

    def _write(self):
        if self._surface is not None:
            self._pulse = (self._pulse + 1) & 0x7fffffff
            yaw, elevation = self.angle
            struct.pack_into("<5i", self._surface, 0, self._pulse, 0, round(yaw * 10),
                             round(elevation * 10), int(self.empty))

    def _read(self):
        if self._game is None:
            return
        if self._game.poll() is not None:
            self.stop()
            self.failed.emit("车辆场景未能载入，请检查新版 UE5 试驾包。")
            return
        self._write()
        *_, w, h, serial, ack = _HEADER.unpack_from(self._surface)
        if serial == ack:
            return
        if w <= 0 or h <= 0 or w * h > _PIXELS:
            self.stop()
            self.failed.emit("车辆场景的画面大小无效。")
            return
        # Do not return the slot to UE until the picture has independent storage.
        frame = QImage(memoryview(self._surface)[_HEADER.size:], w, h, w * 4,
                       QImage.Format.Format_RGB32).copy()
        struct.pack_into("<i", self._surface, 32, serial)
        if not self._received:
            self.status.emit("")
        self._received = serial
        self.frame_ready.emit(frame)

    def orbit(self, dx: float, dy: float):
        yaw, elevation = self.angle
        self.angle = ((yaw - dx * .24) % 360, min(35., max(6., elevation + dy * .14)))
        self._write()

    def preset(self, name: str):
        self.angle = _PRESETS[name]
        self._write()
