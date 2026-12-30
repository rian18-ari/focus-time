from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont
import pystray
from pystray import MenuItem as Item

from focus_ui import (
    TrayUIManager,
    TrayUIState,
    create_sharp_tray_icon,
    enable_windows_dark_mode_menus,
    enable_windows_dpi_awareness,
    get_tray_icon_pixel_size,
    render_about_wordmark,
    render_app_logo_icon,
)

try:
    import winsound
except ImportError:  # pragma: no cover - non-Windows fallback
    winsound = None

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None


APP_VERSION = "1.2.1"
FOCUS_OPTIONS_MINUTES = (15, 25, 45, 60)
BREAK_OPTIONS_MINUTES = (5, 10, 15)
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "FocusTime"

DEFAULT_FOCUS_SOUND = "alias:SystemNotification"
DEFAULT_BREAK_SOUND = "alias:SystemExclamation"
SUPPORTED_AUDIO_EXTENSIONS = (".wav", ".mp3", ".wma", ".m4a", ".aac", ".flac", ".mid", ".midi")
MCI_AUDIO_EXTENSIONS = (".mp3", ".wma", ".mid", ".midi")
WINDOWS_MEDIA_PRESETS: tuple[tuple[str, str], ...] = (
    ("Alarm 01 (Windows)", "Alarm01.wav"),
    ("Alarm 02 (Windows)", "Alarm02.wav"),
    ("Alarm 03 (Windows)", "Alarm03.wav"),
    ("Alarm 04 (Windows)", "Alarm04.wav"),
    ("Ring 01 (Windows)", "Ring01.wav"),
    ("Chimes (Windows)", "chimes.wav"),
    ("Notify (Windows)", "notify.wav"),
    ("Tada (Windows)", "tada.wav"),
)
SYSTEM_ALIAS_LABELS: dict[str, str] = {
    "SystemNotification": "System Notification (Default)",
    "SystemExclamation": "System Exclamation (Default)",
    "SystemAsterisk": "System Asterisk",
    "SystemHand": "System Critical",
}


@dataclass(frozen=True)
class SoundPreset:
    label: str
    source: str


@dataclass
class AppSettings:
    focus_minutes: int = 25
    break_minutes: int = 5
    focus_sound: str = DEFAULT_FOCUS_SOUND
    break_sound: str = DEFAULT_BREAK_SOUND
    sound_enabled: bool = True
    notifications_enabled: bool = True


def get_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "FocusTime" / "config.json"
    return Path.home() / ".focus_time_config.json"


def normalize_sound_source(source: str) -> str:
    value = (source or "").strip()
    if not value:
        return DEFAULT_FOCUS_SOUND
    if value.startswith("alias:"):
        alias = value[len("alias:") :].strip()
        return f"alias:{alias}" if alias else DEFAULT_FOCUS_SOUND
    if value.startswith("file:"):
        raw_path = value[len("file:") :].strip()
        if not raw_path:
            return DEFAULT_FOCUS_SOUND
        return f"file:{os.path.normpath(raw_path)}"
    return f"file:{os.path.normpath(value)}"


def sound_sources_equal(first: str, second: str) -> bool:
    a = normalize_sound_source(first)
    b = normalize_sound_source(second)
    if a.startswith("file:") and b.startswith("file:"):
        return os.path.normcase(a[5:]) == os.path.normcase(b[5:])
    return a == b


def discover_windows_media_presets(media_dir: Optional[Path] = None) -> list[SoundPreset]:
    if media_dir is None:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        media_dir = Path(windir) / "Media"
    presets: list[SoundPreset] = []
    if not media_dir.exists():
        return presets
    for label, filename in WINDOWS_MEDIA_PRESETS:
        candidate = media_dir / filename
        if candidate.is_file():
            presets.append(SoundPreset(label=label, source=f"file:{os.path.normpath(str(candidate))}"))
    return presets


def build_phase_presets(is_break: bool, media_dir: Optional[Path] = None) -> list[SoundPreset]:
    default_source = DEFAULT_BREAK_SOUND if is_break else DEFAULT_FOCUS_SOUND
    default_alias = default_source.split(":", 1)[1]
    presets = [
        SoundPreset(
            label=SYSTEM_ALIAS_LABELS.get(default_alias, default_alias),
            source=default_source,
        )
    ]
    presets.extend(discover_windows_media_presets(media_dir))
    return presets


def is_custom_local_sound(source: str, presets: list[SoundPreset]) -> bool:
    normalized = normalize_sound_source(source)
    if not normalized.startswith("file:"):
        return False
    return not any(sound_sources_equal(normalized, preset.source) for preset in presets)


