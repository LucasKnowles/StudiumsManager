# Wo der Studiums-Manager welche Daten ablegt

Kurz gesagt: **Deine Daten liegen nie im Programmordner**, sondern in einem eigenen Datenordner deines Benutzerkontos. Der Programmordner (das Git-Repository) enthält nur Programmcode und die Python-Umgebung `.venv`, die nicht mit auf GitHub geht. Nichts davon verlässt deinen Rechner, außer den Anfragen an Moodle, den HTW-Mailserver und die Kalender-Links, die du selbst eingetragen hast.

## 1. Datenordner

| System | Ort |
| --- | --- |
| macOS | `~/Library/Application Support/StudiumsManager/` |
| Windows | `%APPDATA%\StudiumsManager\` (meist `C:\Users\<Name>\AppData\Roaming\StudiumsManager\`) |
| Linux | `~/.local/share/studiums-manager/` (bzw. `$XDG_DATA_HOME/studiums-manager/`) |

Mit der Umgebungsvariable `STUDIENMANAGER_DATA_DIR` lässt sich ein anderer Ordner festlegen (z. B. für Tests). Im Programm öffnet **Einstellungen → Daten → Ordner öffnen** diesen Ordner.

Inhalt (gleich auf allen Systemen):

| Datei / Ordner | Was drin steht | Vertraulich? |
| --- | --- | --- |
| `settings.json` | Einstellungen: Erinnerungszeiten, Ansicht, Farbschema, Mail-Benachrichtigungen, Webmail-Adresse | nein |
| `kalender.db` | SQLite-Datenbank: Kalender-Quellen **mit ihren Links**, abgerufene Termine (iCal), eigene Termine, Änderungen an Terminen, Module und Moodle-Aufgaben mit Status, Notizen, bereits verschickte Erinnerungen | **ja** – die Kalender-Links enthalten einen persönlichen Schlüssel |
| `moodle.json` | Moodle-Adresse, **Moodle-Schlüssel (Token)**, Benutzer-ID, Benutzername, Name. Kein Passwort. | **ja**, nur für dich lesbar (Rechte 600) |
| `mail.json` | Mail-Benutzername, Server, Absenderadresse und -name, Ort des Passworts. Nur wenn kein Schlüsselbund verfügbar ist, steht hier auch das **Passwort** (siehe 2). | **ja**, nur für dich lesbar (Rechte 600) |
| `lernen.db` | SQLite-Datenbank: Lernfortschritt pro Frage (Wiederholungsplan), Antwortverlauf, Lernsitzungen | nein |
| `lernen-settings.json` | Lernset-Einstellungen: neue Fragen pro Tag, Erinnerungsuhrzeit, Prüfungsdauer, selbst eingetragene Prüfungstermine | nein |
| `Lernsets/` | deine `.LRNSET`-Dateien (sofern unter Lernsets → Einstellungen kein anderer Ordner gewählt ist) | je nach Inhalt |
| `programm.log` | Ausgaben und Fehler des Programms, wenn es über den Starter läuft (Windows und Linux; wird ab 1 MB nach `programm.log.alt` verschoben) | nein |
| `fenster/` | Speicher des Programmfensters (Webansicht, Windows und Linux): nur Oberflächen-Einstellungen wie ausgeblendete Kategorien | nein |
| `erinnerung.log` | Protokoll der Hintergrund-Erinnerung (nur macOS, wenn eingeschaltet) | nein |
| `.lernset-uebernommen` | Merker, dass Daten aus dem alten Lernset-Programm bereits übernommen wurden | nein |

Die Mails selbst werden **nicht** gespeichert. Sie bleiben auf dem HTW-Mailserver und werden bei Bedarf abgerufen. Lokal steht nur, welche Mail zuletzt gemeldet wurde.

## 2. Mail-Passwort (Schlüsselbund)

Das Mail-Passwort liegt im Passwortspeicher des Betriebssystems, Eintrag **„StudiumsManager-Mail“** mit deinem HTW-Benutzernamen:

| System | Ort |
| --- | --- |
| macOS | Schlüsselbund „Anmeldung“ (App *Schlüsselbundverwaltung*, nach „StudiumsManager-Mail“ suchen) |
| Windows | Anmeldeinformationsverwaltung → Windows-Anmeldeinformationen |
| Linux | Secret Service (GNOME Schlüsselbund / KWallet) |

Gibt es keinen solchen Speicher (z. B. Linux ohne Schlüsselbund), steht das Passwort ersatzweise in `mail.json` im Datenordner (nur für dich lesbar). **Einstellungen → E-Mail → Postfach trennen** löscht es an beiden Orten. Das Moodle-Passwort wird nie gespeichert, nur der Schlüssel, den Moodle bei der Anmeldung ausgibt.

## 3. Programmordner (Repository)

Liegt dort, wo du ihn hingelegt hast (bei dir `~/Desktop/StudiumsManager`). Von `.gitignore` ausgeschlossen und damit nie auf GitHub:

| Datei / Ordner | Was | Woher |
| --- | --- | --- |
| `.venv/` | eigene Python-Umgebung mit den Paketen aus `requirements.txt` | Installation |
| `.venv/.requirements` | Merker, welche Paketliste installiert ist | Installation |
| `__pycache__/` | von Python erzeugte Zwischendateien | automatisch |

Zusätzlich schließt `.gitignore` vorsorglich `*.db`, `settings.json`, `data/`, `*.ics`, `.env` und `*.secret` aus, falls so etwas doch einmal im Programmordner landet.

## 4. Starter (von der Installation angelegt)

| System | Ort |
| --- | --- |
| macOS | `~/Applications/Studiums-Manager.app` (zeigt auf den Programmordner) |
| Windows | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Studiums-Manager.lnk` und `Studiums-Manager.lnk` auf dem Desktop |
| Linux | `~/.local/share/applications/studiums-manager.desktop` |

