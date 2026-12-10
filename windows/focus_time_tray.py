from __future__ import annotations

import argparse
import ctypes
import math
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont
import pystray
from pystray import MenuItem as Item

try:
    import winsound
except ImportError:  # pragma: no cover - non-Windows fallback
    winsound = None

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None


APP_VERSION = "1.0.0"
FOCUS_OPTIONS_MINUTES = (15, 25, 45, 60)
BREAK_OPTIONS_MINUTES = (5, 10, 15)
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "FocusTime"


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
    """Render a crisp anti-aliased RGBA tray icon for idle or active countdown states."""
    scale = max(4, math.ceil((size * 2) / 64))
    canvas_size = 64 * scale
    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 4 * scale
    box = [pad, pad, canvas_size - pad, canvas_size - pad]

    if not is_running:
        # Idle: clean icon only (distinct visuals for focus ready vs break ready)
        if is_break:
            bg_color = (16, 145, 115, 255)
            fg_color = (220, 252, 231, 255)
            draw.ellipse(box, fill=bg_color)
            # Minimalist coffee cup + handle + saucer
            draw.arc(
                [39 * scale, 26 * scale, 51 * scale, 40 * scale],
                start=-90,
                end=90,
                fill=fg_color,
                width=4 * scale,
            )
            draw.rounded_rectangle(
                [17 * scale, 23 * scale, 43 * scale, 45 * scale],
                radius=6 * scale,
                fill=fg_color,
            )
            draw.rounded_rectangle(
                [18 * scale, 47 * scale, 44 * scale, 51 * scale],
                radius=2 * scale,
                fill=fg_color,
            )
        else:
            bg_color = (67, 97, 238, 255)
            ring_color = (224, 231, 255, 255)
            draw.ellipse(box, fill=bg_color)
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

    # Running: dark circle + progress ring + remaining minutes centered
    bg_color = (24, 24, 32, 255)
    track_color = (58, 60, 74, 255)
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

    font = _load_font((26 if len(label) <= 2 else 22) * scale)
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
    if winsound is None:
        return
    try:
        winsound.PlaySound(sound_alias, winsound.SND_ALIAS | winsound.SND_ASYNC)
    except RuntimeError:
        try:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except RuntimeError:
            pass


class FocusTrayApp:
    """Windows System Tray controller for FocusTimer."""

    def __init__(self) -> None:
        self.timer = FocusTimer()
        self._stop_event = threading.Event()
        self._state_cond = threading.Condition()
        self._next_tick: Optional[float] = None
        self._worker_thread: Optional[threading.Thread] = None
        self.icon = pystray.Icon(
            name="focus-time",
            icon=self._build_icon_image(),
            title=self.timer.format_tooltip(),
            menu=self._build_menu(),
        )

    def _build_icon_image(self) -> Image.Image:
        time_left, total, is_break, is_running = self.timer.snapshot()
        return render_tray_icon(time_left, total, is_break, is_running)

    def _refresh_tray(self) -> None:
        if self._stop_event.is_set():
            return
        self.icon.icon = self._build_icon_image()
        self.icon.title = self.timer.format_tooltip()
        self.icon.update_menu()

    def _on_start(self, icon: pystray.Icon, item: Item) -> None:
        if self.timer.start():
            self._refresh_tray()
            with self._state_cond:
                self._next_tick = time.monotonic() + 1.0
                self._state_cond.notify_all()

    def _on_reset(self, icon: pystray.Icon, item: Item) -> None:
        self.timer.reset()
        self._refresh_tray()
        with self._state_cond:
            self._next_tick = None
            self._state_cond.notify_all()

    def _make_focus_setter(self, minutes: int) -> Callable[[pystray.Icon, Item], None]:
        def _setter(icon: pystray.Icon, item: Item) -> None:
            self.timer.set_focus_duration(minutes)
            self._refresh_tray()

        return _setter

    def _make_break_setter(self, minutes: int) -> Callable[[pystray.Icon, Item], None]:
        def _setter(icon: pystray.Icon, item: Item) -> None:
            self.timer.set_break_duration(minutes)
            self._refresh_tray()

        return _setter

    def _on_toggle_startup(self, icon: pystray.Icon, item: Item) -> None:
        set_startup_enabled(not is_startup_enabled())
        self._refresh_tray()

    def _on_quit(self, icon: pystray.Icon, item: Item) -> None:
        self._stop_event.set()
        with self._state_cond:
            self._next_tick = None
            self._state_cond.notify_all()
        icon.stop()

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

        return pystray.Menu(
            Item(lambda item: self.timer.format_status_menu(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item(
                lambda item: "☕ Start Break" if self.timer.is_break else "🚀 Start Focus",
                self._on_start,
                enabled=lambda item: not self.timer.is_running,
                default=True,
            ),
            Item("🛑 Reset", self._on_reset),
            pystray.Menu.SEPARATOR,
            Item("⏱️ Set Focus Duration", focus_submenu),
            Item("☕ Set Break Duration", break_submenu),
            pystray.Menu.SEPARATOR,
            Item(
                "🔁 Start with Windows",
                self._on_toggle_startup,
                checked=lambda item: is_startup_enabled(),
                visible=winreg is not None,
            ),
            Item("❌ Quit", self._on_quit),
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
            self._refresh_tray()

            if event is not None:
                with self._state_cond:
                    self._next_tick = None
                play_sound(event.sound_alias)
                try:
                    self.icon.notify(event.body, event.title)
                except Exception:
                    pass
            else:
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
