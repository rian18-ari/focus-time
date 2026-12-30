# Changelog

Semua perubahan penting pada proyek ini akan didokumentasikan di file ini.

## [1.2.1] - 2026-12-15

### Changed
- Menggunakan aset logo kustom **Focus Time!** untuk ikon aplikasi Windows, ikon System Tray (saat idle), ikon menu Fokus, serta wordmark teks pada jendela **About Focus Time!** (dengan penyesuaian warna otomatis untuk tema gelap/terang).
- Menyertakan aset logo pada proses build PyInstaller (`windows/build.ps1`) dan menambahkan logo pada `README.md`.

## [1.2.0] - 2026-12-14

### Added
- **Per-Monitor V2 HiDPI Awareness** (melalui Windows Application Manifest `windows/FocusTime.manifest` dan runtime DPI API) sehingga menu expand system tray, ikon tray, file picker, dan dialog tampil tajam tanpa blur/pecah pada skala layar 125%–200%+.
- **Dukungan Tema Gelap/Terang Windows 10/11** (`uxtheme` native dark/light menu) serta **ikon menu custom HiDPI** anti-aliased (menggantikan glyph emoji monokrom GDI pada menu klik kanan).
- **Quick Control Panel (Flyout)** bergaya Windows 11 saat klik kiri ikon tray (atau via menu **Open Focus Panel**), lengkap dengan cincin progres anti-aliased, tombol Start/Reset, pill pilihan durasi cepat, dan toggle Sound/Notify/Startup.
- Menu **About Focus Time!** dengan jendela informasi aplikasi yang menampilkan **versi aplikasi**, ringkasan preset aktif, lisensi, dan tautan repository.

## [1.1.0] - 2026-12-10

### Added
- Submenu **Alarm & Notification** pada Windows System Tray dengan pengaturan audio terpisah untuk **Focus Finished Audio** dan **Break Finished Audio**.
- Pilihan audio bawaan perangkat Windows (`Alarm 01–04`, `Ring 01`, `Chimes`, `Notify`, `Tada`, serta default sistem).
- Fitur **Browse Local Audio...** menggunakan native Windows File Explorer untuk memilih file audio lokal (`.wav`, `.mp3`, `.wma`, `.m4a`, `.aac`, `.flac`, `.mid`).
- Tombol **Test Focus Audio**, **Test Break Audio**, **Stop Audio**, serta toggle **Sound Enabled** dan **Notification Enabled**.
- Penyimpanan pengaturan durasi dan audio otomatis di `%APPDATA%\FocusTime\config.json`.

## [1.0.0] - 2026-12-10

### Added
- Rilis perdana **Focus Time! untuk Windows** sebagai aplikasi System Tray portable (`FocusTime.exe`).
- Timer Pomodoro dengan pilihan durasi fokus (`15`, `25`, `45`, `60` menit) dan istirahat (`5`, `10`, `15` menit).
- Ikon System Tray dinamis dengan cincin progres dan sisa menit saat timer berjalan.
- Notifikasi Windows dan suara sistem saat sesi fokus atau istirahat selesai.
- Opsi **Start with Windows** langsung dari menu klik-kanan tray serta proteksi single-instance.
- Script build Windows (`windows/build.ps1` dengan opsi `-BuildOnly` dan `windows/build_and_install.bat`).
- Unit test otomatis (`windows/tests/test_timer.py`) dan workflow GitHub Actions untuk CI & rilis Windows otomatis.
