"""Startet den Studiums-Manager ohne Terminalfenster.

Wird von der Mac-App, der Windows-Verknüpfung und dem Linux-Menüeintrag aufgerufen,
die installieren.py anlegt (immer mit dem Python aus .venv). Hat sich requirements.txt
geändert (z. B. nach einem Update), werden die Pakete vorher still nachinstalliert.
"""
import os
import subprocess
import sys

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


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    if "--check" not in sys.argv:
        _pakete_aktualisieren()
    from studienmanager.__main__ import main
    sys.exit(main(sys.argv[1:]))
