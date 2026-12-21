#!/usr/bin/env python3
"""Deinstalliert den Studiums-Manager vollständig für den aktuellen Benutzer (macOS, Windows, Linux).

Entfernt wird alles, was Installation und Programm angelegt haben (siehe DATENABLAGE.md):
  - die Hintergrund-Erinnerung (LaunchAgent, Aufgabenplanung bzw. systemd-Timer)
  - das Mail-Passwort im Schlüsselbund des Betriebssystems
  - die Starter (Mac-App, Verknüpfungen im Startmenü und auf dem Desktop, Linux-Menüeintrag)
  - den Datenordner mit Einstellungen, Kalender, Moodle-Schlüssel, Lernfortschritt und Protokollen
  - den Programmordner selbst (mit der Python-Umgebung .venv)

Vorher wird gefragt, ob die vorhandenen Lernsets (.LRNSET) gelöscht oder behalten werden.
Behaltene Lernsets werden in einen eigenen Ordner unter „Dokumente“ verschoben, damit sie
die Deinstallation überstehen.

Aufruf: python3 deinstallieren.py                 fragt nach und deinstalliert
        python3 deinstallieren.py --ja            ohne Rückfrage (Lernsets werden dann behalten)
        python3 deinstallieren.py --lernsets behalten|loeschen
        python3 deinstallieren.py --lernsets-ziel ORDNER     wohin behaltene Lernsets kommen
        python3 deinstallieren.py --programmordner-behalten  nur Daten, Starter usw. entfernen

Die Doppelklick-Dateien Deinstallieren.command (macOS) und Deinstallieren.bat (Windows) bzw.
deinstallieren.sh (Linux) rufen dieses Skript mit dem System-Python auf, nicht mit .venv,
damit sich die Python-Umgebung selbst löschen lässt.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import installieren  # noqa: E402  (Starter-Orte und -Entfernen wiederverwenden)

APP_NAME = installieren.APP_NAME
WIN = installieren.WIN
MAC = installieren.MAC
VENV = installieren.VENV
VENV_PY = installieren.PY
NO_WINDOW = installieren.NO_WINDOW
KEYRING_SERVICE = "StudiumsManager-Mail"
LERNSET_ENDUNG = ".lrnset"


def schritt(text: str) -> None:
    print(f"\n» {text}", flush=True)


# --- Orte ----------------------------------------------------------------------------

def datenordner() -> str:
    """Datenordner wie im Programm (studienmanager.store.data_dir), ohne ihn anzulegen."""
    override = os.environ.get("STUDIENMANAGER_DATA_DIR")
    if override:
        return os.path.abspath(override)
    if MAC:
        return os.path.join(os.path.expanduser("~/Library/Application Support"), "StudiumsManager")
    if WIN:
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "StudiumsManager")
    return os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "studiums-manager")


def lernset_ordner(daten: str) -> str:
    """Ordner der Lernsets: aus lernen-settings.json, sonst <Datenordner>/Lernsets."""
    try:
        with open(os.path.join(daten, "lernen-settings.json"), encoding="utf-8") as fh:
            eigener = (json.load(fh) or {}).get("sets_dir") or ""
    except (OSError, ValueError, AttributeError):
        eigener = ""
    return os.path.abspath(os.path.expanduser(eigener)) if eigener else os.path.join(daten, "Lernsets")


def lernsets_finden(ordner: str) -> list[str]:
    gefunden = []
    if os.path.isdir(ordner):
        for wurzel, _dirs, dateien in os.walk(ordner):
            gefunden += [os.path.join(wurzel, d) for d in dateien if d.lower().endswith(LERNSET_ENDUNG)]
    return sorted(gefunden)


def liegt_in(pfad: str, ordner: str) -> bool:
    pfad, ordner = os.path.normcase(os.path.abspath(pfad)), os.path.normcase(os.path.abspath(ordner))
    return pfad == ordner or pfad.startswith(ordner.rstrip(os.sep) + os.sep)


def dokumente_ordner() -> str:
    if WIN:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('MyDocuments')"],
                               capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30)
            if r.stdout.strip() and os.path.isdir(r.stdout.strip()):
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    elif not MAC and shutil.which("xdg-user-dir"):
        try:
            r = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=10)
            if r.stdout.strip() and os.path.isdir(r.stdout.strip()):
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    docs = os.path.expanduser("~/Documents")
    return docs if os.path.isdir(docs) else os.path.expanduser("~")


def freier_name(pfad: str) -> str:
    if not os.path.exists(pfad):
        return pfad
    n = 2
    while os.path.exists(f"{pfad} ({n})"):
        n += 1
    return f"{pfad} ({n})"


# --- Einzelschritte ------------------------------------------------------------------

def hintergrund_entfernen() -> None:
    try:
        from studienmanager import notify
        ok, text = notify.uninstall_background()
    except Exception as exc:  # noqa: BLE001
        notify, ok, text = None, False, str(exc)
    if not ok and notify and not (MAC or WIN):
        # z. B. Linux ohne systemctl: die Unit-Dateien trotzdem entfernen
        for ext in ("timer", "service"):
            pfad = os.path.join(notify._systemd_dir(), f"{notify.SYSTEMD_UNIT}.{ext}")
            if os.path.exists(pfad):
                os.remove(pfad)
        ok, text = True, "Hintergrund-Erinnerungen entfernt."
    print(("  " if ok else "  Achtung: ") + text)


def mail_passwort_loeschen(daten: str) -> None:
    """Löscht das Mail-Passwort aus dem Schlüsselbund (mit dem keyring-Paket aus .venv)."""
    try:
        with open(os.path.join(daten, "mail.json"), encoding="utf-8") as fh:
            user = (json.load(fh) or {}).get("user")
    except (OSError, ValueError, AttributeError):
        user = None
    if not user:
        print("  Kein Mail-Passwort gespeichert.")
        return
    code = ("import sys, keyring\n"
            "try:\n    keyring.delete_password(sys.argv[1], sys.argv[2])\n"
            "except Exception:\n    pass\n")
    if os.path.exists(VENV_PY):
        try:
            subprocess.run([VENV_PY, "-c", code, KEYRING_SERVICE, user], capture_output=True, timeout=60,
                           creationflags=NO_WINDOW)
            print(f"  Mail-Passwort für {user} aus dem Schlüsselbund entfernt.")
            return
        except (OSError, subprocess.SubprocessError):
            pass
    if MAC:  # ohne .venv direkt über den Schlüsselbund
        subprocess.run(["security", "delete-generic-password", "-s", KEYRING_SERVICE, "-a", user], capture_output=True)
        print(f"  Mail-Passwort für {user} aus dem Schlüsselbund entfernt.")
    else:
        print(f"  Hinweis: Bitte den Eintrag „{KEYRING_SERVICE}“ selbst aus dem Passwortspeicher löschen.")


def starter_entfernen() -> None:
    (installieren.mac_entfernen if MAC else installieren.win_entfernen if WIN else installieren.linux_entfernen)()
    if MAC:
        log = os.path.expanduser(f"~/Library/Logs/{APP_NAME}.log")
        if os.path.exists(log):
            os.remove(log)
            print("Entfernt:", log)


def lernsets_sichern(quelle: str, ziel: str) -> str:
    """Kopiert den Lernset-Ordner (mit Unterordnern) nach ziel und gibt den tatsächlichen Ort zurück."""
    ziel = freier_name(ziel)
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    shutil.copytree(quelle, ziel)
    return ziel


def lernset_dateien_loeschen(dateien: list[str], ordner: str) -> None:
    """Löscht nur die Lernset-Dateien eines selbst gewählten Ordners und danach leere Unterordner."""
    for f in dateien:
        try:
            os.remove(f)
        except OSError as exc:
            print("  Konnte nicht löschen:", f, exc)
    for wurzel, _dirs, _files in sorted(os.walk(ordner), key=lambda t: -len(t[0])):
        try:
            os.rmdir(wurzel)  # nur wenn leer
        except OSError:
            pass


def _schreibbar_machen(func, pfad, _info):
    try:
        os.chmod(pfad, stat.S_IWRITE | stat.S_IREAD)
        func(pfad)
    except OSError:
        pass


def ordner_loeschen(pfad: str) -> bool:
    if not os.path.exists(pfad):
        return True
    shutil.rmtree(pfad, onerror=_schreibbar_machen)  # Windows: schreibgeschützte Dateien (z. B. .git)
    return not os.path.exists(pfad)


def programm_laeuft() -> bool:
    """Läuft der Studiums-Manager aus diesem Programmordner noch?"""
    starter = os.path.join(ROOT, "starter.pyw")
    try:
        if WIN:
            ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and "
                  "$_.CommandLine.Contains($env:SM_STARTER) -and -not $_.CommandLine.Contains('--check') } | "
                  "Measure-Object | Select-Object -ExpandProperty Count")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                               timeout=60, creationflags=NO_WINDOW, env=dict(os.environ, SM_STARTER=starter))
            return r.stdout.strip() not in ("", "0")
        if shutil.which("pgrep"):
            r = subprocess.run(["pgrep", "-f", re.escape(starter)], capture_output=True, text=True, timeout=10)
            return any(pid.strip() and int(pid) != os.getpid() for pid in r.stdout.split())
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return False


def git_warnung() -> str:
    """Hinweis, wenn der Programmordner ein Git-Repository mit nicht hochgeladenen Änderungen ist."""
    if not os.path.isdir(os.path.join(ROOT, ".git")) or not shutil.which("git"):
        return ""
    try:
        offen = subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True,
                               timeout=30).stdout.strip()
        r = subprocess.run(["git", "-C", ROOT, "log", "--oneline", "@{u}..HEAD"], capture_output=True, text=True,
                           timeout=30)
        unpushed = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""
    teile = []
    if offen:
        teile.append("nicht gespeicherte (uncommittete) Änderungen")
    if unpushed:
        teile.append("Commits, die noch nicht auf GitHub sind")
    return ("  Achtung: Der Programmordner enthält " + " und ".join(teile) + ". Sie gehen verloren.") if teile else ""


def windows_spaeter_loeschen(pfad: str) -> None:
    """Windows kann einen Ordner nicht löschen, solange das Fenster der .bat darin steht.

    Darum löscht ein unsichtbarer Hilfsprozess ihn ein paar Sekunden nach dem Schließen.
    """
    temp = os.environ.get("TEMP") or os.path.expanduser("~")
    # Als fertige Befehlszeile übergeben: cmd versteht die \"-Maskierung von subprocess nicht.
    befehl = f'cmd /s /c "ping -n 4 127.0.0.1 >nul & rmdir /s /q "{pfad}""'
    subprocess.Popen(befehl, cwd=temp, close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | NO_WINDOW
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


# --- Ablauf --------------------------------------------------------------------------

def frage(text: str, erlaubt: dict[str, str], standard: str | None = None) -> str:
    while True:
        try:
            antwort = input(text).strip().lower()
        except EOFError:  # keine Eingabe möglich: lieber abbrechen als raten
            print("\nKeine Eingabe möglich. Abgebrochen, es wurde nichts verändert.")
            raise SystemExit(1)
        if not antwort and standard:
            return standard
        for key, wert in erlaubt.items():
            if antwort and key.startswith(antwort[0]) or antwort == wert:
                return wert
        print("  Bitte " + " oder ".join(f"„{k}“" for k in erlaubt) + " eingeben.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"{APP_NAME} vollständig deinstallieren")
    p.add_argument("--ja", action="store_true", help="ohne Rückfrage deinstallieren")
    p.add_argument("--lernsets", choices=("behalten", "loeschen"), help="Lernsets behalten oder löschen")
    p.add_argument("--lernsets-ziel", help="Ordner für behaltene Lernsets")
    p.add_argument("--programmordner-behalten", action="store_true", help="Programmordner nicht löschen")
    args = p.parse_args(argv)
    for strom in (sys.stdout, sys.stderr):
        try:  # Windows-Konsole/Umleitung mit cp1252: unbekannte Zeichen ersetzen statt abzubrechen
            strom.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    interaktiv = not args.ja

    os.chdir(os.path.expanduser("~"))  # nicht im Programmordner stehen, sonst lässt Windows ihn nicht löschen
    daten = datenordner()
    lern_ordner = lernset_ordner(daten)
    lernsets = lernsets_finden(lern_ordner)
    # Liegt der Lernset-Ordner im Daten- oder Programmordner, verschwindet er mit ihnen.
    lern_intern = liegt_in(lern_ordner, daten) or (not args.programmordner_behalten and liegt_in(lern_ordner, ROOT))
    ziel = os.path.abspath(os.path.expanduser(args.lernsets_ziel)) if args.lernsets_ziel else \
        os.path.join(dokumente_ordner(), f"{APP_NAME} Lernsets")

    print(f"{APP_NAME} deinstallieren\n")
    print("Entfernt werden:")
    print("  - Hintergrund-Erinnerung und Mail-Passwort im Schlüsselbund")
    print("  - Starter (" + ("~/Applications/Studiums-Manager.app" if MAC else
                             "Startmenü und Desktop" if WIN else "Eintrag im Anwendungsmenü") + ")")
    print(f"  - Datenordner mit Einstellungen, Kalender, Moodle-Verbindung und Lernfortschritt:\n      {daten}")
    if not args.programmordner_behalten:
        print(f"  - Programmordner:\n      {ROOT}")
        warnung = git_warnung()
        if warnung:
            print(warnung)

    # 1. Lernsets: behalten oder löschen?
    wahl = args.lernsets
    if lernsets:
        print(f"\nEs gibt {len(lernsets)} Lernset{'s' if len(lernsets) != 1 else ''} in {lern_ordner}:")
        for f in lernsets[:10]:
            print("  -", os.path.relpath(f, lern_ordner))
        if len(lernsets) > 10:
            print(f"  … und {len(lernsets) - 10} weitere")
        if wahl is None:
            wahl = frage("\nSollen die Lernsets behalten oder gelöscht werden? [b = behalten / l = löschen] ",
                         {"behalten": "behalten", "loeschen": "loeschen", "löschen": "loeschen"}) \
                if interaktiv else "behalten"
        if wahl == "behalten":
            print(f"  Die Lernsets bleiben erhalten, in: {ziel if lern_intern else lern_ordner}")
        else:
            print("  Die Lernsets werden gelöscht.")
    else:
        print("\nEs sind keine Lernsets vorhanden.")

    # 2. Bestätigen
    if interaktiv:
        if frage("\nJetzt endgültig deinstallieren? Das lässt sich nicht rückgängig machen. [j/n] ",
                 {"ja": "ja", "nein": "nein"}) != "ja":
            print("\nAbgebrochen. Es wurde nichts verändert.")
            return 1
        while programm_laeuft():
            if frage("\nDer Studiums-Manager ist noch geöffnet. Bitte schließe ihn und drücke Enter "
                     "(oder „a“ zum Abbrechen). ", {"abbrechen": "a"}, standard="weiter") == "a":
                print("\nAbgebrochen. Es wurde nichts verändert.")
                return 1

    fehler = []

    # 3. Lernsets sichern oder löschen, solange Daten- und Programmordner noch da sind
    if lernsets:
        if wahl == "behalten" and lern_intern:
            schritt("Sichere die Lernsets …")
            try:
                ziel = lernsets_sichern(lern_ordner, ziel)
                print("  Gesichert in:", ziel)
            except OSError as exc:
                print(f"\nDie Lernsets ließen sich nicht sichern ({exc}). Abgebrochen, es wurde nichts gelöscht.")
                return 1
        elif wahl == "loeschen" and not lern_intern:
            schritt("Lösche die Lernsets …")
            lernset_dateien_loeschen(lernsets, lern_ordner)

    schritt("Entferne die Hintergrund-Erinnerung …")
    hintergrund_entfernen()

    schritt("Entferne das Mail-Passwort aus dem Schlüsselbund …")
    mail_passwort_loeschen(daten)

    schritt("Entferne die Starter …")
    try:
        starter_entfernen()
    except OSError as exc:
        fehler.append(f"Starter: {exc}")

    schritt("Lösche den Datenordner …")
    if ordner_loeschen(daten):
        print("  Entfernt:", daten)
    else:
        fehler.append(f"Datenordner {daten}")

    spaeter = False
    if not args.programmordner_behalten:
        schritt("Lösche den Programmordner …")
        if WIN:
            # .venv zuerst: schlägt das fehl, läuft das Programm noch (Dateien gesperrt)
            if not ordner_loeschen(VENV):
                fehler.append(f"Python-Umgebung {VENV} (läuft das Programm noch?)")
            else:
                for name in os.listdir(ROOT):
                    if name.lower() == "deinstallieren.bat":
                        continue  # wird gerade ausgeführt
                    pfad = os.path.join(ROOT, name)
                    try:
                        ordner_loeschen(pfad) if os.path.isdir(pfad) else os.remove(pfad)
                    except OSError:
                        pass
                spaeter = True
                print("  Wird nach dem Schließen dieses Fensters vollständig entfernt:", ROOT)
        elif ordner_loeschen(ROOT):
            print("  Entfernt:", ROOT)
        else:
            fehler.append(f"Programmordner {ROOT}")

    if fehler:
        print("\nFast fertig. Folgendes ließ sich nicht entfernen, bitte von Hand löschen:")
        for f in fehler:
            print("  -", f)
    else:
        print(f"\nFertig. Der {APP_NAME} ist vollständig deinstalliert.")
    if lernsets and wahl == "behalten":
        print("Deine Lernsets liegen in:", ziel if lern_intern else lern_ordner)
        print("Installierst du den Studiums-Manager neu, wähle diesen Ordner unter Lernsets → Einstellungen.")
    if interaktiv:
        try:
            input("\nEnter drücken, um dieses Fenster zu schließen. ")
        except EOFError:
            pass
    if spaeter:
        windows_spaeter_loeschen(ROOT)
    return 2 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
