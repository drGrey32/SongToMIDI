"""Where the native window opens, and how large it is: always inside the free part of the screen.

pywebview multiplies the size by the display scale of Windows and does not compare it with the screen: 800 px at 200 %
is 1600 px, and a Full HD screen has 1040 px above the taskbar. So on Windows the size, the smallest size and the place
are set here, in the pixels of the screen, before the window shows. The size that the user gives the window is kept.
"""
from __future__ import annotations

import logging
import sys

log = logging.getLogger("songtomidi")

SIZE = (1160, 820)          # the size at the first start, where the screen has room for it
MIN_SIZE = (720, 480)       # the smallest size, and never more than the free part of the screen
MARGIN = 16                 # the least space around a window that is not maximized
SHORT = 640                 # less height than this: the window opens maximized, because each row counts

# The values of --page and --text in static/tokens.css, for the parts of the window that Windows draws
PAGE = {False: "#FBFAF9", True: "#131311"}
TEXT = {False: "#1D1C1A", True: "#E9E8E5"}


def fit(area: tuple[int, int, int, int], scale: float = 1.0, saved: dict | None = None) -> dict:
    """area: the free part of the screen (x, y, width, height), without the taskbar, in screen pixels. scale: the
    display scale (2.0 is 200 %). saved: {"width", "height", "maximized"} of the last window, before the scale.
    -> x, y, width, height, min_width and min_height in screen pixels, and maximized."""
    ax, ay, aw, ah = area
    scale = scale if scale and scale > 0 else 1.0
    saved = saved if isinstance(saved, dict) else {}

    def size(key: str, usual: int) -> int:
        v = saved.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 20_000 else usual

    gap = round(MARGIN * scale)
    min_w, min_h = min(round(MIN_SIZE[0] * scale), aw), min(round(MIN_SIZE[1] * scale), ah)
    width = max(min_w, min(round(size("width", SIZE[0]) * scale), aw - 2 * gap))
    height = max(min_h, min(round(size("height", SIZE[1]) * scale), ah - 2 * gap))
    maximized = saved.get("maximized")
    if not isinstance(maximized, bool):
        maximized = ah / scale < SHORT
    return {"x": ax + (aw - width) // 2, "y": ay + (ah - height) // 2, "width": width, "height": height,
            "min_width": min_w, "min_height": min_h, "maximized": maximized}


def start_size(screen: tuple[int, int] | None, saved: dict | None = None) -> dict:
    """The size for create_window, where nothing else sets it (macOS, Linux, a browser window). screen: the size of
    the whole screen before the scale; 100 px of its height are left for the menu bar and the Dock or a panel."""
    if not screen:
        screen = (SIZE[0] + 2 * MARGIN, SIZE[1] + 2 * MARGIN + 100)
    return fit((0, 0, screen[0], max(1, screen[1] - 100)), 1.0, saved)


# ---- Windows ------------------------------------------------------------------------------------------------------

def _dark(theme: str) -> bool:
    """True when the window is dark now: the Colours setting, or with "System" the setting of Windows."""
    if theme in ("light", "dark"):
        return theme == "dark"
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def background(theme: str) -> str:
    """The colour of the empty window, so that it does not flash white in the dark theme."""
    return PAGE[_dark(theme)]


def _colorref(hex_colour: str) -> int:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return r | g << 8 | b << 16


