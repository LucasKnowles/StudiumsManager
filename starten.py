#!/usr/bin/env python3
"""Startet den Studiums-Manager. Legt beim ersten Mal eine eigene Python-Umgebung (.venv) an.

Aufruf: python3 starten.py [--browser] [weitere Optionen von python -m studienmanager]
"""
import os
import subprocess
import sys
import venv

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, ".venv")
PY = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
REQ = os.path.join(ROOT, "requirements.txt")
STAMP = os.path.join(VENV, ".requirements")


def main() -> int:
    if sys.version_info < (3, 9):
        print("Der Studiums-Manager braucht Python 3.9 oder neuer.")
        return 1
    if not os.path.exists(PY):
        print("Erster Start: richte die Python-Umgebung ein …")
        venv.EnvBuilder(with_pip=True).create(VENV)
    with open(REQ, encoding="utf-8") as fh:
        wanted = fh.read()
    have = open(STAMP, encoding="utf-8").read() if os.path.exists(STAMP) else None
    if have != wanted:
        print("Installiere benötigte Pakete …")
        subprocess.check_call([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", REQ])
        with open(STAMP, "w", encoding="utf-8") as fh:
            fh.write(wanted)
    return subprocess.call([PY, "-m", "studienmanager", *sys.argv[1:]], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
