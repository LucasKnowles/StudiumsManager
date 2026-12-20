#!/bin/bash
# Doppelklick installiert den Studiums-Manager (macOS). Danach startest du ihn über das Launchpad.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 fehlt. Bitte von https://www.python.org/downloads/ installieren und dann erneut doppelklicken."
  open "https://www.python.org/downloads/"
  exit 1
fi
python3 installieren.py "$@"
echo
echo "Dieses Fenster kannst du jetzt schließen."
