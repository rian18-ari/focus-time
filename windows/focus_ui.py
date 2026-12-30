from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import webbrowser
from typing import Any, Callable, Optional

from PIL import Image, ImageChops, ImageDraw, ImageFont
import pystray

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None

try:
    import tkinter as tk
    from PIL import ImageTk
except Exception:  # pragma: no cover - headless / no-Tk fallback
    tk = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]

try:
    from pystray import _win32 as pystray_win32
    from pystray._util import win32 as pystray_win32_util
except Exception:  # pragma: no cover - non-Windows fallback
    pystray_win32 = None
    pystray_win32_util = None


APP_NAME = "Focus Time!"
APP_REPO_URL = "https://github.com/rian18-ari/focus-time"
APP_REPO_LABEL = "github.com/rian18-ari/focus-time"
APP_LICENSE = "MIT License"
APP_DESCRIPTION = (
    "Pomodoro timer ringan di Windows System Tray\n"
    "untuk menjaga ritme kerja fokus dan istirahat."
)
MAIN_LOGO_FILENAME = "main-logo.png"
TEXT_LOGO_FILENAME = "text.png"
_ASSET_CROP_CACHE: dict[tuple[str, int, int], Image.Image] = {}

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
PROCESS_PER_MONITOR_DPI_AWARE = 2
MDT_EFFECTIVE_DPI = 0
MONITOR_DEFAULTTONEAREST = 2
SM_CXSMICON = 49
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
BI_RGB = 0
DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


@dataclass(frozen=True)
class UIPalette:
    dark: bool
    bg: str
    surface: str
    control: str
    control_hover: str
    border: str
    text: str
    text_secondary: str
    text_muted: str
    focus_accent: str
    focus_accent_hover: str
    running_accent: str
    break_accent: str
    break_accent_hover: str
    danger: str
    danger_hover: str
    badge_bg: str
    badge_fg: str
    ring_track: tuple[int, int, int, int]
    link: str


def get_ui_palette(dark_mode: bool) -> UIPalette:
    if dark_mode:
        return UIPalette(
            dark=True,
            bg="#1B1D24",
            surface="#232631",
            control="#2D3140",
            control_hover="#383D4F",
            border="#34394A",
            text="#F3F4F6",
            text_secondary="#A1A7B8",
            text_muted="#767D90",
            focus_accent="#5B73F5",
            focus_accent_hover="#4B63E6",
            running_accent="#F97316",
            break_accent="#10B981",
            break_accent_hover="#059669",
            danger="#EF4444",
            danger_hover="#DC2626",
            badge_bg="#293152",
            badge_fg="#A5B4FC",
            ring_track=(52, 57, 74, 255),
            link="#8198FF",
        )
    return UIPalette(
        dark=False,
        bg="#F5F7FB",
        surface="#FFFFFF",
        control="#ECEFF6",
        control_hover="#E1E6F2",
        border="#D8DEEC",
        text="#111827",
        text_secondary="#4B5563",
        text_muted="#6B7280",
        focus_accent="#4361EE",
        focus_accent_hover="#3451DB",
        running_accent="#EA580C",
        break_accent="#059669",
        break_accent_hover="#047857",
        danger="#DC2626",
        danger_hover="#B91C1C",
        badge_bg="#E6ECFF",
        badge_fg="#3651D4",
        ring_track=(224, 229, 240, 255),
        link="#3651D4",
    )


def enable_windows_dpi_awareness() -> str:
    """Enable Per-Monitor V2 DPI awareness on Windows to prevent blurry tray menus & UI."""
    if sys.platform != "win32":
        return "unsupported"

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_ctx = user32.SetProcessDpiAwarenessContext
        set_ctx.argtypes = [ctypes.c_void_p]
        set_ctx.restype = wintypes.BOOL
        if set_ctx(ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)):
            return "per_monitor_v2"
    except (AttributeError, OSError):
        pass

    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        set_aware = shcore.SetProcessDpiAwareness
        set_aware.argtypes = [ctypes.c_int]
        set_aware.restype = ctypes.c_long
        hr = set_aware(PROCESS_PER_MONITOR_DPI_AWARE)
        # S_OK (0) or E_ACCESSDENIED (already set by manifest: 0x80070005 / -2147024891)
        if hr in (0, -2147024891):
            return "per_monitor"
    except (AttributeError, OSError):
        pass

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass

    return "none"


def enable_windows_dark_mode_menus() -> bool:
    """Opt into Windows 10/11 native Dark/Light context menus via uxtheme."""
    if sys.platform != "win32":
        return False
    try:
        uxtheme = ctypes.WinDLL("uxtheme")
        set_preferred_app_mode = uxtheme[135]
        set_preferred_app_mode.argtypes = [ctypes.c_int]
        set_preferred_app_mode.restype = ctypes.c_int
        set_preferred_app_mode(1)  # AllowDark

        flush_menu_themes = uxtheme[136]
        flush_menu_themes.argtypes = []
        flush_menu_themes.restype = None
        flush_menu_themes()
        return True
    except (AttributeError, IndexError, OSError):
        return False


def refresh_windows_menu_theme() -> bool:
    """Refresh Windows native context menu theme so theme changes apply immediately."""
    if sys.platform != "win32":
        return False
    try:
        uxtheme = ctypes.WinDLL("uxtheme")
        flush_menu_themes = uxtheme[136]
        flush_menu_themes.argtypes = []
        flush_menu_themes.restype = None
        flush_menu_themes()
        return True
    except (AttributeError, IndexError, OSError):
        return False