def format_sound_label(source: str, presets: Optional[list[SoundPreset]] = None, max_len: int = 28) -> str:
    normalized = normalize_sound_source(source)
    if presets:
        for preset in presets:
            if sound_sources_equal(normalized, preset.source):
                return preset.label
    if normalized.startswith("alias:"):
        alias = normalized[len("alias:") :]
        return SYSTEM_ALIAS_LABELS.get(alias, alias)
    file_path = Path(normalized[len("file:") :])
    for label, filename in WINDOWS_MEDIA_PRESETS:
        if file_path.name.lower() == filename.lower():
            return label
    name = file_path.name or str(file_path)
    if len(name) > max_len:
        return f"{name[: max_len - 3]}..."
    return name


def load_settings(config_path: Optional[Path] = None) -> AppSettings:
    path = config_path or get_config_path()
    defaults = AppSettings()
    if not path.is_file():
        return defaults
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return defaults
    except (OSError, ValueError):
        return defaults

    focus_minutes = data.get("focus_minutes", defaults.focus_minutes)
    if not isinstance(focus_minutes, int) or isinstance(focus_minutes, bool) or focus_minutes <= 0:
        focus_minutes = defaults.focus_minutes

    break_minutes = data.get("break_minutes", defaults.break_minutes)
    if not isinstance(break_minutes, int) or isinstance(break_minutes, bool) or break_minutes <= 0:
        break_minutes = defaults.break_minutes

    focus_sound = data.get("focus_sound", defaults.focus_sound)
    focus_sound = normalize_sound_source(focus_sound) if isinstance(focus_sound, str) and focus_sound.strip() else defaults.focus_sound

    break_sound = data.get("break_sound", defaults.break_sound)
    break_sound = normalize_sound_source(break_sound) if isinstance(break_sound, str) and break_sound.strip() else defaults.break_sound

    sound_enabled = data.get("sound_enabled", defaults.sound_enabled)
    if not isinstance(sound_enabled, bool):
        sound_enabled = defaults.sound_enabled

    notifications_enabled = data.get("notifications_enabled", defaults.notifications_enabled)
    if not isinstance(notifications_enabled, bool):
        notifications_enabled = defaults.notifications_enabled

    return AppSettings(
        focus_minutes=focus_minutes,
        break_minutes=break_minutes,
        focus_sound=focus_sound,
        break_sound=break_sound,
        sound_enabled=sound_enabled,
        notifications_enabled=notifications_enabled,
    )


def save_settings(settings: AppSettings, config_path: Optional[Path] = None) -> bool:
    path = config_path or get_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(settings)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class TimerFinishedEvent:
    was_break: bool
    title: str
    body: str
    sound_alias: str


