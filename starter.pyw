"""Startet den Studiums-Manager ohne Terminalfenster.

Wird von der Mac-App, der Windows-Verknüpfung und dem Linux-Menüeintrag aufgerufen,
die installieren.py anlegt (immer mit dem Python aus .venv). Hat sich requirements.txt
geändert (z. B. nach einem Update), werden die Pakete vorher still nachinstalliert.
"""
import os
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
REQ = os.path.join(ROOT, "requirements.txt")
STAMP = os.path.join(ROOT, ".venv", ".requirements")


def _pakete_aktualisieren() -> None:
    try:
        with open(REQ, encoding="utf-8") as fh:
            wanted = fh.read()
        have = open(STAMP, encoding="utf-8").read() if os.path.exists(STAMP) else None
    except OSError:
        return
    if have == wanted or os.path.dirname(os.path.dirname(os.path.abspath(sys.executable))) != os.path.join(ROOT, ".venv"):
        return
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", REQ],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode == 0:
        with open(STAMP, "w", encoding="utf-8") as fh:
            fh.write(wanted)


def _protokoll():
    """Ohne Terminal (Windows: pythonw, Linux: Menüeintrag) Ausgaben und Fehler in eine Datei schreiben.

    macOS leitet die Ausgabe schon in der App nach ~/Library/Logs um.
    """
    if sys.platform == "darwin" or (sys.stdout is not None and sys.stdout.isatty()):
        return None
    try:
        from studienmanager.store import data_dir
        path = os.path.join(data_dir(), "programm.log")
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            os.replace(path, path + ".alt")
        fh = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return None
    sys.stdout = sys.stderr = fh
    return path


def _fehler_zeigen(text: str) -> None:
    """Meldet einen Startfehler sichtbar – ohne Terminal sähe man sonst gar nichts."""
    titel = "Studiums-Manager konnte nicht starten"
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, titel, 0x10)
        elif sys.platform == "darwin":
            esc = text.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'display alert "{titel}" message "{esc}" as critical'], timeout=300)
        else:
            for cmd in (["zenity", "--error", "--no-markup", f"--title={titel}", f"--text={text}"],
                        ["kdialog", "--title", titel, "--error", text],
                        ["notify-send", "-u", "critical", titel, text]):
                try:
                    subprocess.run(cmd, timeout=300)
                    break
                except (OSError, subprocess.SubprocessError):
                    continue
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    log = _protokoll()
    try:
        if "--check" not in sys.argv:
            _pakete_aktualisieren()
        from studienmanager.__main__ import main
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
        if "--check" not in sys.argv:
            letzte = traceback.format_exc().strip().splitlines()[-1]
            _fehler_zeigen(f"{letzte}\n\nDetails im Protokoll: {log}" if log else letzte)
        sys.exit(1)
