"""Systembenachrichtigungen (macOS, Windows, Linux) und Hintergrund-Erinnerungen.

Die Hintergrund-Erinnerung startet alle 5 Minuten `python -m studienmanager --check`,
auch wenn das Programm geschlossen ist:
  macOS   LaunchAgent  ~/Library/LaunchAgents/de.studiumsmanager.erinnerung.plist
  Windows Aufgabenplanung, Aufgabe "StudiumsManager Erinnerung"
  Linux   systemd-User-Timer studiums-manager-erinnerung.timer
"""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys

from .store import app_dir, data_dir

AGENT_LABEL = "de.studiumsmanager.erinnerung"
WIN_TASK = "StudiumsManager Erinnerung"
SYSTEMD_UNIT = "studiums-manager-erinnerung"
INTERVAL_MINUTES = 5


def _osa_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _xml(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def send(title: str, message: str, subtitle: str = "") -> bool:
    """Zeigt eine Systembenachrichtigung. Gibt False zurück, wenn das nicht ging."""
    try:
        if sys.platform == "darwin":
            script = f"display notification {_osa_quote(message)} with title {_osa_quote(title)}"
            if subtitle:
                script += f" subtitle {_osa_quote(subtitle)}"
            script += ' sound name "Glass"'
            subprocess.run(["osascript", "-e", script], check=True, capture_output=True, timeout=10)
            return True
        if os.name == "nt":
            # Toast über die Windows-Runtime; als Absender erscheint PowerShell.
            body = f"{subtitle}\n{message}".strip()
            xml = (f"<toast><visual><binding template='ToastGeneric'><text>{_xml(title)}</text>"
                   f"<text>{_xml(body)}</text></binding></visual></toast>")
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
                "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null;"
                "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml($env:SM_TOAST);"
                "$t = [Windows.UI.Notifications.ToastNotification]::new($x);"
                "$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show($t)"
            )
            env = dict(os.environ, SM_TOAST=xml)
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True,
                           capture_output=True, timeout=20, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        subprocess.run(["notify-send", "-a", "Studiums-Manager", title, f"{subtitle}\n{message}".strip()],
                       check=True, capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError):
        pass
    print(f"[Erinnerung] {title}: {subtitle} {message}")
    return False


# --- Hintergrund-Erinnerung ----------------------------------------------------

def _python() -> str:
    exe = sys.executable
    if os.name == "nt":  # ohne Konsolenfenster
        alt = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(alt):
            return alt
    return exe


def _launch_agent_path() -> str:
    return os.path.expanduser(f"~/Library/LaunchAgents/{AGENT_LABEL}.plist")


def _systemd_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return os.path.join(base, "systemd", "user")


def background_installed() -> bool:
    if sys.platform == "darwin":
        return os.path.exists(_launch_agent_path())
    if os.name == "nt":
        r = subprocess.run(["schtasks", "/Query", "/TN", WIN_TASK], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    return os.path.exists(os.path.join(_systemd_dir(), f"{SYSTEMD_UNIT}.timer"))


def install_background() -> tuple[bool, str]:
    log = os.path.join(data_dir(), "erinnerung.log")
    try:
        if sys.platform == "darwin":
            path = _launch_agent_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                plistlib.dump({
                    "Label": AGENT_LABEL,
                    "ProgramArguments": [_python(), "-m", "studienmanager", "--check"],
                    "WorkingDirectory": app_dir(),
                    "EnvironmentVariables": {"PYTHONPATH": app_dir()},
                    "StartInterval": INTERVAL_MINUTES * 60,
                    "RunAtLoad": True,
                    "StandardOutPath": log,
                    "StandardErrorPath": log,
                }, fh)
            subprocess.run(["launchctl", "unload", path], capture_output=True)
            r = subprocess.run(["launchctl", "load", "-w", path], capture_output=True, text=True)
            if r.returncode != 0:
                return False, f"launchctl meldet: {(r.stderr or r.stdout).strip()}"
        elif os.name == "nt":
            # direkt pythonw.exe + starter.pyw: kein Konsolenfenster alle 5 Minuten
            cmd = f'"{_python()}" "{os.path.join(app_dir(), "starter.pyw")}" --check'
            r = subprocess.run(["schtasks", "/Create", "/F", "/TN", WIN_TASK, "/SC", "MINUTE", "/MO",
                                str(INTERVAL_MINUTES), "/TR", cmd], capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0:
                return False, f"Aufgabenplanung meldet: {(r.stderr or r.stdout).strip()}"
        else:
            d = _systemd_dir()
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, f"{SYSTEMD_UNIT}.service"), "w", encoding="utf-8") as fh:
                fh.write("[Unit]\nDescription=Studiums-Manager Erinnerungen\n\n[Service]\nType=oneshot\n"
                         f"WorkingDirectory={app_dir()}\nEnvironment=PYTHONPATH={app_dir()}\n"
                         f"ExecStart={_python()} -m studienmanager --check\n")
            with open(os.path.join(d, f"{SYSTEMD_UNIT}.timer"), "w", encoding="utf-8") as fh:
                fh.write("[Unit]\nDescription=Studiums-Manager Erinnerungen alle 5 Minuten\n\n[Timer]\n"
                         f"OnBootSec=2min\nOnUnitActiveSec={INTERVAL_MINUTES}min\n\n[Install]\nWantedBy=timers.target\n")
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
            r = subprocess.run(["systemctl", "--user", "enable", "--now", f"{SYSTEMD_UNIT}.timer"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                return False, f"systemctl meldet: {(r.stderr or r.stdout).strip()}"
    except OSError as exc:
        return False, f"Einrichten fehlgeschlagen: {exc}"
    return True, "Erinnerungen kommen jetzt auch, wenn das Programm geschlossen ist."


def uninstall_background() -> tuple[bool, str]:
    try:
        if sys.platform == "darwin":
            path = _launch_agent_path()
            if os.path.exists(path):
                subprocess.run(["launchctl", "unload", path], capture_output=True)
                os.remove(path)
        elif os.name == "nt":
            subprocess.run(["schtasks", "/Delete", "/F", "/TN", WIN_TASK], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            subprocess.run(["systemctl", "--user", "disable", "--now", f"{SYSTEMD_UNIT}.timer"], capture_output=True)
            for ext in ("timer", "service"):
                p = os.path.join(_systemd_dir(), f"{SYSTEMD_UNIT}.{ext}")
                if os.path.exists(p):
                    os.remove(p)
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    except OSError as exc:
        return False, f"Entfernen fehlgeschlagen: {exc}"
    return True, "Hintergrund-Erinnerungen entfernt."
