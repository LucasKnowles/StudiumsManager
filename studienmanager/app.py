"""Programmlogik: Termine abfragen, Quellen abrufen, Erinnerungen prüfen."""
from __future__ import annotations

import datetime as dt
import threading
import time

from . import notify, termine
from .store import CATEGORIES, Settings, Store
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
        out.sort(key=termine.sort_key)
        return out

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
        due = [e for e in events if e["category"] == "abgabe" and not_over(e)]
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

    # --- Erinnerungen ---------------------------------------------------------
    def reminder_offsets(self, ev: dict) -> list[int]:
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


def start_background_loop(app: App, interval: float = 60) -> None:
    """Solange das Programm läuft: jede Minute Erinnerungen prüfen, Quellen nach Plan abrufen."""
    def loop():
        time.sleep(3)
        last_sync_check = 0.0
        while True:
            try:
                if time.time() - last_sync_check > 600:
                    last_sync_check = time.time()
                    app.sync_all(only_stale=True)
                app.check_and_notify()
            except Exception as exc:  # noqa: BLE001
                print("Hintergrundprüfung fehlgeschlagen:", exc)
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True).start()
