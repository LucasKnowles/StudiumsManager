#!/usr/bin/env python3
"""Installiert den Studiums-Manager für den aktuellen Benutzer (macOS, Windows, Linux).

1. legt im Programmordner eine eigene Python-Umgebung (.venv) an und installiert die Pakete
2. legt einen Starter ohne Terminalfenster an:
   - macOS:   ~/Applications/Studiums-Manager.app (auch im Launchpad und per Spotlight)
   - Windows: Verknüpfung im Startmenü und auf dem Desktop
   - Linux:   Eintrag im Anwendungsmenü (~/.local/share/applications)
3. startet das Programm

Aufruf: python3 installieren.py            installieren oder aktualisieren
        python3 installieren.py --entfernen Starter wieder entfernen (Daten bleiben)
        Vollständig deinstallieren (mit Daten und Programmordner): deinstallieren.py

Es wird nur im Programmordner und in den genannten Starter-Orten geschrieben, nichts mit
Administratorrechten. Wird der Programmordner verschoben, einfach erneut ausführen.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import venv

APP_NAME = "Studiums-Manager"
ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, ".venv")
WIN = os.name == "nt"
MAC = sys.platform == "darwin"
PY = os.path.join(VENV, "Scripts", "python.exe") if WIN else os.path.join(VENV, "bin", "python")
PYW = os.path.join(VENV, "Scripts", "pythonw.exe") if WIN else PY
REQ = os.path.join(ROOT, "requirements.txt")
STAMP = os.path.join(VENV, ".requirements")
STARTER = os.path.join(ROOT, "starter.pyw")
ASSETS = os.path.join(ROOT, "studienmanager", "assets")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def schritt(text: str) -> None:
    print(f"\n» {text}", flush=True)


# --- Python-Umgebung ---------------------------------------------------------------

def umgebung() -> None:
    if os.path.exists(PY):
        try:
            subprocess.run([PY, "-c", "import sys"], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            schritt("Die alte Python-Umgebung funktioniert nicht mehr (z. B. nach einem Python-Update) – lege sie neu an …")
            shutil.rmtree(VENV, ignore_errors=True)
    if not os.path.exists(PY):
        schritt("Lege die Python-Umgebung an …")
        # Unter Linux kommt die Fensterbibliothek (GTK, python3-gi) aus dem System.
        venv.EnvBuilder(with_pip=True, system_site_packages=not (WIN or MAC)).create(VENV)
    with open(REQ, encoding="utf-8") as fh:
        wanted = fh.read()
    have = open(STAMP, encoding="utf-8").read() if os.path.exists(STAMP) else None
    if have != wanted:
        schritt("Installiere die benötigten Pakete (einmalig, etwa eine Minute) …")
        subprocess.check_call([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "pip"])
        subprocess.check_call([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", REQ])
        with open(STAMP, "w", encoding="utf-8") as fh:
            fh.write(wanted)
    else:
        schritt("Pakete sind aktuell.")


# --- macOS ---------------------------------------------------------------------------

def mac_app_pfad() -> str:
    return os.path.expanduser(f"~/Applications/{APP_NAME}.app")


def mac_starter() -> str:
    app = mac_app_pfad()
    schritt(f"Lege die App an: {app}")
    shutil.rmtree(app, ignore_errors=True)
    macos, res = os.path.join(app, "Contents", "MacOS"), os.path.join(app, "Contents", "Resources")
    os.makedirs(macos)
    os.makedirs(res)
    shutil.copy(os.path.join(ASSETS, "icon.icns"), os.path.join(res, "icon.icns"))
    with open(os.path.join(app, "Contents", "Info.plist"), "wb") as fh:
        plistlib.dump({
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": "de.studiumsmanager.app",
            "CFBundleExecutable": "studiums-manager",
            "CFBundleIconFile": "icon.icns",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": _version(),
            "CFBundleVersion": _version(),
            "LSMinimumSystemVersion": "10.13",
            "NSHighResolutionCapable": True,
        }, fh)
    log = os.path.expanduser("~/Library/Logs/Studiums-Manager.log")
    script = f"""#!/bin/bash
# Startet den Studiums-Manager aus {ROOT}
ROOT={_sh(ROOT)}
if [ ! -x "$ROOT/.venv/bin/python" ] || [ ! -f "$ROOT/starter.pyw" ]; then
  osascript -e 'display alert "Studiums-Manager nicht gefunden" message "Der Programmordner wurde verschoben oder gelöscht. Führe im Programmordner Installieren.command erneut aus." as critical'
  exit 1
