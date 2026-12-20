#!/bin/sh
# Installiert den Studiums-Manager (Linux). Danach steht er im Anwendungsmenü.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 fehlt, z. B.: sudo apt install python3 python3-venv"
  exit 1
fi
if ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
  echo "Das Python-Modul venv fehlt, z. B.: sudo apt install python3-venv"
  exit 1
fi
exec python3 installieren.py "$@"
