# Das .LRNSET-Format (Version 1)

Ein Lernset ist eine Textdatei im **JSON-Format** (UTF-8) mit der Endung **.LRNSET** (Groß- oder Kleinschreibung egal). Lege sie in den Lernset-Ordner oder importiere sie im Programm per Knopf bzw. Drag-and-drop. Eine Vorlage mit allen Fragetypen ist `Vorlage.LRNSET`.

Beim Import prüft der Studiums-Manager die Datei und zeigt Fehler mit der betroffenen Frage an. Hinweise (z. B. Code-Fragen ohne Tests) stehen danach an der Lernset-Karte.

## Aufbau

```json
{
  "format": "LRNSET",
  "version": 1,
  "id": "analogelektronik-ce42",
  "title": "Analogelektronik (CE42)",
  "subject": "HTW Berlin · WiSe 2026/27",
  "description": "Worum es geht",
  "author": "Name",
  "language": "de",
  "exam_date": "2027-01-26",
  "topics": ["Dioden", "Transistoren"],
  "questions": [ … ]
}
```

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `format` | ja | immer `"LRNSET"` |
| `version` | ja | `1` |
| `id` | empfohlen | eindeutiger Name (Buchstaben, Ziffern, `-_.`). Dein Lernfortschritt hängt an dieser id – nicht ändern. |
| `title` | ja | Anzeigename |
| `subject`, `description`, `author`, `language` | nein | Zusatzinfos |
| `exam_date` | nein | Prüfungstermin `JJJJ-MM-TT`. Lässt sich im Programm überschreiben. |
| `topics` | nein | Reihenfolge der Themen; fehlende werden aus den Fragen ergänzt |
| `questions` | ja | Liste der Fragen |

## Gemeinsame Felder jeder Frage

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `id` | empfohlen | eindeutig innerhalb des Lernsets. Ohne id wird eine aus dem Text erzeugt – ändert sich der Text, geht der Fortschritt dieser Frage verloren. |
| `type` | ja | `mc`, `text`, `number` oder `code` |
| `question` | ja | Fragetext. Erlaubt: `**fett**`, `*kursiv*`, `` `code` ``, Listen mit `- `, Codeblöcke mit ` ```python … ``` ` (mit Syntaxhervorhebung) |
| `topic` | nein | Thema für Filter und Statistik |
| `hint` | nein | Tipp, abrufbar während der Frage |
| `explanation` | nein | Erklärung, erscheint nach der Antwort |
| `difficulty` | nein | 1–3 |
| `tags` | nein | Liste von Stichworten |

## Fragetyp `mc` – Multiple Choice

```json
{"id": "q1", "type": "mc", "question": "…",
 "options": ["A", "B", "C", "D"], "correct": [1],
 "multi": false, "shuffle": true}
```

- `correct`: Index (ab 0) der richtigen Antwort oder Liste mehrerer Indizes. Bei mehreren richtigen Antworten wird automatisch Mehrfachauswahl verwendet.
- `shuffle`: Antworten mischen (Standard `true`). Bei „Alle oben genannten“-Antworten auf `false` setzen.

## Fragetyp `text` – Freitext

```json
{"id": "q2", "type": "text", "question": "…",
 "answer": "Musterlösung",
 "keywords": ["durchbruch|bricht", "konstant|stabil"],
 "keywords_min": 2}
```

- `answer`: Musterlösung (Pflicht), wird nach der Antwort gezeigt.
- `keywords`: Schlüsselbegriffe. Alternativen mit `|` trennen. Groß-/Kleinschreibung und Umlaute (ä/ae) sind egal; ein Begriff zählt, wenn er irgendwo in der Antwort vorkommt.
- `keywords_min`: wie viele Begriffe für „richtig“ nötig sind (Standard 60 %).
- Ohne `keywords` bewertest du dich nur selbst anhand der Musterlösung.

## Fragetyp `number` – Rechenaufgabe

```json
{"id": "q3", "type": "number", "question": "…",
 "answer": 150, "unit": "Ω", "tolerance": 0.02,
 "solution": "RV = (5 − 2) V / 20 mA = 150 Ω"}
```

- `answer`: Zahl in der **Grundeinheit** (z. B. `0.0175` für 17,5 mA) oder Liste mehrerer richtiger Werte.
- `unit`: Einheit für die Anzeige.
- `tolerance`: erlaubte relative Abweichung (0.02 = 2 %). `abs_tolerance`: erlaubte absolute Abweichung (z. B. bei ganzen Zahlen `0.5` mit `tolerance: 0`).
- Eingaben wie `3,25k`, `17,5 mA`, `1e-3`, `4,7·10^3` werden verstanden.

## Fragetyp `code` – Programmieren

```json
{"id": "q4", "type": "code", "language": "python", "question": "…",
 "starter": "def f(x):\n    ",
 "solution": "def f(x):\n    return 2 * x",
 "tests": [{"call": "f(3)", "expected": 6}],
 "timeout": 5}
```

- `language`: `python`, `c`, `cpp`, `java`, `javascript` (`js`), `bash` (`sh`) – diese werden mit Tests ausgeführt. `vhdl`, `verilog` und `asm` bekommen Syntaxhervorhebung, werden aber nicht ausgeführt: Dort vergleichst du selbst mit der Musterlösung (Tests werden ignoriert).
- `starter`: Code, der im Editor vorgegeben ist. `solution`: Musterlösung.
- `harness`: Code, der **hinter** die Antwort gehängt wird – z. B. eine `main()`, die die Funktion aufruft.
- `timeout`: Sekunden pro Test (Standard 5).

**Tests für Python**

- Funktionstest: `{"call": "f(3)", "expected": 6}` – `expected` ist ein JSON-Wert; alternativ `"expected_expr": "Python-Ausdruck"`. Zahlen werden mit Toleranz `tol` (Standard 1e-6, relativ) verglichen. Optional `"name"`.
- Ein-/Ausgabetest: `{"stdin": "3\n", "expected_stdout": "9"}` – startet die Datei als Programm.
- `test_code`: beliebige `assert`-Zeilen, die nach dem Code ausgeführt werden.

**Tests für C und C++**

- `{"stdin": "…", "expected_stdout": "…", "args": [], "tol": 0.001, "name": "…"}` – das Programm wird kompiliert (`-std=c11` bzw. `-std=c++17`, `-lm`) und mit der Eingabe gestartet. Die Ausgabe wird zeilenweise verglichen, Leerzeichen am Zeilenende zählen nicht. Mit `tol` werden Zahlen tolerant verglichen.
- Für C/C++ brauchst du einen Compiler. Auf dem Mac installierst du ihn mit `xcode-select --install`.

**Tests für Java, JavaScript und Bash**

- Gleiche Form wie bei C: `{"stdin": "…", "expected_stdout": "…", "tol": 0.001, "name": "…"}`.
- Java: Die Datei wird nach der `public class` benannt, mit `javac` übersetzt und mit `java` gestartet (JDK nötig). JavaScript läuft mit `node`, Bash mit `bash`.

Der Code läuft auf deinem Rechner mit deinen Rechten. Öffne nur Lernsets, denen du vertraust.
