import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import focus_time_tray
from focus_time_tray import (
    APP_VERSION,
    FocusTimer,
    export_app_icon,
    get_startup_command,
    is_startup_enabled,
    render_tray_icon,
    set_startup_enabled,
)


class TestFocusTimer(unittest.TestCase):
    def test_initial_state_and_concise_idle_tooltip(self):
        timer = FocusTimer()
        self.assertEqual(timer.focus_duration, 25 * 60)
        self.assertEqual(timer.break_duration, 5 * 60)
        self.assertEqual(timer.time_left, 25 * 60)
        self.assertFalse(timer.is_break)
        self.assertFalse(timer.is_running)
        self.assertEqual(timer.format_tooltip(), "Focus Time! (25m)")
        self.assertEqual(timer.format_status_menu(), "🎯 25:00")

    def test_start_and_tick_countdown(self):
        timer = FocusTimer(focus_minutes=1, break_minutes=1)
        self.assertTrue(timer.start())
        self.assertFalse(timer.start())  # already running

        event = timer.tick()
        self.assertIsNone(event)
        self.assertEqual(timer.time_left, 59)
        self.assertEqual(timer.format_tooltip(), "⏳ 00:59")
        self.assertEqual(timer.format_status_menu(), "⏳ 00:59")

    def test_focus_finishes_and_switches_to_break_idle(self):
        timer = FocusTimer(focus_minutes=1, break_minutes=5)
        timer.time_left = 0
        timer.start()

        event = timer.tick()
        self.assertIsNotNone(event)
        self.assertFalse(event.was_break)
        self.assertEqual(event.title, "Waktu Fokus Selesai!")
        self.assertNotIn("Ari", event.body)
        self.assertTrue(timer.is_break)
        self.assertFalse(timer.is_running)
        self.assertEqual(timer.time_left, 5 * 60)
        self.assertEqual(timer.format_tooltip(), "Break Time (5m)")
        self.assertEqual(timer.format_status_menu(), "☕ 05:00")

    def test_break_finishes_and_switches_to_focus_idle(self):
        timer = FocusTimer(focus_minutes=25, break_minutes=5)
        timer.is_break = True
        timer.time_left = 0
        timer.start()

        event = timer.tick()
        self.assertIsNotNone(event)
        self.assertTrue(event.was_break)
        self.assertEqual(event.title, "Waktu Istirahat Selesai!")
        self.assertFalse(timer.is_break)
        self.assertFalse(timer.is_running)
        self.assertEqual(timer.time_left, 25 * 60)
        self.assertEqual(timer.format_tooltip(), "Focus Time! (25m)")

    def test_reset_restores_focus_idle(self):
        timer = FocusTimer(focus_minutes=45, break_minutes=10)
        timer.is_break = True
        timer.time_left = 123
        timer.start()

        timer.reset()
        self.assertFalse(timer.is_running)
        self.assertFalse(timer.is_break)
        self.assertEqual(timer.time_left, 45 * 60)

    def test_duration_setters_respect_running_and_phase(self):
        timer = FocusTimer(focus_minutes=25, break_minutes=5)
        timer.set_focus_duration(60)
        self.assertEqual(timer.time_left, 60 * 60)

        # Changing break duration while in focus idle does not overwrite focus time_left
        timer.set_break_duration(15)
        self.assertEqual(timer.time_left, 60 * 60)

        # Changing focus duration while running does not overwrite active countdown
        timer.start()
        timer.tick()
        timer.set_focus_duration(15)
        self.assertEqual(timer.focus_duration, 15 * 60)
        self.assertEqual(timer.time_left, 60 * 60 - 1)

    def test_break_duration_setter_updates_idle_break_and_running_break_display(self):
        timer = FocusTimer(focus_minutes=1, break_minutes=5)
        timer.time_left = 0
        timer.start()
        timer.tick()  # transitions to break idle

        timer.set_break_duration(10)
        self.assertEqual(timer.time_left, 10 * 60)
        self.assertEqual(timer.format_tooltip(), "Break Time (10m)")
        self.assertEqual(timer.format_status_menu(), "☕ 10:00")

        timer.start()
        timer.tick()
        self.assertEqual(timer.time_left, 10 * 60 - 1)
        self.assertEqual(timer.format_tooltip(), "☕ 09:59")
        self.assertEqual(timer.format_status_menu(), "☕ 09:59")

    def test_tick_while_idle_is_noop(self):
        timer = FocusTimer(focus_minutes=25, break_minutes=5)
        self.assertIsNone(timer.tick())
        self.assertEqual(timer.time_left, 25 * 60)
        self.assertFalse(timer.is_running)

    def test_invalid_durations_raise_value_error(self):
        with self.assertRaises(ValueError):
            FocusTimer(focus_minutes=0)
        with self.assertRaises(ValueError):
            FocusTimer(break_minutes=-5)

        timer = FocusTimer()
        with self.assertRaises(ValueError):
            timer.set_focus_duration(0)
        with self.assertRaises(ValueError):
            timer.set_break_duration(-1)


