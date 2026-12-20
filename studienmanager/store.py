"""Daten im Benutzerordner: Einstellungen (JSON) und Termine/Quellen (SQLite).

Nichts davon liegt im Programmordner, damit es nie im Git-Repository landet.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from typing import Any

from . import APP_NAME

CATEGORIES = ("vorlesung", "uebung", "labor", "klausur", "abgabe", "sonstiges")


def data_dir() -> str:
    override = os.environ.get("STUDIENMANAGER_DATA_DIR")
    if override:
        path = override
    elif sys.platform == "darwin":
        path = os.path.join(os.path.expanduser("~/Library/Application Support"), APP_NAME)
    elif os.name == "nt":
        path = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
    else:
        path = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "studiums-manager")
    os.makedirs(path, exist_ok=True)
    return path


def app_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


DEFAULT_SETTINGS: dict[str, Any] = {
    "notifications": True,
    # Erinnerungen in Minuten vor Beginn, je Kategorie
    "reminders": {
        "klausur": [7 * 24 * 60, 24 * 60, 120],
        "abgabe": [3 * 24 * 60, 24 * 60, 120],
        "vorlesung": [],
        "uebung": [],
        "labor": [60],
        "sonstiges": [60],
    },
    "sync_hours": 6,              # Quellen automatisch alle N Stunden abrufen (0 = nur von Hand)
    "theme": "auto",              # auto | light | dark
    "week_start_hour": 7,
    "week_end_hour": 21,
    "default_view": "week",       # month | week | list
    "show_weekends": True,
    "moodle_in_calendar": True,   # Abgaben aus der Moodle-Verbindung im Kalender zeigen
    "mail_notify": "all",         # all | important (Lehrende/Module) | off
    "webmail_url": "https://webmail.htw-berlin.de/",
}


class Settings:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "settings.json")
        self._lock = threading.Lock()
        self.values = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                for k, v in stored.items():
                    if k in DEFAULT_SETTINGS:
                        self.values[k] = v
        except (OSError, json.JSONDecodeError):
            pass
        # neue Kategorien ergänzen, falls die gespeicherten Einstellungen älter sind
        rem = self.values.get("reminders")
        if not isinstance(rem, dict):
            rem = self.values["reminders"] = {}
        for cat, mins in DEFAULT_SETTINGS["reminders"].items():
            rem.setdefault(cat, list(mins))

    def get(self, key: str) -> Any:
        return self.values.get(key, DEFAULT_SETTINGS.get(key))

    def update(self, changes: dict) -> dict:
        with self._lock:
            for k, v in changes.items():
                if k not in DEFAULT_SETTINGS:
                    continue
                if k == "reminders":
                    v = {c: clean_minutes(v.get(c, [])) for c in CATEGORIES} if isinstance(v, dict) else self.values[k]
                elif isinstance(DEFAULT_SETTINGS[k], bool):
                    v = bool(v)
                elif isinstance(DEFAULT_SETTINGS[k], int):
                    v = int(v)
                self.values[k] = v
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.values, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
            return dict(self.values)


def read_secret(folder: str, name: str) -> dict:
    """Zugangsdaten (z. B. Moodle-Schlüssel) aus einer nur für dich lesbaren Datei."""
    path = os.path.join(folder, f"{name}.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_secret(folder: str, name: str, data: dict | None) -> None:
    path = os.path.join(folder, f"{name}.json")
    if not data:
        if os.path.exists(path):
            os.remove(path)
        return
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(path + ".tmp", path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def clean_minutes(values) -> list[int]:
    out = set()
    for v in values or []:
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if 0 <= n <= 60 * 24 * 60:
            out.add(n)
    return sorted(out, reverse=True)


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,              -- url | file
    url TEXT,
    default_category TEXT NOT NULL DEFAULT 'sonstiges',
    color TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    ics TEXT,
    last_sync REAL,
    last_error TEXT,
    event_count INTEGER DEFAULT 0,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start TEXT NOT NULL,             -- ISO, lokale Zeit oder Datum (ganztägig)
    end TEXT,
    all_day INTEGER NOT NULL DEFAULT 0,
    location TEXT,
    description TEXT,
    category TEXT NOT NULL DEFAULT 'sonstiges',
    module TEXT,
    repeat TEXT,                     -- leer | weekly | biweekly
    repeat_until TEXT,
    reminders TEXT,                  -- JSON-Liste in Minuten oder NULL = Standard der Kategorie
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS overrides (
    source_id TEXT NOT NULL,
    uid TEXT NOT NULL,
    category TEXT,
    module TEXT,
    hidden INTEGER NOT NULL DEFAULT 0,
    reminders TEXT,
    note TEXT,
    PRIMARY KEY (source_id, uid)
);
CREATE TABLE IF NOT EXISTS notified (
    key TEXT PRIMARY KEY,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS modules (
    id TEXT PRIMARY KEY,             -- moodle:<kurs-id>
    moodle_id INTEGER,
    name TEXT NOT NULL,
    shortname TEXT,
    url TEXT,
    start REAL,
    end REAL,
    teachers TEXT,                   -- JSON-Liste
    hidden INTEGER,                  -- NULL = automatisch (nach Semester), 0 = immer zeigen, 1 = ausblenden
    note TEXT,
    synced REAL
);
CREATE TABLE IF NOT EXISTS assignments (
    id TEXT PRIMARY KEY,             -- moodle:<aufgaben-id>
    module_id TEXT NOT NULL,
    cmid INTEGER,
    name TEXT NOT NULL,
    due REAL,
    cutoff REAL,
    opens REAL,
    url TEXT,
    intro TEXT,
    state TEXT,                      -- new | draft | submitted | reopened
    graded INTEGER DEFAULT 0,
    grade TEXT,
    submitted_at REAL,
    nosubmissions INTEGER DEFAULT 0,
    manual_done INTEGER,             -- NULL = wie Moodle, 1 = von Hand erledigt, 0 = von Hand offen
    synced REAL
);
"""


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "kalender.db")
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    # --- Hilfen ---------------------------------------------------------------
    def _all(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args=()) -> dict | None:
        with self._lock:
            r = self.db.execute(sql, args).fetchone()
            return dict(r) if r else None

    def _exec(self, sql: str, args=()) -> int:
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.rowcount

    def meta_get(self, key: str, default: str | None = None) -> str | None:
        r = self._one("SELECT value FROM meta WHERE key=?", (key,))
        return r["value"] if r else default

    def meta_set(self, key: str, value: str) -> None:
        self._exec("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # --- Quellen --------------------------------------------------------------
    def sources(self, with_ics: bool = False) -> list[dict]:
        cols = "*" if with_ics else "id,name,kind,url,default_category,color,enabled,last_sync,last_error,event_count,created"
        return self._all(f"SELECT {cols} FROM sources ORDER BY created")

    def source(self, sid: str) -> dict:
        r = self._one("SELECT * FROM sources WHERE id=?", (sid,))
        if not r:
            raise KeyError("Quelle nicht gefunden")
        return r

    def add_source(self, name: str, kind: str, url: str | None, default_category: str, color: str | None,
                   ics: str | None = None) -> str:
        sid = uuid.uuid4().hex[:12]
        self._exec("INSERT INTO sources(id,name,kind,url,default_category,color,ics,created) VALUES(?,?,?,?,?,?,?,?)",
                   (sid, name, kind, url, default_category, color, ics, time.time()))
        return sid

    def update_source(self, sid: str, **fields) -> None:
        allowed = {"name", "url", "default_category", "color", "enabled", "ics", "last_sync", "last_error", "event_count"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        cols = ", ".join(f"{k}=?" for k in sets)
        self._exec(f"UPDATE sources SET {cols} WHERE id=?", (*sets.values(), sid))

    def delete_source(self, sid: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM sources WHERE id=?", (sid,))
            self.db.execute("DELETE FROM overrides WHERE source_id=?", (sid,))
            self.db.commit()

    # --- eigene Termine -------------------------------------------------------
    def events(self) -> list[dict]:
        return self._all("SELECT * FROM events")

    def event(self, eid: str) -> dict:
        r = self._one("SELECT * FROM events WHERE id=?", (eid,))
        if not r:
            raise KeyError("Termin nicht gefunden")
        return r

    def save_event(self, data: dict) -> str:
        now = time.time()
        eid = data.get("id") or uuid.uuid4().hex[:12]
        reminders = data.get("reminders")
        row = (
            data["title"], data["start"], data.get("end"), 1 if data.get("all_day") else 0, data.get("location") or "",
            data.get("description") or "", data.get("category") or "sonstiges", data.get("module") or "",
            data.get("repeat") or "", data.get("repeat_until") or "",
            None if reminders is None else json.dumps(clean_minutes(reminders)),
        )
        with self._lock:
            exists = self.db.execute("SELECT 1 FROM events WHERE id=?", (eid,)).fetchone()
            if exists:
                self.db.execute("""UPDATE events SET title=?,start=?,end=?,all_day=?,location=?,description=?,category=?,
                                   module=?,repeat=?,repeat_until=?,reminders=?,updated=? WHERE id=?""", (*row, now, eid))
            else:
                self.db.execute("""INSERT INTO events(title,start,end,all_day,location,description,category,module,repeat,
                                   repeat_until,reminders,created,updated,id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (*row, now, now, eid))
            self.db.commit()
        return eid

    def delete_event(self, eid: str) -> None:
        self._exec("DELETE FROM events WHERE id=?", (eid,))

    # --- Anpassungen importierter Termine -------------------------------------
    def overrides(self) -> dict[tuple[str, str], dict]:
        return {(r["source_id"], r["uid"]): r for r in self._all("SELECT * FROM overrides")}

    def set_override(self, source_id: str, uid: str, **fields) -> None:
        cur = self._one("SELECT * FROM overrides WHERE source_id=? AND uid=?", (source_id, uid)) or {}
        merged = {k: cur.get(k) for k in ("category", "module", "hidden", "reminders", "note")}
        for k, v in fields.items():
            if k == "reminders":
                v = None if v is None else json.dumps(clean_minutes(v))
            if k in merged:
                merged[k] = v
        self._exec("""INSERT INTO overrides(source_id,uid,category,module,hidden,reminders,note) VALUES(?,?,?,?,?,?,?)
                      ON CONFLICT(source_id,uid) DO UPDATE SET category=excluded.category, module=excluded.module,
                      hidden=excluded.hidden, reminders=excluded.reminders, note=excluded.note""",
                   (source_id, uid, merged["category"], merged["module"], int(merged["hidden"] or 0),
                    merged["reminders"], merged["note"]))

    def clear_override(self, source_id: str, uid: str) -> None:
        self._exec("DELETE FROM overrides WHERE source_id=? AND uid=?", (source_id, uid))

    # --- Erinnerungen ---------------------------------------------------------
    def claim_notification(self, key: str) -> bool:
        """True, wenn diese Erinnerung noch nicht verschickt wurde (und markiert sie)."""
        with self._lock:
            cur = self.db.execute("INSERT OR IGNORE INTO notified(key,at) VALUES(?,?)", (key, time.time()))
            self.db.commit()
            return cur.rowcount == 1

    # --- Module und Abgaben ---------------------------------------------------
    def modules(self) -> list[dict]:
        rows = self._all("SELECT * FROM modules ORDER BY start DESC, name")
        for r in rows:
            r["teachers"] = json.loads(r["teachers"] or "[]")
        return rows

    def module(self, mid: str) -> dict:
        r = self._one("SELECT * FROM modules WHERE id=?", (mid,))
        if not r:
            raise KeyError("Modul nicht gefunden")
        r["teachers"] = json.loads(r["teachers"] or "[]")
        return r

    def upsert_module(self, m: dict) -> None:
        """Übernimmt Moodle-Daten; eigene Felder (hidden, note) bleiben erhalten."""
        self._exec("""INSERT INTO modules(id,moodle_id,name,shortname,url,start,end,teachers,synced)
                      VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET moodle_id=excluded.moodle_id,
                      name=excluded.name, shortname=excluded.shortname, url=excluded.url, start=excluded.start,
                      end=excluded.end, teachers=COALESCE(excluded.teachers, modules.teachers), synced=excluded.synced""",
                   (m["id"], m.get("moodle_id"), m["name"], m.get("shortname"), m.get("url"), m.get("start"),
                    m.get("end"), None if m.get("teachers") is None else json.dumps(m["teachers"]), time.time()))

    def update_module(self, mid: str, **fields) -> None:
        sets = {k: v for k, v in fields.items() if k in ("hidden", "note")}
        if sets:
            self._exec(f"UPDATE modules SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), mid))

    def assignments(self, module_id: str | None = None) -> list[dict]:
        if module_id:
            return self._all("SELECT * FROM assignments WHERE module_id=? ORDER BY COALESCE(due, 9e12), name", (module_id,))
        return self._all("SELECT * FROM assignments ORDER BY COALESCE(due, 9e12), name")

    def upsert_assignment(self, a: dict) -> None:
        keep_status = a.get("state") is None  # ohne Statusabfrage den alten Stand behalten
        self._exec(f"""INSERT INTO assignments(id,module_id,cmid,name,due,cutoff,opens,url,intro,state,graded,grade,
                      submitted_at,nosubmissions,synced) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(id) DO UPDATE SET module_id=excluded.module_id, cmid=excluded.cmid, name=excluded.name,
                      due=excluded.due, cutoff=excluded.cutoff, opens=excluded.opens, url=excluded.url,
                      intro=excluded.intro, nosubmissions=excluded.nosubmissions, synced=excluded.synced
                      {"" if keep_status else ", state=excluded.state, graded=excluded.graded, grade=excluded.grade, submitted_at=excluded.submitted_at"}""",
                   (a["id"], a["module_id"], a.get("cmid"), a["name"], a.get("due"), a.get("cutoff"), a.get("opens"),
                    a.get("url"), a.get("intro"), a.get("state"), int(bool(a.get("graded"))), a.get("grade"),
                    a.get("submitted_at"), int(bool(a.get("nosubmissions"))), time.time()))

    def set_assignment_done(self, aid: str, done) -> None:
        self._exec("UPDATE assignments SET manual_done=? WHERE id=?", (None if done is None else int(bool(done)), aid))

    def remove_missing(self, table: str, keep_ids: set[str], where: str = "", args=()) -> None:
        assert table in ("modules", "assignments")
        rows = self._all(f"SELECT id FROM {table} {where}", args)
        for r in rows:
            if r["id"] not in keep_ids:
                self._exec(f"DELETE FROM {table} WHERE id=?", (r["id"],))

    def prune_notifications(self, older_than_days: int = 120) -> None:
        self._exec("DELETE FROM notified WHERE at < ?", (time.time() - older_than_days * 86400,))
