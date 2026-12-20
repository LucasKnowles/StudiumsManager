"""Startpunkt: python -m studienmanager [--browser] [--check] [--sync] [--port N]"""
from __future__ import annotations

import argparse
import sys
import time
import webbrowser

from . import __version__


def _lernset_uebernehmen() -> None:
    """Beim ersten Start Lernsets und Fortschritt des alten Lernset-Programms übernehmen (nur kopieren)."""
    import os
    import plistlib
    from .lernen.store import migrate_from_old_lernset
    from .store import data_dir
    candidates = []
    plist = os.path.expanduser("~/Library/LaunchAgents/de.lernset.erinnerung.plist")
    try:
        with open(plist, "rb") as fh:
            wd = plistlib.load(fh).get("WorkingDirectory")
        if wd:
            candidates.append(os.path.join(wd, "Lernsets"))
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    candidates.append(os.path.expanduser("~/Desktop/AITest/Lernset-Programm/Lernsets"))
    try:
        done = migrate_from_old_lernset(data_dir(), old_sets_dirs=candidates)
    except Exception as exc:  # noqa: BLE001
        print("Lernset-Übernahme fehlgeschlagen:", exc)
        return
    if done:
        print("Aus dem Lernset-Programm übernommen:", ", ".join(done))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="studienmanager", description="Studiums-Manager")
    parser.add_argument("--browser", action="store_true", help="im Standardbrowser statt im eigenen Fenster öffnen")
    parser.add_argument("--port", type=int, default=0, help="fester Port für den lokalen Server")
    parser.add_argument("--check", action="store_true",
                        help="fällige Erinnerungen verschicken und veraltete Kalender abrufen (für den Hintergrund)")
    parser.add_argument("--sync", action="store_true", help="alle Kalender-Abos jetzt abrufen")
    parser.add_argument("--version", action="version", version=f"Studiums-Manager {__version__}")
    args = parser.parse_args(argv)

    from .app import App, start_background_loop
    _lernset_uebernehmen()
    app = App()

    if args.sync:
        for r in app.sync_all():
            print(f"{r['name']}: {r['message']}")
        if app.moodle_state()["connected"]:
            print("Moodle:", app.moodle_sync()["message"])
        return 0
    if args.check:
        app.sync_all(only_stale=True)
        app.moodle_sync(only_stale=True)
        mails = app.mail_check_new()
        sent = app.check_and_notify() + app.lernen_check()
        print(time.strftime("%Y-%m-%d %H:%M"), "–", "; ".join(sent + [f"Mail: {m}" for m in mails]) or "nichts fällig")
        return 0

    from .server import start_server
    httpd, url = start_server(app, args.port)
    start_background_loop(app)

    if not args.browser:
        try:
            import webview  # pywebview
        except ImportError:
            print("pywebview ist nicht installiert – der Studiums-Manager öffnet sich im Browser.")
        else:
            webview.create_window("Studiums-Manager", url, width=1320, height=880, min_size=(960, 640),
                                  background_color="#F4F3EE", text_select=True)
            webview.start()
            httpd.shutdown()
            return 0

    print(f"Studiums-Manager läuft unter {url}  (Beenden mit Strg+C)")
    webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
