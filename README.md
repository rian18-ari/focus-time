# Focus Time!

![Focus Time! logo](assets/main-logo-with-text.png)

[![Version](https://img.shields.io/badge/version-1.2.1-4361EE)](CHANGELOG.md)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0078D4)](#download--cara-pakai-windows)
[![License](https://img.shields.io/badge/license-MIT-10B981)](LICENSE)

Aplikasi timer Pomodoro ringan yang berjalan di **Windows System Tray** untuk membantu menjaga ritme kerja fokus dan istirahat tanpa mengganggu layar kerja.

> **Catatan:** Rilis saat ini berfokus pada versi **Windows** (`windows/`). File awal untuk GNOME Shell Extension (`extension.js`, `metadata.json`, `stylesheet.css`) juga berada di root repository dan akan dirapikan pada tahap berikutnya.

## Fitur Utama (Windows)

- **Berjalan di System Tray (Tajam HiDPI & Dark/Light Mode)**: Mendukung Per-Monitor V2 DPI awareness sehingga ikon tray dan menu expand tampil tajam di skala layar 125%–200%+, lengkap dengan tema gelap/terang otomatis mengikuti Windows dan ikon menu vector-style.
- **Quick Control Panel (Klik Kiri)**: Klik kiri ikon di system tray untuk membuka panel ringkas bergaya Windows 11 dengan cincin progres real-time, tombol Start/Reset, pilihan durasi cepat, dan toggle Sound/Notify/Startup.
- **Menu About & Info Versi**: Tersedia menu **About Focus Time!** di system tray dan panel cepat untuk melihat versi aplikasi, preset aktif, lisensi, dan tautan repository.
- **Siklus Fokus & Istirahat Otomatis**: Berpindah otomatis ke mode siap istirahat setelah sesi fokus selesai, dan sebaliknya.
- **Pilihan Durasi Fleksibel**:
  - Fokus: `15`, `25` (default), `45`, `60` menit
  - Istirahat: `5` (default), `10`, `15` menit
- **Alarm & Notifikasi Kustom**: Menampilkan notifikasi Windows dan memutar alarm saat sesi fokus atau istirahat selesai — bisa memilih audio bawaan Windows (`Alarm 01–04`, `Ring 01`, `Chimes`, `Notify`, `Tada`, default sistem) **atau memilih file audio lokal** dari perangkat (`.wav`, `.mp3`, `.wma`, `.m4a`, `.aac`, `.flac`).
- **Kontrol Audio Lengkap & Tersimpan Otomatis**: Tersedia preview audio (`Test Audio`), tombol `Stop Audio`, toggle nyala/mati suara & notifikasi, serta penyimpanan pengaturan otomatis di `%APPDATA%\FocusTime\config.json`.
- **Start with Windows**: Opsi auto-start langsung dari menu klik-kanan tray (melalui `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`).
- **Single Instance**: Mencegah aplikasi terbuka lebih dari satu kali secara bersamaan.
- **Portable `.exe`**: Tidak perlu instalasi Python untuk menjalankan file hasil rilis.

## Download & Cara Pakai (Windows)

1. Buka halaman **[GitHub Releases](https://github.com/rian18-ari/focus-time/releases)** dan unduh **`FocusTime.exe`** dari rilis terbaru.
2. Simpan `FocusTime.exe` di folder pilihan Anda (misalnya `C:\Apps\FocusTime\FocusTime.exe`).
3. Jalankan `FocusTime.exe` — ikon **Focus Time!** akan muncul di Windows System Tray (pojok kanan bawah).
4. **Klik kiri** ikon di System Tray untuk membuka **Quick Control Panel** (cincin progres, Start/Reset, pilihan durasi & toggle cepat).
5. **Klik kanan** ikon di System Tray untuk:
   - Membuka **Open Focus Panel**, memulai sesi (**Start Focus** / **Start Break**), mengatur ulang timer (**Reset Timer**), atau menghentikan alarm (**Stop Audio**)
   - Mengubah durasi fokus atau istirahat (**Focus Duration** / **Break Duration**)
   - Mengatur **Alarm & Notification**: pilih suara bawaan perangkat atau **Browse Local Audio...** secara terpisah untuk *Focus Finished* dan *Break Finished*, tes audio, serta toggle suara/notifikasi
   - Mengaktifkan/menonaktifkan **Start with Windows**
   - Membuka **About Focus Time!** untuk melihat informasi & versi aplikasi

> **Catatan Windows SmartScreen:** Karena `FocusTime.exe` belum ditandatangani dengan sertifikat code-signing berbayar, Windows Defender SmartScreen mungkin menampilkan peringatan *"Windows protected your PC"* saat pertama kali dijalankan. Klik **More info** lalu **Run anyway** untuk melanjutkan. Anda juga dapat memverifikasi integritas file menggunakan `SHA256SUMS.txt` yang tersedia di halaman Release, atau mem-build sendiri dari source code di bawah.

## Build dari Source Code

### Prasyarat
- Windows 10 / 11
- Python 3.10 atau lebih baru

### Build & Install Otomatis (termasuk Start Menu & Auto-Start)
Jalankan salah satu perintah berikut:

```bat
windows\build_and_install.bat
```

atau via PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\build.ps1
```

### Build Executable Saja (tanpa install ke sistem)
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\build.ps1 -BuildOnly
```

Hasil build akan tersedia di `windows\dist\FocusTime.exe`.

### Menjalankan Unit Test
```powershell
python -m unittest discover -s windows\tests -v
```

## Struktur Proyek

```text
focus-time/
├── .github/workflows/
│   └── windows-release.yml   # CI test & otomatis build/publish GitHub Release saat push tag v*
├── windows/
│   ├── focus_time_tray.py    # Aplikasi utama Windows System Tray
│   ├── focus_ui.py           # HiDPI/Dark-Mode tray menu, Quick Panel flyout & About dialog
│   ├── FocusTime.manifest    # Windows manifest (Per-Monitor V2 HiDPI & Common Controls v6)
│   ├── requirements.txt      # Dependensi Python (pystray, Pillow)
│   ├── build.ps1             # Script build & instalasi Windows
│   ├── build_and_install.bat # Launcher klik-dua-kali untuk build.ps1
│   └── tests/
│       └── test_timer.py     # Unit test timer, ikon, UI HiDPI, audio, dan helper startup Windows
├── extension.js              # GNOME Shell extension (tahap awal)
├── metadata.json             # Metadata GNOME Shell extension
├── stylesheet.css            # Styling GNOME Shell extension
├── CHANGELOG.md
├── LICENSE
└── README.md
```

## Lisensi

Proyek ini dirilis di bawah lisensi [MIT](LICENSE).
