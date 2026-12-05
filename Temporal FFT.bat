@echo off
cd /d "%~dp0"
set "APP=%~dp0temporal_app.py"

rem 1. The Python this was built with.
if exist "C:\Python314\pythonw.exe" (
  start "" "C:\Python314\pythonw.exe" "%APP%"
  exit /b 0
)

rem 2. The Python launcher from python.org.
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw -3 "%APP%"
  exit /b 0
)

rem 3. Any pythonw on PATH.
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw "%APP%"
  exit /b 0
)

echo Python 3 was not found.
echo Install it from https://www.python.org/downloads/ and run:
echo   py -3 -m pip install opencv-python numpy pillow imageio-ffmpeg
pause
