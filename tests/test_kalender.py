import datetime as dt
import json
import os
import tempfile
import unittest
import urllib.request

os.environ.setdefault("TZ", "Europe/Berlin")
import time
if hasattr(time, "tzset"):
    time.tzset()

from studienmanager import termine
from studienmanager.app import App
from studienmanager.store import Settings, Store

HERE = os.path.dirname(os.path.abspath(__file__))


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as fh:
        return fh.read()


class ClassifyTest(unittest.TestCase):
    def test_categories(self):
        c = termine.classify
        self.assertEqual(c("Klausur Mathe 2"), "klausur")
        self.assertEqual(c("Modulprüfung Analogelektronik"), "klausur")
        self.assertEqual(c("Übungsblatt 7 ist fällig"), "abgabe")
        self.assertEqual(c("Assignment 3 is due"), "abgabe")
        self.assertEqual(c("Digitaltechnik 2 Labor"), "labor")
        self.assertEqual(c("Mathematik 2 (Ü)"), "uebung")
        self.assertEqual(c("Digitaltechnik 2 (V)"), "vorlesung")
        self.assertEqual(c("Digitaltechnik 2", default="vorlesung"), "vorlesung")
        self.assertEqual(c("Projektbericht", "Abgabe als PDF"), "abgabe")
        self.assertEqual(c("Sprechstunde"), "sonstiges")

    def test_module(self):
        self.assertEqual(termine.guess_module("Digitaltechnik 2 (V)", []), "Digitaltechnik 2")
        self.assertEqual(termine.guess_module("Blatt 7", ["Signalverarbeitung"]), "Signalverarbeitung")


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Settings(os.path.join(self.tmp.name, "s.json")), Store(os.path.join(self.tmp.name, "k.db")))
        self.lsf = self.app.add_source("LSF", ics=fixture("lsf_beispiel.ics"), default_category="vorlesung")
        self.moodle = self.app.add_source("Moodle", ics=fixture("moodle_beispiel.ics"), default_category="abgabe")

    def tearDown(self):
        self.app.store.db.close()
        self.tmp.cleanup()

    def between(self, a, b):
        return self.app.events_between(dt.datetime.fromisoformat(a), dt.datetime.fromisoformat(b))

    def test_recurring_lecture_with_exdates(self):
        evs = [e for e in self.between("2026-12-01", "2027-01-31") if e["uid"] == "lsf-4711-v"]
        days = [e["start"][:10] for e in evs]
        self.assertIn("2026-12-14", days)
        self.assertNotIn("2026-12-21", days)
        self.assertNotIn("2026-12-28", days)
        self.assertIn("2027-01-04", days)
        self.assertEqual(evs[0]["start"][11:], "10:00")  # Winterzeit, lokale Zeit bleibt 10 Uhr
        self.assertEqual(evs[0]["category"], "vorlesung")
        self.assertEqual(evs[0]["module"], "Digitaltechnik 2")
        self.assertEqual(evs[0]["location"], "WH C 601")

    def test_biweekly_lab_count(self):
        evs = [e for e in self.between("2026-10-01", "2027-03-01") if e["uid"] == "lsf-4711-l"]
        self.assertEqual(len(evs), 7)
        self.assertEqual(evs[1]["start"], "2026-10-28T12:15")
        self.assertEqual(evs[0]["category"], "labor")

    def test_moodle_utc_to_local(self):
        evs = {e["uid"]: e for e in self.between("2027-01-01", "2027-02-01")}
        due = evs["1234@moodle.htw-berlin.de"]
        self.assertEqual(due["start"], "2027-01-15T23:59")
        self.assertEqual(due["category"], "abgabe")
        self.assertEqual(due["module"], "Signalverarbeitung WiSe 26/27")
        rep = evs["1235@moodle.htw-berlin.de"]
        self.assertTrue(rep["all_day"])
        self.assertEqual((rep["start"], rep["end"]), ("2027-01-20", "2027-01-21"))

    def test_override_category_and_hide(self):
        sid = self.lsf["id"]
        self.app.store.set_override(sid, "lsf-4711-v", category="uebung")
        evs = [e for e in self.between("2026-11-01", "2026-11-30") if e["uid"] == "lsf-4711-v"]
        self.assertTrue(evs and all(e["category"] == "uebung" for e in evs))
        self.app.store.set_override(sid, "lsf-4711-v", hidden=1)
        self.assertFalse([e for e in self.between("2026-11-01", "2026-11-30") if e["uid"] == "lsf-4711-v"])
        self.app.store.clear_override(sid, "lsf-4711-v")
        self.assertTrue([e for e in self.between("2026-11-01", "2026-11-30") if e["uid"] == "lsf-4711-v"])

    def test_manual_weekly_event(self):
        self.app.save_event({"title": "Lerngruppe", "start": "2026-11-02T18:00", "end": "2026-11-02T20:00",
                             "category": "sonstiges", "repeat": "weekly", "repeat_until": "2026-11-30"})
        evs = [e for e in self.between("2026-11-10", "2026-12-31") if e["title"] == "Lerngruppe"]
        self.assertEqual([e["start"][:10] for e in evs], ["2026-11-16", "2026-11-23", "2026-11-30"])
        self.assertTrue(evs[0]["editable"])

    def test_manual_all_day_exam(self):
        self.app.save_event({"title": "Klausur Mathe", "start": "2027-02-10", "all_day": True, "category": "klausur"})
        up = self.app.upcoming(days=90, now=dt.datetime(2027, 2, 1, 12))
        self.assertEqual([e["title"] for e in up["exams"]], ["Klausur Digitaltechnik 2", "Klausur Mathe"])

    def test_save_event_validation(self):
        with self.assertRaises(ValueError):
            self.app.save_event({"title": " ", "start": "2026-11-02T18:00"})
        with self.assertRaises(ValueError):
            self.app.save_event({"title": "x", "start": "2026-11-02T18:00", "end": "2026-11-02T17:00"})

    def test_reminders_once(self):
        sent = []
        import studienmanager.notify as n
        orig = n.send
        n.send = lambda t, m, subtitle="": sent.append((t, m, subtitle)) or True
        try:
            # Klausur am 08.02.2027 9:00 → Erinnerung einen Tag vorher
            now = dt.datetime(2027, 2, 7, 9, 5)
            first = self.app.check_and_notify(now)
            again = self.app.check_and_notify(now + dt.timedelta(minutes=1))
        finally:
            n.send = orig
        self.assertEqual(len(first), 1)
        self.assertEqual(again, [])
        self.assertIn("Klausur: Klausur Digitaltechnik 2", sent[0][0])
        self.assertIn("Morgen", sent[0][1])

    def test_old_reminders_not_flooded(self):
        now = dt.datetime(2027, 2, 7, 12, 0)  # 3 Stunden nach dem 1-Tag-Zeitpunkt
        self.assertEqual([k for k, *_ in self.app.due_reminders(now) if "lsf-pruefung" in k], [])