def is_windows_dark_mode() -> bool:
    """Return True when Windows Apps theme is set to Dark Mode."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            0,
            winreg.KEY_READ,
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except OSError:
        return False


def get_system_dpi() -> int:
    if sys.platform != "win32":
        return 96
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetDpiForSystem.restype = wintypes.UINT
        dpi = int(user32.GetDpiForSystem())
        if dpi > 0:
            return dpi
    except (AttributeError, OSError):
        pass
    return 96


def get_monitor_dpi_at_point(x: int, y: int) -> int:
    if sys.platform != "win32":
        return 96
    try:
        user32 = ctypes.WinDLL("user32")
        shcore = ctypes.WinDLL("shcore")
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        hmon = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
        if hmon:
            dpi_x = wintypes.UINT()
            dpi_y = wintypes.UINT()
            shcore.GetDpiForMonitor.argtypes = [
                wintypes.HMONITOR,
                ctypes.c_int,
                ctypes.POINTER(wintypes.UINT),
                ctypes.POINTER(wintypes.UINT),
            ]
            shcore.GetDpiForMonitor.restype = ctypes.c_long
            if shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                if dpi_x.value > 0:
                    return int(dpi_x.value)
    except (AttributeError, OSError):
        pass
    return get_system_dpi()


def get_tray_icon_pixel_size(dpi: Optional[int] = None) -> int:
    """Return exact native small icon size (SM_CXSMICON) for the given DPI."""
    effective_dpi = dpi or get_system_dpi()
    if sys.platform == "win32":
        try:
            user32 = ctypes.WinDLL("user32")
            user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
            user32.GetSystemMetricsForDpi.restype = ctypes.c_int
            metric = int(user32.GetSystemMetricsForDpi(SM_CXSMICON, effective_dpi))
            if metric >= 16:
                return metric
        except (AttributeError, OSError):
            pass
    return max(16, round(16 * effective_dpi / 96.0))


def get_cursor_position() -> tuple[int, int]:
    if sys.platform != "win32":
        return (0, 0)
    try:
        user32 = ctypes.WinDLL("user32")
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y))
    except (AttributeError, OSError):
        pass
    return (0, 0)


def get_monitor_work_area_at_point(x: int, y: int) -> Optional[tuple[int, int, int, int]]:
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        hmon = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return None
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcWork
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except (AttributeError, OSError):
        pass
    return None


def _hex_to_colorref(hex_color: str) -> int:
    clean = hex_color.lstrip("#")
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_windows_window_style(
    hwnd: int,
    *,
    dark: bool,
    rounded: bool = True,
    border_hex: Optional[str] = None,
    tool_window: bool = False,
) -> None:
    """Apply native Windows 11 DWM rounded corners, dark titlebar, and crisp border."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        dark_val = ctypes.c_int(1 if dark else 0)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )

        if rounded:
            corner_val = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner_val), ctypes.sizeof(corner_val)
            )

        if border_hex:
            border_val = ctypes.c_uint32(_hex_to_colorref(border_hex))
            dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border_val), ctypes.sizeof(border_val)
            )
    except (AttributeError, OSError, ValueError):
        pass

    if tool_window:
        try:
            user32 = ctypes.WinDLL("user32")
            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            style = get_long(hwnd, GWL_EXSTYLE)
            new_style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
            set_long(hwnd, GWL_EXSTYLE, new_style)
        except (AttributeError, OSError):
            pass


