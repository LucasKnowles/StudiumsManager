@echo off
rem Doppelklick installiert den Studiums-Manager (Windows). Danach startest du ihn ueber das Startmenue.
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 installieren.py %*
) else (
  python --version >nul 2>nul
  if errorlevel 1 (
    echo Python 3 fehlt. Bitte von https://www.python.org/downloads/ installieren
    echo und dabei "Add python.exe to PATH" anhaken. Dann erneut doppelklicken.
    start "" https://www.python.org/downloads/
    pause
    exit /b 1
  )
  python installieren.py %*
)
echo.
pause
