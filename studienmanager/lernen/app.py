"""Lernfunktion: Lernsets laden, Sitzungen, Bewertung, Statistik und die JSON-API unter /lernen/api/."""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from . import __version__, grading, srs
from .lrnset import LrnsetError, is_lrnset_file, load_folder, validate
from .store import Settings, Store, app_dir, data_dir

LEARN_MODES = ("learn", "new", "weak")       # verändern den Wiederholungsplan
PRACTICE_MODES = ("cram", "exam")            # nur Protokoll, kein Einfluss auf den Plan


def start_of_today(now: float | None = None) -> float:
    d = dt.date.fromtimestamp(now or time.time())
    return time.mktime(d.timetuple())


def parse_date(text: str) -> float | None:
    try:
        d = dt.date.fromisoformat(str(text).strip())
    except ValueError:
        return None
    return time.mktime(d.timetuple()) + 8 * 3600


def interleave_topics(questions: list[dict]) -> list[dict]:
    """Neue Fragen abwechselnd aus allen Themen (Reihenfolge innerhalb eines Themas bleibt)."""
    groups: dict[str, list[dict]] = {}
    for q in questions:
        groups.setdefault(q["topic"], []).append(q)
    out: list[dict] = []
    while any(groups.values()):
        for topic in list(groups):
            if groups[topic]:
                out.append(groups[topic].pop(0))
    return out