class ServerTest(unittest.TestCase):
    def setUp(self):
        from studienmanager.server import start_server
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Settings(os.path.join(self.tmp.name, "s.json")), Store(os.path.join(self.tmp.name, "k.db")))
        self.httpd, self.url = start_server(self.app)
        html = urllib.request.urlopen(self.url).read().decode()
        self.token = html.split('name="app-token" content="')[1].split('"')[0]

    def tearDown(self):
        self.httpd.shutdown()
        self.app.store.db.close()
        self.tmp.cleanup()

    def call(self, path, body=None, token=True):
        req = urllib.request.Request(self.url + path.lstrip("/"), data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-App-Token": self.token if token else "x",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_token_required(self):
        self.assertEqual(self.call("/api/meta", token=False)[0], 403)

    def test_roundtrip(self):
        st, res = self.call("/api/source/add", {"name": "LSF", "ics": fixture("lsf_beispiel.ics"), "default_category": "vorlesung"})
        self.assertEqual(st, 200, res)
        st, res = self.call("/api/event/save", {"event": {"title": "Abgabe Bericht", "start": "2027-01-10T12:00", "category": "abgabe"}})
        self.assertEqual(st, 200, res)
        st, res = self.call("/api/events?start=2027-01-04&end=2027-01-11")
        self.assertEqual(st, 200)
        titles = [e["title"] for e in res["events"]]
        self.assertIn("Abgabe Bericht", titles)
        self.assertIn("Digitaltechnik 2 (V)", titles)
        st, res = self.call("/api/source/add", {"name": "kaputt", "ics": "kein kalender"})
        self.assertEqual(st, 400)
        st, meta = self.call("/api/meta")
        self.assertEqual(len(meta["categories"]), 6)


if __name__ == "__main__":
    unittest.main()
