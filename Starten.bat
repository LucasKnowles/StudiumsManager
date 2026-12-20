@echo off
rem Doppelklick startet den Studiums-Manager (Windows)
cd /d "%~dp0"
where py >nul 2>nul && (py -3 starten.py %*) || (python starten.py %*)
if errorlevel 1 pause