fi
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/starter.pyw" "$@" >>{_sh(log)} 2>&1
"""
    exe = os.path.join(macos, "studiums-manager")
    with open(exe, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(exe, 0o755)
    # Finder/Launchpad sofort Bescheid geben (sonst erscheint das Icon manchmal erst später)
    lsregister = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
                  "LaunchServices.framework/Support/lsregister")
    if os.path.exists(lsregister):
        subprocess.run([lsregister, "-f", app], capture_output=True)
    return app


def mac_entfernen() -> None:
    app = mac_app_pfad()
    if os.path.exists(app):
        shutil.rmtree(app)
        print("Entfernt:", app)


# --- Windows -------------------------------------------------------------------------

def win_verknuepfungen() -> list[str]:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return [os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", f"{APP_NAME}.lnk"),
            os.path.join(_desktop(), f"{APP_NAME}.lnk")]


def win_starter() -> str:
    links = win_verknuepfungen()
    schritt("Lege Verknüpfungen im Startmenü und auf dem Desktop an …")
    q = lambda s: "'" + s.replace("'", "''") + "'"  # PowerShell-String
    ps = ["$s = New-Object -ComObject WScript.Shell"]
    for link in links:
        os.makedirs(os.path.dirname(link), exist_ok=True)
        ps += [f"$l = $s.CreateShortcut({q(link)})",
               f"$l.TargetPath = {q(PYW)}",
               f"$l.Arguments = {q(chr(34) + STARTER + chr(34))}",
               f"$l.WorkingDirectory = {q(ROOT)}",
               f"$l.IconLocation = {q(os.path.join(ASSETS, 'icon.ico'))}",
               f"$l.Description = {q('Studium an einem Ort: Kalender, Module, E-Mail, Lernsets')}",
               "$l.Save()"]
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "; ".join(ps)],
                   check=True, creationflags=NO_WINDOW)
    return links[0]


def win_entfernen() -> None:
    for link in win_verknuepfungen():
        if os.path.exists(link):
            os.remove(link)
            print("Entfernt:", link)


def _desktop() -> str:
    if WIN:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                               capture_output=True, text=True, creationflags=NO_WINDOW)
            if r.stdout.strip():
                return r.stdout.strip()
        except OSError:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


# --- Linux ---------------------------------------------------------------------------

def linux_desktop_datei() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "applications", "studiums-manager.desktop")


def linux_starter() -> str:
    path = linux_desktop_datei()
    schritt(f"Lege den Eintrag im Anwendungsmenü an: {path}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    esc = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("[Desktop Entry]\nType=Application\n"
                 f"Name={APP_NAME}\nComment=Kalender, Module, E-Mail und Lernsets fürs Studium\n"
                 f"Exec={esc(PY)} {esc(STARTER)}\nPath={ROOT}\n"
                 f"Icon={os.path.join(ASSETS, 'icon.png')}\nTerminal=false\n"
                 "Categories=Education;Office;\nStartupNotify=true\nStartupWMClass=studiums-manager\n")
    os.chmod(path, 0o755)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", os.path.dirname(path)], capture_output=True)
    try:
        subprocess.run([PY, "-c", "import gi; gi.require_version('Gtk', '3.0')\n"
                        "try: gi.require_version('WebKit2', '4.1')\nexcept ValueError: gi.require_version('WebKit2', '4.0')"],
                       check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        print("  Hinweis: Für ein eigenes Fenster braucht Linux GTK mit WebKit, z. B. unter Ubuntu/Debian:\n"
              "    sudo apt install python3-gi gir1.2-webkit2-4.1\n"
              "  Danach installieren.sh noch einmal ausführen. Bis dahin öffnet sich das Programm im Browser.")
    return path


def linux_entfernen() -> None:
    path = linux_desktop_datei()
    if os.path.exists(path):
        os.remove(path)
        print("Entfernt:", path)


# --- Hilfen --------------------------------------------------------------------------

def _version() -> str:
    with open(os.path.join(ROOT, "studienmanager", "__init__.py"), encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("__version__"):
                return line.split("=")[1].strip().strip("\"'")
    return "0"


def _sh(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def starten() -> None:
    if MAC:
        subprocess.Popen(["open", mac_app_pfad()])
    elif WIN:
        subprocess.Popen([PYW, STARTER], cwd=ROOT, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | NO_WINDOW)
    else:
        subprocess.Popen([PY, STARTER], cwd=ROOT, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    if sys.version_info < (3, 9):
        print(f"Der Studiums-Manager braucht Python 3.9 oder neuer (gefunden: {sys.version.split()[0]}).")
        print("Download: https://www.python.org/downloads/")
        return 1
    if "--entfernen" in sys.argv:
        (mac_entfernen if MAC else win_entfernen if WIN else linux_entfernen)()
        print("Starter entfernt. Deine Daten und der Programmordner bleiben erhalten.")
        return 0
    print(f"{APP_NAME} {_version()} – Installation in {ROOT}")
    try:
        umgebung()
        where = mac_starter() if MAC else win_starter() if WIN else linux_starter()
    except subprocess.CalledProcessError as exc:
        print(f"\nDas hat nicht geklappt ({exc}). Ist eine Internetverbindung da? Dann bitte erneut versuchen.")
        return 1
    print(f"\nFertig. Ab jetzt startest du den {APP_NAME} über:")
    if MAC:
        print("  das Launchpad, Spotlight (⌘ Leertaste, „Studiums“) oder ~/Applications.")
        print("  Tipp: Nach dem Start im Dock Rechtsklick → Optionen → Im Dock behalten.")
    elif WIN:
        print("  das Startmenü oder die Verknüpfung auf dem Desktop.")
    else:
        print("  das Anwendungsmenü (Studiums-Manager).")
    print(f"  ({where})")
    if "--nicht-starten" not in sys.argv:
        starten()
    return 0


if __name__ == "__main__":
    sys.exit(main())