`python3 installieren.py --entfernen` löscht die Starter wieder.

## 5. Hintergrund-Erinnerung (nur wenn eingeschaltet)

Unter **Einstellungen → Auch erinnern, wenn das Programm geschlossen ist**:

| System | Ort |
| --- | --- |
| macOS | `~/Library/LaunchAgents/de.studiumsmanager.erinnerung.plist`, Protokoll in `erinnerung.log` im Datenordner |
| Windows | Aufgabenplanung, Aufgabe **„StudiumsManager Erinnerung“** |
| Linux | `~/.config/systemd/user/studiums-manager-erinnerung.service` und `.timer` |

Ausschalten im Programm entfernt diese Einträge wieder.

## 6. Weitere Orte

| Was | macOS | Windows | Linux |
| --- | --- | --- | --- |
| Gespeicherte Mail-Anhänge | `~/Downloads` | `Downloads` im Benutzerordner | `~/Downloads` |
| Programmprotokoll (beim Start über den Starter) | `~/Library/Logs/Studiums-Manager.log` | `programm.log` im Datenordner | `programm.log` im Datenordner |
| Code-Aufgaben beim Ausführen | Temp-Ordner des Systems (`lernset-…`), wird sofort danach gelöscht | ebenso | ebenso |
| Programmfenster (Webansicht) | privat: keine Cookies oder Website-Daten gespeichert | Ordner `fenster/` im Datenordner (nur Oberflächen-Einstellungen) | ebenso |

## 7. Altes Lernset-Programm

Beim ersten Start wurden Fortschritt, Einstellungen und Lernsets aus dem alten Lernset-Programm **kopiert**. Die Originale bleiben unverändert:

| System | alter Datenordner |
| --- | --- |
| macOS | `~/Library/Application Support/Lernset/` |
| Windows | `%APPDATA%\Lernset\` |
| Linux | `~/.local/share/lernset/` |

Die alten Lernset-Dateien liegen weiter im Ordner des alten Programms (bei dir `~/Desktop/AITest/Lernset-Programm/Lernsets`). Dessen Erinnerungsdienst ist abgeschaltet. Die Datei liegt als `de.lernset.erinnerung.plist.deaktiviert` im alten Programmordner.

## Alles entfernen

**Deinstallieren.command** (macOS), **Deinstallieren.bat** (Windows) bzw. `./deinstallieren.sh` (Linux) im Programmordner entfernt alles aus den Abschnitten 1 bis 5: Hintergrund-Erinnerung, Mail-Passwort im Schlüsselbund, Starter (und unter macOS das Protokoll in `~/Library/Logs`), Datenordner und Programmordner. Vorher fragt es, ob die Lernsets behalten werden. Behaltene Lernsets aus dem Datenordner landen in `Dokumente/Studiums-Manager Lernsets`. Ein selbst gewählter Lernset-Ordner bleibt beim Behalten unverändert, beim Löschen werden darin nur die `.LRNSET`-Dateien entfernt.

Nicht angefasst werden der Moodle-Schlüssel auf dem Moodle-Server (unter Moodle → Profil → Sicherheitsschlüssel zurücksetzbar), gespeicherte Mail-Anhänge in `Downloads` und die Daten des alten Lernset-Programms (Abschnitt 7).
