# Studiums-Manager

Ein Programm, das alles rund ums Studium an einem Ort sammelt. Version 0.1 enthält den **Kalender**: Lehrveranstaltungen, Klausuren und Abgaben, automatisch aus LSF und Moodle geholt, mit Erinnerungen als Systembenachrichtigung.

Läuft auf macOS, Windows und Linux (Python 3.9 oder neuer).

## Starten

| System | So geht's |
| --- | --- |
| macOS | Doppelklick auf **Starten.command** (beim ersten Mal: Rechtsklick → Öffnen) |
| Windows | Doppelklick auf **Starten.bat** |
| Linux | `./starten.sh` |

Beim ersten Start wird im Programmordner eine eigene Python-Umgebung (`.venv`) angelegt und die Pakete aus `requirements.txt` werden installiert. Das dauert einmalig etwa eine Minute.

Im Browser statt im eigenen Fenster: `python3 starten.py --browser`

## Kalender verbinden

Unter **Kalender-Quellen** fügst du die iCal-Links deiner Hochschulsysteme ein. Danach holt das Programm die Termine selbst, standardmäßig alle 6 Stunden. Eine KI braucht es dafür nicht.

**LSF (Lehrveranstaltungen):** Im LSF anmelden, oben rechts bei der Semester-Auswahl auf *iCal Export* klicken und per Rechtsklick den Link kopieren.

**Moodle (Abgaben, Kurstermine):** Kalender → *Kalender importieren oder exportieren* → *Kalender exportieren*. *Alle Termine* und *Letzte und nächste 60 Tage* wählen, dann *Kalender-URL abfragen* und die URL kopieren.

Alternativ lässt sich jede `.ics`-Datei importieren (hineinziehen oder *Datei wählen*).

Das Programm erkennt an Titel und Beschreibung, ob ein Termin eine Vorlesung, Übung, Labor, Klausur oder Abgabe ist. Liegt es falsch, öffne den Termin und ändere unter *Anpassen* die Kategorie. Das gilt dann für die ganze Serie und bleibt auch nach dem nächsten Abruf erhalten.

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

Termine, Kalender-Links und Einstellungen liegen **nur auf deinem Rechner**, nie im Programmordner und damit nie auf GitHub:

- macOS: `~/Library/Application Support/StudiumsManager/`
- Windows: `%APPDATA%\StudiumsManager\`
- Linux: `~/.local/share/studiums-manager/`

Die Kalender-Links enthalten einen persönlichen Schlüssel. Behandle sie wie ein Passwort.

## Entwicklung

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m studienmanager --browser
```

Aufbau:

- `studienmanager/termine.py` – iCal lesen, Wiederholungen auflösen, Kategorie erkennen
- `studienmanager/app.py` – Programmlogik, Abruf, Erinnerungen
- `studienmanager/store.py` – SQLite-Datenbank und Einstellungen
- `studienmanager/notify.py` – Benachrichtigungen und Hintergrund-Erinnerung je Betriebssystem
- `studienmanager/server.py` – lokaler Server (nur 127.0.0.1, mit Zugriffsschlüssel)
- `studienmanager/web/` – Oberfläche

## Geplant

- Modulübersicht mit Abgaben-Status, Dozenten und Kontaktdaten
- Lernfunktion (aus dem Lernset-Programm übernommen)
- Optionale Anmeldung mit dem Claude-Konto für Zusammenfassungen und Fragen zu Terminen