class App:
    def __init__(self, settings: Settings | None = None, store: Store | None = None, exam_lookup=None):
        self.settings = settings or Settings()
        self.store = store or Store()
        # exam_lookup(lernset) -> (JJJJ-MM-TT, Beschreibung) | None: Klausur aus dem Kalender
        self.exam_lookup = exam_lookup
        self._sets: dict[str, dict] = {}
        self._problems: list[dict] = []
        self._loaded_sig = None
        self._lock = threading.Lock()
        self.reload(force=True)

    # --- Lernsets laden ----------------------------------------------------
    def _signature(self, folder: str):
        sig = []
        for root, _d, files in os.walk(folder):
            for f in files:
                if is_lrnset_file(f):
                    p = os.path.join(root, f)
                    try:
                        sig.append((p, os.path.getmtime(p), os.path.getsize(p)))
                    except OSError:
                        pass
        return (folder, tuple(sorted(sig)))

    def reload(self, force: bool = False) -> None:
        folder = self.settings.sets_dir()
        sig = self._signature(folder)
        with self._lock:
            if force or sig != self._loaded_sig:
                self._sets, self._problems = load_folder(folder)
                self._loaded_sig = sig

    def get_set(self, set_id: str) -> dict:
        self.reload()
        s = self._sets.get(set_id)
        if not s:
            raise KeyError(f"Lernset {set_id!r} nicht gefunden")
        return s

    def exam_info(self, s: dict) -> tuple[str, str]:
        """(Datum, Quelle): eigener Eintrag > Kalender (Klausur) > Datum in der Datei."""
        own = (self.settings.get("exam_dates") or {}).get(s["id"])
        if own:
            return own, "eigener Eintrag"
        if self.exam_lookup:
            try:
                hit = self.exam_lookup(s)
            except Exception:  # noqa: BLE001 – Kalenderfehler dürfen das Lernen nicht blockieren
                hit = None
            if hit:
                return hit[0], f"Kalender: {hit[1]}"
        if s.get("exam_date"):
            return s["exam_date"], "Lernset-Datei"
        return "", ""

    def exam_ts(self, s: dict) -> float | None:
        date = self.exam_info(s)[0]
        return parse_date(date) if date else None

    def exam_date_str(self, s: dict) -> str:
        return self.exam_info(s)[0]

    # --- Übersichten ---------------------------------------------------------
    def summary(self, s: dict, now: float | None = None) -> dict:
        now = now or time.time()
        cards = self.store.cards(s["id"])
        ids = {q["id"] for q in s["questions"]}
        counts = {"new": 0, "learning": 0, "due": 0, "review": 0, "mastered": 0}
        next_due = None
        retention_sum = 0.0
        for q in s["questions"]:
            c = cards.get(q["id"])
            if not c or c["state"] == "new":
                counts["new"] += 1
                continue
            retention_sum += srs.retrievability(c, now)
            if c["state"] in ("learning", "relearning"):
                counts["learning"] += 1
            else:
                counts["review"] += 1
            if srs.is_mastered(c):
                counts["mastered"] += 1
            if c["due"] <= now:
                counts["due"] += 1
            elif next_due is None or c["due"] < next_due:
                next_due = c["due"]
        total = len(s["questions"])
        recent = [r for r in self.store.reviews(s["id"], since=now - 7 * 86400) if r["correct"] is not None]
        accuracy7 = (sum(r["correct"] for r in recent) / len(recent)) if recent else None
        exam_ts = self.exam_ts(s)
        exam_days = None
        if exam_ts:
            exam_days = int((start_of_today(exam_ts) - start_of_today(now)) // 86400)
        new_today = self.store.new_introduced_since(s["id"], start_of_today(now))
        new_available = min(counts["new"], max(0, int(self.settings.get("new_per_day")) - new_today))
        return {
            "id": s["id"], "title": s["title"], "subject": s["subject"], "description": s["description"],
            "file": s["file"], "author": s["author"], "topics": s["topics"], "total": total,
            "types": sorted({q["type"] for q in s["questions"]}),
            **counts, "new_available": new_available,
            "seen": total - counts["new"],
            "knowledge": round(retention_sum / total * 100) if total else 0,
            "mastery": round(counts["mastered"] / total * 100) if total else 0,
            "last_review": self.store.last_review_ts(s["id"]) or None,
            "next_due": next_due, "accuracy7": accuracy7,
            "exam_date": self.exam_date_str(s), "exam_source": self.exam_info(s)[1], "exam_days_left": exam_days,
            "warnings": s.get("warnings", []), "orphaned": len(set(cards) - ids),
        }

    def library(self) -> dict:
        self.reload()
        now = time.time()
        sets = [self.summary(s, now) for s in self._sets.values()]
        sets.sort(key=lambda x: (-(x["due"] > 0), x["exam_days_left"] if x["exam_days_left"] is not None and x["exam_days_left"] >= 0 else 9999, x["title"].lower()))
        return {"sets": sets, "problems": self._problems, "sets_dir": self.settings.sets_dir(), "now": now}

    def set_detail(self, set_id: str) -> dict:
        s = self.get_set(set_id)
        now = time.time()
        cards = self.store.cards(set_id)
        reviews = self.store.reviews(set_id)
        by_q: dict[str, list] = {}
        for r in reviews:
            if r["correct"] is not None:
                by_q.setdefault(r["qid"], []).append(r["correct"])
        topics = {}
        questions = []
        for q in s["questions"]:
            c = cards.get(q["id"])
            t = topics.setdefault(q["topic"], {"topic": q["topic"], "total": 0, "seen": 0, "mastered": 0,
                                                "due": 0, "right": 0, "answered": 0, "knowledge": 0.0})
            t["total"] += 1
            hist = by_q.get(q["id"], [])
            t["answered"] += len(hist)
            t["right"] += sum(hist)
            r = srs.retrievability(c, now)
            t["knowledge"] += r
            if c and c["state"] != "new":
                t["seen"] += 1
                t["mastered"] += int(srs.is_mastered(c))
                t["due"] += int(c["due"] <= now)
            questions.append({
                "id": q["id"], "type": q["type"], "topic": q["topic"],
                "question": q["question"][:160], "state": c["state"] if c else "new",
                "due": c["due"] if c else None, "interval": c["interval"] if c else 0,
                "lapses": c["lapses"] if c else 0, "retention": round(r * 100),
                "answered": len(hist), "right": sum(hist),
            })
        for t in topics.values():
            t["knowledge"] = round(t["knowledge"] / t["total"] * 100) if t["total"] else 0
            t["accuracy"] = round(t["right"] / t["answered"] * 100) if t["answered"] else None
        return {"summary": self.summary(s, now), "topics": list(topics.values()), "questions": questions,
                "sessions": self.store.sessions(set_id, 10)}

    # --- Sitzungen ---------------------------------------------------------
    def client_question(self, s: dict, q: dict, card: dict | None, now: float) -> dict:
        out = {k: q[k] for k in ("id", "type", "question", "topic", "hint", "difficulty")}
        if q["type"] == "mc":
            order = list(range(len(q["options"])))
            if q.get("shuffle", True):
                random.shuffle(order)
            out["options"] = [{"index": i, "text": q["options"][i]} for i in order]
            out["multi"] = q["multi"]
        elif q["type"] == "number":
            out["unit"] = q["unit"]
        elif q["type"] == "code":
            out["language"] = q["language"]
            out["starter"] = q["starter"]
            out["test_names"] = [t.get("name") or t.get("call") or (("Eingabe: " + str(t.get("stdin")).strip()) if t.get("stdin") else f"Test {i+1}")
                                 for i, t in enumerate(q["tests"])]
            if q.get("test_code"):
                out["test_names"].append("Zusatztests")
        out["state"] = card["state"] if card else "new"
        return out

    def build_session(self, set_id: str, mode: str, topics: list[str] | None, count: int | None,
                      qids: list[str] | None = None) -> dict:
        s = self.get_set(set_id)
        now = time.time()
        cards = self.store.cards(set_id)
        qs = [q for q in s["questions"] if not topics or q["topic"] in topics]
        if qids:
            wanted = set(qids)
            qs = [q for q in qs if q["id"] in wanted]
        limit = int(self.settings.get("max_reviews_per_session"))
        picked: list[dict] = []

        if mode == "learn":
            due = sorted([q for q in qs if q["id"] in cards and cards[q["id"]]["state"] != "new"
                          and cards[q["id"]]["due"] <= now], key=lambda q: cards[q["id"]]["due"])
            new_today = self.store.new_introduced_since(set_id, start_of_today(now))
            allowed = max(0, int(self.settings.get("new_per_day")) - new_today)
            if count:
                allowed = max(allowed, int(count))
            fresh = interleave_topics([q for q in qs if q["id"] not in cards or cards[q["id"]]["state"] == "new"])[:allowed]
            while due or fresh:
                for _ in range(3):
                    if due:
                        picked.append(due.pop(0))
                if fresh:
                    picked.append(fresh.pop(0))
            picked = picked[:limit]
        elif mode == "new":
            n = int(count or self.settings.get("new_per_day"))
            picked = interleave_topics([q for q in qs if q["id"] not in cards or cards[q["id"]]["state"] == "new"])[:n]
        elif mode == "weak":
            seen = [q for q in qs if q["id"] in cards and cards[q["id"]]["state"] != "new"]

            def weakness(q):
                c = cards[q["id"]]
                return c["lapses"] * 2 + (srs.START_EASE - c["ease"]) * 2 + (1 - srs.retrievability(c, now))
            seen.sort(key=weakness, reverse=True)
            picked = seen[: int(count or 20)]
        elif mode == "cram":
            picked = list(qs)
            random.shuffle(picked)
            if count:
                picked = picked[: int(count)]
        elif mode == "exam":
            n = int(count or self.settings.get("exam_questions"))
            picked = random.sample(qs, min(n, len(qs)))
        else:
            raise ValueError(f"Unbekannter Modus {mode!r}")

        session_id = self.store.start_session(set_id, mode)
        exam_ts = self.exam_ts(s)
        questions = []
        for q in picked:
            cq = self.client_question(s, q, cards.get(q["id"]), now)
            if mode in LEARN_MODES:
                cq["preview"] = {g: srs.format_delay(v) for g, v in srs.preview(cards.get(q["id"]), now, exam_ts).items()}
            questions.append(cq)
        return {"session_id": session_id, "mode": mode, "set": self.summary(s, now), "questions": questions,
                "exam_minutes": int(self.settings.get("exam_minutes")) if mode == "exam" else None}

    def grade(self, set_id: str, qid: str, answer) -> dict:
        s = self.get_set(set_id)
        q = next((x for x in s["questions"] if x["id"] == qid), None)
        if not q:
            raise KeyError(f"Frage {qid!r} nicht gefunden")
        res = grading.grade(q, answer)
        if q["type"] == "mc":
            res["options"] = q["options"]
        card = self.store.card(set_id, qid)
        res["preview"] = {g: srs.format_delay(v) for g, v in srs.preview(card, time.time(), self.exam_ts(s)).items()}
        return res

    def review(self, set_id: str, qid: str, grade: int | None, correct, mode: str, duration: float | None) -> dict:
        s = self.get_set(set_id)
        now = time.time()
        self.store.log_review(set_id, qid, grade, correct, mode, duration, now)
        if mode in LEARN_MODES and grade:
            card = srs.schedule(self.store.card(set_id, qid), int(grade), now, self.exam_ts(s), random.Random())
            self.store.save_card(set_id, qid, card)
            return {"card": card, "next": srs.format_delay(card["due"] - now),
                    "requeue": card["state"] in ("learning", "relearning") and card["due"] - now < 30 * 60}
        return {"card": None, "next": None, "requeue": False}

    # --- Statistik ---------------------------------------------------------
    def stats(self) -> dict:
        self.reload()
        now = time.time()
        today = start_of_today(now)
        reviews = self.store.reviews(since=today - 7 * 17 * 86400)
        per_day: dict[str, dict] = {}
        for r in reviews:
            key = dt.date.fromtimestamp(r["ts"]).isoformat()
            d = per_day.setdefault(key, {"n": 0, "right": 0, "graded": 0, "seconds": 0.0})
            d["n"] += 1
            d["seconds"] += float(r["duration"] or 0)
            if r["correct"] is not None:
                d["graded"] += 1
                d["right"] += r["correct"]
        streak = 0
        day = dt.date.fromtimestamp(now)
        if day.isoformat() not in per_day:
            day -= dt.timedelta(days=1)
        while day.isoformat() in per_day:
            streak += 1
            day -= dt.timedelta(days=1)
        forecast = [0] * 14
        overdue = 0
        for s in self._sets.values():
            for c in self.store.cards(s["id"]).values():
                if c["state"] == "new" or c["qid"] not in {q["id"] for q in s["questions"]}:
                    continue
                if c["due"] <= now:
                    overdue += 1
                else:
                    idx = int((start_of_today(c["due"]) - today) // 86400)
                    if 0 <= idx < 14:
                        forecast[idx] += 1
        forecast[0] += overdue
        total_reviews = len(self.store.reviews())
        return {"per_day": per_day, "streak": streak, "forecast": forecast, "today": dt.date.fromtimestamp(now).isoformat(),
                "total_reviews": total_reviews,
                "sets": [self.summary(s, now) for s in self._sets.values()]}

    # --- Verwaltung --------------------------------------------------------
    def import_set(self, filename: str, content: str, overwrite: bool = False) -> dict:
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LrnsetError(f"Kein gültiges JSON (Zeile {exc.lineno}): {exc.msg}")
        lernset, warnings = validate(data, filename)
        base = os.path.basename(filename or "") or f"{lernset['id']}.LRNSET"
        base = re.sub(r"[^\w .()-]", "_", base)
        if not is_lrnset_file(base):
            base += ".LRNSET"
        target = os.path.join(self.settings.sets_dir(), base)
        self.reload()
        existing = self._sets.get(lernset["id"])
        if existing and os.path.abspath(existing["path"]) != os.path.abspath(target):
            target = existing["path"]
        if os.path.exists(target) and not overwrite:
            return {"ok": False, "exists": True, "file": os.path.basename(target),
                    "message": f"{os.path.basename(target)} gibt es schon. Ersetzen? Dein Lernfortschritt bleibt erhalten."}
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        self.reload(force=True)
        return {"ok": True, "id": lernset["id"], "title": lernset["title"], "warnings": warnings,
                "questions": len(lernset["questions"])}

    def set_exam_date(self, set_id: str, date: str) -> None:
        dates = dict(self.settings.get("exam_dates") or {})
        if date:
            if parse_date(date) is None:
                raise ValueError("Datum bitte als JJJJ-MM-TT")
            dates[set_id] = date
        else:
            dates.pop(set_id, None)
        self.settings.update({"exam_dates": dates})
        s = self.get_set(set_id)
        exam_ts = self.exam_ts(s)
        if exam_ts:  # bestehende Termine an die Prüfung anpassen
            now = time.time()
            for qid, c in self.store.cards(set_id).items():
                if c["state"] == "review" and c["due"] > exam_ts - 86400 > now + 2 * 3600:
                    c["due"] = exam_ts - 86400
                    self.store.save_card(set_id, qid, c)


def open_path(path: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", path])


# --- Erinnerungen (laufen über die Benachrichtigungen des Studiums-Managers) ---------
THROTTLE_SECONDS = 4 * 3600


def reminder_messages(overview: list[dict]) -> list[tuple[str, str]]:
    """Baut aus der Bibliotheksübersicht die Erinnerungstexte (Titel, Text)."""
    msgs = []
    for s in overview:
        days = s.get("exam_days_left")
        exam = ""
        if days is not None and 0 <= days <= 14:
            exam = "Prüfung heute! " if days == 0 else f"Prüfung in {days} Tag{'en' if days != 1 else ''}. "
        if s["due"] > 0:
            msgs.append((s["title"], f"{exam}{s['due']} Frage{'n' if s['due'] != 1 else ''} fällig – jetzt wiederholen."))
        elif exam and s["new"] > 0:
            msgs.append((s["title"], f"{exam}{s['new']} Fragen hast du noch nie gelernt."))
    return msgs


def check_and_notify(app: "App", send, force: bool = False, now: float | None = None) -> list[tuple[str, str]]:
    """Einmal am Tag ab der eingestellten Uhrzeit (danach höchstens alle 4 Stunden) an fällige Fragen erinnern."""
    if not force and not app.settings.get("notifications"):
        return []
    now = now or time.time()
    if not force:
        t = time.localtime(now)
        if (t.tm_hour, t.tm_min) < (int(app.settings.get("reminder_hour")), int(app.settings.get("reminder_minute"))):
            return []
        last = float(app.store.meta_get("last_notify", "0") or 0)
        if now - last < THROTTLE_SECONDS:
            return []
    msgs = reminder_messages(app.library()["sets"])
    if not msgs:
        return []
    if len(msgs) == 1:
        send("Lernset", msgs[0][1], subtitle=msgs[0][0])
    else:
        body = " · ".join(f"{t}: {m.split(' – ')[0]}" for t, m in msgs[:3])
        send("Lernsets", body, subtitle=f"{len(msgs)} Lernsets wollen wiederholt werden")
    app.store.meta_set("last_notify", str(now))
    return msgs


# --- API -----------------------------------------------------------------------------

def api_get(app: "App", path: str, qs: dict):
    if path == "/api/library":
        return app.library()
    if path == "/api/set":
        return app.set_detail(qs["id"])
    if path == "/api/stats":
        return app.stats()
    if path == "/api/settings":
        return {"settings": app.settings.values, "sets_dir": app.settings.sets_dir(),
                "data_dir": data_dir(), "app_dir": app_dir(), "version": __version__,
                "reminder_installed": True, "embedded": True, "platform": sys.platform}
    if path == "/api/template":
        with open(os.path.join(app_dir(), "Vorlage.LRNSET"), encoding="utf-8") as fh:
            return {"content": fh.read()}
    if path == "/api/format":
        with open(os.path.join(app_dir(), "LRNSET_FORMAT.md"), encoding="utf-8") as fh:
            return {"content": fh.read()}
    raise LookupError


def api_post(app: "App", path: str, b: dict, send):
    if path == "/api/session/start":
        return app.build_session(b["set_id"], b.get("mode", "learn"), b.get("topics") or None,
                                 b.get("count"), b.get("qids") or None)
    if path == "/api/grade":
        return app.grade(b["set_id"], b["qid"], b.get("answer"))
    if path == "/api/review":
        return app.review(b["set_id"], b["qid"], b.get("grade"), b.get("correct"),
                          b.get("mode", "learn"), b.get("duration"))
    if path == "/api/session/end":
        app.store.end_session(int(b["session_id"]), int(b.get("answered", 0)), int(b.get("correct", 0)))
        return {"ok": True}
    if path == "/api/settings":
        values = app.settings.update(b.get("settings", {}))
        app.reload(force=True)
        return {"settings": values, "sets_dir": app.settings.sets_dir(), "message": ""}
    if path == "/api/reminder":
        return {"ok": True, "installed": True,
                "message": "Erinnerungen laufen über den Studiums-Manager (Einstellungen → Benachrichtigungen)."}
    if path == "/api/notify/test":
        msgs = reminder_messages(app.library()["sets"])
        if msgs:
            sent = send("Lernset", msgs[0][1], subtitle=msgs[0][0])
        else:
            sent = send("Lernset", "Benachrichtigungen funktionieren. Gerade ist nichts fällig.")
        return {"ok": sent}
    if path == "/api/import":
        try:
            return app.import_set(b.get("filename", ""), b["content"], bool(b.get("overwrite")))
        except LrnsetError as exc:
            return {"ok": False, "message": str(exc)}
    if path == "/api/set/exam-date":
        app.set_exam_date(b["set_id"], b.get("date", ""))
        return {"ok": True}
    if path == "/api/set/reset":
        app.store.reset_set(b["set_id"])
        return {"ok": True}
    if path == "/api/reload":
        app.reload(force=True)
        return app.library()
    if path == "/api/open":
        target = {"sets": app.settings.sets_dir(), "data": data_dir(), "app": app_dir()}.get(b.get("what"), app.settings.sets_dir())
        if b.get("set_id"):
            target = os.path.dirname(app.get_set(b["set_id"])["path"])
        open_path(target)
        return {"ok": True}
    raise LookupError