def _load_ui_font(size: int, bold: bool = True) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = (
        ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "segoeui.ttf")
        if bold
        else ("segoeui.ttf", "arial.ttf")
    )
    for font_name in candidates:
        try:
            return ImageFont.truetype(font_name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def get_assets_dir() -> Path:
    """Resolve the repository or PyInstaller-bundled assets directory."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "assets"
        if bundled.is_dir():
            return bundled
    repo_assets = Path(__file__).resolve().parent.parent / "assets"
    if repo_assets.is_dir():
        return repo_assets
    return Path(__file__).resolve().parent / "assets"


def get_asset_path(filename: str) -> Path:
    return get_assets_dir() / filename


def _load_cropped_rgba_asset(path: Path) -> Optional[Image.Image]:
    try:
        resolved = path.resolve()
        stat = resolved.stat()
    except OSError:
        return None

    cache_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    cached = _ASSET_CROP_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    try:
        with Image.open(resolved) as raw:
            rgba = raw.convert("RGBA")
            bbox = rgba.getbbox()
            cropped = rgba.crop(bbox) if bbox is not None else rgba.copy()
    except OSError:
        return None

    _ASSET_CROP_CACHE[cache_key] = cropped
    return cropped.copy()


def render_app_logo_icon(
    size: int = 64,
    *,
    padding_ratio: float = 0.04,
    asset_path: Optional[Path] = None,
) -> Optional[Image.Image]:
    """Render the square app icon from assets/main-logo.png with tight HiDPI framing."""
    target_size = max(1, int(size))
    source_path = asset_path if asset_path is not None else get_asset_path(MAIN_LOGO_FILENAME)
    cropped = _load_cropped_rgba_asset(source_path)
    if cropped is None:
        return None

    clamped_pad = max(0.0, min(0.35, padding_ratio))
    inner = max(1, round(target_size * (1.0 - 2.0 * clamped_pad)))
    src_w, src_h = cropped.size
    scale = min(inner / src_w, inner / src_h)
    new_w = max(1, round(src_w * scale))
    new_h = max(1, round(src_h * scale))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    offset_x = (target_size - new_w) // 2
    offset_y = (target_size - new_h) // 2
    canvas.paste(resized, (offset_x, offset_y), resized)
    return canvas


def render_about_wordmark(
    max_width: int = 230,
    max_height: int = 74,
    *,
    dark_mode: bool = False,
    asset_path: Optional[Path] = None,
) -> Optional[Image.Image]:
    """Render the text-only FocusTime! wordmark from assets/text.png for the About dialog."""
    source_path = asset_path if asset_path is not None else get_asset_path(TEXT_LOGO_FILENAME)
    cropped = _load_cropped_rgba_asset(source_path)
    if cropped is None:
        return None

    if dark_mode:
        # Remap black lettering in text.png to crisp off-white for dark backgrounds while
        # preserving the royal-blue brand accents and exact alpha anti-aliasing.
        r, g, b, a = cropped.split()
        max_rgb = ImageChops.lighter(ImageChops.lighter(r, g), b)
        blue_diff = ImageChops.subtract(b, r)
        is_dark = max_rgb.point(lambda v: 255 if v <= 60 else 0)
        is_not_blue = blue_diff.point(lambda v: 255 if v < 25 else 0)
        has_alpha = a.point(lambda v: 255 if v > 0 else 0)
        dark_mask = ImageChops.darker(ImageChops.darker(is_dark, is_not_blue), has_alpha)
        light_fill = Image.new("RGBA", cropped.size, (243, 244, 246, 255))
        cropped = Image.composite(light_fill, cropped, dark_mask)
        cropped.putalpha(a)

    src_w, src_h = cropped.size
    limit_w = max(1, int(max_width))
    limit_h = max(1, int(max_height))
    scale = min(limit_w / src_w, limit_h / src_h)
    new_w = max(1, round(src_w * scale))
    new_h = max(1, round(src_h * scale))
    return cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)


def render_menu_icon(kind: str, size: int = 20, dark_mode: bool = True) -> Image.Image:
    """Render a crisp 4x-supersampled RGBA icon for Windows native context menu items."""
    scale = 4
    s = 64 * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    indigo = (111, 134, 255, 255) if dark_mode else (67, 97, 238, 255)
    emerald = (52, 211, 153, 255) if dark_mode else (16, 155, 115, 255)
    orange = (251, 146, 60, 255) if dark_mode else (234, 88, 12, 255)
    red = (248, 113, 113, 255) if dark_mode else (220, 38, 38, 255)
    amber = (251, 191, 36, 255) if dark_mode else (217, 119, 6, 255)
    neutral = (218, 224, 238, 255) if dark_mode else (68, 76, 94, 255)

    def _p(v: float) -> int:
        return round(v * scale)

    if kind == "focus":
        brand_icon = render_app_logo_icon(size=size, padding_ratio=0.06)
        if brand_icon is not None:
            return brand_icon
        draw.ellipse([_p(7), _p(7), _p(57), _p(57)], outline=indigo, width=_p(5))
        draw.ellipse([_p(18), _p(18), _p(46), _p(46)], outline=indigo, width=_p(4))
        draw.ellipse([_p(27), _p(27), _p(37), _p(37)], fill=indigo)
    elif kind == "running":
        draw.ellipse([_p(8), _p(8), _p(56), _p(56)], outline=(82, 88, 110, 200), width=_p(6))
        draw.arc([_p(8), _p(8), _p(56), _p(56)], start=-90, end=190, fill=orange, width=_p(6))
        draw.ellipse([_p(26), _p(26), _p(38), _p(38)], fill=orange)
    elif kind == "break":
        draw.arc([_p(41), _p(23), _p(54), _p(39)], start=-90, end=90, fill=emerald, width=_p(5))
        draw.rounded_rectangle([_p(14), _p(20), _p(44), _p(45)], radius=_p(7), fill=emerald)
        draw.rounded_rectangle([_p(14), _p(49), _p(46), _p(54)], radius=_p(2.5), fill=emerald)
    elif kind == "panel":
        draw.rounded_rectangle([_p(8), _p(10), _p(56), _p(54)], radius=_p(10), outline=indigo, width=_p(5))
        draw.line([_p(10), _p(24), _p(54), _p(24)], fill=indigo, width=_p(4))
        draw.ellipse([_p(25), _p(31), _p(39), _p(45)], fill=indigo)
    elif kind == "play":
        draw.ellipse([_p(6), _p(6), _p(58), _p(58)], fill=indigo)
        draw.polygon([(_p(25), _p(20)), (_p(25), _p(44)), (_p(45), _p(32))], fill=(255, 255, 255, 255))
    elif kind == "play_break":
        draw.ellipse([_p(6), _p(6), _p(58), _p(58)], fill=emerald)
        draw.polygon([(_p(25), _p(20)), (_p(25), _p(44)), (_p(45), _p(32))], fill=(255, 255, 255, 255))
    elif kind == "reset":
        draw.arc([_p(11), _p(11), _p(53), _p(53)], start=-50, end=250, fill=neutral, width=_p(5.5))
        draw.polygon([(_p(14), _p(11)), (_p(29), _p(11)), (_p(14), _p(26))], fill=neutral)
    elif kind == "stop":
        draw.rounded_rectangle([_p(12), _p(12), _p(52), _p(52)], radius=_p(9), fill=red)
        draw.rounded_rectangle([_p(23), _p(23), _p(41), _p(41)], radius=_p(3), fill=(255, 255, 255, 255))
    elif kind == "timer":
        draw.line([_p(24), _p(7), _p(40), _p(7)], fill=indigo, width=_p(5))
        draw.ellipse([_p(11), _p(14), _p(53), _p(56)], outline=indigo, width=_p(5))
        draw.line([_p(32), _p(35), _p(32), _p(23)], fill=indigo, width=_p(4.5))
        draw.line([_p(32), _p(35), _p(42), _p(35)], fill=indigo, width=_p(4.5))
    elif kind == "bell":
        draw.arc([_p(15), _p(11), _p(49), _p(46)], start=180, end=360, fill=amber, width=_p(5))
        draw.line([_p(17), _p(28), _p(13), _p(44)], fill=amber, width=_p(5))
        draw.line([_p(47), _p(28), _p(51), _p(44)], fill=amber, width=_p(5))
        draw.line([_p(11), _p(45), _p(53), _p(45)], fill=amber, width=_p(5))
        draw.ellipse([_p(27), _p(48), _p(37), _p(56)], fill=amber)
    elif kind == "folder":
        draw.rounded_rectangle([_p(8), _p(14), _p(30), _p(26)], radius=_p(4), fill=amber)
        draw.rounded_rectangle([_p(8), _p(21), _p(56), _p(50)], radius=_p(6), fill=amber)
    elif kind == "audio":
        draw.polygon([(_p(11), _p(25)), (_p(23), _p(25)), (_p(35), _p(15)), (_p(35), _p(49)), (_p(23), _p(39)), (_p(11), _p(39))], fill=indigo)
        draw.arc([_p(33), _p(21), _p(47), _p(43)], start=-55, end=55, fill=indigo, width=_p(4.5))
        draw.arc([_p(37), _p(14), _p(55), _p(50)], start=-55, end=55, fill=indigo, width=_p(4.5))
    elif kind == "info":
        draw.ellipse([_p(8), _p(8), _p(56), _p(56)], outline=indigo, width=_p(5))
        draw.ellipse([_p(29), _p(18), _p(35), _p(24)], fill=indigo)
        draw.rounded_rectangle([_p(29), _p(29), _p(35), _p(46)], radius=_p(3), fill=indigo)
    elif kind == "quit":
        draw.line([_p(16), _p(16), _p(48), _p(48)], fill=red, width=_p(6))
        draw.line([_p(48), _p(16), _p(16), _p(48)], fill=red, width=_p(6))
    else:
        draw.ellipse([_p(16), _p(16), _p(48), _p(48)], fill=neutral)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def pil_image_to_hbitmap(image: Image.Image) -> Optional[int]:
    """Convert a PIL RGBA image to a 32-bit premultiplied BGRA Windows HBITMAP."""
    if sys.platform != "win32":
        return None
    rgba = image.convert("RGBA")
    width, height = rgba.size
    if width <= 0 or height <= 0:
        return None

    raw = rgba.tobytes()
    bgra = bytearray(len(raw))
    for i in range(0, len(raw), 4):
        r = raw[i]
        g = raw[i + 1]
        b = raw[i + 2]
        a = raw[i + 3]
        if a == 255:
            bgra[i] = b
            bgra[i + 1] = g
            bgra[i + 2] = r
            bgra[i + 3] = 255
        elif a > 0:
            bgra[i] = (b * a + 127) // 255
            bgra[i + 1] = (g * a + 127) // 255
            bgra[i + 2] = (r * a + 127) // 255
            bgra[i + 3] = a

    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # top-down DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits = ctypes.c_void_p()
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP

    hbmp = gdi32.CreateDIBSection(None, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not hbmp or not bits.value:
        return None

    ctypes.memmove(bits.value, (ctypes.c_ubyte * len(bgra)).from_buffer(bgra), len(bgra))
    return int(hbmp)


def delete_hbitmap(hbmp: int) -> None:
    if sys.platform != "win32" or not hbmp:
        return
    try:
        gdi32 = ctypes.WinDLL("gdi32")
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteObject(wintypes.HGDIOBJ(hbmp))
    except (AttributeError, OSError):
        pass


def render_flyout_ring(
    time_left: int,
    total_duration: int,
    is_break: bool,
    is_running: bool,
    size: int = 164,
    dark_mode: bool = True,
) -> Image.Image:
    """Render a crisp 4x-supersampled circular progress ring with live countdown text."""
    palette = get_ui_palette(dark_mode)
    scale = 4
    canvas_size = size * scale
    bg_hex = palette.surface.lstrip("#")
    bg_rgba = (int(bg_hex[0:2], 16), int(bg_hex[2:4], 16), int(bg_hex[4:6], 16), 255)
    img = Image.new("RGBA", (canvas_size, canvas_size), bg_rgba)
    draw = ImageDraw.Draw(img)

    pad = round(10 * scale * (size / 164.0))
    ring_width = max(4, round(10 * scale * (size / 164.0)))
    box = [pad, pad, canvas_size - pad, canvas_size - pad]

    # Track ring
    draw.ellipse(box, outline=palette.ring_track, width=ring_width)

    if is_break:
        accent = (16, 185, 129, 255) if dark_mode else (5, 150, 105, 255)
    elif is_running:
        accent = (249, 115, 22, 255) if dark_mode else (234, 88, 12, 255)
    else:
        accent = (91, 115, 245, 255) if dark_mode else (67, 97, 238, 255)

    ratio = (time_left / total_duration) if total_duration > 0 else 0.0
    ratio = max(0.0, min(1.0, ratio))

    if ratio >= 0.999:
        draw.ellipse(box, outline=accent, width=ring_width)
    elif ratio > 0.0:
        sweep = 360.0 * ratio
        draw.arc(box, start=-90, end=-90 + sweep, fill=accent, width=ring_width)
        # Smooth rounded endcaps
        cx = canvas_size / 2.0
        cy = canvas_size / 2.0
        radius = (canvas_size - 2 * pad - ring_width) / 2.0
        cap_r = ring_width / 2.0
        for deg in (-90.0, -90.0 + sweep):
            rad = math.radians(deg)
            px = cx + radius * math.cos(rad)
            py = cy + radius * math.sin(rad)
            draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=accent)

    # Countdown text
    mins = max(0, time_left) // 60
    secs = max(0, time_left) % 60
    time_text = f"{mins:02d}:{secs:02d}"
    if is_running:
        phase_text = "ON BREAK" if is_break else "FOCUSING"
    else:
        phase_text = "BREAK READY" if is_break else "FOCUS READY"

    text_hex = palette.text.lstrip("#")
    text_rgba = (int(text_hex[0:2], 16), int(text_hex[2:4], 16), int(text_hex[4:6], 16), 255)
    sub_hex = palette.text_secondary.lstrip("#")
    sub_rgba = (int(sub_hex[0:2], 16), int(sub_hex[2:4], 16), int(sub_hex[4:6], 16), 255)

    time_font = _load_ui_font(max(12, round(36 * scale * (size / 164.0))), bold=True)
    phase_font = _load_ui_font(max(8, round(11 * scale * (size / 164.0))), bold=True)

    tb = draw.textbbox((0, 0), time_text, font=time_font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    tx = (canvas_size - tw) / 2 - tb[0]
    ty = (canvas_size - th) / 2 - tb[1] - round(9 * scale * (size / 164.0))
    draw.text((tx, ty), time_text, fill=text_rgba, font=time_font)

    pb = draw.textbbox((0, 0), phase_text, font=phase_font)
    pw, ph = pb[2] - pb[0], pb[3] - pb[1]
    px_pos = (canvas_size - pw) / 2 - pb[0]
    py_pos = (canvas_size / 2) + round(19 * scale * (size / 164.0)) - pb[1]
    draw.text((px_pos, py_pos), phase_text, fill=accent if is_running else sub_rgba, font=phase_font)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def create_sharp_tray_icon(
    *,
    name: str,
    icon: Image.Image,
    title: str,
    menu: pystray.Menu,
    menu_icon_resolver: Optional[Callable[[Any], Optional[str]]] = None,
    on_before_menu: Optional[Callable[[], None]] = None,
) -> pystray.Icon:
    """Create a HiDPI & Dark-Mode enhanced Win32 tray icon with fallback to pystray.Icon."""
    if sys.platform != "win32" or pystray_win32 is None or pystray_win32_util is None:
        return pystray.Icon(name=name, icon=icon, title=title, menu=menu)

    return _SharpWin32Icon(
        name=name,
        icon=icon,
        title=title,
        menu=menu,
        menu_icon_resolver=menu_icon_resolver,
        on_before_menu=on_before_menu,
    )


if pystray_win32 is not None and pystray_win32_util is not None:

    class _SharpWin32Icon(pystray_win32.Icon):  # type: ignore[misc]
        """pystray Win32 Icon enhanced with Per-Monitor V2 sharpness, dark menus & HiDPI icons."""

        def __init__(
            self,
            *args: Any,
            menu_icon_resolver: Optional[Callable[[Any], Optional[str]]] = None,
            on_before_menu: Optional[Callable[[], None]] = None,
            **kwargs: Any,
        ) -> None:
            self._menu_bitmaps: list[int] = []
            self._menu_dpi: int = get_system_dpi()
            self._menu_dark_mode: bool = is_windows_dark_mode()
            self._menu_icon_resolver = menu_icon_resolver
            self._on_before_menu = on_before_menu
            super().__init__(*args, **kwargs)

        def _release_menu_bitmaps(self) -> None:
            for hbmp in self._menu_bitmaps:
                delete_hbitmap(hbmp)
            self._menu_bitmaps.clear()

        def _update_menu(self) -> None:
            old_bitmaps = self._menu_bitmaps
            self._menu_bitmaps = []
            try:
                super()._update_menu()
            finally:
                for hbmp in old_bitmaps:
                    delete_hbitmap(hbmp)

        def _mainloop(self) -> None:
            try:
                super()._mainloop()
            finally:
                self._release_menu_bitmaps()

        def _assert_icon_handle(self) -> None:
            if self._icon_handle:
                return
            target_px = get_tray_icon_pixel_size()
            fd, icon_path = tempfile.mkstemp(".ico")
            try:
                with os.fdopen(fd, "wb") as f:
                    self.icon.save(f, format="ICO", sizes=[(target_px, target_px)])
                self._icon_handle = pystray_win32_util.LoadImage(
                    None,
                    icon_path,
                    pystray_win32_util.IMAGE_ICON,
                    target_px,
                    target_px,
                    pystray_win32_util.LR_LOADFROMFILE,
                )
            finally:
                try:
                    os.unlink(icon_path)
                except OSError:
                    pass

        def _create_menu_item(self, descriptor: Any, callbacks: Any) -> Any:
            menu_item = super()._create_menu_item(descriptor, callbacks)
            if (
                descriptor is pystray.Menu.SEPARATOR
                or self._menu_icon_resolver is None
                or descriptor.radio
                or descriptor.checked is not None
            ):
                return menu_item

            icon_kind = self._menu_icon_resolver(descriptor)
            if not icon_kind:
                return menu_item

            icon_px = get_tray_icon_pixel_size(self._menu_dpi)
            pil_icon = render_menu_icon(icon_kind, size=icon_px, dark_mode=self._menu_dark_mode)
            hbmp = pil_image_to_hbitmap(pil_icon)
            if hbmp:
                self._menu_bitmaps.append(hbmp)
                menu_item.fMask |= pystray_win32_util.MIIM_BITMAP
                menu_item.hbmpItem = hbmp
            return menu_item

        def _on_notify(self, wparam: Any, lparam: Any) -> None:
            if lparam == pystray_win32_util.WM_LBUTTONUP:
                self()
                return

            if self._menu_handle and lparam == pystray_win32_util.WM_RBUTTONUP:
                if self._on_before_menu is not None:
                    try:
                        self._on_before_menu()
                    except Exception:
                        pass

                refresh_windows_menu_theme()

                point = wintypes.POINT()
                pystray_win32_util.GetCursorPos(ctypes.byref(point))

                cursor_dpi = get_monitor_dpi_at_point(point.x, point.y)
                dark_mode = is_windows_dark_mode()
                if cursor_dpi != self._menu_dpi or dark_mode != self._menu_dark_mode:
                    self._menu_dpi = cursor_dpi
                    self._menu_dark_mode = dark_mode
                    self._update_menu()

                # Move hidden menu owner window to the cursor monitor so TrackPopupMenuEx
                # uses the exact Per-Monitor V2 DPI of the monitor where the tray was clicked.
                try:
                    user32 = ctypes.WinDLL("user32")
                    user32.SetWindowPos(
                        self._menu_hwnd,
                        0,
                        point.x,
                        point.y,
                        0,
                        0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                    )
                except (AttributeError, OSError):
                    pass

                pystray_win32_util.SetForegroundWindow(self._hwnd)

                hmenu, descriptors = self._menu_handle
                index = pystray_win32_util.TrackPopupMenuEx(
                    hmenu,
                    pystray_win32_util.TPM_RIGHTALIGN
                    | pystray_win32_util.TPM_BOTTOMALIGN
                    | pystray_win32_util.TPM_RETURNCMD,
                    point.x,
                    point.y,
                    self._menu_hwnd,
                    None,
                )
                # Ensure menu closes cleanly per Microsoft KB135788
                pystray_win32_util.PostMessage(self._menu_hwnd, 0, 0, 0)
                if index > 0:
                    descriptors[index - 1](self)


def show_fallback_about_messagebox(version: str, focus_minutes: int, break_minutes: int) -> None:
    """Fallback native DPI-aware Windows MessageBox if Tk is unavailable."""
    if sys.platform != "win32":
        return
    text = (
        f"{APP_NAME} v{version}\n\n"
        f"Pomodoro timer ringan di Windows System Tray.\n\n"
        f"Preset aktif: Focus {focus_minutes} menit • Break {break_minutes} menit\n"
        f"Lisensi: {APP_LICENSE}\n"
        f"Repository: {APP_REPO_URL}"
    )
    try:
        user32 = ctypes.WinDLL("user32")
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, text, f"About {APP_NAME}", 0x00000040 | 0x00040000)
    except (AttributeError, OSError):
        pass


@dataclass(frozen=True)
class TrayUIState:
    time_left: int
    total_duration: int
    is_break: bool
    is_running: bool
    focus_minutes: int
    break_minutes: int
    sound_enabled: bool
    notifications_enabled: bool
    startup_enabled: bool
    alarm_active: bool
    version: str


class TrayUIManager:
    """Dedicated lazy Tk UI thread hosting the crisp Windows 11 Flyout & About dialog."""

    def __init__(
        self,
        *,
        get_state: Callable[[], TrayUIState],
        render_app_logo: Callable[[int], Image.Image],
        render_about_logo: Optional[Callable[[int, int, bool], Optional[Image.Image]]] = None,
        focus_options: tuple[int, ...],
        break_options: tuple[int, ...],
        on_start: Callable[[], None],
        on_reset: Callable[[], None],
        on_stop_audio: Callable[[], None],
        on_set_focus: Callable[[int], None],
        on_set_break: Callable[[int], None],
        on_toggle_sound: Callable[[], None],
        on_toggle_notifications: Callable[[], None],
        on_toggle_startup: Callable[[], None],
    ) -> None:
        self._get_state = get_state
        self._render_app_logo = render_app_logo
        self._render_about_logo = render_about_logo or (
            lambda max_w, max_h, dark_mode: render_about_wordmark(
                max_width=max_w,
                max_height=max_h,
                dark_mode=dark_mode,
            )
        )
        self._focus_options = focus_options
        self._break_options = break_options
        self._on_start = on_start
        self._on_reset = on_reset
        self._on_stop_audio = on_stop_audio
        self._on_set_focus = on_set_focus
        self._on_set_break = on_set_break
        self._on_toggle_sound = on_toggle_sound
        self._on_toggle_notifications = on_toggle_notifications
        self._on_toggle_startup = on_toggle_startup

        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._thread_lock = threading.Lock()
        self._shutdown_requested = False

        # Accessed strictly from the Tk UI thread
        self._root: Any = None
        self._flyout: Any = None
        self._flyout_widgets: dict[str, Any] = {}
        self._flyout_images: dict[str, Any] = {}
        self._flyout_dark: Optional[bool] = None
        self._flyout_dpi: int = 96
        self._flyout_last_hidden: float = 0.0
        self._flyout_hide_job: Any = None

        self._about: Any = None
        self._about_images: dict[str, Any] = {}

    def _ensure_thread(self) -> bool:
        if tk is None or ImageTk is None:
            return False
        with self._thread_lock:
            if self._shutdown_requested:
                return False
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._ui_loop, name="FocusTimeUI", daemon=True)
                self._thread.start()
            return True

    def toggle_flyout(self) -> None:
        cursor = get_cursor_position()
        if self._ensure_thread():
            self._queue.put(("toggle_flyout", cursor))

    def hide_flyout(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put(("hide_flyout", None))

    def show_about(self) -> None:
        cursor = get_cursor_position()
        if self._ensure_thread():
            self._queue.put(("show_about", cursor))
        else:
            state = self._get_state()
            threading.Thread(
                target=show_fallback_about_messagebox,
                args=(state.version, state.focus_minutes, state.break_minutes),
                daemon=True,
            ).start()

    def notify_state_changed(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._queue.put(("refresh", None))

    def shutdown(self) -> None:
        with self._thread_lock:
            self._shutdown_requested = True
            thread = self._thread
        if thread is not None and thread.is_alive():
            self._queue.put(("shutdown", None))
            thread.join(timeout=2.0)

    def _ui_loop(self) -> None:
        assert tk is not None
        try:
            root = tk.Tk()
            root.withdraw()
            self._root = root
            root.after(30, self._poll_queue)
            root.mainloop()
        except Exception:
            pass
        finally:
            self._root = None
            self._flyout = None
            self._about = None

    def _poll_queue(self) -> None:
        if self._root is None:
            return
        try:
            while True:
                action, payload = self._queue.get_nowait()
                if action == "shutdown":
                    self._close_flyout()
                    self._close_about()
                    self._root.quit()
                    self._root.destroy()
                    return
                if action == "toggle_flyout":
                    self._handle_toggle_flyout(payload)
                elif action == "hide_flyout":
                    self._hide_flyout_now()
                elif action == "show_about":
                    self._handle_show_about(payload)
                elif action == "refresh":
                    self._refresh_flyout_contents()
        except queue.Empty:
            pass

        if self._root is not None:
            self._root.after(30, self._poll_queue)

    def _scale_px(self, logical: float, dpi: int) -> int:
        return max(1, round(logical * dpi / 96.0))

    def _font(self, logical_px: int, dpi: int, weight: str = "normal") -> tuple[str, int, str]:
        return ("Segoe UI", -self._scale_px(logical_px, dpi), weight)

    def _make_hover_button(
        self,
        parent: Any,
        *,
        text: str,
        command: Callable[[], None],
        bg: str,
        fg: str,
        hover_bg: str,
        font: tuple[str, int, str],
        padx: int,
        pady: int,
        border_color: Optional[str] = None,
    ) -> Any:
        assert tk is not None
        btn = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=font,
            padx=padx,
            pady=pady,
            cursor="hand2",
            highlightthickness=1 if border_color else 0,
            highlightbackground=border_color or bg,
            highlightcolor=border_color or bg,
        )
        btn._base_bg = bg
        btn._hover_bg = hover_bg
        btn._enabled = True

        def _on_enter(_event: Any) -> None:
            if btn._enabled:
                btn.configure(bg=btn._hover_bg)

        def _on_leave(_event: Any) -> None:
            btn.configure(bg=btn._base_bg)

        def _on_click(_event: Any) -> None:
            if btn._enabled:
                command()

        btn.bind("<Enter>", _on_enter)
        btn.bind("<Leave>", _on_leave)
        btn.bind("<Button-1>", _on_click)
        return btn

    def _close_flyout(self) -> None:
        if self._flyout_hide_job is not None and self._root is not None:
            try:
                self._root.after_cancel(self._flyout_hide_job)
            except Exception:
                pass
            self._flyout_hide_job = None
        if self._flyout is not None:
            try:
                self._flyout.destroy()
            except Exception:
                pass
            self._flyout = None
            self._flyout_widgets.clear()
            self._flyout_images.clear()

    def _hide_flyout_now(self) -> None:
        if self._flyout is not None and self._flyout.winfo_exists():
            try:
                if self._flyout.state() != "withdrawn":
                    self._flyout.withdraw()
                    self._flyout_last_hidden = time.monotonic()
            except Exception:
                pass

    def _schedule_focus_out_hide(self, _event: Any = None) -> None:
        if self._root is None or self._flyout is None:
            return
        if self._flyout_hide_job is not None:
            try:
                self._root.after_cancel(self._flyout_hide_job)
            except Exception:
                pass

        def _check() -> None:
            self._flyout_hide_job = None
            if self._flyout is None or not self._flyout.winfo_exists():
                return
            try:
                focused = self._flyout.focus_get()
                if focused is None:
                    self._hide_flyout_now()
            except Exception:
                self._hide_flyout_now()

        self._flyout_hide_job = self._root.after(90, _check)

    def _handle_toggle_flyout(self, cursor: tuple[int, int]) -> None:
        # If currently visible, hide it
        if self._flyout is not None and self._flyout.winfo_exists():
            try:
                if self._flyout.state() != "withdrawn":
                    self._hide_flyout_now()
                    return
            except Exception:
                pass

        # Debounce: clicking the tray icon while flyout is open causes FocusOut first
        if time.monotonic() - self._flyout_last_hidden < 0.25:
            return

        cx, cy = cursor
        dpi = get_monitor_dpi_at_point(cx, cy)
        dark = is_windows_dark_mode()

        if (
            self._flyout is None
            or not self._flyout.winfo_exists()
            or self._flyout_dark != dark
            or self._flyout_dpi != dpi
        ):
            self._build_flyout(dpi=dpi, dark=dark)

        self._refresh_flyout_contents()
        self._position_flyout(cx, cy, dpi)
        assert self._flyout is not None
        self._flyout.deiconify()
        self._flyout.lift()
        self._flyout.focus_force()

    def _build_flyout(self, *, dpi: int, dark: bool) -> None:
        assert tk is not None and ImageTk is not None and self._root is not None
        self._close_flyout()

        self._flyout_dpi = dpi
        self._flyout_dark = dark
        p = get_ui_palette(dark)
        px = lambda v: self._scale_px(v, dpi)

        win = tk.Toplevel(self._root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=p.border)
        win.bind("<Escape>", lambda _e: self._hide_flyout_now())
        win.bind("<FocusOut>", self._schedule_focus_out_hide)

        outer = tk.Frame(win, bg=p.bg, padx=px(14), pady=px(12))
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        # Header row
        header = tk.Frame(outer, bg=p.bg)
        header.pack(fill="x", pady=(0, px(10)))

        logo_img = self._render_app_logo(px(20))
        logo_tk = ImageTk.PhotoImage(logo_img)
        self._flyout_images["logo"] = logo_tk
        tk.Label(header, image=logo_tk, bg=p.bg).pack(side="left", padx=(0, px(7)))
        tk.Label(
            header,
            text=APP_NAME,
            bg=p.bg,
            fg=p.text,
            font=self._font(13, dpi, "bold"),
        ).pack(side="left")

        close_btn = self._make_hover_button(
            header,
            text="✕",
            command=self._hide_flyout_now,
            bg=p.bg,
            fg=p.text_secondary,
            hover_bg=p.control,
            font=self._font(11, dpi, "bold"),
            padx=px(6),
            pady=px(2),
        )
        close_btn.pack(side="right")

        state = self._get_state()
        ver_btn = self._make_hover_button(
            header,
            text=f"v{state.version}",
            command=lambda: (self._hide_flyout_now(), self._handle_show_about(get_cursor_position())),
            bg=p.badge_bg,
            fg=p.badge_fg,
            hover_bg=p.control_hover,
            font=self._font(10, dpi, "bold"),
            padx=px(8),
            pady=px(2),
        )
        ver_btn.pack(side="right", padx=(0, px(6)))

        # Hero Timer Card
        hero_border = tk.Frame(outer, bg=p.border, padx=1, pady=1)
        hero_border.pack(fill="x", pady=(0, px(10)))
        hero = tk.Frame(hero_border, bg=p.surface, padx=px(12), pady=px(12))
        hero.pack(fill="both", expand=True)

        ring_label = tk.Label(hero, bg=p.surface, bd=0)
        ring_label.pack(pady=(0, px(10)))

        actions = tk.Frame(hero, bg=p.surface)
        actions.pack(fill="x")
        actions.columnconfigure(0, weight=3)
        actions.columnconfigure(1, weight=2)

        start_btn = self._make_hover_button(
            actions,
            text="Start Focus",
            command=self._on_start,
            bg=p.focus_accent,
            fg="#FFFFFF",
            hover_bg=p.focus_accent_hover,
            font=self._font(12, dpi, "bold"),
            padx=px(12),
            pady=px(7),
        )
        start_btn.grid(row=0, column=0, sticky="ew", padx=(0, px(6)))

        reset_btn = self._make_hover_button(
            actions,
            text="Reset",
            command=self._on_reset,
            bg=p.control,
            fg=p.text,
            hover_bg=p.control_hover,
            font=self._font(12, dpi, "normal"),
            padx=px(10),
            pady=px(7),
        )
        reset_btn.grid(row=0, column=1, sticky="ew")

        stop_audio_btn = self._make_hover_button(
            hero,
            text="Stop Alarm Audio",
            command=self._on_stop_audio,
            bg=p.danger,
            fg="#FFFFFF",
            hover_bg=p.danger_hover,
            font=self._font(11, dpi, "bold"),
            padx=px(10),
            pady=px(5),
        )

        # Duration Presets Card
        presets_border = tk.Frame(outer, bg=p.border, padx=1, pady=1)
        presets_border.pack(fill="x", pady=(0, px(10)))
        presets = tk.Frame(presets_border, bg=p.surface, padx=px(10), pady=px(9))
        presets.pack(fill="both", expand=True)

        focus_row = tk.Frame(presets, bg=p.surface)
        focus_row.pack(fill="x", pady=(0, px(6)))
        tk.Label(
            focus_row,
            text="Focus",
            bg=p.surface,
            fg=p.text_secondary,
            font=self._font(11, dpi, "bold"),
            width=6,
            anchor="w",
        ).pack(side="left")

        focus_pills: dict[int, Any] = {}
        focus_pills_wrap = tk.Frame(focus_row, bg=p.surface)
        focus_pills_wrap.pack(side="left", fill="x", expand=True)
        for idx, mins in enumerate(self._focus_options):
            focus_pills_wrap.columnconfigure(idx, weight=1)
            pill = self._make_hover_button(
                focus_pills_wrap,
                text=f"{mins}m",
                command=lambda m=mins: self._on_set_focus(m),
                bg=p.control,
                fg=p.text,
                hover_bg=p.control_hover,
                font=self._font(11, dpi, "bold"),
                padx=px(4),
                pady=px(4),
            )
            pill.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else px(4), 0))
            focus_pills[mins] = pill

        break_row = tk.Frame(presets, bg=p.surface)
        break_row.pack(fill="x")
        tk.Label(
            break_row,
            text="Break",
            bg=p.surface,
            fg=p.text_secondary,
            font=self._font(11, dpi, "bold"),
            width=6,
            anchor="w",
        ).pack(side="left")

        break_pills: dict[int, Any] = {}
        break_pills_wrap = tk.Frame(break_row, bg=p.surface)
        break_pills_wrap.pack(side="left", fill="x", expand=True)
        for idx, mins in enumerate(self._break_options):
            break_pills_wrap.columnconfigure(idx, weight=1)
            pill = self._make_hover_button(
                break_pills_wrap,
                text=f"{mins}m",
                command=lambda m=mins: self._on_set_break(m),
                bg=p.control,
                fg=p.text,
                hover_bg=p.control_hover,
                font=self._font(11, dpi, "bold"),
                padx=px(4),
                pady=px(4),
            )
            pill.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else px(4), 0))
            break_pills[mins] = pill

        # Quick Toggles Row
        toggles = tk.Frame(outer, bg=p.bg)
        toggles.pack(fill="x", pady=(0, px(8)))
        for idx in range(3):
            toggles.columnconfigure(idx, weight=1)

        sound_btn = self._make_hover_button(
            toggles,
            text="Sound: On",
            command=self._on_toggle_sound,
            bg=p.surface,
            fg=p.text,
            hover_bg=p.control_hover,
            font=self._font(10, dpi, "bold"),
            padx=px(6),
            pady=px(5),
            border_color=p.border,
        )
        sound_btn.grid(row=0, column=0, sticky="ew", padx=(0, px(5)))

        notify_btn = self._make_hover_button(
            toggles,
            text="Notify: On",
            command=self._on_toggle_notifications,
            bg=p.surface,
            fg=p.text,
            hover_bg=p.control_hover,
            font=self._font(10, dpi, "bold"),
            padx=px(6),
            pady=px(5),
            border_color=p.border,
        )
        notify_btn.grid(row=0, column=1, sticky="ew", padx=(0, px(5)))

        startup_btn = self._make_hover_button(
            toggles,
            text="Auto-Start",
            command=self._on_toggle_startup,
            bg=p.surface,
            fg=p.text,
            hover_bg=p.control_hover,
            font=self._font(10, dpi, "bold"),
            padx=px(6),
            pady=px(5),
            border_color=p.border,
        )
        startup_btn.grid(row=0, column=2, sticky="ew")

        # Footer Row
        footer = tk.Frame(outer, bg=p.bg)
        footer.pack(fill="x")
        tk.Label(
            footer,
            text="Klik kanan ikon tray untuk opsi audio",
            bg=p.bg,
            fg=p.text_muted,
            font=self._font(10, dpi, "normal"),
        ).pack(side="left")

        about_link = tk.Label(
            footer,
            text="About",
            bg=p.bg,
            fg=p.link,
            font=self._font(10, dpi, "bold"),
            cursor="hand2",
        )
        about_link.pack(side="right")
        about_link.bind(
            "<Button-1>",
            lambda _e: (self._hide_flyout_now(), self._handle_show_about(get_cursor_position())),
        )

        win.update_idletasks()
        hwnd = win.winfo_id()
        apply_windows_window_style(hwnd, dark=dark, rounded=True, border_hex=p.border, tool_window=True)

        self._flyout = win
        self._flyout_widgets = {
            "ring_label": ring_label,
            "start_btn": start_btn,
            "stop_audio_btn": stop_audio_btn,
            "focus_pills": focus_pills,
            "break_pills": break_pills,
            "sound_btn": sound_btn,
            "notify_btn": notify_btn,
            "startup_btn": startup_btn,
            "palette": p,
        }

    def _position_flyout(self, cursor_x: int, cursor_y: int, dpi: int) -> None:
        assert self._flyout is not None
        self._flyout.update_idletasks()
        px = lambda v: self._scale_px(v, dpi)
        width = max(px(312), self._flyout.winfo_reqwidth())
        height = self._flyout.winfo_reqheight()
        margin = px(12)

        work = get_monitor_work_area_at_point(cursor_x, cursor_y)
        if work is not None:
            left, top, right, bottom = work
            # Anchor near bottom-right above taskbar, or near cursor horizontally if feasible
            x = min(right - width - margin, max(left + margin, cursor_x - width // 2))
            if cursor_y < (top + bottom) // 2:
                y = top + margin
            else:
                y = bottom - height - margin
        else:
            sw = self._flyout.winfo_screenwidth()
            sh = self._flyout.winfo_screenheight()
            x = max(margin, sw - width - margin)
            y = max(margin, sh - height - px(56))

        self._flyout.geometry(f"{width}x{height}+{x}+{y}")

    def _refresh_flyout_contents(self) -> None:
        if self._flyout is None or not self._flyout.winfo_exists() or ImageTk is None:
            return
        state = self._get_state()
        p: UIPalette = self._flyout_widgets["palette"]
        dpi = self._flyout_dpi
        ring_px = self._scale_px(156, dpi)

        ring_img = render_flyout_ring(
            state.time_left,
            state.total_duration,
            state.is_break,
            state.is_running,
            size=ring_px,
            dark_mode=p.dark,
        )
        ring_tk = ImageTk.PhotoImage(ring_img)
        self._flyout_images["ring"] = ring_tk
        self._flyout_widgets["ring_label"].configure(image=ring_tk)

        start_btn = self._flyout_widgets["start_btn"]
        if state.is_running:
            start_btn._enabled = False
            start_btn._base_bg = p.control
            start_btn._hover_bg = p.control
            start_btn.configure(
                text="Break Running..." if state.is_break else "Focus Running...",
                bg=p.control,
                fg=p.text_muted,
                cursor="arrow",
            )
        else:
            start_btn._enabled = True
            accent = p.break_accent if state.is_break else p.focus_accent
            accent_hover = p.break_accent_hover if state.is_break else p.focus_accent_hover
            start_btn._base_bg = accent
            start_btn._hover_bg = accent_hover
            start_btn.configure(
                text="Start Break" if state.is_break else "Start Focus",
                bg=accent,
                fg="#FFFFFF",
                cursor="hand2",
            )

        stop_audio_btn = self._flyout_widgets["stop_audio_btn"]
        if state.alarm_active:
            if not stop_audio_btn.winfo_manager():
                stop_audio_btn.pack(fill="x", pady=(self._scale_px(7, dpi), 0))
        else:
            if stop_audio_btn.winfo_manager():
                stop_audio_btn.pack_forget()

        for mins, pill in self._flyout_widgets["focus_pills"].items():
            active = state.focus_minutes == mins
            pill._base_bg = p.focus_accent if active else p.control
            pill._hover_bg = p.focus_accent_hover if active else p.control_hover
            pill.configure(bg=pill._base_bg, fg="#FFFFFF" if active else p.text)

        for mins, pill in self._flyout_widgets["break_pills"].items():
            active = state.break_minutes == mins
            pill._base_bg = p.break_accent if active else p.control
            pill._hover_bg = p.break_accent_hover if active else p.control_hover
            pill.configure(bg=pill._base_bg, fg="#FFFFFF" if active else p.text)

        def _style_toggle(btn: Any, label: str, enabled: bool) -> None:
            btn._base_bg = p.badge_bg if enabled else p.surface
            btn._hover_bg = p.control_hover
            btn.configure(
                text=f"{label}: On" if enabled else f"{label}: Off",
                bg=btn._base_bg,
                fg=p.badge_fg if enabled else p.text_muted,
                highlightbackground=p.focus_accent if enabled else p.border,
            )

        _style_toggle(self._flyout_widgets["sound_btn"], "Sound", state.sound_enabled)
        _style_toggle(self._flyout_widgets["notify_btn"], "Notify", state.notifications_enabled)
        _style_toggle(self._flyout_widgets["startup_btn"], "Startup", state.startup_enabled)

    def _close_about(self) -> None:
        if self._about is not None:
            try:
                self._about.destroy()
            except Exception:
                pass
            self._about = None
            self._about_images.clear()

    def _handle_show_about(self, cursor: tuple[int, int]) -> None:
        assert tk is not None and ImageTk is not None and self._root is not None
        if self._about is not None and self._about.winfo_exists():
            self._about.deiconify()
            self._about.lift()
            self._about.focus_force()
            return

        cx, cy = cursor
        dpi = get_monitor_dpi_at_point(cx, cy)
        dark = is_windows_dark_mode()
        p = get_ui_palette(dark)
        px = lambda v: self._scale_px(v, dpi)
        state = self._get_state()

        win = tk.Toplevel(self._root)
        win.withdraw()
        win.title(f"About {APP_NAME}")
        win.resizable(False, False)
        win.configure(bg=p.bg)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self._close_about)
        win.bind("<Escape>", lambda _e: self._close_about())
        win.bind("<Return>", lambda _e: self._close_about())

        icon_img = self._render_app_logo(px(32))
        icon_tk = ImageTk.PhotoImage(icon_img)
        self._about_images["win_icon"] = icon_tk
        try:
            win.iconphoto(False, icon_tk)
        except Exception:
            pass

        body = tk.Frame(win, bg=p.bg, padx=px(24), pady=px(20))
        body.pack(fill="both", expand=True)

        # Hero wordmark logo (text-only) + version badge
        wordmark_img = self._render_about_logo(px(230), px(74), dark)
        if wordmark_img is not None:
            wordmark_tk = ImageTk.PhotoImage(wordmark_img)
            self._about_images["wordmark"] = wordmark_tk
            tk.Label(body, image=wordmark_tk, bg=p.bg, bd=0).pack(pady=(px(2), px(8)))
        else:
            tk.Label(
                body,
                text=APP_NAME,
                bg=p.bg,
                fg=p.text,
                font=self._font(19, dpi, "bold"),
            ).pack(pady=(0, px(4)))

        tk.Label(
            body,
            text=f"Version {state.version}",
            bg=p.badge_bg,
            fg=p.badge_fg,
            font=self._font(11, dpi, "bold"),
            padx=px(12),
            pady=px(3),
        ).pack(pady=(px(4), px(10)))

        tk.Label(
            body,
            text=APP_DESCRIPTION,
            bg=p.bg,
            fg=p.text_secondary,
            font=self._font(11, dpi, "normal"),
            justify="center",
        ).pack(pady=(0, px(16)))

        # Metadata card
        card_border = tk.Frame(body, bg=p.border, padx=1, pady=1)
        card_border.pack(fill="x", pady=(0, px(16)))
        card = tk.Frame(card_border, bg=p.surface, padx=px(14), pady=px(10))
        card.pack(fill="both", expand=True)

        rows: list[tuple[str, str, Optional[str]]] = [
            ("Version", f"v{state.version}", None),
            ("Active Preset", f"Focus {state.focus_minutes}m  •  Break {state.break_minutes}m", None),
            ("Platform", "Windows System Tray (Per-Monitor HiDPI)", None),
            ("License", APP_LICENSE, None),
            ("Repository", APP_REPO_LABEL, APP_REPO_URL),
        ]

        for idx, (label, value, url) in enumerate(rows):
            row = tk.Frame(card, bg=p.surface)
            row.pack(fill="x", pady=(0 if idx == 0 else px(5), 0))
            tk.Label(
                row,
                text=label,
                bg=p.surface,
                fg=p.text_muted,
                font=self._font(11, dpi, "normal"),
                anchor="w",
            ).pack(side="left")

            if url:
                val_lbl = tk.Label(
                    row,
                    text=value,
                    bg=p.surface,
                    fg=p.link,
                    font=self._font(11, dpi, "bold"),
                    cursor="hand2",
                    anchor="e",
                )
                val_lbl.pack(side="right")
                val_lbl.bind("<Button-1>", lambda _e, target=url: webbrowser.open(target))
            else:
                tk.Label(
                    row,
                    text=value,
                    bg=p.surface,
                    fg=p.text,
                    font=self._font(11, dpi, "bold" if idx == 0 else "normal"),
                    anchor="e",
                ).pack(side="right")

        close_btn = self._make_hover_button(
            body,
            text="Close",
            command=self._close_about,
            bg=p.focus_accent,
            fg="#FFFFFF",
            hover_bg=p.focus_accent_hover,
            font=self._font(12, dpi, "bold"),
            padx=px(24),
            pady=px(7),
        )
        close_btn.pack(fill="x")

        win.update_idletasks()
        width = max(px(360), win.winfo_reqwidth())
        height = win.winfo_reqheight()

        work = get_monitor_work_area_at_point(cx, cy)
        if work is not None:
            left, top, right, bottom = work
            x = left + (right - left - width) // 2
            y = top + (bottom - top - height) // 2
        else:
            x = (win.winfo_screenwidth() - width) // 2
            y = (win.winfo_screenheight() - height) // 2

        win.geometry(f"{width}x{height}+{x}+{y}")
        win.update_idletasks()

        # Apply DWM titlebar dark mode & rounded corners to the outer top-level HWND
        try:
            user32 = ctypes.WinDLL("user32")
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        except (AttributeError, OSError):
            hwnd = win.winfo_id()
        apply_windows_window_style(hwnd, dark=dark, rounded=True, border_hex=p.border, tool_window=False)

        win.deiconify()
        win.lift()
        win.focus_force()
        self._about = win
