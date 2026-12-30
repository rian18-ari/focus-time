param(
    [switch]$SkipTests,
    [switch]$SkipInstallDeps,
    [switch]$BuildOnly,
    [switch]$NoAutoStart,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$BrandAssetsDir = Join-Path $RepoRoot "assets"
$MainLogoPng = Join-Path $BrandAssetsDir "main-logo.png"
$TextLogoPng = Join-Path $BrandAssetsDir "text.png"
$AppScript = Join-Path $ScriptDir "focus_time_tray.py"
$Requirements = Join-Path $ScriptDir "requirements.txt"
$TestsDir = Join-Path $ScriptDir "tests"
$AssetsDir = Join-Path $ScriptDir "build_assets"
$ManifestPath = Join-Path $ScriptDir "FocusTime.manifest"
$WorkDir = Join-Path $ScriptDir "build"
$DistDir = Join-Path $ScriptDir "dist"
$IconPath = Join-Path $AssetsDir "focus_time.ico"

$InstallDir = Join-Path $env:LOCALAPPDATA "FocusTime"
$BuiltExe = Join-Path $DistDir "FocusTime.exe"
$InstalledExe = Join-Path $InstallDir "FocusTime.exe"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenuDir "Focus Time!.lnk"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python tidak ditemukan di PATH. Install Python 3.10+ terlebih dahulu."
}

if (-not $BuildOnly) {
    Write-Host "[1/6] Menghentikan instance FocusTime yang sedang berjalan (jika ada)..." -ForegroundColor Cyan
    Get-Process -Name "FocusTime" -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 300
} else {
    Write-Host "[1/6] Mode -BuildOnly: melewati penghentian proses lokal." -ForegroundColor Yellow
}

if (-not $SkipInstallDeps) {
    Write-Host "[2/6] Menginstall dependensi (pystray, Pillow, pyinstaller)..." -ForegroundColor Cyan
    python -m pip install --upgrade -r $Requirements pyinstaller
    if ($LASTEXITCODE -ne 0) {
        throw "Gagal menginstall dependensi Python."
    }
} else {
    Write-Host "[2/6] Instalasi dependensi dilewati (-SkipInstallDeps)." -ForegroundColor Yellow
}

if (-not $SkipTests) {
    Write-Host "[3/6] Menjalankan unit test..." -ForegroundColor Cyan
    python -m unittest discover -s $TestsDir -v
    if ($LASTEXITCODE -ne 0) {
        throw "Unit test gagal. Build dibatalkan."
    }
} else {
    Write-Host "[3/6] Unit test dilewati (-SkipTests)." -ForegroundColor Yellow
}

Write-Host "[4/6] Membuat file icon aplikasi (.ico)..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
python $AppScript --export-icon $IconPath
if ($LASTEXITCODE -ne 0) {
    throw "Gagal mengekspor icon aplikasi."
}

$PyInstallerDataArgs = @()
foreach ($AssetFile in @($MainLogoPng, $TextLogoPng)) {
    if (-not (Test-Path $AssetFile)) {
        throw "File aset logo tidak ditemukan: $AssetFile"
    }
    $PyInstallerDataArgs += "--add-data"
    $PyInstallerDataArgs += "$AssetFile;assets"
}

Write-Host "[5/6] Mem-build FocusTime.exe dengan PyInstaller..." -ForegroundColor Cyan
python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --noconsole `
    --name "FocusTime" `
    --icon $IconPath `
    --manifest $ManifestPath `
    --paths $ScriptDir `
    --distpath $DistDir `
    --workpath $WorkDir `
    --specpath $WorkDir `
    --hidden-import pystray._win32 `
    --hidden-import PIL._tkinter_finder `
    @PyInstallerDataArgs `
    $AppScript
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build gagal."
}

if (-not (Test-Path $BuiltExe)) {
    throw "File hasil build tidak ditemukan di $BuiltExe"
}

if ($BuildOnly) {
    Write-Host "[6/6] Instalasi lokal dilewati (-BuildOnly)." -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Build selesai!" -ForegroundColor Green
    Write-Host "  - Executable (repo): $BuiltExe"
    exit 0
}

Write-Host "[6/6] Memasang aplikasi ke $InstallDir & mengatur shortcut/auto-start..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path $BuiltExe -Destination $InstalledExe -Force

# Buat shortcut di Start Menu Windows
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $InstalledExe
$Shortcut.WorkingDirectory = $InstallDir
$Shortcut.Description = "Focus Time! Pomodoro System Tray"
$Shortcut.IconLocation = "$InstalledExe,0"
$Shortcut.Save()

# Daftarkan ke Windows Startup (HKCU Run)
if (-not $NoAutoStart) {
    $RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (-not (Test-Path $RegPath)) {
        New-Item -Path $RegPath -Force | Out-Null
    }
    Set-ItemProperty -Path $RegPath -Name "FocusTime" -Value "`"$InstalledExe`""
    Write-Host "  -> Auto-start Windows AKTIF (HKCU\...\Run\FocusTime)" -ForegroundColor Green
} else {
    Write-Host "  -> Auto-start dilewati (-NoAutoStart)." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Build & instalasi selesai!" -ForegroundColor Green
Write-Host "  - Executable (repo):     $BuiltExe"
Write-Host "  - Executable (installed): $InstalledExe"
Write-Host "  - Start Menu Shortcut:   $ShortcutPath"

if (-not $NoLaunch) {
    Write-Host ""
    Write-Host "Menjalankan Focus Time! di System Tray..." -ForegroundColor Cyan
    Start-Process -FilePath $InstalledExe
}
