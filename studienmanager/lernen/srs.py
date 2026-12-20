"""Spaced Repetition (SM-2-Variante mit Lern- und Wiederlernschritten).

Bewertungen:
    1 = Nochmal (falsch / nicht gewusst)
    2 = Schwer   (richtig, aber mühsam)
    3 = Gut      (richtig)
    4 = Leicht   (sofort gewusst)

Zustände einer Karte:
    new        – noch nie gelernt
    learning   – in den ersten Lernschritten (Minuten)
    review     – im Wiederholungsrhythmus (Tage)
    relearning – nach einem Fehler wieder in kurzen Schritten

Ist ein Prüfungsdatum gesetzt, werden Intervalle so gekappt, dass jede Frage
spätestens einen Tag vor der Prüfung noch einmal drankommt.
"""
from __future__ import annotations

import math
import random

MINUTE = 60.0
DAY = 86400.0
START_EASE = 2.5
MIN_EASE = 1.3
MAX_INTERVAL_DAYS = 365.0
MASTERED_DAYS = 21.0
TARGET_RETENTION = 0.9

GRADE_NAMES = {1: "Nochmal", 2: "Schwer", 3: "Gut", 4: "Leicht"}


def new_card() -> dict:
    return {"state": "new", "ease": START_EASE, "interval": 0.0, "reps": 0, "lapses": 0, "due": 0.0, "last": 0.0}


def _fuzz(days: float, rng: random.Random | None) -> float:
    if days < 2.5 or rng is None:
        return days
    spread = max(1.0, days * 0.05)
    return days + rng.uniform(-spread, spread)


def _cap_for_exam(due: float, now: float, exam_ts: float | None) -> float:
    if not exam_ts or exam_ts <= now:
        return due
    cap = exam_ts - DAY
    if cap > now + 2 * 3600 and due > cap:
        return cap
    return due


def schedule(card: dict | None, grade: int, now: float, exam_ts: float | None = None,
             rng: random.Random | None = None) -> dict:
    """Berechnet den neuen Kartenzustand nach einer Bewertung."""
    if grade not in (1, 2, 3, 4):
        raise ValueError("grade muss 1–4 sein")
    c = dict(card or new_card())
    state = c.get("state", "new")
    ease = float(c.get("ease", START_EASE))
    interval = float(c.get("interval", 0.0))
    reps = int(c.get("reps", 0))
    lapses = int(c.get("lapses", 0))

    if state in ("new", "learning"):
        if grade == 1:
            state, due = "learning", now + 1 * MINUTE
        elif grade == 2:
            state, due = "learning", now + 6 * MINUTE
        elif grade == 3:
            if state == "new":
                # Beim ersten Mal richtig: kurz später noch einmal festigen
                state, due = "learning", now + 10 * MINUTE
            else:
                state, interval, reps = "review", 1.0, reps + 1
                due = now + interval * DAY
        else:
            state, interval, reps = "review", 4.0, reps + 1
            ease = ease + 0.15
            due = now + interval * DAY

    elif state == "relearning":
        if grade == 1:
            due = now + 1 * MINUTE
        elif grade == 2:
            due = now + 10 * MINUTE
        else:
            state, reps = "review", reps + 1
            interval = max(1.0, interval)
            due = now + _fuzz(interval, rng) * DAY

    else:  # review
        elapsed = max(0.0, (now - float(c.get("last") or now)) / DAY)
        if grade == 1:
            lapses += 1
            ease = max(MIN_EASE, ease - 0.2)
            interval = max(1.0, interval * 0.5)
            state, due = "relearning", now + 10 * MINUTE
        else:
            # Spät, aber richtig wiederholt? Dann zählt die tatsächliche Pause mit.
            base = max(interval, min(elapsed, interval * 2))
            if grade == 2:
                ease = max(MIN_EASE, ease - 0.15)
                new_int = max(interval + 1, base * 1.2)
            elif grade == 3:
                new_int = max(interval + 1, base * ease)
            else:
                ease = ease + 0.15
                new_int = max(interval + 2, base * ease * 1.3)
            interval = min(MAX_INTERVAL_DAYS, new_int)
            reps += 1
            due = now + _fuzz(interval, rng) * DAY

    due = _cap_for_exam(due, now, exam_ts)
    c.update(state=state, ease=round(ease, 3), interval=round(interval, 4), reps=reps,
             lapses=lapses, due=due, last=now)
    return c


def preview(card: dict | None, now: float, exam_ts: float | None = None) -> dict[int, float]:
    """Sekunden bis zur nächsten Wiederholung für jede Bewertung (ohne Zufall)."""
    return {g: schedule(card, g, now, exam_ts)["due"] - now for g in (1, 2, 3, 4)}


def retrievability(card: dict | None, now: float) -> float:
    """Geschätzte Wahrscheinlichkeit (0–1), die Frage jetzt noch zu wissen."""
    if not card or card.get("state", "new") == "new":
        return 0.0
    interval = float(card.get("interval") or 0)
    last = float(card.get("last") or 0)
    if interval <= 0 or last <= 0:
        return 0.5
    elapsed = max(0.0, (now - last) / DAY)
    return math.exp(math.log(TARGET_RETENTION) * elapsed / interval)


def is_due(card: dict | None, now: float) -> bool:
    return bool(card) and card.get("state", "new") != "new" and float(card.get("due") or 0) <= now


def is_mastered(card: dict | None) -> bool:
    return bool(card) and card.get("state") == "review" and float(card.get("interval") or 0) >= MASTERED_DAYS


def format_delay(seconds: float) -> str:
    """Kurzform wie '10 min', '3 T', '2 Mo' für die Bewertungsknöpfe."""
    if seconds < 60:
        return "< 1 min"
    if seconds < 3600:
        return f"{round(seconds / 60)} min"
    if seconds < DAY:
        return f"{round(seconds / 3600)} h"
    days = seconds / DAY
    if days < 30:
        return f"{round(days)} T"
    if days < 365:
        return f"{round(days / 30.4, 1):g} Mo".replace(".", ",")
    return f"{round(days / 365, 1):g} J".replace(".", ",")
