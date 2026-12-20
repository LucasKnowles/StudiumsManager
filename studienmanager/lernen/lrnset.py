"""Laden und Prüfen von .LRNSET-Dateien.

Ein Lernset ist eine UTF-8-JSON-Datei mit der Endung .LRNSET (Groß-/Kleinschreibung egal).
Die vollständige Beschreibung des Formats steht in LRNSET_FORMAT.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

EXTENSIONS = (".lrnset",)
FORMAT_NAME = "LRNSET"
FORMAT_VERSION = 1
QUESTION_TYPES = ("mc", "text", "number", "code")
# ausführbar mit Tests: python, c, cpp, java, javascript, bash
# nur Editor mit Syntaxhervorhebung (Selbstbewertung mit Musterlösung): vhdl, verilog, asm
CODE_LANGUAGES = ("python", "c", "cpp", "java", "javascript", "bash", "vhdl", "verilog", "asm")
RUNNABLE_LANGUAGES = ("python", "c", "cpp", "java", "javascript", "bash")
LANGUAGE_ALIASES = {"c++": "cpp", "cxx": "cpp", "js": "javascript", "node": "javascript", "sh": "bash",
                    "shell": "bash", "assembler": "asm", "assembly": "asm", "systemverilog": "verilog", "sv": "verilog"}


class LrnsetError(Exception):
    """Fehler in einer .LRNSET-Datei."""


def is_lrnset_file(name: str) -> bool:
    return name.lower().endswith(EXTENSIONS)


def slugify(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "lernset"


def _qid_from_text(text: str) -> str:
    return "q-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def validate(data: Any, source: str = "") -> tuple[dict, list[str]]:
    """Prüft und normalisiert ein Lernset.

    Gibt (lernset, warnungen) zurück. Bei schweren Fehlern wird LrnsetError ausgelöst.
    """
    warnings: list[str] = []
    if not isinstance(data, dict):
        raise LrnsetError("Die Datei muss ein JSON-Objekt { ... } enthalten.")
    fmt = str(data.get("format", FORMAT_NAME)).upper()
    if fmt != FORMAT_NAME:
        raise LrnsetError(f'Feld "format" muss "{FORMAT_NAME}" sein, gefunden: "{fmt}".')
    version = data.get("version", FORMAT_VERSION)
    if not isinstance(version, int) or version > FORMAT_VERSION:
        raise LrnsetError(f"Unbekannte Formatversion {version!r} (unterstützt: bis {FORMAT_VERSION}).")
    title = str(data.get("title") or "").strip()
    if not title:
        base = os.path.splitext(os.path.basename(source))[0] if source else ""
        title = base or "Unbenanntes Lernset"
        warnings.append('Feld "title" fehlt – Dateiname wird verwendet.')
    set_id = str(data.get("id") or "").strip() or slugify(title)
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", set_id):
        set_id = slugify(set_id)
        warnings.append(f'Feld "id" enthielt unerlaubte Zeichen und wurde zu "{set_id}".')

    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list) or not raw_questions:
        raise LrnsetError('Feld "questions" muss eine nicht-leere Liste sein.')

    questions: list[dict] = []
    seen: set[str] = set()
    for i, q in enumerate(raw_questions, start=1):
        where = f"Frage {i}"
        if not isinstance(q, dict):
            raise LrnsetError(f"{where}: muss ein Objekt sein.")
        qtype = str(q.get("type", "")).lower()
        if qtype not in QUESTION_TYPES:
            raise LrnsetError(f'{where}: "type" muss einer von {", ".join(QUESTION_TYPES)} sein, gefunden: "{qtype}".')
        text = str(q.get("question") or "").strip()
        if not text:
            raise LrnsetError(f'{where}: Feld "question" fehlt.')
        qid = str(q.get("id") or "").strip()
        if not qid:
            qid = _qid_from_text(text)
            warnings.append(f'{where}: keine "id" – automatisch vergeben. Fortschritt geht verloren, wenn sich der Fragetext ändert.')
        if qid in seen:
            raise LrnsetError(f'{where}: "id" "{qid}" kommt doppelt vor.')
        seen.add(qid)
        where = f'Frage "{qid}"'

        out: dict[str, Any] = {
            "id": qid,
            "type": qtype,
            "question": text,
            "topic": str(q.get("topic") or "Allgemein"),
            "hint": str(q.get("hint") or ""),
            "explanation": str(q.get("explanation") or ""),
            "difficulty": int(q.get("difficulty") or 2),
            "tags": [str(t) for t in _as_list(q.get("tags"))],
        }

        if qtype == "mc":
            options = q.get("options")
            if not isinstance(options, list) or len(options) < 2:
                raise LrnsetError(f'{where}: "options" braucht mindestens zwei Antworten.')
            correct = _as_list(q.get("correct"))
            if not correct or not all(isinstance(c, int) and 0 <= c < len(options) for c in correct):
                raise LrnsetError(f'{where}: "correct" muss Index/Indizes (ab 0) der richtigen Antwort(en) enthalten.')
            out["options"] = [str(o) for o in options]
            out["correct"] = sorted(set(correct))
            out["multi"] = bool(q.get("multi", len(out["correct"]) > 1))
            out["shuffle"] = bool(q.get("shuffle", True))

        elif qtype == "text":
            answer = str(q.get("answer") or "").strip()
            if not answer:
                raise LrnsetError(f'{where}: Feld "answer" (Musterlösung) fehlt.')
            keywords = [str(k) for k in _as_list(q.get("keywords")) if str(k).strip()]
            out["answer"] = answer
            out["keywords"] = keywords
            default_min = max(1, round(len(keywords) * 0.6)) if keywords else 0
            out["keywords_min"] = int(q.get("keywords_min") or default_min)

        elif qtype == "number":
            answers = _as_list(q.get("answer"))
            try:
                answers = [float(a) for a in answers]
            except (TypeError, ValueError):
                raise LrnsetError(f'{where}: "answer" muss eine Zahl (oder Liste von Zahlen) sein.')
            if not answers:
                raise LrnsetError(f'{where}: Feld "answer" fehlt.')
            out["answer"] = answers
            out["unit"] = str(q.get("unit") or "")
            out["tolerance"] = float(q.get("tolerance", 0.02))
            out["abs_tolerance"] = float(q.get("abs_tolerance", 0.0))
            out["solution"] = str(q.get("solution") or "")

        elif qtype == "code":
            lang = str(q.get("language") or "python").lower()
            lang = LANGUAGE_ALIASES.get(lang, lang)
            if lang not in CODE_LANGUAGES:
                raise LrnsetError(f'{where}: "language" muss einer von {", ".join(CODE_LANGUAGES)} sein.')
            tests = q.get("tests") or []
            if not isinstance(tests, list):
                raise LrnsetError(f'{where}: "tests" muss eine Liste sein.')
            for t in tests:
                if not isinstance(t, dict):
                    raise LrnsetError(f'{where}: jeder Test muss ein Objekt sein.')
                if lang == "python" and "call" not in t and "expected_stdout" not in t:
                    raise LrnsetError(f'{where}: Python-Test braucht "call"+"expected" oder "stdin"+"expected_stdout".')
                if lang != "python" and lang in RUNNABLE_LANGUAGES and "expected_stdout" not in t:
                    raise LrnsetError(f'{where}: Test braucht "expected_stdout".')
            out["language"] = lang
            out["starter"] = str(q.get("starter") or "")
            out["solution"] = str(q.get("solution") or "")
            out["harness"] = str(q.get("harness") or "")
            out["test_code"] = str(q.get("test_code") or "")
            if lang not in RUNNABLE_LANGUAGES and tests:
                warnings.append(f"{where}: {lang} wird nicht ausgeführt – Tests werden ignoriert, es gibt Selbstbewertung.")
                tests = []
            out["tests"] = tests
            out["timeout"] = float(q.get("timeout", 5))
            if not tests and not out["test_code"] and lang in RUNNABLE_LANGUAGES:
                warnings.append(f"{where}: keine Tests – Antwort wird nur per Selbstbewertung geprüft.")
        questions.append(out)

    topics = [str(t) for t in _as_list(data.get("topics"))]
    for q in questions:
        if q["topic"] not in topics:
            topics.append(q["topic"])

    lernset = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "id": set_id,
        "title": title,
        "subject": str(data.get("subject") or ""),
        "description": str(data.get("description") or ""),
        "author": str(data.get("author") or ""),
        "language": str(data.get("language") or "de"),
        "exam_date": str(data.get("exam_date") or ""),
        "topics": topics,
        "questions": questions,
    }
    return lernset, warnings


def load_file(path: str) -> tuple[dict, list[str]]:
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise LrnsetError(f"Kein gültiges JSON (Zeile {exc.lineno}, Spalte {exc.colno}): {exc.msg}")
    except OSError as exc:
        raise LrnsetError(f"Datei kann nicht gelesen werden: {exc}")
    lernset, warnings = validate(data, path)
    lernset["path"] = path
    lernset["file"] = os.path.basename(path)
    lernset["mtime"] = os.path.getmtime(path)
    return lernset, warnings


def load_folder(folder: str) -> tuple[dict[str, dict], list[dict]]:
    """Lädt alle Lernsets eines Ordners (inkl. Unterordner).

    Gibt (sets_nach_id, probleme) zurück. probleme: [{file, error, warnings}]
    """
    sets: dict[str, dict] = {}
    problems: list[dict] = []
    if not folder or not os.path.isdir(folder):
        return sets, problems
    for root, _dirs, files in os.walk(folder):
        for name in sorted(files):
            if not is_lrnset_file(name):
                continue
            path = os.path.join(root, name)
            try:
                lernset, warnings = load_file(path)
            except LrnsetError as exc:
                problems.append({"file": os.path.relpath(path, folder), "error": str(exc), "warnings": []})
                continue
            if lernset["id"] in sets:
                problems.append({
                    "file": os.path.relpath(path, folder),
                    "error": f'Die id "{lernset["id"]}" wird schon von {sets[lernset["id"]]["file"]} benutzt.',
                    "warnings": [],
                })
                continue
            lernset["warnings"] = warnings
            sets[lernset["id"]] = lernset
    return sets, problems
