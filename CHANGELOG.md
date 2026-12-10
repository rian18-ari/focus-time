# Changelog

Semua perubahan penting pada proyek ini akan didokumentasikan di file ini.

## [1.0.0] - 2026-12-10

### Added
- Rilis perdana **Focus Time! untuk Windows** sebagai aplikasi System Tray portable (`FocusTime.exe`).
- Timer Pomodoro dengan pilihan durasi fokus (`15`, `25`, `45`, `60` menit) dan istirahat (`5`, `10`, `15` menit).
- Ikon System Tray dinamis dengan cincin progres dan sisa menit saat timer berjalan.
- Notifikasi Windows dan suara sistem saat sesi fokus atau istirahat selesai.
- Opsi **Start with Windows** langsung dari menu klik-kanan tray serta proteksi single-instance.
- Script build Windows (`windows/build.ps1` dengan opsi `-BuildOnly` dan `windows/build_and_install.bat`).
- Unit test otomatis (`windows/tests/test_timer.py`) dan workflow GitHub Actions untuk CI & rilis Windows otomatis.
