"""Termine aus iCal-Quellen (LSF, Moodle, …) und eigenen Einträgen zusammenführen.

Alle Zeiten werden in die lokale Zeitzone des Rechners umgerechnet und als ISO-Text
ohne Zeitzone ausgegeben ("2026-01-12T10:00"). Ganztägige Termine sind reine Daten
("2026-01-12"), das Ende ist dabei exklusiv wie in iCal.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import ssl
import urllib.error
import urllib.request

import icalendar
import recurring_ical_events

from .store import CATEGORIES

CATEGORY_LABELS = {
    "vorlesung": "Vorlesung",
    "uebung": "Übung",
    "labor": "Labor",
    "klausur": "Klausur",
    "abgabe": "Abgabe",
    "sonstiges": "Sonstiges",
}

# Reihenfolge = Vorrang. Wörter werden auf Wortgrenzen geprüft (kleingeschrieben).
_RULES: list[tuple[str, re.Pattern]] = [
    ("klausur", re.compile(r"\b(klausur\w*|nachklausur|prüfung\w*|pruefung\w*|exam\w*|nachprüfung|"
                           r"testat|modulprüfung|mündliche prüfung|klausureinsicht)\b")),
    ("abgabe", re.compile(r"(\bist fällig\b|\bis due\b|\bfällig\b|\babgabe\w*|\bdeadline\b|\beinsendeschluss\b|"
                          r"\bdue\b|\bschließt\b|\bcloses\b|\babgabetermin\b|\babzugeben\b)")),
    ("labor", re.compile(r"\b(labor\w*|praktikum\w*|lab|labs)\b")),
    ("uebung", re.compile(r"(\bübung\w*|\buebung\w*|\btutorium\w*|\btutorial\w*|\bseminar\w*|\(ü\)|\bü\b|\bue\b)")),
    ("vorlesung", re.compile(r"(\bvorlesung\w*|\bvl\b|\blecture\w*|\(v\)|\(vl\))")),
]


def classify(summary: str, extra: str = "", default: str = "sonstiges") -> str:
    """Errät die Kategorie eines Termins aus Titel und Zusatzinfos."""
    title = (summary or "").lower()
    rest = (extra or "").lower()
    for cat, rx in _RULES:
        if rx.search(title):
            return cat
    # Zusatzinfos (Beschreibung, iCal-Kategorien) nur für eindeutige Fälle
    for cat, rx in _RULES[:2]:
        if rx.search(rest[:400]):
            return cat
    return default if default in CATEGORIES else "sonstiges"


_TYPE_SUFFIX = re.compile(r"\s*[\(\[](v|vl|ü|ue|l|p|s|labor|übung|vorlesung|seminar)[\)\]]\s*$", re.I)
_MOODLE_DUE = re.compile(r"\s+(ist fällig|is due|schließt|closes|öffnet|opens|endet|ends)\s*\.?$", re.I)


def guess_module(summary: str, categories: list[str]) -> str:
    """Modulname: Moodle liefert ihn als CATEGORIES (Kurs), LSF steht er im Titel."""
    for c in categories:
        c = c.strip()
        if c and c.lower() not in ("veranstaltung", "event", "course", "kurs", "user", "group", "site"):
            return c
    return _TYPE_SUFFIX.sub("", summary or "").strip()


# --- Zeiten -------------------------------------------------------------------

def _local_iso(value) -> tuple[str, bool]:
    """(ISO-Text, ganztägig) für einen iCal-Zeitwert."""
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)
        return value.replace(second=0, microsecond=0).isoformat(timespec="minutes"), False
    if isinstance(value, dt.date):
        return value.isoformat(), True
    raise ValueError(f"Unbekannter Zeitwert: {value!r}")


def parse_local(text: str) -> dt.datetime:
    """ISO-Text (Datum oder Datum+Zeit) → naive lokale datetime."""
    text = text.strip()
    if len(text) == 10:
        return dt.datetime.combine(dt.date.fromisoformat(text), dt.time())
    d = dt.datetime.fromisoformat(text)
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d


def _text(component, key: str) -> str:
    v = component.get(key)
    if v is None:
        return ""
    return str(v).strip()


def _categories(component) -> list[str]:
    raw = component.get("CATEGORIES")
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out = []
    for item in items:
        cats = getattr(item, "cats", None)
        if cats is None:
            cats = [str(item)]
        out.extend(str(c) for c in cats)
    return out


# --- iCal ---------------------------------------------------------------------

class IcsError(Exception):
    pass


def load_calendar(ics_text: str):
    try:
        cal = icalendar.Calendar.from_ical(ics_text)
    except Exception as exc:  # noqa: BLE001 – icalendar wirft verschiedene Fehler
        raise IcsError(f"Die Datei ist kein gültiger iCal-Kalender ({exc}).") from exc
    if cal.name != "VCALENDAR":
        raise IcsError("Die Datei ist kein iCal-Kalender (VCALENDAR fehlt).")
    return cal


def count_events(ics_text: str) -> int:
    return len(load_calendar(ics_text).walk("VEVENT"))


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not re.match(r"^https?://", url, re.I):
        raise IcsError("Bitte eine Adresse angeben, die mit https:// oder webcal:// beginnt.")
    return url


def fetch_ics(url: str, timeout: float = 30) -> str:
    req = urllib.request.Request(normalize_url(url), headers={
        "User-Agent": "StudiumsManager/0.1 (Kalender-Abo)",
        "Accept": "text/calendar, text/plain, */*",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as resp:
            raw = resp.read(20 * 1024 * 1024)
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise IcsError(f"Zugriff verweigert ({exc.code}). Ist der Link noch gültig? Bei Moodle den Export-Link neu erzeugen.") from exc
        raise IcsError(f"Server antwortet mit Fehler {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise IcsError(f"Keine Verbindung: {reason}") from exc
    text = raw.decode(charset, errors="replace")
    if "BEGIN:VCALENDAR" not in text[:2000].upper():
        if "<html" in text[:2000].lower():
            raise IcsError("Statt eines Kalenders kam eine Webseite zurück. Vermutlich ist eine Anmeldung nötig "
                           "oder der Link ist abgelaufen.")
        raise IcsError("Unter dieser Adresse liegt kein iCal-Kalender.")
    load_calendar(text)
    return text


def expand_source(source: dict, start: dt.datetime, end: dt.datetime, overrides: dict) -> list[dict]:
    """Alle Termine einer Quelle im Zeitraum [start, end)."""
    if not source.get("ics"):
        return []
    cal = load_calendar(source["ics"])
    out = []
    for comp in recurring_ical_events.of(cal, skip_bad_series=True).between(start, end):
        if comp.name != "VEVENT":
            continue
        if _text(comp, "STATUS").upper() == "CANCELLED":
            continue
        dtstart = comp.get("DTSTART")
        if dtstart is None:
            continue
        s_iso, all_day = _local_iso(dtstart.dt)
        dtend = comp.get("DTEND")
        if dtend is not None:
            e_iso, _ = _local_iso(dtend.dt)
        elif comp.get("DURATION") is not None:
            e_iso, _ = _local_iso(dtstart.dt + comp.get("DURATION").dt)
        else:
            e_iso = (dt.date.fromisoformat(s_iso) + dt.timedelta(days=1)).isoformat() if all_day else s_iso
        uid = _text(comp, "UID") or f"{_text(comp, 'SUMMARY')}|{s_iso}"
        summary = _text(comp, "SUMMARY") or "(ohne Titel)"
        description = _text(comp, "DESCRIPTION")
        cats = _categories(comp)
        ov = overrides.get((source["id"], uid)) or {}
        if ov.get("hidden"):
            continue
        category = ov.get("category") or classify(summary, " ".join(cats) + " " + description,
                                                  source.get("default_category") or "sonstiges")
        module = ov.get("module") or guess_module(_MOODLE_DUE.sub("", summary), cats)
        out.append({
            "id": f"{source['id']}:{uid}:{s_iso}",
            "uid": uid,
            "source_id": source["id"],
            "source_name": source["name"],
            "title": summary,
            "start": s_iso,
            "end": e_iso,
            "all_day": all_day,
            "location": _text(comp, "LOCATION"),
            "description": description,
            "url": _text(comp, "URL"),
            "category": category,
            "module": module,
            "recurring": comp.get("RRULE") is not None or comp.get("RECURRENCE-ID") is not None,
            "reminders": json.loads(ov["reminders"]) if ov.get("reminders") else None,
            "note": ov.get("note") or "",
            "editable": False,
            "color": source.get("color"),
        })
    return out


def expand_manual(event: dict, start: dt.datetime, end: dt.datetime) -> list[dict]:
    """Eigene Termine (mit optionaler wöchentlicher Wiederholung) im Zeitraum."""
    s = parse_local(event["start"])
    e = parse_local(event["end"]) if event.get("end") else s
    all_day = bool(event.get("all_day"))
    if all_day and e <= s:
        e = s + dt.timedelta(days=1)
    length = e - s
    step = {"weekly": 7, "biweekly": 14}.get(event.get("repeat") or "")
    until = parse_local(event["repeat_until"]) + dt.timedelta(days=1) if event.get("repeat_until") else None
    out = []
    occ = s
    if step and occ + length < start:
        jumps = max(0, (start - occ).days // step - 1)
        occ = occ + dt.timedelta(days=jumps * step)
    while True:
        if occ >= end or (until and occ >= until):
            break
        if occ + length > start or (length == dt.timedelta(0) and occ >= start):
            fmt = (lambda d: d.date().isoformat()) if all_day else (lambda d: d.isoformat(timespec="minutes"))
            out.append({
                "id": f"manual:{event['id']}:{fmt(occ)}",
                "uid": event["id"],
                "source_id": None,
                "source_name": "Eigener Termin",
                "title": event["title"],
                "start": fmt(occ),
                "end": fmt(occ + length),
                "all_day": all_day,
                "location": event.get("location") or "",
                "description": event.get("description") or "",
                "url": "",
                "category": event.get("category") or "sonstiges",
                "module": event.get("module") or "",
                "recurring": bool(step),
                "repeat": event.get("repeat") or "",
                "repeat_until": event.get("repeat_until") or "",
                "reminders": json.loads(event["reminders"]) if event.get("reminders") else None,
                "series_start": event["start"],
                "series_end": event.get("end"),
                "note": "",
                "editable": True,
                "color": None,
            })
        if not step:
            break
        occ += dt.timedelta(days=step)
    return out


def sort_key(ev: dict):
    return (ev["start"][:10], 0 if ev["all_day"] else 1, ev["start"], ev["title"].lower())
