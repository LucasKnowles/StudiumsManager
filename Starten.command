#!/bin/bash
# Doppelklick startet den Studiums-Manager (macOS)
cd "$(dirname "$0")" && exec python3 starten.py "$@"
