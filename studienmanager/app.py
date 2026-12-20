"""Programmlogik: Termine abfragen, Quellen abrufen, Erinnerungen prüfen."""
from __future__ import annotations

import datetime as dt
import threading
import time

import os
import re

from . import mail, moodle, notify, termine
from .store import CATEGORIES, Settings, Store, read_secret, write_secret
from .termine import CATEGORY_LABELS, IcsError

SOURCE_COLORS = ["#2457a6", "#7a3fb0", "#0f7a6b", "#b4541a", "#a6245a", "#4f6b12"]
MAX_RANGE_DAYS = 800


def fmt_offset(minutes: int) -> str:
    if minutes == 0:
        return "jetzt"
    if minutes % (7 * 1440) == 0:
        w = minutes // (7 * 1440)
        return f"in {w} Woche{'n' if w != 1 else ''}"
    if minutes % 1440 == 0:
        d = minutes // 1440
        return "morgen" if d == 1 else f"in {d} Tagen"
    if minutes % 60 == 0:
        h = minutes // 60
        return f"in {h} Stunde{'n' if h != 1 else ''}"
    return f"in {minutes} Minuten"


class App:
    def __init__(self, settings: Settings | None = None, store: Store | None = None):
        self.settings = settings or Settings()
        self.store = store or Store()
        self._sync_lock = threading.Lock()
        self._mail_lock = threading.Lock()
        self.imap_factory = None   # nur für Tests
        self.smtp_factory = None
        self._lernen = None
        self._lernen_lock = threading.Lock()
        self._exam_cache: tuple[float, list[dict]] = (0.0, [])

    # --- Termine --------------------------------------------------------------
    def events_between(self, start: dt.datetime, end: dt.datetime, include_errors: list | None = None) -> list[dict]:
        if end <= start:
            raise ValueError("Das Ende des Zeitraums liegt vor dem Anfang.")
        if (end - start).days > MAX_RANGE_DAYS:
            raise ValueError("Zeitraum zu groß.")
        overrides = self.store.overrides()
        out: list[dict] = []
        for src in self.store.sources(with_ics=True):
            if not src["enabled"]:
                continue
            try:
                out.extend(termine.expand_source(src, start, end, overrides))
            except Exception as exc:  # noqa: BLE001 – eine kaputte Quelle soll den Rest nicht blockieren
                if include_errors is not None:
                    include_errors.append({"source": src["name"], "error": str(exc)})
        for ev in self.store.events():
            out.extend(termine.expand_manual(ev, start, end))
        if self.settings.get("moodle_in_calendar"):
            out = self._merge_assignments(out, start, end)
        out.sort(key=termine.sort_key)
        return out

    def _merge_assignments(self, events: list[dict], start: dt.datetime, end: dt.datetime) -> list[dict]:
        """Abgaben aus der Moodle-Verbindung in den Kalender; doppelte Einträge aus dem Moodle-iCal fallen weg."""
        modules = {m["id"]: m for m in self.store.modules()}
        now = time.time()
        added = []
        for a in self.store.assignments():
            if not a["due"]:
                continue
            due = dt.datetime.fromtimestamp(a["due"]).replace(second=0, microsecond=0)
            if not (start <= due < end):
                continue
            mod = modules.get(a["module_id"]) or {}
            st = assignment_status(a, now)
            added.append({
                "id": f"assign:{a['id']}",
                "uid": a["id"],
                "source_id": None,
                "source_name": "Moodle (Verbindung)",
                "title": a["name"],
                "start": due.isoformat(timespec="minutes"),
                "end": due.isoformat(timespec="minutes"),
                "all_day": False,
                "location": "",
                "description": "",
                "url": a.get("url") or "",
                "category": "abgabe",
                "module": mod.get("name") or "",
                "module_id": a["module_id"],
                "recurring": False,
                "reminders": None,
                "note": "",
                "editable": False,
                "assignment": True,
                "status": st,
                "done": st in ("abgegeben", "bewertet", "erledigt"),
                "color": None,
            })
        if not added:
            return events
        keys = {(e["start"], _norm(e["title"])) for e in added}
        times = {}
        for e in added:
            times.setdefault(e["start"], []).append(_norm(e["title"]))
        def duplicate(ev):
            if ev.get("source_id") is None or ev["category"] != "abgabe":
                return False
            names = times.get(ev["start"])
            if not names:
                return False
            t = _norm(ev["title"])
            return (ev["start"], t) in keys or any(n and n in t for n in names)
        return [e for e in events if not duplicate(e)] + added

    def range_query(self, start: str, end: str) -> dict:
        errors: list = []
        events = self.events_between(termine.parse_local(start), termine.parse_local(end), errors)
        return {"events": events, "errors": errors}

    def upcoming(self, days: int = 60, now: dt.datetime | None = None) -> dict:
        """Nächste Klausuren und Abgaben für die Seitenleiste."""
        now = now or dt.datetime.now().replace(second=0, microsecond=0)
        start = now - dt.timedelta(days=1)
        events = self.events_between(start, now + dt.timedelta(days=days))
        def not_over(e):
            end = termine.parse_local(e["end"] or e["start"])
            return end > now if not e["all_day"] else end.date() > now.date()
        exams = [e for e in events if e["category"] == "klausur" and not_over(e)]
        due = [e for e in events if e["category"] == "abgabe" and not e.get("done") and not_over(e)]
        today = [e for e in events if e["start"][:10] == now.date().isoformat() and not_over(e)]
        return {"exams": exams[:12], "deadlines": due[:12], "today": today}

    def modules(self) -> list[str]:
        now = dt.datetime.now()
        names = {e["module"] for e in self.events_between(now - dt.timedelta(days=180), now + dt.timedelta(days=240))
                 if e.get("module")}
        return sorted(names, key=str.lower)

    # --- eigene Termine -------------------------------------------------------
    def save_event(self, data: dict) -> str:
        title = (data.get("title") or "").strip()
        if not title:
            raise ValueError("Bitte einen Titel angeben.")
        if data.get("category") not in CATEGORIES:
            data["category"] = "sonstiges"
        s = termine.parse_local(data["start"])
        if data.get("all_day"):
            data["start"] = s.date().isoformat()
            e = termine.parse_local(data["end"]) if data.get("end") else s
            # Ende ist exklusiv: ein eintägiger Termin endet am Folgetag
            data["end"] = max(e.date(), s.date() + dt.timedelta(days=1)).isoformat()
        else:
            data["start"] = s.isoformat(timespec="minutes")
            e = termine.parse_local(data["end"]) if data.get("end") else s + dt.timedelta(hours=1)
            if e < s:
                raise ValueError("Das Ende liegt vor dem Beginn.")
            data["end"] = e.isoformat(timespec="minutes")
        if data.get("repeat") not in ("", None, "weekly", "biweekly"):
            data["repeat"] = ""
        data["title"] = title
        return self.store.save_event(data)

    # --- Quellen --------------------------------------------------------------
    def add_source(self, name: str, url: str = "", ics: str = "", default_category: str = "sonstiges") -> dict:
        name = (name or "").strip() or "Kalender"
        if default_category not in CATEGORIES:
            default_category = "sonstiges"
        color = SOURCE_COLORS[len(self.store.sources()) % len(SOURCE_COLORS)]
        if url:
            url = termine.normalize_url(url)
            text = termine.fetch_ics(url)
            sid = self.store.add_source(name, "url", url, default_category, color, text)
        elif ics:
            termine.load_calendar(ics)
            text = ics
            sid = self.store.add_source(name, "file", None, default_category, color, text)
        else:
            raise ValueError("Bitte einen Link oder eine .ics-Datei angeben.")
        self.store.update_source(sid, last_sync=time.time(), last_error=None, event_count=termine.count_events(text))
        return self.store.source(sid)

    def sync_source(self, sid: str) -> dict:
        src = self.store.source(sid)
        if src["kind"] != "url":
            return {"ok": True, "message": "Datei-Kalender werden nicht abgerufen. Zum Aktualisieren die Datei neu importieren."}
        try:
            text = termine.fetch_ics(src["url"])
        except IcsError as exc:
            self.store.update_source(sid, last_error=str(exc), last_sync=time.time())
            return {"ok": False, "message": str(exc)}
        self.store.update_source(sid, ics=text, last_sync=time.time(), last_error=None,
                                 event_count=termine.count_events(text))
        return {"ok": True, "message": "Aktualisiert."}

    def sync_all(self, only_stale: bool = False) -> list[dict]:
        if not self._sync_lock.acquire(blocking=False):
            return []
        try:
            hours = max(0, int(self.settings.get("sync_hours") or 0))
            results = []
            for src in self.store.sources():
                if src["kind"] != "url" or not src["enabled"]:
                    continue
                if only_stale and (hours == 0 or (src["last_sync"] or 0) > time.time() - hours * 3600):
                    continue
                results.append({"id": src["id"], "name": src["name"], **self.sync_source(src["id"])})
            return results
        finally:
            self._sync_lock.release()

    def replace_source_file(self, sid: str, ics: str) -> None:
        termine.load_calendar(ics)
        self.store.update_source(sid, ics=ics, last_sync=time.time(), last_error=None,
                                 event_count=termine.count_events(ics))

    # --- Moodle ---------------------------------------------------------------
    def moodle_creds(self) -> dict:
        return read_secret(self.secret_dir, "moodle")

    @property
    def secret_dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.store.path))

    def moodle_state(self) -> dict:
        c = self.moodle_creds()
        return {
            "connected": bool(c.get("token")),
            "site": c.get("site") or moodle.DEFAULT_SITE,
            "fullname": c.get("fullname") or "",
            "username": c.get("username") or "",
            "last_sync": float(self.store.meta_get("moodle_last_sync", "0") or 0) or None,
            "last_error": self.store.meta_get("moodle_last_error", "") or "",
        }

    def moodle_connect(self, site: str, username: str = "", password: str = "", token: str = "") -> dict:
        site = moodle.normalize_site(site)
        if not token:
            if not username or not password:
                raise ValueError("Bitte Benutzername und Passwort angeben.")
            token = moodle.get_token(site, username.strip(), password)
        client = moodle.Client(site, token.strip())
        info = client.site_info()
        if not isinstance(info, dict) or not info.get("userid"):
            raise moodle.MoodleError("Moodle hat keine Benutzerdaten geliefert.")
        write_secret(self.secret_dir, "moodle", {
            "site": site, "token": token.strip(), "userid": info["userid"],
            "username": info.get("username") or username, "fullname": info.get("fullname") or "",
        })
        result = self.moodle_sync()
        return {**self.moodle_state(), **result}

    def moodle_disconnect(self, forget_data: bool = False) -> None:
        write_secret(self.secret_dir, "moodle", None)
        if forget_data:
            self.store.remove_missing("assignments", set())
            self.store.remove_missing("modules", set())
        self.store.meta_set("moodle_last_error", "")

    def moodle_sync(self, only_stale: bool = False) -> dict:
        creds = self.moodle_creds()
        if not creds.get("token"):
            return {"ok": False, "message": "Moodle ist nicht verbunden."}
        hours = max(0, int(self.settings.get("sync_hours") or 0))
        last = float(self.store.meta_get("moodle_last_sync", "0") or 0)
        if only_stale and (hours == 0 or last > time.time() - hours * 3600):
            return {"ok": True, "message": "aktuell"}
        try:
            stats = self._moodle_sync(moodle.Client(creds["site"], creds["token"]), int(creds["userid"]))
        except moodle.MoodleError as exc:
            self.store.meta_set("moodle_last_error", str(exc))
            self.store.meta_set("moodle_last_sync", str(time.time()))
            return {"ok": False, "message": str(exc)}
        self.store.meta_set("moodle_last_error", "")
        self.store.meta_set("moodle_last_sync", str(time.time()))
        return {"ok": True, "message": f"{stats['modules']} Module, {stats['assignments']} Aufgaben abgerufen.", **stats}

    def _moodle_sync(self, client: "moodle.Client", userid: int) -> dict:
        now = time.time()
        courses = client.courses(userid)
        mods = {}
        for c in courses:
            mid = f"moodle:{c['id']}"
            mods[c["id"]] = mid
            self.store.upsert_module({
                "id": mid, "moodle_id": c["id"],
                "name": strip_html(c.get("displayname") or c.get("fullname") or c.get("shortname") or "Kurs"),
                "shortname": c.get("shortname") or "",
                "url": f"{client.site}/course/view.php?id={c['id']}",
                "start": c.get("startdate") or None, "end": c.get("enddate") or None,
            })
        self.store.remove_missing("modules", set(mods.values()), "WHERE id LIKE 'moodle:%'")
        current_ids = [c["id"] for c in courses if is_current(c.get("startdate"), c.get("enddate"), now)]
        n_assign = 0
        seen: set[str] = set()
        for course in client.assignments(current_ids):
            mid = mods.get(course.get("id"))
            if not mid:
                continue
            for a in course.get("assignments") or []:
                aid = f"moodle:{a['id']}"
                seen.add(aid)
                try:
                    st = moodle.submission_summary(client.submission_status(a["id"]))
                except moodle.LoginError:
                    raise
                except moodle.MoodleError:
                    st = {}
                self.store.upsert_assignment({
                    "id": aid, "module_id": mid, "cmid": a.get("cmid"), "name": strip_html(a.get("name") or "Aufgabe"),
                    "due": a.get("duedate") or None, "cutoff": a.get("cutoffdate") or None,
                    "opens": a.get("allowsubmissionsfromdate") or None,
                    "url": f"{client.site}/mod/assign/view.php?id={a['cmid']}" if a.get("cmid") else "",
                    "intro": strip_html(a.get("intro") or "")[:2000],
                    "state": st.get("state"), "graded": st.get("graded"), "grade": st.get("grade"),
                    "submitted_at": st.get("submitted_at"), "nosubmissions": st.get("nosubmissions"),
                })
                n_assign += 1
            self.store.upsert_module({**self.store.module(mid), "teachers": client.teachers(course["id"])})
        # Aufgaben, die es in aktuellen Kursen nicht mehr gibt, entfernen
        for mid in (mods[c] for c in current_ids if c in mods):
            self.store.remove_missing("assignments", seen, "WHERE module_id=?", (mid,))
        return {"modules": len(courses), "current": len(current_ids), "assignments": n_assign}

    def modules_overview(self, now: float | None = None) -> dict:
        now = now or time.time()
        by_module: dict[str, list] = {}
        for a in self.store.assignments():
            a["status"] = assignment_status(a, now)
            by_module.setdefault(a["module_id"], []).append(a)
        out = []
        for m in self.store.modules():
            items = by_module.get(m["id"], [])
            auto_current = is_current(m["start"], m["end"], now)
            m["current"] = auto_current if m["hidden"] is None else not m["hidden"]
            m["semester"] = semester_label(m["start"])
            m["count_total"] = len(items)
            m["count_done"] = sum(1 for a in items if a["status"] in ("abgegeben", "bewertet", "erledigt"))
            m["count_overdue"] = sum(1 for a in items if a["status"] == "überfällig")
            upcoming = [a for a in items if a["status"] in ("offen", "entwurf") and a["due"]]
            m["next_due"] = min(upcoming, key=lambda a: a["due"]) if upcoming else None
            out.append(m)
        open_items = []
        for m in out:
            if not m["current"]:
                continue
            for a in by_module.get(m["id"], []):
                if a["status"] in ("offen", "entwurf", "überfällig"):
                    open_items.append({**a, "module_name": m["name"]})
        open_items.sort(key=lambda a: a["due"] or 9e12)
        return {"modules": out, "open": open_items, "moodle": self.moodle_state()}

    def module_detail(self, mid: str) -> dict:
        m = self.store.module(mid)
        now = time.time()
        m["semester"] = semester_label(m["start"])
        m["current"] = is_current(m["start"], m["end"], now) if m["hidden"] is None else not m["hidden"]
        items = self.store.assignments(mid)
        for a in items:
            a["status"] = assignment_status(a, now)
        today = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        names = {_norm(m["name"]), _norm(m.get("shortname") or "")} - {""}
        events = [e for e in self.events_between(today, today + dt.timedelta(days=120))
                  if not e.get("assignment") and (_norm(e.get("module") or "") in names
                                                  or any(n in _norm(e["title"]) for n in names))]
        return {"module": m, "assignments": items, "events": events[:40],
                "lernsets": self.lernsets_for_module(m["name"], m.get("shortname") or "")}

    # --- E-Mail ---------------------------------------------------------------
    def mail_creds(self) -> dict:
        return read_secret(self.secret_dir, "mail")

    def mail_state(self) -> dict:
        c = self.mail_creds()
        return {
            "connected": bool(c.get("user")),
            "user": c.get("user") or "",
            "address": c.get("address") or "",
            "name": c.get("name") or "",
            "host": c.get("host") or mail.DEFAULT_HOST,
            "webmail": self.settings.get("webmail_url"),
            "unread": int(self.store.meta_get("mail_unread", "0") or 0),
            "last_check": float(self.store.meta_get("mail_last_check", "0") or 0) or None,
            "last_error": self.store.meta_get("mail_last_error", "") or "",
            "password_in": c.get("stored_in", ""),
        }

    def _mailbox(self) -> "mail.Mailbox":
        c = self.mail_creds()
        if not c.get("user"):
            raise mail.MailError("E-Mail ist nicht verbunden.")
        pw = mail.load_password(c["user"], c)
        if not pw:
            raise mail.MailLoginError("Passwort nicht gefunden. Bitte E-Mail neu verbinden.")
        return mail.Mailbox(c.get("host") or mail.DEFAULT_HOST, c["user"], pw, imap_factory=self.imap_factory)

    def mail_connect(self, user: str, password: str, address: str = "", name: str = "", host: str = "") -> dict:
        user, address, host = (user or "").strip(), (address or "").strip().lower(), (host or mail.DEFAULT_HOST).strip()
        if not user or not password:
            raise ValueError("Bitte Benutzername und Passwort angeben.")
        if address and not mail.valid_address(address):
            raise ValueError("Die E-Mail-Adresse sieht nicht gültig aus.")
        with mail.Mailbox(host, user, password, imap_factory=self.imap_factory) as mb:
            mb.folders()
        creds = {"user": user, "host": host, "address": address or f"{user}@htw-berlin.de", "name": (name or "").strip()}
        creds["stored_in"] = mail.save_password(user, password, creds)
        write_secret(self.secret_dir, "mail", creds)
        self.store.meta_set("mail_last_uid", "")
        self.mail_check_new(notify_new=False)
        return self.mail_state()

    def mail_disconnect(self) -> None:
        c = self.mail_creds()
        if c.get("user"):
            mail.delete_password(c["user"])
        write_secret(self.secret_dir, "mail", None)
        for k in ("mail_unread", "mail_last_uid", "mail_last_error"):
            self.store.meta_set(k, "")

    def mail_update_profile(self, address: str, name: str) -> None:
        c = self.mail_creds()
        if not c.get("user"):
            raise mail.MailError("E-Mail ist nicht verbunden.")
        address = (address or "").strip().lower()
        if not mail.valid_address(address):
            raise ValueError("Die E-Mail-Adresse sieht nicht gültig aus.")
        c.update(address=address, name=(name or "").strip())
        write_secret(self.secret_dir, "mail", c)

    def _module_index(self) -> tuple[dict, list]:
        """Absender-Adresse → Modul (Lehrende aus Moodle) und Stichwörter für Betreffzeilen."""
        by_mail, words = {}, []
        now = time.time()
        task_names: dict[str, list[str]] = {}
        for a in self.store.assignments():
            if len(a["name"]) >= 6:
                task_names.setdefault(a["module_id"], []).append(_norm(a["name"]))
        for m in self.store.modules():
            current = is_current(m["start"], m["end"], now) if m["hidden"] is None else not m["hidden"]
            for t in m["teachers"]:
                if t.get("email"):
                    entry = {"id": m["id"], "name": m["name"], "short": _norm(m.get("shortname") or ""), "current": current,
                             "tasks": task_names.get(m["id"], [])}
                    by_mail.setdefault(t["email"].lower(), []).append(entry)
            if current:
                for w in {m["name"], m.get("shortname") or ""}:
                    if len(w) >= 3:
                        words.append((_norm(w), {"id": m["id"], "name": m["name"]}))
        return by_mail, words

    def _tag(self, msgs: list[dict]) -> list[dict]:
        by_mail, words = self._module_index()
        for m in msgs:
            subj = _norm(m["subject"])
            cands = by_mail.get(m["from"]) or []
            m["from_teacher"] = bool(cands)
            # Lehrende mit mehreren Modulen: das Modul, das im Betreff steht, sonst ein aktuelles
            hit = next((c for c in cands if _norm(c["name"]) in subj or any(t in subj for t in c["tasks"]) or (c["short"] and re.search(
                r"(?<!\w)" + re.escape(c["short"]) + r"(?!\w)", subj))), None) \
                or next((c for c in cands if c["current"]), None) or (cands[0] if cands else None)
            if not hit:
                hit = next((mod for w, mod in words if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", subj)), None)
            m["module"] = {"id": hit["id"], "name": hit["name"]} if hit else None
            m["from_moodle"] = "moodle" in m["from"]
        return msgs

    def mail_folders(self) -> list[dict]:
        with self._mailbox() as mb:
            return mb.folders()

    def mail_list(self, folder: str = "INBOX", query: str = "", unseen: bool = False, limit: int = 50,
                  before: int | None = None) -> dict:
        query = (query or "").strip()
        with self._mailbox() as mb:
            mb.select(folder)
            uids = mb.search(unseen_only=unseen)
            if before:
                uids = [u for u in uids if u < before]
            if query:
                q = _norm(query)
                pool = uids[-1500:]
                found = []
                for i in range(len(pool), 0, -300):
                    chunk = pool[max(0, i - 300):i]
                    for m in mb.headers(chunk):
                        if q in _norm(m["subject"]) or q in _norm(m["from_name"]) or q in m["from"]:
                            found.append(m)
                    if len(found) >= limit:
                        break
                msgs = sorted(found, key=lambda m: m["uid"], reverse=True)[:limit]
                more = False
            else:
                page = uids[-limit:]
                msgs = mb.headers(page)
                more = len(uids) > len(page)
            if folder.upper() == "INBOX" and not query and not unseen and not before:
                try:
                    self.store.meta_set("mail_unread", str(mb.unseen_count("INBOX")))
                except mail.MailError:
                    pass
        return {"messages": self._tag(msgs), "has_more": more, "folder": folder}

    def mail_get(self, folder: str, uid: int, mark_seen: bool = True) -> dict:
        with self._mailbox() as mb:
            mb.select(folder, readonly=not mark_seen)
            raw = mb.fetch_raw(int(uid))
            if mark_seen:
                try:
                    mb.set_flag(int(uid), "\\Seen", True)
                except mail.MailError:
                    pass
            try:
                self.store.meta_set("mail_unread", str(mb.unseen_count("INBOX")))
            except mail.MailError:
                pass
        msg = mail.parse_full(raw)
        msg.update(uid=int(uid), folder=folder)
        tagged = self._tag([{"from": msg["from"], "subject": msg["subject"]}])[0]
        msg["module"], msg["from_teacher"] = tagged["module"], tagged["from_teacher"]
        return msg

    def mail_flag(self, folder: str, uid: int, seen: bool | None = None, flagged: bool | None = None) -> None:
        with self._mailbox() as mb:
            mb.select(folder, readonly=False)
            if seen is not None:
                mb.set_flag(int(uid), "\\Seen", bool(seen))
            if flagged is not None:
                mb.set_flag(int(uid), "\\Flagged", bool(flagged))
            try:
                self.store.meta_set("mail_unread", str(mb.unseen_count("INBOX")))
            except mail.MailError:
                pass

    def mail_attachment(self, folder: str, uid: int, index: int) -> str:
        with self._mailbox() as mb:
            mb.select(folder)
            raw = mb.fetch_raw(int(uid))
        name, _ctype, data = mail.attachment_bytes(raw, int(index))
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(". ") or "anhang"
        folder_path = os.path.join(os.path.expanduser("~"), "Downloads")
        if not os.path.isdir(folder_path):
            folder_path = os.path.expanduser("~")
        base, ext = os.path.splitext(name)
        path = os.path.join(folder_path, name)
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(folder_path, f"{base} ({n}){ext}")
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def mail_send(self, to: list[str], cc: list[str], subject: str, body: str, reply_to: dict | None = None) -> dict:
        c = self.mail_creds()
        if not c.get("user"):
            raise mail.MailError("E-Mail ist nicht verbunden.")
        to = [a.strip() for a in to if a.strip()]
        cc = [a.strip() for a in cc if a.strip()]
        if not to:
            raise ValueError("Bitte mindestens einen Empfänger angeben.")
        bad = [a for a in to + cc if not mail.valid_address(a)]
        if bad:
            raise ValueError(f"Ungültige Adresse: {', '.join(bad)}")
        if not (subject or "").strip():
            raise ValueError("Bitte einen Betreff angeben.")
        reply_to = reply_to or {}
        msg = mail.build_message(c["address"], c.get("name", ""), to, cc, subject.strip(), body or "",
                                 reply_to.get("message_id", ""), reply_to.get("references", ""))
        pw = mail.load_password(c["user"], c)
        if not pw:
            raise mail.MailLoginError("Passwort nicht gefunden. Bitte E-Mail neu verbinden.")
        mail.send(c.get("host") or mail.DEFAULT_HOST, c["user"], pw, msg, smtp_factory=self.smtp_factory)
        saved = False
        try:
            with self._mailbox() as mb:
                sent = next((f for f in mb.folders() if f["special"] == "sent"), None)
                if sent:
                    mb.conn.append('"' + sent["id"].replace('"', '\\"') + '"', "(\\Seen)", None, msg.as_bytes())
                    saved = True
                if reply_to.get("uid") and reply_to.get("folder"):
                    mb.select(reply_to["folder"], readonly=False)
                    mb.set_flag(int(reply_to["uid"]), "\\Answered", True)
        except mail.MailError:
            pass
        return {"ok": True, "saved_to_sent": saved}

    def mail_check_new(self, notify_new: bool = True) -> list[str]:
        """Neue Mails im Posteingang erkennen und je nach Einstellung benachrichtigen."""
        if not self.mail_creds().get("user") or not self._mail_lock.acquire(blocking=False):
            return []
        try:
            with self._mailbox() as mb:
                mb.select("INBOX")
                validity = mb.uidvalidity()
                uids = mb.search()
                unseen = set(mb.search(unseen_only=True))
                self.store.meta_set("mail_unread", str(len(unseen)))
                stored = (self.store.meta_get("mail_last_uid", "") or "").split(":")
                last = int(stored[1]) if len(stored) == 2 and stored[0] == validity and stored[1].isdigit() else None
                new = [u for u in uids if last is not None and u > last and u in unseen]
                headers = mb.headers(new[-20:]) if new else []
                if uids:
                    self.store.meta_set("mail_last_uid", f"{validity}:{max(uids)}")
            self.store.meta_set("mail_last_check", str(time.time()))
            self.store.meta_set("mail_last_error", "")
        except mail.MailError as exc:
            self.store.meta_set("mail_last_error", str(exc))
            return []
        finally:
            self._mail_lock.release()
        mode = self.settings.get("mail_notify")
        if not notify_new or mode == "off" or not self.settings.get("notifications") or not headers:
            return []
        msgs = self._tag(headers)
        if mode == "important":
            msgs = [m for m in msgs if m["from_teacher"] or m["module"]]
        sent = []
        for m in msgs[:5]:
            sub = m["module"]["name"] if m["module"] else ""
            notify.send(f"Neue Mail: {m['from_name']}", m["subject"], subtitle=sub)
            sent.append(m["subject"])
        if len(msgs) > 5:
            notify.send("Neue Mails", f"und {len(msgs) - 5} weitere")
        return sent

    # --- Erinnerungen ---------------------------------------------------------
    def reminder_offsets(self, ev: dict) -> list[int]:
        if ev.get("done"):
            return []  # bereits abgegeben
        if ev.get("reminders") is not None:
            return ev["reminders"]
        return self.settings.get("reminders").get(ev["category"], [])

    def due_reminders(self, now: dt.datetime | None = None, grace_minutes: int = 30) -> list[tuple[str, dict, int]]:
        """Erinnerungen, deren Zeitpunkt erreicht ist (höchstens grace_minutes alt)."""
        now = now or dt.datetime.now()
        rem = self.settings.get("reminders")
        # eigene Erinnerungen einzelner Termine sind auf 30 Tage begrenzt (siehe Oberfläche)
        horizon = max([m for mins in rem.values() for m in mins] + [30 * 1440]) + 1440
        events = self.events_between(now - dt.timedelta(minutes=grace_minutes), now + dt.timedelta(minutes=horizon))
        out = []
        for ev in events:
            start = termine.parse_local(ev["start"])
            if ev["all_day"]:
                start = start.replace(hour=8)  # ganztägige Termine: Bezugspunkt 8 Uhr morgens
            for minutes in self.reminder_offsets(ev):
                at = start - dt.timedelta(minutes=minutes)
                if at <= now and now - at <= dt.timedelta(minutes=grace_minutes) and start > now - dt.timedelta(minutes=5):
                    out.append((f"{ev['id']}|{minutes}", ev, minutes))
        return out

    def check_and_notify(self, now: dt.datetime | None = None) -> list[str]:
        if not self.settings.get("notifications"):
            return []
        sent = []
        for key, ev, minutes in self.due_reminders(now):
            if not self.store.claim_notification(key):
                continue
            label = CATEGORY_LABELS.get(ev["category"], "Termin")
            start = termine.parse_local(ev["start"])
            when = start.strftime("%d.%m.") if ev["all_day"] else start.strftime("%d.%m. um %H:%M Uhr")
            if minutes == 0 or ev["all_day"] and minutes < 1440:
                lead = "Heute" if ev["all_day"] else "Jetzt"
            else:
                lead = fmt_offset(minutes).capitalize()
            body = f"{lead}: {when}"
            if ev.get("location"):
                body += f" · {ev['location']}"
            notify.send(f"{label}: {ev['title']}", body, subtitle=ev.get("module") or "")
            sent.append(f"{label}: {ev['title']} ({body})")
        if sent:
            self.store.prune_notifications()
        return sent


    # --- Lernsets -------------------------------------------------------------
    @property
    def lernen(self):
        """Lernset-Teil (wird erst beim ersten Zugriff geladen)."""
        with self._lernen_lock:
            if self._lernen is None:
                from .lernen import app as lern_app, store as lern_store
                self._lernen = lern_app.App(
                    lern_store.Settings(os.path.join(self.secret_dir, "lernen-settings.json")),
                    lern_store.Store(os.path.join(self.secret_dir, "lernen.db")),
                    exam_lookup=self.exam_for_lernset)
            return self._lernen

    def _exam_events(self) -> list[dict]:
        """Klausuren der nächsten 12 Monate (5 Minuten zwischengespeichert)."""
        ts, events = self._exam_cache
        if time.time() - ts < 300:
            return events
        now = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            events = [e for e in self.events_between(now, now + dt.timedelta(days=365)) if e["category"] == "klausur"]
        except Exception:  # noqa: BLE001
            events = []
        self._exam_cache = (time.time(), events)
        return events

    def exam_for_lernset(self, s: dict) -> tuple[str, str] | None:
        """Nächste Klausur im Kalender, die zum Lernset passt: (JJJJ-MM-TT, Bezeichnung)."""
        for ev in self._exam_events():
            if lernset_matches(s.get("title", ""), s.get("subject", ""), f"{ev.get('title', '')} {ev.get('module') or ''}"):
                return ev["start"][:10], ev["title"]
        return None

    def lernsets_for_module(self, name: str, shortname: str = "") -> list[dict]:
        try:
            lib = self.lernen.library()["sets"]
        except Exception:  # noqa: BLE001
            return []
        text = f"{name} {shortname}"
        return [{"id": s["id"], "title": s["title"], "due": s["due"], "new": s["new"], "total": s["total"],
                 "knowledge": s["knowledge"]}
                for s in lib if lernset_matches(s["title"], s.get("subject", ""), text)]

    def lernen_check(self) -> list[str]:
        if not self.settings.get("notifications"):
            return []
        from .lernen import app as lern_app
        return [f"Lernset: {t} – {m}" for t, m in lern_app.check_and_notify(self.lernen, notify.send)]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


_STOP = {"und", "der", "die", "das", "für", "von", "mit", "zur", "zum", "des", "den", "dem", "ein", "eine",
         "einführung", "grundlagen", "vorlesung", "übung", "klausur", "prüfung", "labor", "modul", "teil"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zäöüß0-9]+", _norm(text)) if (len(w) >= 4 or re.search(r"\d", w)) and w not in _STOP}


def lernset_matches(title: str, subject: str, text: str) -> bool:
    """Passt ein Lernset (Titel, Untertitel) zu einem Termin- oder Modultext?

    Treffer bei gleichem Modulkürzel in Klammern (z. B. CE30) oder wenn die
    meisten Wörter des Titels (ohne Klammerzusatz) im Text vorkommen.
    """
    text_n = _norm(text)
    if not text_n:
        return False
    for code in re.findall(r"\(([^)]{2,12})\)", title):
        code = _norm(code)
        if re.search(r"\d", code) and re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])", text_n):
            return True
    base = re.sub(r"\([^)]*\)", " ", title)
    for part in [base] + re.split(r"\s+[–-]\s+|:", base):
        words = _words(part)
        if not words:
            continue
        target = _words(text)
        hit = sum(1 for w in words if w in target or any(t.startswith(w[:6]) for t in target if len(w) >= 6))
        if hit >= max(1, round(len(words) * 0.6)) and (hit >= 2 or len(words) == 1):
            return True
    return False