class FocusTimer:
    """Core Pomodoro/Focus timer state machine mirroring extension.js."""

    def __init__(self, focus_minutes: int = 25, break_minutes: int = 5) -> None:
        if focus_minutes <= 0 or break_minutes <= 0:
            raise ValueError("Focus and break durations must be positive integers.")
        self._lock = threading.Lock()
        self.focus_duration: int = focus_minutes * 60
        self.break_duration: int = break_minutes * 60
        self.time_left: int = self.focus_duration
        self.is_break: bool = False
        self.is_running: bool = False

    def start(self) -> bool:
        with self._lock:
            if self.is_running:
                return False
            self.is_running = True
            return True

    def reset(self) -> None:
        with self._lock:
            self.is_running = False
            self.is_break = False
            self.time_left = self.focus_duration

    def set_focus_duration(self, minutes: int) -> None:
        if minutes <= 0:
            raise ValueError("Focus duration must be positive.")
        with self._lock:
            self.focus_duration = minutes * 60
            if not self.is_running and not self.is_break:
                self.time_left = self.focus_duration

    def set_break_duration(self, minutes: int) -> None:
        if minutes <= 0:
            raise ValueError("Break duration must be positive.")
        with self._lock:
            self.break_duration = minutes * 60
            if not self.is_running and self.is_break:
                self.time_left = self.break_duration

    def tick(self) -> Optional[TimerFinishedEvent]:
        """Advance timer by 1 second. Returns TimerFinishedEvent when phase completes."""
        with self._lock:
            if not self.is_running:
                return None

            if self.time_left > 0:
                self.time_left -= 1
                return None

            self.is_running = False
            if not self.is_break:
                self.is_break = True
                self.time_left = self.break_duration
                return TimerFinishedEvent(
                    was_break=False,
                    title="Waktu Fokus Selesai!",
                    body="Kerja bagus! Waktunya istirahat. Klik menu tray untuk memulai jeda. ☕",
                    sound_alias="SystemNotification",
                )

            self.is_break = False
            self.time_left = self.focus_duration
            return TimerFinishedEvent(
                was_break=True,
                title="Waktu Istirahat Selesai!",
                body="Waktu istirahat habis. Yuk klik start lagi di tray buat kembali produktif! 🚀",
                sound_alias="SystemExclamation",
            )

    def current_total_duration(self) -> int:
        with self._lock:
            return self.break_duration if self.is_break else self.focus_duration

    def snapshot(self) -> tuple[int, int, bool, bool]:
        """Return (time_left, total_duration, is_break, is_running)."""
        with self._lock:
            total = self.break_duration if self.is_break else self.focus_duration
            return self.time_left, total, self.is_break, self.is_running

    def format_mmss(self) -> str:
        with self._lock:
            mins = self.time_left // 60
            secs = self.time_left % 60
            return f"{mins:02d}:{secs:02d}"

    def format_tooltip(self) -> str:
        time_left, _, is_break, is_running = self.snapshot()
        if is_running:
            mins = time_left // 60
            secs = time_left % 60
            icon = "☕" if is_break else "⏳"
            return f"{icon} {mins:02d}:{secs:02d}"

        mins = time_left // 60
        if is_break:
            return f"Break Time ({mins}m)"
        return f"Focus Time! ({mins}m)"

    def format_status_menu(self) -> str:
        time_left, _, is_break, is_running = self.snapshot()
        mins = time_left // 60
        secs = time_left % 60
        if is_running:
            icon = "☕" if is_break else "⏳"
        else:
            icon = "☕" if is_break else "🎯"
        return f"{icon} {mins:02d}:{secs:02d}"

    def format_menu_header(self) -> str:
        time_left, _, is_break, is_running = self.snapshot()
        mins = time_left // 60
        secs = time_left % 60
        if is_running:
            phase = "On Break" if is_break else "Focusing"
        else:
            phase = "Break Ready" if is_break else "Focus Ready"
        return f"{phase}  —  {mins:02d}:{secs:02d}"


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for font_name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(font_name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def render_tray_icon(
    time_left: int,
    total_duration: int,
    is_break: bool,
    is_running: bool,
    size: int = 64,
) -> Image.Image:
    """Render a crisp high-DPI anti-aliased RGBA tray icon for idle or active countdown states."""
    scale = max(6, math.ceil((size * 4) / 64))
    canvas_size = 64 * scale
    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 3 * scale
    box = [pad, pad, canvas_size - pad, canvas_size - pad]

    if not is_running:
        # Idle: clean geometric icon with crisp subtle rim highlight
        if is_break:
            bg_color = (16, 155, 118, 255)
            rim_color = (52, 211, 153, 255)
            fg_color = (236, 253, 245, 255)
            draw.ellipse(box, fill=bg_color, outline=rim_color, width=2 * scale)
            # Minimalist coffee cup + handle + saucer
            draw.arc(
                [38 * scale, 25 * scale, 51 * scale, 40 * scale],
                start=-90,
                end=90,
                fill=fg_color,
                width=4 * scale,
            )
            draw.rounded_rectangle(
                [16 * scale, 22 * scale, 43 * scale, 45 * scale],
                radius=6 * scale,
                fill=fg_color,
            )
            draw.rounded_rectangle(
                [17 * scale, 47 * scale, 45 * scale, 51 * scale],
                radius=2 * scale,
                fill=fg_color,
            )
        else:
            brand_icon = render_app_logo_icon(size=size, padding_ratio=0.04)
            if brand_icon is not None:
                return brand_icon
            bg_color = (67, 97, 238, 255)
            rim_color = (129, 152, 255, 255)
            ring_color = (238, 242, 255, 255)
            draw.ellipse(box, fill=bg_color, outline=rim_color, width=2 * scale)
            inner_pad = 14 * scale
            draw.ellipse(
                [inner_pad, inner_pad, canvas_size - inner_pad, canvas_size - inner_pad],
                outline=ring_color,
                width=5 * scale,
            )
            center_pad = 24 * scale
            draw.ellipse(
                [center_pad, center_pad, canvas_size - center_pad, canvas_size - center_pad],
                fill=ring_color,
            )
        return img.resize((size, size), Image.Resampling.LANCZOS)

    # Running: dark circle + smooth progress ring + remaining minutes centered
    bg_color = (22, 24, 34, 255)
    track_color = (62, 66, 84, 255)
    progress_color = (34, 197, 94, 255) if is_break else (249, 115, 22, 255)
    ring_width = 7 * scale

    draw.ellipse(box, fill=bg_color)
    draw.ellipse(box, outline=track_color, width=ring_width)

    ratio = (time_left / total_duration) if total_duration > 0 else 0.0
    ratio = max(0.0, min(1.0, ratio))
    if ratio >= 1.0:
        draw.ellipse(box, outline=progress_color, width=ring_width)
    elif ratio > 0.0:
        sweep = 360.0 * ratio
        draw.arc(box, start=-90, end=-90 + sweep, fill=progress_color, width=ring_width)

    if time_left == 0:
        label = "0"
    elif time_left < 60:
        label = "<1"
    else:
        label = str(math.ceil(time_left / 60))

    font = _load_font((27 if len(label) <= 2 else 22) * scale)
    bbox = draw.textbbox((0, 0), label, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    text_x = (canvas_size - text_w) / 2 - bbox[0]
    text_y = (canvas_size - text_h) / 2 - bbox[1]
    draw.text((text_x, text_y), label, fill=(255, 255, 255, 255), font=font)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def export_app_icon(output_path: Path) -> Path:
    """Export a multi-resolution Windows .ico file for PyInstaller and shortcuts."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = render_tray_icon(25 * 60, 25 * 60, is_break=False, is_running=False, size=256)
    img.save(
        output_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return output_path


def get_startup_command() -> str:
    """Return the Windows Run registry command for the current executable/script."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'

    executable = Path(sys.executable).resolve()
    pythonw = executable.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else executable
    script = Path(__file__).resolve()
    return f'"{launcher}" "{script}"'


def is_startup_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            STARTUP_REG_PATH,
            0,
            winreg.KEY_READ,
        ) as key:
            value, _ = winreg.QueryValueEx(key, STARTUP_APP_NAME)
            return bool(value)
    except OSError:
        return False


def set_startup_enabled(enabled: bool, command: Optional[str] = None) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            STARTUP_REG_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                cmd = command if command is not None else get_startup_command()
                winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


class SingleInstanceLock:
    """Prevent duplicate tray instances on Windows using a named mutex."""

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, name: str = "Local\\FocusTimeTrayAppMutex") -> None:
        self._name = name
        self._handle: Optional[int] = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool

        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            return True
        if ctypes.get_last_error() == self.ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_bool
            kernel32.CloseHandle(self._handle)
            self._handle = None


