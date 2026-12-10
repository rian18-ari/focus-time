@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
set EXIT_CODE=%ERRORLEVEL%
echo.
if %EXIT_CODE% neq 0 (
    echo Build gagal dengan kode error %EXIT_CODE%.
) else (
    echo Selesai! Focus Time! sudah terpasang dan siap auto-start saat laptop menyala.
)
pause
exit /b %EXIT_CODE%