class TestTrayIconRendering(unittest.TestCase):
    def test_render_idle_and_running_icons(self):
        for params in [
            (25 * 60, 25 * 60, False, False),
            (5 * 60, 5 * 60, True, False),
            (25 * 60, 25 * 60, False, True),
            (15 * 60, 25 * 60, False, True),
            (45, 5 * 60, True, True),
            (0, 5 * 60, False, True),
        ]:
            img = render_tray_icon(*params)
            self.assertEqual(img.size, (64, 64))
            self.assertEqual(img.mode, "RGBA")

    def test_idle_focus_and_break_icons_are_visually_distinct(self):
        focus_idle = render_tray_icon(25 * 60, 25 * 60, False, False)
        break_idle = render_tray_icon(5 * 60, 5 * 60, True, False)
        self.assertNotEqual(focus_idle.tobytes(), break_idle.tobytes())

        focus_running = render_tray_icon(15 * 60, 25 * 60, False, True)
        break_running = render_tray_icon(15 * 60, 25 * 60, True, True)
        self.assertNotEqual(focus_running.tobytes(), break_running.tobytes())

    def test_export_app_icon_creates_valid_ico(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ico_path = Path(tmpdir) / "focus_time.ico"
            out = export_app_icon(ico_path)
            self.assertEqual(out, ico_path)
            self.assertTrue(ico_path.exists())
            self.assertGreater(ico_path.stat().st_size, 0)


class TestWindowsStartupHelpers(unittest.TestCase):
    def test_startup_command_when_frozen(self):
        fake_exe = r"C:\Apps\FocusTime\FocusTime.exe"
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "executable", fake_exe
        ):
            cmd = get_startup_command()
        self.assertEqual(cmd, f'"{Path(fake_exe).resolve()}"')

    def test_is_and_set_startup_enabled_with_mock_winreg(self):
        store: dict[str, str] = {}

        class FakeKey:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        fake_winreg = mock.MagicMock()
        fake_winreg.HKEY_CURRENT_USER = object()
        fake_winreg.KEY_READ = 1
        fake_winreg.KEY_SET_VALUE = 2
        fake_winreg.REG_SZ = 1
        fake_winreg.OpenKey.side_effect = lambda *args, **kwargs: FakeKey()
        fake_winreg.CreateKeyEx.side_effect = lambda *args, **kwargs: FakeKey()

        def fake_query(key, name):
            if name not in store:
                raise FileNotFoundError(name)
            return store[name], 1

        def fake_set(key, name, reserved, reg_type, value):
            store[name] = value

        def fake_delete(key, name):
            if name not in store:
                raise FileNotFoundError(name)
            del store[name]

        fake_winreg.QueryValueEx.side_effect = fake_query
        fake_winreg.SetValueEx.side_effect = fake_set
        fake_winreg.DeleteValue.side_effect = fake_delete

        with mock.patch.object(focus_time_tray, "winreg", fake_winreg):
            self.assertFalse(is_startup_enabled())
            self.assertTrue(set_startup_enabled(True, command='"C:\\FocusTime.exe"'))
            self.assertTrue(is_startup_enabled())
            self.assertEqual(store["FocusTime"], '"C:\\FocusTime.exe"')
            self.assertTrue(set_startup_enabled(False))
            self.assertFalse(is_startup_enabled())


    def test_app_version_format(self):
        parts = APP_VERSION.split(".")
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(part.isdigit() for part in parts))


if __name__ == "__main__":
    unittest.main()