def strip_html(text: str) -> str:
    import html
    text = re.sub(r"<br\s*/?>|</p>", "\n", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def is_current(start: float | None, end: float | None, now: float) -> bool:
    """Kurs läuft gerade (oder beginnt bald). Ohne Enddatum: bis 7 Monate nach Beginn."""
    start = start or 0
    if start and start > now + 45 * 86400:
        return False
    if end:
        return end >= now - 21 * 86400
    return not start or start >= now - 210 * 86400


def semester_label(start: float | None) -> str:
    if not start:
        return ""
    d = dt.date.fromtimestamp(start)
    if 3 <= d.month <= 8:
        return f"SoSe {d.year}"
    y = d.year if d.month >= 9 else d.year - 1
    return f"WiSe {y % 100:02d}/{(y + 1) % 100:02d}"


def assignment_status(a: dict, now: float) -> str:
    """offen | entwurf | überfällig | abgegeben | bewertet | erledigt"""
    if a.get("manual_done") == 1:
        return "erledigt"
    if a.get("graded"):
        return "bewertet"
    if a.get("manual_done") is None and a.get("state") == "submitted":
        return "abgegeben"
    deadline = a.get("cutoff") or a.get("due")
    if a.get("due") and a["due"] < now:
        return "überfällig"
    if deadline and deadline < now:
        return "überfällig"
    return "entwurf" if a.get("state") == "draft" else "offen"


def start_background_loop(app: App, interval: float = 60) -> None:
    """Solange das Programm läuft: jede Minute Erinnerungen prüfen, Quellen nach Plan abrufen."""
    def loop():
        time.sleep(3)
        last_sync_check = 0.0
        last_mail_check = 0.0
        while True:
            try:
                if time.time() - last_sync_check > 600:
                    last_sync_check = time.time()
                    app.sync_all(only_stale=True)
                    app.moodle_sync(only_stale=True)
                if time.time() - last_mail_check > 300:
                    last_mail_check = time.time()
                    app.mail_check_new()
                app.check_and_notify()
                app.lernen_check()
            except Exception as exc:  # noqa: BLE001
                print("Hintergrundprüfung fehlgeschlagen:", exc)
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True).start()
