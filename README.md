# Studiums-Manager

Ein Programm, das alles rund ums Studium an einem Ort sammelt. Version 0.4 enthält:

- den **Kalender**: Lehrveranstaltungen, Klausuren und Abgaben, automatisch aus LSF und Moodle geholt, mit Erinnerungen als Systembenachrichtigung
- die **Modulübersicht**: aktuelle Module mit Lehrenden, allen Moodle-Aufgaben und deren Abgabestatus
- das **E-Mail-Postfach** der Hochschule: lesen, suchen, antworten, Mails den Modulen zugeordnet
- die **Lernsets** (aus dem Lernset-Programm): Karteikarten mit Wiederholungsplan für Multiple Choice, Freitext, Rechen- und Programmieraufgaben

Läuft auf macOS, Windows und Linux (Python 3.9 oder neuer).

## Installieren

Voraussetzung ist Python 3.9 oder neuer ([python.org](https://www.python.org/downloads/); unter Windows bei der Installation „Add python.exe to PATH“ anhaken).

| System | Einmal ausführen | Danach starten über |
| --- | --- | --- |
| macOS | Doppelklick auf **Installieren.command** (beim ersten Mal: Rechtsklick → Öffnen) | Launchpad, Spotlight oder `~/Applications/Studiums-Manager.app` |
| Windows | Doppelklick auf **Installieren.bat** | Startmenü oder Verknüpfung auf dem Desktop |
| Linux | `./installieren.sh` | Anwendungsmenü |

Die Installation legt im Programmordner eine eigene Python-Umgebung (`.venv`) an, installiert die Pakete aus `requirements.txt` (einmalig etwa eine Minute) und richtet den Starter ein. Der Starter öffnet das Programm in einem eigenen Fenster, ohne Terminal. Neue Pakete nach einem Update installiert er beim Start selbst nach.

- **Ordner verschoben?** Installation einfach noch einmal ausführen.
- **Starter entfernen:** `python3 installieren.py --entfernen` (Daten bleiben erhalten).

## Deinstallieren

| System | Ausführen |
| --- | --- |
| macOS | Doppelklick auf **Deinstallieren.command** im Programmordner (beim ersten Mal: Rechtsklick → Öffnen) |
| Windows | Doppelklick auf **Deinstallieren.bat** im Programmordner |
| Linux | `./deinstallieren.sh` |

Vorher solltest du den Studiums-Manager schließen. Das Skript zeigt, was entfernt wird, und fragt dann, ob deine **Lernsets behalten oder gelöscht** werden sollen. Behaltene Lernsets kommen nach `Dokumente/Studiums-Manager Lernsets` (liegen sie in einem selbst gewählten Ordner, bleiben sie einfach dort). Nach einer zweiten Bestätigung entfernt es vollständig:

- die Hintergrund-Erinnerung und das Mail-Passwort im Schlüsselbund
- die Starter (Mac-App, Verknüpfungen im Startmenü und auf dem Desktop, Linux-Menüeintrag)
- den Datenordner mit Einstellungen, Kalender, Moodle-Verbindung, Lernfortschritt und Protokollen
- den Programmordner selbst. Ist er ein Git-Repository mit noch nicht hochgeladenen Änderungen, warnt das Skript vorher.

Ohne Rückfrage: `python3 deinstallieren.py --ja --lernsets behalten` (oder `loeschen`). Nur Daten und Starter entfernen, den Programmordner behalten: `--programmordner-behalten`. Die Deinstallation wird bei jedem Push auf Windows, macOS und Ubuntu mitgetestet.
- **Linux:** Für das eigene Fenster braucht es GTK mit WebKit (`sudo apt install python3-gi gir1.2-webkit2-4.1`). Ohne öffnet sich das Programm im Browser und beendet sich 15 Minuten nach dem Schließen des Tabs.
- **Protokoll:** macOS `~/Library/Logs/Studiums-Manager.log`, Windows `%APPDATA%\StudiumsManager\programm.log`, Linux `~/.local/share/studiums-manager/programm.log`. Kann das Programm nicht starten, zeigt der Starter eine Fehlermeldung mit dem Ort des Protokolls.
- **Selbsttest:** `.venv/bin/python starter.pyw --selbsttest` (Windows: `.venv\Scripts\python.exe starter.pyw --selbsttest`) öffnet das Fenster, prüft, ob die Oberfläche lädt, und schließt es wieder. Dasselbe läuft bei jedem Push automatisch auf Windows, macOS und Ubuntu (GitHub Actions).

## Kalender verbinden

Unter **Kalender-Quellen** fügst du die iCal-Links deiner Hochschulsysteme ein. Danach holt das Programm die Termine selbst, standardmäßig alle 6 Stunden. Eine KI braucht es dafür nicht.

**LSF (Lehrveranstaltungen):** Im LSF anmelden, den Stundenplan öffnen und über oder unter dem Wochenplan nach *iCalendar Export* bzw. *iCal* suchen. Ist es ein Link, per Rechtsklick kopieren. Ist es nur ein Download, die `.ics`-Datei importieren (bei Änderungen neu importieren).

**Moodle (Abgaben, Kurstermine):** Kalender → *Kalender importieren oder exportieren* → *Kalender exportieren*. *Alle Termine* und *Letzte und nächste 60 Tage* wählen, dann *Kalender-URL abfragen* und die URL kopieren.

Alternativ lässt sich jede `.ics`-Datei importieren (hineinziehen oder *Datei wählen*).

Das Programm erkennt an Titel und Beschreibung, ob ein Termin eine Vorlesung, Übung, Labor, Klausur oder Abgabe ist. Liegt es falsch, öffne den Termin und ändere unter *Anpassen* die Kategorie. Das gilt dann für die ganze Serie und bleibt auch nach dem nächsten Abruf erhalten.

## Module & Abgaben (Moodle-Verbindung)

Unter **Module & Abgaben** meldest du dich einmal mit deinem HTW-Konto bei Moodle an. Das Programm nutzt dieselbe Schnittstelle wie die offizielle Moodle-App und holt danach automatisch (wie die Kalender, standardmäßig alle 6 Stunden):

- deine Kurse, getrennt in aktuelle und frühere Module (nach Semester)
- alle Aufgaben aktueller Module mit Frist und Status: offen, Entwurf, überfällig, abgegeben, bewertet (mit Note)
- die Lehrenden jedes aktuellen Kurses mit E-Mail-Adresse

Dein Passwort wird nicht gespeichert, nur der Zugangsschlüssel, den Moodle zurückgibt (`moodle.json` im Datenordner, nur für dich lesbar). Klappt die Anmeldung nicht, kannst du den Schlüssel von Hand eintragen (Moodle → Profil → Einstellungen → Sicherheitsschlüssel → „Moodle mobile web service“).

Weitere Funktionen:

- Aufgaben lassen sich von Hand als erledigt markieren, z. B. wenn du per Mail oder auf Papier abgegeben hast.
- Pro Modul gibt es Notizen und die nächsten Termine aus dem Kalender.
- Module, die falsch einsortiert sind, kannst du immer als aktuell oder als früher anzeigen lassen.
- Die Abgaben erscheinen auch im Kalender. Bereits Abgegebenes ist durchgestrichen und löst keine Erinnerung mehr aus. Steht dieselbe Abgabe auch im Moodle-iCal, wird sie nur einmal angezeigt.

## E-Mail

Unter **E-Mail** verbindest du dein HTW-Postfach mit Benutzername und Passwort. Das Programm spricht direkt mit dem Mailserver (`mail.htw-berlin.de`, IMAP über Port 993 und SMTP über Port 465, beides verschlüsselt), also mit demselben Postfach wie das Webmail.

- Ordner, Suche nach Betreff und Absender, „nur ungelesene“, ältere Mails nachladen
- Mails lesen (formatiert oder als reiner Text), Anhänge in den Downloads-Ordner speichern
- Antworten, allen antworten, neue Mail schreiben. Gesendetes landet im Ordner „Gesendet“.
- Mails von Lehrenden und Mails, deren Betreff ein Modul oder eine Aufgabe nennt, bekommen ein Modul-Etikett. Ein Klick darauf öffnet das Modul.
- Die Zahl ungelesener Mails steht in der Seitenleiste. Bei neuen Mails kommt eine Mitteilung: bei allen, nur bei wichtigen (von Lehrenden oder zu Modulen) oder nie (Einstellungen → E-Mail).

Formatierte Mails werden abgeschottet angezeigt: ohne Skripte und ohne Bilder oder Inhalte aus dem Internet (kein Tracking).

Für den Mailabruf braucht das Programm dein Passwort dauerhaft. Es liegt im Schlüsselbund deines Betriebssystems (macOS-Schlüsselbund, Windows-Anmeldeinformationen, Linux Secret Service). Gibt es keinen, liegt es in `mail.json` im Datenordner (nur für dich lesbar). „Postfach trennen“ in den Einstellungen löscht es wieder.

## Lernsets

Unter **Lernsets** lernst du mit `.LRNSET`-Dateien wie im bisherigen Lernset-Programm: Lernen nach Wiederholungsplan, Schwächen üben, Prüfungssimulation, Statistik. Das Dateiformat steht in [LRNSET_FORMAT.md](LRNSET_FORMAT.md), eine Vorlage in `Vorlage.LRNSET`.

- **Übernahme:** Beim ersten Start werden Lernfortschritt, Einstellungen, Prüfungstermine und Lernsets des alten Lernset-Programms in den Datenordner kopiert (Ordner `Lernsets`). Am alten Programm wird nichts geändert.
- **Prüfungstermin aus dem Kalender:** Steht im Kalender eine Klausur, die zum Lernset passt (gleiches Modulkürzel in Klammern, z. B. `(CE30)`, oder ähnlicher Name), plant das Lernset automatisch auf diesen Tag hin. Ein selbst eingetragener Termin geht vor.
- **Modulseite:** Passende Lernsets stehen auf der Seite des Moduls, ein Klick startet sie.
- **Code-Aufgaben:** Python, C, C++, Java, JavaScript und Bash mit automatischen Tests; VHDL, Verilog und Assembler mit Syntaxhervorhebung und Selbstbewertung. Der Editor rückt automatisch ein und schließt Klammern.
- **Erinnerung:** Einmal am Tag ab der eingestellten Uhrzeit (Lernsets → Einstellungen) kommt eine Mitteilung, wenn Fragen fällig sind. Das läuft über dieselbe Hintergrundprüfung wie die Kalender-Erinnerungen.

## Kalender bedienen

- **Ansichten:** Woche, Monat, Liste (Tasten `W`, `M`, `L`; `←`/`→` blättern, `T` springt zu heute)
- **Neuer Termin:** `+ Termin`, Taste `N` oder Doppelklick in den Kalender. Klausuren, die nicht im LSF stehen, trägst du so ein. Wöchentliche und 14-tägliche Wiederholung ist möglich.
- **Filter:** Kategorien oben ein- und ausblenden
- **Seitenleiste:** heutige Termine sowie Countdown bis zu den nächsten Klausuren und Abgaben

## Erinnerungen

Pro Kategorie stellst du unter **Einstellungen** ein, wie lange vorher erinnert wird (Standard: Klausuren 1 Woche, 1 Tag und 2 Stunden vorher; Abgaben 3 Tage, 1 Tag und 2 Stunden vorher). Einzelne Termine können eigene Erinnerungen haben.

Solange das Programm läuft, prüft es jede Minute. Mit *Auch erinnern, wenn das Programm geschlossen ist* läuft die Prüfung zusätzlich alle 5 Minuten im Hintergrund:

- macOS: LaunchAgent `~/Library/LaunchAgents/de.studiumsmanager.erinnerung.plist`
- Windows: Aufgabenplanung, Aufgabe „StudiumsManager Erinnerung“
- Linux: systemd-User-Timer `studiums-manager-erinnerung.timer`

## Deine Daten

Termine, Kalender-Links, Lernfortschritt und Einstellungen liegen **nur auf deinem Rechner**, nie im Programmordner und damit nie auf GitHub:

- macOS: `~/Library/Application Support/StudiumsManager/`
- Windows: `%APPDATA%\StudiumsManager\`
- Linux: `~/.local/share/studiums-manager/`

Die Kalender-Links enthalten einen persönlichen Schlüssel. Behandle sie wie ein Passwort.

Welche Datei was enthält und wo Starter, Passwort und Hintergrund-Erinnerung auf jedem System liegen, steht in [DATENABLAGE.md](DATENABLAGE.md).

## Entwicklung

```
python3 installieren.py --nicht-starten
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m studienmanager --browser
```

Aufbau:

- `studienmanager/termine.py` – iCal lesen, Wiederholungen auflösen, Kategorie erkennen
- `studienmanager/app.py` – Programmlogik, Abruf, Module, Erinnerungen
- `studienmanager/moodle.py` – Moodle-Webservice (Anmeldung, Kurse, Aufgaben, Abgabestatus)
- `studienmanager/mail.py` – E-Mail per IMAP/SMTP, Passwort im Schlüsselbund
- `studienmanager/store.py` – SQLite-Datenbank und Einstellungen
- `studienmanager/notify.py` – Benachrichtigungen und Hintergrund-Erinnerung je Betriebssystem
- `studienmanager/lernen/` – Lernsets: Format, Wiederholungsplan (SM-2), Bewertung, Code ausführen
- `studienmanager/server.py` – lokaler Server (nur 127.0.0.1, mit Zugriffsschlüssel)
- `studienmanager/web/` – Oberfläche

## Geplant

- Optionale Anmeldung mit dem Claude-Konto für Zusammenfassungen und Fragen zu Terminen
