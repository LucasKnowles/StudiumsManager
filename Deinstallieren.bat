@echo off
rem Doppelklick deinstalliert den Studiums-Manager vollstaendig (Windows). Vorher wird gefragt,
rem ob deine Lernsets behalten oder geloescht werden sollen.
chcp 65001 >nul
set "SM_DIR=%~dp0"
rem Nicht im Programmordner stehen, sonst laesst Windows ihn nicht loeschen.
cd /d "%USERPROFILE%"
where py >nul 2>nul
if %errorlevel%==0 (
  set "SM_PY=py -3"
) else (
  python --version >nul 2>nul
  if errorlevel 1 (
    echo Python 3 fehlt. Bitte von https://www.python.org/downloads/ installieren.
    pause
    exit /b 1
  )
  set "SM_PY=python"
)
rem Alles in einer Zeile: Die .bat wird waehrenddessen geloescht und darf danach nicht weiterlesen.
%SM_PY% "%SM_DIR%deinstallieren.py" %* & exit /b
