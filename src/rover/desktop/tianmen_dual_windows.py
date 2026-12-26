"""Arrange two local seats. Qt uses logical coordinates, Win64 games use physical pixels."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import sys
from typing import NamedTuple


class Rect(NamedTuple):
    x: int
    y: int
    width: int
    height: int


class SeatWindow(NamedTuple):
    outer: Rect
    client: Rect


def dual_windows(work: Rect, frame: tuple[int, int, int, int], *, gap: int = 6,
                 max_width: int = 1280) -> tuple[SeatWindow, SeatWindow]:
    """Centre equal 16:10 clients with room for the actual title bars and resize borders."""
    left, top, right, bottom = frame

    def size(cols: int, rows: int) -> int:
        width = (work.width-(cols+1)*gap)//cols-left-right
        height = (work.height-(rows+1)*gap)//rows-top-bottom
        return max(1, min(width, height*8//5, max_width))

    horizontal, vertical = size(2, 1), size(1, 2)
    across = horizontal >= vertical
    width = max(horizontal, vertical)
    height = max(1, width*5//8)
    outer_w, outer_h = width+left+right, height+top+bottom
    dx, dy = (outer_w+gap, 0) if across else (0, outer_h+gap)
    x = work.x + (work.width-outer_w-dx)//2
    y = work.y + (work.height-outer_h-dy)//2

    def seat(x: int, y: int) -> SeatWindow:
        return SeatWindow(Rect(x, y, outer_w, outer_h), Rect(x+left, y+top, width, height))

    return seat(x, y), seat(x+dx, y+dy)


@contextmanager
def _physical_desktop():
    # This is the delivery worker. Never change the Qt application's DPI awareness.
    api = ctypes.WinDLL("user32", use_last_error=True)
    awareness = api.SetThreadDpiAwarenessContext
    awareness.argtypes, awareness.restype = (ctypes.c_void_p,), ctypes.c_void_p
    previous = awareness(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield api
    finally:
        awareness(previous)


def primary_windows() -> tuple[SeatWindow, SeatWindow]:
    """Read the primary work area without the taskbar, even on a scaled desktop."""
    if sys.platform == "win32":
        try:
            with _physical_desktop() as api:
                area, frame = wintypes.RECT(), wintypes.RECT()
                dpi = api.GetDpiForSystem()
                # SPI_GETWORKAREA, WS_OVERLAPPEDWINDOW and WS_EX_APPWINDOW match the game window.
                if (api.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)
                        and api.AdjustWindowRectExForDpi(ctypes.byref(frame), 0x00CF0000, False, 0x40000, dpi)):
                    work = Rect(area.left, area.top, area.right-area.left, area.bottom-area.top)
                    return dual_windows(work, (-frame.left, -frame.top, frame.right, frame.bottom),
                                        gap=max(4, round(6*dpi/96)))
        except (AttributeError, OSError):
            pass
    return dual_windows(Rect(0, 0, 1280, 720), (8, 31, 8, 8))


def place_game_window(pid: int, target: Rect) -> None:
    """Correct only this child's first visible game frame, without stealing focus."""
    if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
        return
    try:
        with _physical_desktop() as api:
            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def visit(handle, _):
                hwnd = wintypes.HWND(handle)
                owner = wintypes.DWORD()
                api.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                if owner.value != pid or not api.IsWindowVisible(hwnd) or api.IsIconic(hwnd):
                    return True
                name = ctypes.create_unicode_buffer(64)
                api.GetClassNameW(hwnd, name, len(name))
                if name.value != "UnrealWindow":
                    return True
                actual = wintypes.RECT()
                if api.GetWindowRect(hwnd, ctypes.byref(actual)):
                    bounds = Rect(actual.left, actual.top, actual.right-actual.left, actual.bottom-actual.top)
                    if bounds != target:
                        # ASYNCWINDOWPOS | NOACTIVATE | NOZORDER keeps the simulation thread responsive.
                        api.SetWindowPos(hwnd, None, *target, 0x4014)
                return False

            api.EnumWindows(visit, 0)
    except (AttributeError, OSError):
        pass  # The launch coordinates are already usable without the optional correction.
