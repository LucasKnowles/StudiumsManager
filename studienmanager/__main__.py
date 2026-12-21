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


def _icon(name: str) -> str:
    import os
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", name)


def _macos_name_and_icon() -> None:
    """Im Dock und in der Menüleiste „Studiums-Manager“ mit eigenem Icon statt „Python“ zeigen."""
    if sys.platform != "darwin":
        return
    try:
        from AppKit import NSApplication, NSImage  # kommt mit pywebview (pyobjc)
        from Foundation import NSBundle
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "Studiums-Manager"
        info["CFBundleDisplayName"] = "Studiums-Manager"
        image = NSImage.alloc().initWithContentsOfFile_(_icon("icon.icns"))
        if image:
            NSApplication.sharedApplication().setApplicationIconImage_(image)
    except Exception:  # noqa: BLE001 – nur Kosmetik
        pass


_SELBSTTEST = {"ok": False}


def _fenster_oeffnen(url: str, selbsttest: bool = False) -> bool:
    """Öffnet die Oberfläche im eigenen Fenster (pywebview). False, wenn das hier nicht geht."""
    import os
    from .store import data_dir
    if sys.platform.startswith("linux"):
        # WebKitGTK zeigt mit dem DMA-BUF-Renderer auf manchen Grafiktreibern und in VMs nur ein
        # leeres oder eingefrorenes Fenster (u. a. Ubuntu 24.04 mit NVIDIA oder VirtualBox).
        os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    try:
        import webview  # pywebview
    except ImportError:
        print("pywebview ist nicht installiert – der Studiums-Manager öffnet sich im Browser.")
        return False
    try:
        window = webview.create_window("Studiums-Manager", url, width=1320, height=880, min_size=(960, 640),
                                       background_color="#F4F3EE", text_select=True)
        _macos_name_and_icon()
        import inspect
        params = inspect.signature(webview.start).parameters
        extra: dict = {}
        if "icon" in params:
            # Windows (WinForms) kann nur .ico laden; ein PNG lässt dort das Fenster abstürzen.
            extra["icon"] = _icon("icon.ico" if os.name == "nt" else "icon.png")
        if "private_mode" in params and sys.platform != "darwin":
            # Im privaten Modus schaltet pywebview unter Linux localStorage ab – die Oberfläche
            # braucht es aber. Deshalb ein eigener, dauerhafter Speicherort im Datenordner
            # (Windows nutzt ihn ebenso; macOS ignoriert storage_path und bleibt privat).
            extra["private_mode"] = False
            extra["storage_path"] = os.path.join(data_dir(), "fenster")
        if selbsttest:
            extra["func"] = _selbsttest
            extra["args"] = (window,)
        webview.start(**extra)
    except Exception as exc:  # noqa: BLE001 – z. B. Linux ohne GTK/WebKit: dann im Browser
        print("Eigenes Fenster nicht möglich:", exc)
        return False
    return True


def _selbsttest(window) -> None:
    """Wartet, bis die Oberfläche den Kalender zeigt (oder 30 s vergangen sind), und schließt das Fenster."""
    ergebnis = "Oberfläche nicht geladen"
    for _ in range(60):
        time.sleep(0.5)
        try:
            text = window.evaluate_js("document.getElementById('main').innerText") or ""
        except Exception as exc:  # noqa: BLE001
            ergebnis = f"JavaScript-Fehler: {exc}"
            continue
        if "Heute" in text and "Lade" not in text[:20]:
            _SELBSTTEST["ok"] = True
            ergebnis = "Oberfläche geladen"
            break
    print("Selbsttest:", ergebnis, flush=True)
    window.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="studienmanager", description="Studiums-Manager")
    parser.add_argument("--browser", action="store_true", help="im Standardbrowser statt im eigenen Fenster öffnen")
    parser.add_argument("--port", type=int, default=0, help="fester Port für den lokalen Server")
    parser.add_argument("--check", action="store_true",
                        help="fällige Erinnerungen verschicken und veraltete Kalender abrufen (für den Hintergrund)")
    parser.add_argument("--sync", action="store_true", help="alle Kalender-Abos jetzt abrufen")
    parser.add_argument("--selbsttest", action="store_true",
                        help="Fenster öffnen, prüfen ob die Oberfläche lädt, wieder schließen (Exit-Code 0 = in Ordnung)")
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
        if _fenster_oeffnen(url, selbsttest=args.selbsttest):
            httpd.shutdown()
            return 0 if not args.selbsttest or _SELBSTTEST["ok"] else 1
        if args.selbsttest:
            httpd.shutdown()
            return 1

    print(f"Studiums-Manager läuft unter {url}  (Beenden mit Strg+C)")
    webbrowser.open(url)
    # Ohne Terminal (über den Starter geöffnet) beendet sich das Programm, wenn 15 Minuten
    # lang kein Browser-Tab mehr nachgefragt hat – sonst liefe es unsichtbar weiter.
    headless = not (sys.stdin and sys.stdin.isatty())
    try:
        while True:
            time.sleep(60)
            if headless and time.time() - httpd.last_request > 15 * 60:
                httpd.shutdown()
                return 0
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
