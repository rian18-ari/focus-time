import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import focus_time_tray
from focus_time_tray import (
    APP_VERSION,
    AppSettings,
    AudioPlayer,
    DEFAULT_BREAK_SOUND,
    DEFAULT_FOCUS_SOUND,
    FocusTimer,
    SoundPreset,
    build_phase_presets,
    discover_windows_media_presets,
    export_app_icon,
    format_sound_label,
    get_startup_command,
    is_custom_local_sound,
    is_startup_enabled,
    load_settings,
    normalize_sound_source,
    render_tray_icon,
    save_settings,
    set_startup_enabled,
    sound_sources_equal,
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


class TestAudioSettingsAndPresets(unittest.TestCase):
    def test_load_and_save_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = Path(tmpdir) / "FocusTime" / "config.json"
            defaults = load_settings(cfg)
            self.assertEqual(defaults.focus_minutes, 25)
            self.assertEqual(defaults.break_minutes, 5)
            self.assertEqual(defaults.focus_sound, DEFAULT_FOCUS_SOUND)
            self.assertEqual(defaults.break_sound, DEFAULT_BREAK_SOUND)
            self.assertTrue(defaults.sound_enabled)
            self.assertTrue(defaults.notifications_enabled)

            custom = AppSettings(
                focus_minutes=45,
                break_minutes=10,
                focus_sound=r"file:C:\Sounds\focus_alarm.mp3",
                break_sound=r"file:C:\Sounds\break_bell.wav",
                sound_enabled=False,
                notifications_enabled=True,
            )
            self.assertTrue(save_settings(custom, cfg))
            loaded = load_settings(cfg)
            self.assertEqual(loaded.focus_minutes, 45)
            self.assertEqual(loaded.break_minutes, 10)
            self.assertEqual(loaded.focus_sound, normalize_sound_source(custom.focus_sound))
            self.assertEqual(loaded.break_sound, normalize_sound_source(custom.break_sound))
            self.assertFalse(loaded.sound_enabled)
            self.assertTrue(loaded.notifications_enabled)

    def test_load_settings_recovers_from_corrupt_or_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = Path(tmpdir) / "config.json"
            cfg.write_text("{not valid json", encoding="utf-8")
            recovered = load_settings(cfg)
            self.assertEqual(recovered, AppSettings())

            cfg.write_text(
                '{"focus_minutes": -10, "break_minutes": true, "sound_enabled": "yes", "focus_sound": "C:/alarm.mp3"}',
                encoding="utf-8",
            )
            sanitized = load_settings(cfg)
            self.assertEqual(sanitized.focus_minutes, 25)
            self.assertEqual(sanitized.break_minutes, 5)
            self.assertTrue(sanitized.sound_enabled)
            self.assertTrue(sanitized.focus_sound.startswith("file:"))

    def test_discover_media_presets_and_labels(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            media_dir = Path(tmpdir)
            (media_dir / "Alarm01.wav").write_bytes(b"RIFF")
            (media_dir / "tada.wav").write_bytes(b"RIFF")

            discovered = discover_windows_media_presets(media_dir)
            labels = [p.label for p in discovered]
            self.assertEqual(labels, ["Alarm 01 (Windows)", "Tada (Windows)"])

            focus_presets = build_phase_presets(is_break=False, media_dir=media_dir)
            self.assertEqual(focus_presets[0].source, DEFAULT_FOCUS_SOUND)
            self.assertEqual(len(focus_presets), 3)

            custom_mp3 = r"file:D:\Audio\very_long_custom_lofi_focus_alarm_sound.mp3"
            self.assertTrue(is_custom_local_sound(custom_mp3, focus_presets))
            self.assertFalse(is_custom_local_sound(focus_presets[0].source, focus_presets))
            self.assertFalse(is_custom_local_sound(focus_presets[1].source, focus_presets))

            short_label = format_sound_label(custom_mp3, focus_presets, max_len=24)
            self.assertLessEqual(len(short_label), 24)
            self.assertTrue(short_label.endswith("..."))
            self.assertEqual(format_sound_label(focus_presets[1].source, focus_presets), "Alarm 01 (Windows)")
            self.assertEqual(
                format_sound_label(DEFAULT_BREAK_SOUND),
                "System Exclamation (Default)",
            )

    def test_sound_sources_equal_handles_case_and_separators(self):
        self.assertTrue(
            sound_sources_equal(
                r"file:C:\Windows\Media\Alarm01.wav",
                r"file:c:/windows/media/alarm01.wav",
            )
        )
        self.assertFalse(
            sound_sources_equal(DEFAULT_FOCUS_SOUND, DEFAULT_BREAK_SOUND)
        )


class TestAudioPlayer(unittest.TestCase):
    def test_audio_player_plays_alias_wav_mci_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_file = Path(tmpdir) / "bell.wav"
            wav_file.write_bytes(b"RIFF")
            mp3_file = Path(tmpdir) / "alarm.mp3"
            mp3_file.write_bytes(b"ID3")
            missing_file = Path(tmpdir) / "missing.mp3"

            player = AudioPlayer()
            try:
                with mock.patch.object(focus_time_tray, "play_sound") as mock_play_alias, mock.patch.object(
                    player, "_play_wav_file", return_value=True
                ) as mock_wav, mock.patch.object(
                    player, "_play_mci_file", return_value=True
                ) as mock_mci, mock.patch.object(
                    player, "_stop_current"
                ) as mock_stop:
                    player._play_now(DEFAULT_FOCUS_SOUND, "SystemNotification")
                    mock_play_alias.assert_called_once_with("SystemNotification")

                    player._play_now(f"file:{wav_file}", "SystemNotification")
                    mock_wav.assert_called_once_with(wav_file)

                    player._play_now(f"file:{mp3_file}", "SystemExclamation")
                    mock_mci.assert_called_once_with(mp3_file)

                    mock_play_alias.reset_mock()
                    player._play_now(f"file:{missing_file}", "SystemExclamation")
                    mock_play_alias.assert_called_once_with("SystemExclamation")
                    self.assertGreaterEqual(mock_stop.call_count, 4)
            finally:
                player.shutdown()

    def test_open_file_name_struct_size(self):
        expected = 152 if ctypes.sizeof(ctypes.c_void_p) == 8 else 88
        self.assertEqual(ctypes.sizeof(focus_time_tray._OPENFILENAMEW), expected)


class TestSharpUIAndAboutMenu(unittest.TestCase):
    def test_format_menu_header_all_states(self):
        timer = FocusTimer(focus_minutes=25, break_minutes=5)
        self.assertEqual(timer.format_menu_header(), "Focus Ready  —  25:00")

        timer.start()
        timer.tick()
        self.assertEqual(timer.format_menu_header(), "Focusing  —  24:59")

        timer.time_left = 0
        timer.tick()
        self.assertEqual(timer.format_menu_header(), "Break Ready  —  05:00")

        timer.start()
        timer.tick()
        self.assertEqual(timer.format_menu_header(), "On Break  —  04:59")

    def test_manifest_declares_per_monitor_v2_dpi_awareness(self):
        manifest_path = Path(__file__).resolve().parents[1] / "FocusTime.manifest"
        self.assertTrue(manifest_path.is_file())
        content = manifest_path.read_text(encoding="utf-8")
        self.assertIn("PerMonitorV2", content)
        self.assertIn("Microsoft.Windows.Common-Controls", content)

    def test_render_menu_icons_and_flyout_ring(self):
        import focus_ui

        kinds = (
            "focus",
            "running",
            "break",
            "panel",
            "play",
            "play_break",
            "reset",
            "stop",
            "timer",
            "bell",
            "folder",
            "audio",
            "info",
            "quit",
        )
        for dark in (True, False):
            palette = focus_ui.get_ui_palette(dark)
            self.assertEqual(palette.dark, dark)
            for kind in kinds:
                img = focus_ui.render_menu_icon(kind, size=24, dark_mode=dark)
                self.assertEqual(img.size, (24, 24))
                self.assertEqual(img.mode, "RGBA")

            ring = focus_ui.render_flyout_ring(15 * 60, 25 * 60, False, True, size=180, dark_mode=dark)
            self.assertEqual(ring.size, (180, 180))
            self.assertEqual(ring.mode, "RGBA")

            if sys.platform == "win32":
                hbmp = focus_ui.pil_image_to_hbitmap(
                    focus_ui.render_menu_icon("info", size=20, dark_mode=dark)
                )
                self.assertIsNotNone(hbmp)
                self.assertGreater(hbmp, 0)
                focus_ui.delete_hbitmap(hbmp)

    def test_tray_menu_contains_about_and_panel_and_triggers_actions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = Path(tmpdir) / "config.json"
            app = focus_time_tray.FocusTrayApp(config_path=cfg)
            try:
                menu_items = list(app.icon.menu.items)
                texts = [item.text for item in menu_items if item is not focus_time_tray.pystray.Menu.SEPARATOR]
                self.assertIn("Open Focus Panel", texts)
                self.assertIn("About Focus Time!", texts)
                self.assertIn("Quit", texts)

                about_item = next(
                    item for item in menu_items
                    if item is not focus_time_tray.pystray.Menu.SEPARATOR and item.text == "About Focus Time!"
                )
                self.assertEqual(app._resolve_menu_icon(about_item), "info")

                with mock.patch.object(app.ui, "show_about") as mock_about, mock.patch.object(
                    app.ui, "toggle_flyout"
                ) as mock_panel:
                    app._on_about(app.icon, about_item)
                    mock_about.assert_called_once()

                    panel_item = next(
                        item for item in menu_items
                        if item is not focus_time_tray.pystray.Menu.SEPARATOR and item.text == "Open Focus Panel"
                    )
                    self.assertEqual(app._resolve_menu_icon(panel_item), "panel")
                    app._on_open_panel(app.icon, panel_item)
                    mock_panel.assert_called_once()

                state = app._build_ui_state()
                self.assertEqual(state.version, APP_VERSION)
            finally:
                app.ui.shutdown()
                app.audio_player.shutdown()

    def test_brand_logo_icon_and_about_wordmark_rendering(self):
        import focus_ui

        main_logo_path = focus_ui.get_asset_path(focus_ui.MAIN_LOGO_FILENAME)
        text_logo_path = focus_ui.get_asset_path(focus_ui.TEXT_LOGO_FILENAME)
        self.assertTrue(main_logo_path.is_file())
        self.assertTrue(text_logo_path.is_file())

        # App icon matches assets/main-logo.png and is used for Focus idle tray icon
        brand_icon = focus_ui.render_app_logo_icon(size=64)
        self.assertIsNotNone(brand_icon)
        self.assertEqual(brand_icon.size, (64, 64))
        self.assertEqual(brand_icon.mode, "RGBA")
        # Center of concentric ring logo is crisp white
        center_r, center_g, center_b, center_a = brand_icon.getpixel((32, 32))
        self.assertGreater(center_a, 240)
        self.assertGreater(center_r, 230)
        self.assertGreater(center_g, 230)
        self.assertGreater(center_b, 230)

        tray_idle = render_tray_icon(25 * 60, 25 * 60, False, False, size=64)
        self.assertEqual(tray_idle.tobytes(), brand_icon.tobytes())

        # About wordmark renders text.png cropped tightly and adapts dark lettering in dark mode
        light_wm = focus_ui.render_about_wordmark(max_width=230, max_height=74, dark_mode=False)
        dark_wm = focus_ui.render_about_wordmark(max_width=230, max_height=74, dark_mode=True)
        self.assertIsNotNone(light_wm)
        self.assertIsNotNone(dark_wm)
        self.assertEqual(light_wm.size, dark_wm.size)
        self.assertLessEqual(light_wm.width, 230)
        self.assertLessEqual(light_wm.height, 74)
        self.assertGreater(light_wm.width, light_wm.height * 2)
        self.assertNotEqual(light_wm.tobytes(), dark_wm.tobytes())

        # Missing asset paths degrade cleanly to None
        missing = Path(__file__).resolve().parent / "__does_not_exist__.png"
        self.assertIsNone(focus_ui.render_app_logo_icon(size=32, asset_path=missing))
        self.assertIsNone(focus_ui.render_about_wordmark(asset_path=missing))

        # PyInstaller build script bundles both logo assets
        build_script = (Path(__file__).resolve().parents[1] / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("main-logo.png", build_script)
        self.assertIn("text.png", build_script)
        self.assertIn("--add-data", build_script)


if __name__ == "__main__":
    unittest.main()
