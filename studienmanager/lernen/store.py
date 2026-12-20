"""Fortschritt (SQLite) und Einstellungen (JSON) im Benutzerordner."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
from typing import Any



def data_dir() -> str:
    """Gemeinsamer Datenordner des Studiums-Managers."""
    from ..store import data_dir as _data_dir
    return _data_dir()


def app_dir() -> str:
    """Programmordner (dort liegen Vorlage.LRNSET und LRNSET_FORMAT.md)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def old_lernset_dir() -> str:
    """Datenordner des eigenständigen Lernset-Programms (für die Übernahme des Fortschritts)."""
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~/Library/Application Support"), "Lernset")
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Lernset")
    return os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "lernset")


DEFAULT_SETTINGS: dict[str, Any] = {
    "sets_dir": "",               # leer = <Datenordner>/Lernsets
    "new_per_day": 20,            # neue Fragen pro Tag und Lernset
    "max_reviews_per_session": 200,
    "notifications": True,
    "reminder_hour": 18,
    "reminder_minute": 0,
    "exam_questions": 20,
    "exam_minutes": 30,
    "theme": "auto",              # auto | light | dark
    "editor_font_size": 14,
    "exam_dates": {},             # set_id -> "JJJJ-MM-TT" (überschreibt exam_date in der Datei)
}


class Settings:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "lernen-settings.json")
        self._lock = threading.Lock()
        self.values = dict(DEFAULT_SETTINGS)
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                self.values.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
        except (OSError, json.JSONDecodeError):
            pass

    def sets_dir(self) -> str:
        folder = self.values.get("sets_dir") or os.path.join(os.path.dirname(self.path), "Lernsets")
        folder = os.path.expanduser(folder)
        os.makedirs(folder, exist_ok=True)
        return folder

    def get(self, key: str) -> Any:
        return self.values.get(key, DEFAULT_SETTINGS.get(key))

    def update(self, changes: dict) -> dict:
        with self._lock:
            for key, value in changes.items():
                if key not in DEFAULT_SETTINGS:
                    continue
                default = DEFAULT_SETTINGS[key]
                if isinstance(default, bool):
                    value = bool(value)
                elif isinstance(default, int):
                    value = int(value)
                elif isinstance(default, dict):
                    value = dict(value or {})
                else:
                    value = str(value)
                self.values[key] = value
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.values, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        return dict(self.values)


SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    set_id TEXT NOT NULL, qid TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'new', ease REAL NOT NULL DEFAULT 2.5,
    interval REAL NOT NULL DEFAULT 0, reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
    last REAL NOT NULL DEFAULT 0, first_seen REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (set_id, qid)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    set_id TEXT NOT NULL, qid TEXT NOT NULL, grade INTEGER,
    correct INTEGER, mode TEXT NOT NULL, duration REAL
);
CREATE INDEX IF NOT EXISTS reviews_set_ts ON reviews(set_id, ts);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, set_id TEXT NOT NULL, mode TEXT NOT NULL,
    started REAL NOT NULL, ended REAL, answered INTEGER DEFAULT 0, correct INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "lernen.db")
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # --- Karten -----------------------------------------------------------
    def cards(self, set_id: str) -> dict[str, dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM cards WHERE set_id=?", (set_id,)).fetchall()
        return {r["qid"]: dict(r) for r in rows}

    def card(self, set_id: str, qid: str) -> dict | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM cards WHERE set_id=? AND qid=?", (set_id, qid)).fetchone()
        return dict(row) if row else None

    def save_card(self, set_id: str, qid: str, card: dict) -> None:
        with self._lock:
            first = self.db.execute("SELECT first_seen FROM cards WHERE set_id=? AND qid=?", (set_id, qid)).fetchone()
            first_seen = first["first_seen"] if first and first["first_seen"] else card.get("last") or time.time()
            self.db.execute(
                """INSERT INTO cards (set_id, qid, state, ease, interval, reps, lapses, due, last, first_seen)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(set_id, qid) DO UPDATE SET state=excluded.state, ease=excluded.ease,
                   interval=excluded.interval, reps=excluded.reps, lapses=excluded.lapses,
                   due=excluded.due, last=excluded.last""",
                (set_id, qid, card["state"], card["ease"], card["interval"], card["reps"],
                 card["lapses"], card["due"], card["last"], first_seen),
            )
            self.db.commit()

    def reset_set(self, set_id: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM cards WHERE set_id=?", (set_id,))
            self.db.execute("DELETE FROM reviews WHERE set_id=?", (set_id,))
            self.db.execute("DELETE FROM sessions WHERE set_id=?", (set_id,))
            self.db.commit()

    # --- Verlauf ----------------------------------------------------------
    def log_review(self, set_id: str, qid: str, grade: int | None, correct: bool | None,
                   mode: str, duration: float | None, ts: float | None = None) -> None:
        with self._lock:
            self.db.execute(
                "INSERT INTO reviews (ts, set_id, qid, grade, correct, mode, duration) VALUES (?,?,?,?,?,?,?)",
                (ts or time.time(), set_id, qid, grade, None if correct is None else int(bool(correct)), mode, duration),
            )
            self.db.commit()

    def reviews(self, set_id: str | None = None, since: float = 0) -> list[dict]:
        sql = "SELECT * FROM reviews WHERE ts>=?"
        args: list[Any] = [since]
        if set_id:
            sql += " AND set_id=?"
            args.append(set_id)
        with self._lock:
            return [dict(r) for r in self.db.execute(sql + " ORDER BY ts", args).fetchall()]

    def last_review_ts(self, set_id: str) -> float:
        with self._lock:
            row = self.db.execute("SELECT MAX(ts) AS t FROM reviews WHERE set_id=? AND mode!='exam'", (set_id,)).fetchone()
        return float(row["t"] or 0)

    def new_introduced_since(self, set_id: str, since: float) -> int:
        with self._lock:
            row = self.db.execute("SELECT COUNT(*) AS n FROM cards WHERE set_id=? AND first_seen>=?", (set_id, since)).fetchone()
        return int(row["n"])

    # --- Sitzungen --------------------------------------------------------
    def start_session(self, set_id: str, mode: str) -> int:
        with self._lock:
            cur = self.db.execute("INSERT INTO sessions (set_id, mode, started) VALUES (?,?,?)", (set_id, mode, time.time()))
            self.db.commit()
            return int(cur.lastrowid)

    def end_session(self, session_id: int, answered: int, correct: int) -> None:
        with self._lock:
            self.db.execute("UPDATE sessions SET ended=?, answered=?, correct=? WHERE id=?",
                            (time.time(), answered, correct, session_id))
            self.db.commit()

    def sessions(self, set_id: str | None = None, limit: int = 20) -> list[dict]:
        sql = "SELECT * FROM sessions WHERE ended IS NOT NULL"
        args: list[Any] = []
        if set_id:
            sql += " AND set_id=?"
            args.append(set_id)
        sql += " ORDER BY started DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # --- Kleinkram ---------------------------------------------------------
    def meta_get(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def meta_set(self, key: str, value: str) -> None:
        with self._lock:
            self.db.execute("INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
            self.db.commit()


def migrate_from_old_lernset(target_dir: str, old_dir: str | None = None, old_sets_dirs: list[str] | None = None) -> list[str]:
    """Übernimmt beim ersten Start Fortschritt, Einstellungen und Lernsets des alten Lernset-Programms.

    Kopiert nur, löscht nichts. Gibt eine Liste der übernommenen Dinge zurück.
    """
    import shutil
    done: list[str] = []
    marker = os.path.join(target_dir, ".lernset-uebernommen")
    if os.path.exists(marker):
        return done
    os.makedirs(target_dir, exist_ok=True)
    old_dir = old_dir or old_lernset_dir()
    db_old, db_new = os.path.join(old_dir, "fortschritt.db"), os.path.join(target_dir, "lernen.db")
    if os.path.isfile(db_old) and not os.path.exists(db_new):
        src = sqlite3.connect(db_old)
        dst = sqlite3.connect(db_new)
        src.backup(dst)  # sicher, auch wenn das alte Programm gerade läuft
        dst.close()
        src.close()
        done.append("Lernfortschritt")
    st_old, st_new = os.path.join(old_dir, "settings.json"), os.path.join(target_dir, "lernen-settings.json")
    old_settings: dict = {}
    if os.path.isfile(st_old):
        try:
            with open(st_old, encoding="utf-8") as fh:
                old_settings = json.load(fh) or {}
        except (OSError, json.JSONDecodeError):
            old_settings = {}
    if old_settings and not os.path.exists(st_new):
        keep = {k: v for k, v in old_settings.items() if k in DEFAULT_SETTINGS and k != "sets_dir"}
        with open(st_new, "w", encoding="utf-8") as fh:
            json.dump(keep, fh, ensure_ascii=False, indent=2)
        done.append("Einstellungen und Prüfungstermine")
    # Lernsets kopieren (alter Ordner aus den Einstellungen oder bekannte Programmordner)
    candidates = [old_settings.get("sets_dir") or ""] + list(old_sets_dirs or [])
    new_sets = os.path.join(target_dir, "Lernsets")
    copied = 0
    for folder in candidates:
        folder = os.path.expanduser(folder or "")
        if not folder or not os.path.isdir(folder):
            continue
        os.makedirs(new_sets, exist_ok=True)
        for name in os.listdir(folder):
            if name.lower().endswith(".lrnset") and not os.path.exists(os.path.join(new_sets, name)):
                shutil.copy2(os.path.join(folder, name), os.path.join(new_sets, name))
                copied += 1
        break
    if copied:
        done.append(f"{copied} Lernsets")
    os.makedirs(target_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(", ".join(done) or "nichts gefunden")
    return done