def paint_title_bar(window, theme: str):
    """The title bar in the colour of the page (Windows 11), light or dark as the page (Windows 10 too)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        set_attribute = ctypes.WinDLL("dwmapi").DwmSetWindowAttribute
        set_attribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dark = _dark(theme)
        # 20: dark mode; 35 and 36: the colours of the title bar and of its text (Windows 10 answers with an error)
        for name, value in ((20, int(dark)), (35, _colorref(PAGE[dark])), (36, _colorref(TEXT[dark]))):
            v = ctypes.c_int(value)
            set_attribute(int(window.native.Handle.ToInt64()), name, ctypes.byref(v), 4)
    except Exception:  # noqa: BLE001  (only the look of the title bar)
        log.info("could not colour the title bar", exc_info=True)


def _scale(form) -> float:
    """The display scale for the window: 1.5 is 150 %. The same source as pywebview (WinForms' own value is 96 dots per
    inch when the program has no high-DPI settings file)."""
    try:
        import ctypes

        return ctypes.WinDLL("user32").GetDpiForWindow(int(form.Handle.ToInt64())) / 96 or 1.0
    except (OSError, AttributeError):          # before Windows 10 1607
        return float(getattr(form, "_scale", 1.0) or 1.0)


def keep_on_screen(window):
    """After the window shows: a last check in the pixels of the screen. A window that is over the edge of the free part
    is made smaller and moved into it."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.IsZoomed.argtypes = [wintypes.HWND]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        hwnd = int(window.native.Handle.ToInt64())
        info, rect = Info(cbSize=ctypes.sizeof(Info)), wintypes.RECT()
        if user32.IsZoomed(hwnd) or not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)) \
                or not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return
        free = info.rcWork
        old = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        new = inside(old, (free.left, free.top, free.right - free.left, free.bottom - free.top))
        if new != old:
            log.info("window moved into the screen: %s -> %s", old, new)
            user32.SetWindowPos(hwnd, None, *new, 0x0014)       # no change of the order, no focus
    except Exception:  # noqa: BLE001
        log.info("could not check the place of the window", exc_info=True)


def inside(box: tuple[int, int, int, int], area: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """box (x, y, width, height) made to fit in area, with the least change."""
    (x, y, w, h), (ax, ay, aw, ah) = box, area
    w, h = min(w, aw), min(h, ah)
    return max(ax, min(x, ax + aw - w)), max(ay, min(y, ay + ah - h)), w, h


def browser_arguments(saved: dict | None = None) -> list[str]:
    """The size for a window of Edge or Chrome, which counts before the scale, as this function does."""
    area = (0, 0, SIZE[0] + 2 * MARGIN, SIZE[1] + 2 * MARGIN)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32, rect = ctypes.WinDLL("user32"), wintypes.RECT()
            if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):          # the free part of the screen
                scale = user32.GetDpiForSystem() / 96 or 1.0
                area = tuple(round(v / scale) for v in (rect.left, rect.top, rect.right - rect.left,
                                                         rect.bottom - rect.top))
        except (OSError, AttributeError):
            pass
    at = fit(area, 1.0, saved)
    return ["--start-maximized"] if at["maximized"] else [f"--window-size={at['width']},{at['height']}",
                                                          f"--window-position={at['x']},{at['y']}"]


def place(window, saved: dict | None = None):
    """Before the window shows (the event before_show, in the window's own thread): the size and the place, from the
    free part of the screen that has the pointer."""
    if sys.platform != "win32":
        return
    try:
        import System.Windows.Forms as Forms   # pythonnet, which pywebview loaded
        from System.Drawing import Point, Size

        form = window.native
        free = Forms.Screen.FromPoint(Forms.Control.MousePosition).WorkingArea
        at = fit((free.X, free.Y, free.Width, free.Height), _scale(form), saved)
        form.StartPosition = Forms.FormStartPosition.Manual
        form.MinimumSize = Size(at["min_width"], at["min_height"])
        form.Size = Size(at["width"], at["height"])
        form.Location = Point(at["x"], at["y"])
        if at["maximized"]:
            form.WindowState = Forms.FormWindowState.Maximized
        log.info("window %s x %s at %s, %s in %s x %s, scale %s%s", at["width"], at["height"], at["x"], at["y"],
                 free.Width, free.Height, _scale(form), ", maximized" if at["maximized"] else "")
    except Exception:  # noqa: BLE001  (the window opens with the size of create_window)
        log.exception("could not place the window")


def current(window) -> dict | None:
    """The size of the window now, before the scale, to keep for the next start. In the window's own thread."""
    if sys.platform != "win32":
        return None
    try:
        import System.Windows.Forms as Forms

        form = window.native
        maximized = form.WindowState == Forms.FormWindowState.Maximized
        box = form.Bounds if form.WindowState == Forms.FormWindowState.Normal else form.RestoreBounds
        scale = _scale(form)
        return {"width": round(box.Width / scale), "height": round(box.Height / scale), "maximized": maximized}
    except Exception:  # noqa: BLE001
        log.info("could not read the size of the window", exc_info=True)
        return None
