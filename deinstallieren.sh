#!/bin/sh
# Deinstalliert den Studiums-Manager vollständig (Linux). Vorher wird gefragt,
# ob deine Lernsets behalten oder gelöscht werden sollen.
DIR="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HOME" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 fehlt, z. B.: sudo apt install python3"
  exit 1
fi
exec python3 "$DIR/deinstallieren.py" "$@"
