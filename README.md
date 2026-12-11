# Focus Time!

Aplikasi timer Pomodoro ringan yang berjalan di **Windows System Tray** untuk membantu menjaga ritme kerja fokus dan istirahat tanpa mengganggu layar kerja.

> **Catatan:** Rilis saat ini berfokus pada versi **Windows** (`windows/`). File awal untuk GNOME Shell Extension (`extension.js`, `metadata.json`, `stylesheet.css`) juga berada di root repository dan akan dirapikan pada tahap berikutnya.

## Fitur Utama (Windows)

- **Berjalan di System Tray**: Ringan, tanpa jendela yang mengganggu, lengkap dengan ikon progres dan sisa menit secara real-time.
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
4. Klik kanan ikon di System Tray untuk:
   - Memulai sesi (**Start Focus** / **Start Break**)
   - Mengatur ulang timer (**Reset**) atau menghentikan alarm (**Stop Audio**)
   - Mengubah durasi fokus atau istirahat
   - Mengatur **Alarm & Notification**: pilih suara bawaan perangkat atau **Browse Local Audio...** secara terpisah untuk *Focus Finished* dan *Break Finished*, tes audio, serta toggle suara/notifikasi
   - Mengaktifkan/menonaktifkan **Start with Windows**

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
│   ├── requirements.txt      # Dependensi Python (pystray, Pillow)
│   ├── build.ps1             # Script build & instalasi Windows
│   ├── build_and_install.bat # Launcher klik-dua-kali untuk build.ps1
│   └── tests/
│       └── test_timer.py     # Unit test timer, ikon, dan helper startup Windows
├── extension.js              # GNOME Shell extension (tahap awal)
├── metadata.json             # Metadata GNOME Shell extension
├── stylesheet.css            # Styling GNOME Shell extension
├── CHANGELOG.md
├── LICENSE
└── README.md
```

## Lisensi

Proyek ini dirilis di bawah lisensi [MIT](LICENSE).