def play_sound(sound_alias: str) -> None:
    """Play a Windows system sound alias asynchronously."""
    if winsound is None:
        return
    try:
        winsound.PlaySound(sound_alias, winsound.SND_ALIAS | winsound.SND_ASYNC)
    except RuntimeError:
        try:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except RuntimeError:
            pass


class _OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR),
        ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD),
        ("lpstrFile", wintypes.LPWSTR),
        ("nMaxFile", wintypes.DWORD),
        ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD),
        ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR),
        ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD),
        ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR),
        ("lCustData", ctypes.c_ssize_t),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


def pick_local_audio_file(
    title: str = "Pilih File Audio Alarm",
    initial_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Open native Windows file picker for selecting a local audio file."""
    if sys.platform != "win32":
        return None

    ofn_nochangedir = 0x00000008
    ofn_pathmustexist = 0x00000800
    ofn_filemustexist = 0x00001000
    ofn_explorer = 0x00080000

    patterns = ";".join(f"*{ext}" for ext in SUPPORTED_AUDIO_EXTENSIONS)
    filter_spec = (
        f"Audio Files ({patterns})\0{patterns}\0"
        "WAV Audio (*.wav)\0*.wav\0"
        "MP3 Audio (*.mp3)\0*.mp3\0"
        "All Files (*.*)\0*.*\0\0"
    )
    filter_buf = ctypes.create_unicode_buffer(filter_spec)
    file_buf = ctypes.create_unicode_buffer(32768)
    title_buf = ctypes.create_unicode_buffer(title)

    start_dir: Optional[Path] = None
    if initial_dir is not None and initial_dir.is_dir():
        start_dir = initial_dir
    else:
        music_dir = Path.home() / "Music"
        if music_dir.is_dir():
            start_dir = music_dir
    dir_buf = ctypes.create_unicode_buffer(str(start_dir)) if start_dir else None

    ofn = _OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(_OPENFILENAMEW)
    ofn.lpstrFilter = ctypes.cast(filter_buf, wintypes.LPCWSTR)
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(file_buf, wintypes.LPWSTR)
    ofn.nMaxFile = len(file_buf)
    ofn.lpstrInitialDir = ctypes.cast(dir_buf, wintypes.LPCWSTR) if dir_buf else None
    ofn.lpstrTitle = ctypes.cast(title_buf, wintypes.LPCWSTR)
    ofn.Flags = ofn_explorer | ofn_filemustexist | ofn_pathmustexist | ofn_nochangedir

    comdlg32 = ctypes.WinDLL("comdlg32", use_last_error=True)
    comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(_OPENFILENAMEW)]
    comdlg32.GetOpenFileNameW.restype = wintypes.BOOL

    if comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
        selected = file_buf.value.strip()
        if selected:
            return Path(selected)
    return None


class AudioPlayer:
    """Thread-safe Windows audio player supporting system aliases, WAV, MP3, and more."""

    MCI_ALIAS = "focus_time_alarm"

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._mci_open = False
        self._winmm = None
        if sys.platform == "win32":
            try:
                self._winmm = ctypes.WinDLL("winmm")
                self._winmm.mciSendStringW.argtypes = [
                    wintypes.LPCWSTR,
                    wintypes.LPWSTR,
                    wintypes.UINT,
                    wintypes.HWND,
                ]
                self._winmm.mciSendStringW.restype = wintypes.DWORD
            except OSError:
                self._winmm = None
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()

    def play(self, sound_source: str, fallback_alias: str = "SystemNotification") -> None:
        self._queue.put(("play", (normalize_sound_source(sound_source), fallback_alias)))

    def stop(self) -> None:
        self._queue.put(("stop", None))

    def shutdown(self) -> None:
        self._queue.put(("shutdown", None))
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _mci_send(self, command: str) -> int:
        if self._winmm is None:
            return -1
        buf = ctypes.create_unicode_buffer(256)
        return int(self._winmm.mciSendStringW(command, buf, len(buf), None))

    def _stop_current(self) -> None:
        if winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except RuntimeError:
                pass
        if self._mci_open:
            self._mci_send(f"stop {self.MCI_ALIAS}")
            self._mci_send(f"close {self.MCI_ALIAS}")
            self._mci_open = False
        if self._proc is not None:
            if self._proc.poll() is None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=0.5)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
            self._proc = None

    def _play_wav_file(self, path: Path) -> bool:
        if winsound is None:
            return False
        try:
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        except RuntimeError:
            return False

    def _play_mci_file(self, path: Path) -> bool:
        if self._winmm is None:
            return False
        quoted = str(path).replace('"', "")
        rc = self._mci_send(f'open "{quoted}" type mpegvideo alias {self.MCI_ALIAS}')
        if rc != 0:
            rc = self._mci_send(f'open "{quoted}" alias {self.MCI_ALIAS}')
        if rc != 0:
            return False
        self._mci_open = True
        if self._mci_send(f"play {self.MCI_ALIAS}") != 0:
            self._mci_send(f"close {self.MCI_ALIAS}")
            self._mci_open = False
            return False
        return True

    def _play_media_foundation_file(self, path: Path) -> bool:
        if sys.platform != "win32":
            return False
        ps_script = (
            "Add-Type -AssemblyName PresentationCore; "
            "$p = New-Object System.Windows.Media.MediaPlayer; "
            "$p.Open([Uri]::new($env:FOCUS_TIME_AUDIO_PATH)); "
            "$p.Play(); "
            "$deadline = (Get-Date).AddSeconds(120); "
            "Start-Sleep -Milliseconds 300; "
            "while ((Get-Date) -lt $deadline) { "
            "  if ($p.NaturalDuration.HasTimeSpan -and $p.Position -ge $p.NaturalDuration.TimeSpan) { break }; "
            "  Start-Sleep -Milliseconds 250 "
            "}; "
            "$p.Close()"
        )
        env = os.environ.copy()
        env["FOCUS_TIME_AUDIO_PATH"] = str(path.resolve())
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    ps_script,
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            return True
        except OSError:
            return False

    def _play_now(self, sound_source: str, fallback_alias: str) -> None:
        self._stop_current()
        if sound_source.startswith("alias:"):
            alias = sound_source[len("alias:") :] or fallback_alias
            play_sound(alias)
            return

        if sound_source.startswith("file:"):
            path = Path(sound_source[len("file:") :])
            if path.is_file():
                ext = path.suffix.lower()
                if ext == ".wav" and self._play_wav_file(path):
                    return
                if self._play_mci_file(path):
                    return
                if self._play_media_foundation_file(path):
                    return

        play_sound(fallback_alias)

    def _worker_loop(self) -> None:
        while True:
            action, payload = self._queue.get()
            if action == "shutdown":
                self._stop_current()
                break
            if action == "stop":
                self._stop_current()
            elif action == "play":
                source, fallback_alias = payload  # type: ignore[misc]
                self._play_now(source, fallback_alias)


class FocusTrayApp:
    """Windows System Tray controller for FocusTimer."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._config_path = config_path or get_config_path()
        self.settings = load_settings(self._config_path)
        self.timer = FocusTimer(
            focus_minutes=self.settings.focus_minutes,
            break_minutes=self.settings.break_minutes,
        )
        self.audio_player = AudioPlayer()
        self._focus_presets = build_phase_presets(is_break=False)
        self._break_presets = build_phase_presets(is_break=True)
        self._alarm_active = False
        self._picker_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._state_cond = threading.Condition()
        self._next_tick: Optional[float] = None
        self._worker_thread: Optional[threading.Thread] = None
        self.ui = TrayUIManager(
            get_state=self._build_ui_state,
            render_app_logo=lambda sz: render_tray_icon(
                25 * 60, 25 * 60, is_break=False, is_running=False, size=sz
            ),
            render_about_logo=lambda max_w, max_h, dark: render_about_wordmark(
                max_width=max_w,
                max_height=max_h,
                dark_mode=dark,
            ),
            focus_options=FOCUS_OPTIONS_MINUTES,
            break_options=BREAK_OPTIONS_MINUTES,
            on_start=self._start_timer,
            on_reset=self._reset_timer,
            on_stop_audio=self._stop_alarm_and_refresh,
            on_set_focus=self._set_focus_minutes,
            on_set_break=self._set_break_minutes,
            on_toggle_sound=self._toggle_sound,
            on_toggle_notifications=self._toggle_notifications,
            on_toggle_startup=self._toggle_startup,
        )
        self.icon = create_sharp_tray_icon(
            name="focus-time",
            icon=self._build_icon_image(),
            title=self.timer.format_tooltip(),
            menu=self._build_menu(),
            menu_icon_resolver=self._resolve_menu_icon,
            on_before_menu=self.ui.hide_flyout,
        )

    def _build_ui_state(self) -> TrayUIState:
        time_left, total, is_break, is_running = self.timer.snapshot()
        return TrayUIState(
            time_left=time_left,
            total_duration=total,
            is_break=is_break,
            is_running=is_running,
            focus_minutes=self.settings.focus_minutes,
            break_minutes=self.settings.break_minutes,
            sound_enabled=self.settings.sound_enabled,
            notifications_enabled=self.settings.notifications_enabled,
            startup_enabled=is_startup_enabled(),
            alarm_active=self._alarm_active,
            version=APP_VERSION,
        )

    @staticmethod
    def _resolve_menu_icon(descriptor: Item) -> Optional[str]:
        text = (descriptor.text or "").strip()
        if text.startswith("Focus Ready"):
            return "focus"
        if text.startswith("Focusing"):
            return "running"
        if text.startswith(("Break Ready", "On Break")):
            return "break"
        if text == "Open Focus Panel":
            return "panel"
        if text == "Start Focus":
            return "play"
        if text == "Start Break":
            return "play_break"
        if text == "Reset Timer":
            return "reset"
        if text == "Stop Audio":
            return "stop"
        if text.startswith("Focus Duration"):
            return "timer"
        if text.startswith("Break Duration"):
            return "break"
        if text == "Alarm & Notification":
            return "bell"
        if text == "Focus Finished Audio":
            return "focus"
        if text == "Break Finished Audio":
            return "break"
        if text.startswith("Active:"):
            return "audio"
        if text.startswith("Browse Local Audio"):
            return "folder"
        if text.startswith("Test "):
            return "play"
        if text.startswith("About "):
            return "info"
        if text == "Quit":
            return "quit"
        return None

    def _save_settings(self) -> None:
        save_settings(self.settings, self._config_path)

    def _stop_alarm(self) -> None:
        self.audio_player.stop()
        self._alarm_active = False

    def _build_icon_image(self) -> Image.Image:
        time_left, total, is_break, is_running = self.timer.snapshot()
        icon_size = max(64, get_tray_icon_pixel_size() * 2)
        return render_tray_icon(time_left, total, is_break, is_running, size=icon_size)

    def _refresh_tray(self) -> None:
        if self._stop_event.is_set():
            return
        self.icon.icon = self._build_icon_image()
        self.icon.title = self.timer.format_tooltip()
        self.icon.update_menu()
        self.ui.notify_state_changed()

    def _start_timer(self) -> None:
        self._stop_alarm()
        if self.timer.start():
            self._refresh_tray()
            with self._state_cond:
                self._next_tick = time.monotonic() + 1.0
                self._state_cond.notify_all()

    def _reset_timer(self) -> None:
        self._stop_alarm()
        self.timer.reset()
        self._refresh_tray()
        with self._state_cond:
            self._next_tick = None
            self._state_cond.notify_all()

    def _stop_alarm_and_refresh(self) -> None:
        self._stop_alarm()
        self._refresh_tray()

    def _set_focus_minutes(self, minutes: int) -> None:
        self.timer.set_focus_duration(minutes)
        self.settings.focus_minutes = minutes
        self._save_settings()
        self._refresh_tray()

    def _set_break_minutes(self, minutes: int) -> None:
        self.timer.set_break_duration(minutes)
        self.settings.break_minutes = minutes
        self._save_settings()
        self._refresh_tray()

    def _toggle_sound(self) -> None:
        self.settings.sound_enabled = not self.settings.sound_enabled
        if not self.settings.sound_enabled:
            self._stop_alarm()
        self._save_settings()
        self._refresh_tray()

    def _toggle_notifications(self) -> None:
        self.settings.notifications_enabled = not self.settings.notifications_enabled
        self._save_settings()
        self._refresh_tray()

    def _toggle_startup(self) -> None:
        set_startup_enabled(not is_startup_enabled())
        self._refresh_tray()

    def _on_open_panel(self, icon: pystray.Icon, item: Item) -> None:
        self.ui.toggle_flyout()

    def _on_about(self, icon: pystray.Icon, item: Item) -> None:
        self.ui.show_about()

    def _on_start(self, icon: pystray.Icon, item: Item) -> None:
        self._start_timer()

    def _on_reset(self, icon: pystray.Icon, item: Item) -> None:
        self._reset_timer()

    def _on_stop_audio(self, icon: pystray.Icon, item: Item) -> None:
        self._stop_alarm_and_refresh()

    def _make_focus_setter(self, minutes: int) -> Callable[[pystray.Icon, Item], None]:
        def _setter(icon: pystray.Icon, item: Item) -> None:
            self._set_focus_minutes(minutes)

        return _setter

    def _make_break_setter(self, minutes: int) -> Callable[[pystray.Icon, Item], None]:
        def _setter(icon: pystray.Icon, item: Item) -> None:
            self._set_break_minutes(minutes)

        return _setter

    def _make_sound_setter(self, is_break: bool, source: str) -> Callable[[pystray.Icon, Item], None]:
        def _setter(icon: pystray.Icon, item: Item) -> None:
            normalized = normalize_sound_source(source)
            if is_break:
                self.settings.break_sound = normalized
            else:
                self.settings.focus_sound = normalized
            self._save_settings()
            if self.settings.sound_enabled:
                fallback = "SystemExclamation" if is_break else "SystemNotification"
                self._alarm_active = True
                self.audio_player.play(normalized, fallback_alias=fallback)
            self._refresh_tray()

        return _setter

    def _browse_audio_async(self, is_break: bool) -> None:
        if not self._picker_lock.acquire(blocking=False):
            return

        def _run_picker() -> None:
            try:
                current = self.settings.break_sound if is_break else self.settings.focus_sound
                initial_dir: Optional[Path] = None
                if current.startswith("file:"):
                    parent = Path(current[len("file:") :]).parent
                    if parent.is_dir():
                        initial_dir = parent

                dialog_title = (
                    "Pilih Audio Alarm Istirahat Selesai"
                    if is_break
                    else "Pilih Audio Alarm Fokus Selesai"
                )
                picked = pick_local_audio_file(title=dialog_title, initial_dir=initial_dir)
                if picked is None:
                    return

                source = normalize_sound_source(f"file:{picked}")
                if is_break:
                    self.settings.break_sound = source
                else:
                    self.settings.focus_sound = source
                self._save_settings()

                if self.settings.sound_enabled:
                    fallback = "SystemExclamation" if is_break else "SystemNotification"
                    self._alarm_active = True
                    self.audio_player.play(source, fallback_alias=fallback)
                self._refresh_tray()
            finally:
                self._picker_lock.release()

        threading.Thread(target=_run_picker, daemon=True).start()

    def _on_browse_focus_audio(self, icon: pystray.Icon, item: Item) -> None:
        self._browse_audio_async(is_break=False)

    def _on_browse_break_audio(self, icon: pystray.Icon, item: Item) -> None:
        self._browse_audio_async(is_break=True)

    def _on_test_focus_audio(self, icon: pystray.Icon, item: Item) -> None:
        self._alarm_active = True
        self.audio_player.play(self.settings.focus_sound, fallback_alias="SystemNotification")
        self._refresh_tray()

    def _on_test_break_audio(self, icon: pystray.Icon, item: Item) -> None:
        self._alarm_active = True
        self.audio_player.play(self.settings.break_sound, fallback_alias="SystemExclamation")
        self._refresh_tray()

    def _on_toggle_sound(self, icon: pystray.Icon, item: Item) -> None:
        self._toggle_sound()

    def _on_toggle_notifications(self, icon: pystray.Icon, item: Item) -> None:
        self._toggle_notifications()

    def _on_toggle_startup(self, icon: pystray.Icon, item: Item) -> None:
        self._toggle_startup()

    def _on_quit(self, icon: pystray.Icon, item: Item) -> None:
        self._stop_alarm()
        self._stop_event.set()
        self.ui.shutdown()
        with self._state_cond:
            self._next_tick = None
            self._state_cond.notify_all()
        icon.stop()

    def _build_audio_phase_submenu(self, is_break: bool) -> pystray.Menu:
        presets = self._break_presets if is_break else self._focus_presets

        def _get_current() -> str:
            return self.settings.break_sound if is_break else self.settings.focus_sound

        items: list[Item] = [
            Item(
                lambda item: f"Active: {format_sound_label(_get_current(), presets)}",
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
        ]
        for preset in presets:
            items.append(
                Item(
                    preset.label,
                    self._make_sound_setter(is_break=is_break, source=preset.source),
                    checked=lambda item, src=preset.source: sound_sources_equal(_get_current(), src),
                    radio=True,
                )
            )
        items.append(
            Item(
                lambda item: f"Local: {format_sound_label(_get_current(), presets)}",
                self._on_browse_break_audio if is_break else self._on_browse_focus_audio,
                checked=lambda item: is_custom_local_sound(_get_current(), presets),
                radio=True,
                visible=lambda item: is_custom_local_sound(_get_current(), presets),
            )
        )
        items.extend(
            [
                pystray.Menu.SEPARATOR,
                Item(
                    "Browse Local Audio...",
                    self._on_browse_break_audio if is_break else self._on_browse_focus_audio,
                ),
                Item(
                    "Test Break Audio" if is_break else "Test Focus Audio",
                    self._on_test_break_audio if is_break else self._on_test_focus_audio,
                ),
            ]
        )
        return pystray.Menu(*items)

    def _build_menu(self) -> pystray.Menu:
        focus_submenu = pystray.Menu(
            *[
                Item(
                    f"{mins} Minutes",
                    self._make_focus_setter(mins),
                    checked=lambda item, m=mins: self.timer.focus_duration == m * 60,
                    radio=True,
                )
                for mins in FOCUS_OPTIONS_MINUTES
            ]
        )

        break_submenu = pystray.Menu(
            *[
                Item(
                    f"{mins} Minutes",
                    self._make_break_setter(mins),
                    checked=lambda item, m=mins: self.timer.break_duration == m * 60,
                    radio=True,
                )
                for mins in BREAK_OPTIONS_MINUTES
            ]
        )

        alarm_submenu = pystray.Menu(
            Item(
                "Sound Enabled",
                self._on_toggle_sound,
                checked=lambda item: self.settings.sound_enabled,
            ),
            Item(
                "Notification Enabled",
                self._on_toggle_notifications,
                checked=lambda item: self.settings.notifications_enabled,
            ),
            pystray.Menu.SEPARATOR,
            Item("Focus Finished Audio", self._build_audio_phase_submenu(is_break=False)),
            Item("Break Finished Audio", self._build_audio_phase_submenu(is_break=True)),
            pystray.Menu.SEPARATOR,
            Item("Stop Audio", self._on_stop_audio),
        )

        return pystray.Menu(
            Item(lambda item: self.timer.format_menu_header(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item(
                "Open Focus Panel",
                self._on_open_panel,
                default=True,
            ),
            Item(
                lambda item: "Start Break" if self.timer.is_break else "Start Focus",
                self._on_start,
                enabled=lambda item: not self.timer.is_running,
            ),
            Item("Reset Timer", self._on_reset),
            Item(
                "Stop Audio",
                self._on_stop_audio,
                visible=lambda item: self._alarm_active,
            ),
            pystray.Menu.SEPARATOR,
            Item(
                lambda item: f"Focus Duration ({self.settings.focus_minutes}m)",
                focus_submenu,
            ),
            Item(
                lambda item: f"Break Duration ({self.settings.break_minutes}m)",
                break_submenu,
            ),
            Item("Alarm & Notification", alarm_submenu),
            pystray.Menu.SEPARATOR,
            Item(
                "Start with Windows",
                self._on_toggle_startup,
                checked=lambda item: is_startup_enabled(),
                visible=winreg is not None,
            ),
            Item("About Focus Time!", self._on_about),
            Item("Quit", self._on_quit),
        )

    def _tick_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._state_cond:
                while not self._stop_event.is_set() and not self.timer.is_running:
                    self._next_tick = None
                    self._state_cond.wait()

                if self._stop_event.is_set():
                    break

                now = time.monotonic()
                if self._next_tick is None:
                    self._next_tick = now + 1.0

                delay = self._next_tick - now
                if delay > 0:
                    self._state_cond.wait(timeout=delay)
                    continue

                scheduled_tick = self._next_tick

            if self._stop_event.is_set() or not self.timer.is_running:
                continue

            event = self.timer.tick()

            if event is not None:
                with self._state_cond:
                    self._next_tick = None
                if self.settings.sound_enabled:
                    sound_source = (
                        self.settings.break_sound if event.was_break else self.settings.focus_sound
                    )
                    self._alarm_active = True
                    self.audio_player.play(sound_source, fallback_alias=event.sound_alias)
                self._refresh_tray()
                if self.settings.notifications_enabled:
                    try:
                        self.icon.notify(event.body, event.title)
                    except Exception:
                        pass
            else:
                self._refresh_tray()
                with self._state_cond:
                    if self._next_tick == scheduled_tick:
                        now = time.monotonic()
                        self._next_tick = max(scheduled_tick + 1.0, now)

    def run(self) -> None:
        self._worker_thread = threading.Thread(target=self._tick_loop, daemon=True)
        self._worker_thread.start()
        try:
            self.icon.run()
        finally:
            self._stop_event.set()
            with self._state_cond:
                self._next_tick = None
                self._state_cond.notify_all()
            if self._worker_thread is not None:
                self._worker_thread.join(timeout=2.0)
            self.ui.shutdown()
            self.audio_player.shutdown()


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Focus Time! Windows System Tray App")
    parser.add_argument(
        "--version",
        action="version",
        version=f"Focus Time! {APP_VERSION}",
    )
    parser.add_argument(
        "--export-icon",
        type=Path,
        help="Export application .ico file to the given path and exit.",
    )
    startup_group = parser.add_mutually_exclusive_group()
    startup_group.add_argument(
        "--enable-startup",
        action="store_true",
        help="Register Focus Time! to start automatically with Windows and exit.",
    )
    startup_group.add_argument(
        "--disable-startup",
        action="store_true",
        help="Remove Focus Time! from Windows startup and exit.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)

    if args.export_icon is not None:
        export_app_icon(args.export_icon)
        return 0

    if args.enable_startup:
        return 0 if set_startup_enabled(True) else 1

    if args.disable_startup:
        return 0 if set_startup_enabled(False) else 1

    enable_windows_dpi_awareness()
    enable_windows_dark_mode_menus()

    instance_lock = SingleInstanceLock()
    if not instance_lock.acquire():
        return 0

    try:
        app = FocusTrayApp()
        app.run()
    finally:
        instance_lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
