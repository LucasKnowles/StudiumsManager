#!/bin/bash
# Doppelklick deinstalliert den Studiums-Manager vollständig (macOS). Vorher wird gefragt,
# ob deine Lernsets behalten oder gelöscht werden sollen.
DIR="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HOME" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 fehlt. Bitte von https://www.python.org/downloads/ installieren und dann erneut doppelklicken."
  exit 1
fi
exec python3 "$DIR/deinstallieren.py" "$@"
