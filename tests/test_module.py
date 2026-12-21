import datetime as dt
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

os.environ.setdefault("TZ", "Europe/Berlin")
if hasattr(time, "tzset"):
    time.tzset()

from studienmanager import moodle
from studienmanager.app import App, assignment_status, is_current, semester_label
from studienmanager.store import Settings, Store

NOW = time.time()
DAY = 86400


class FakeMoodle:
    """Kleiner Nachbau der Moodle-Webservice-Antworten."""

    def __init__(self):
        self.calls = []
        self.courses = [
            {"id": 11, "shortname": "DT2", "fullname": "Digitaltechnik 2", "displayname": "Digitaltechnik 2",
             "startdate": int(NOW - 60 * DAY), "enddate": int(NOW + 60 * DAY)},
            {"id": 12, "shortname": "SV", "fullname": "Signalverarbeitung &amp; Systeme", "startdate": int(NOW - 50 * DAY), "enddate": 0},
            {"id": 5, "shortname": "MA1", "fullname": "Mathematik 1", "startdate": int(NOW - 400 * DAY), "enddate": int(NOW - 250 * DAY)},
        ]
        self.assign = {
            11: [{"id": 101, "cmid": 9101, "name": "Laborbericht 1", "duedate": int(NOW - 10 * DAY), "cutoffdate": 0, "intro": "<p>PDF</p>"},
                 {"id": 102, "cmid": 9102, "name": "Laborbericht 2", "duedate": int(NOW + 5 * DAY), "cutoffdate": 0, "intro": ""}],
            12: [{"id": 201, "cmid": 9201, "name": "Übungsblatt 7", "duedate": int(NOW - 2 * DAY), "cutoffdate": 0, "intro": ""},
                 {"id": 202, "cmid": 9202, "name": "Übungsblatt 8", "duedate": int(NOW + 9 * DAY), "cutoffdate": 0, "intro": ""}],
        }
        self.status = {101: {"lastattempt": {"submission": {"status": "submitted", "timemodified": int(NOW - 11 * DAY)},
                                             "gradingstatus": "graded"}, "feedback": {"gradefordisplay": "<b>1,7</b>"}},
                       102: {"lastattempt": {"submission": {"status": "draft"}}},
                       201: {"lastattempt": {"submission": {"status": "new"}}},
                       202: {"lastattempt": {"submission": {"status": "submitted"}}}}

    def handle(self, path, form):
        self.calls.append(form.get("wsfunction", path))
        if path == "/login/token.php":
            if form.get("username") == "lucas" and form.get("password") == "geheim":
                return {"token": "tok123"}
            return {"error": "Ungültige Anmeldedaten", "errorcode": "invalidlogin"}
        if form.get("wstoken") != "tok123":
            return {"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Invalid token"}
        fn = form["wsfunction"]
        if fn == "core_webservice_get_site_info":
            return {"userid": 77, "username": "lucas", "fullname": "Lucas K."}
        if fn == "core_enrol_get_users_courses":
            assert form["userid"] == "77"
            return self.courses
        if fn == "mod_assign_get_assignments":
            ids = [int(v) for k, v in form.items() if k.startswith("courseids[")]
            return {"courses": [{"id": c, "assignments": self.assign.get(c, [])} for c in ids]}
        if fn == "mod_assign_get_submission_status":
            return self.status[int(form["assignid"])]
        if fn == "core_enrol_get_enrolled_users":
            return [{"id": 1, "fullname": "Prof. Dr. Muster", "email": "muster@htw-berlin.de", "roles": [{"shortname": "editingteacher"}]},
                    {"id": 2, "fullname": "Kommilitone", "roles": [{"shortname": "student"}]}]
        return {"exception": "x", "errorcode": "unknown", "message": fn}


def serve(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
            data = json.dumps(fake.handle(self.path.split("?")[0], form)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


class HelperTest(unittest.TestCase):
    def test_semester(self):
        self.assertEqual(semester_label(dt.datetime(2026, 10, 1).timestamp()), "WiSe 26/27")
        self.assertEqual(semester_label(dt.datetime(2027, 1, 10).timestamp()), "WiSe 26/27")
        self.assertEqual(semester_label(dt.datetime(2027, 4, 1).timestamp()), "SoSe 2027")

    def test_current(self):
        self.assertTrue(is_current(NOW - 30 * DAY, NOW + 30 * DAY, NOW))
        self.assertFalse(is_current(NOW - 400 * DAY, NOW - 200 * DAY, NOW))
        self.assertTrue(is_current(NOW - 30 * DAY, 0, NOW))
        self.assertFalse(is_current(NOW - 300 * DAY, 0, NOW))

    def test_status(self):
        self.assertEqual(assignment_status({"state": "submitted", "due": NOW - 5}, NOW), "abgegeben")
        self.assertEqual(assignment_status({"state": "new", "due": NOW - 5}, NOW), "überfällig")
        self.assertEqual(assignment_status({"state": "new", "due": NOW - 5, "manual_done": 1}, NOW), "erledigt")
        self.assertEqual(assignment_status({"state": "submitted", "due": NOW + 5, "manual_done": 0}, NOW), "offen")
        self.assertEqual(assignment_status({"state": "draft", "due": NOW + 5}, NOW), "entwurf")
        self.assertEqual(assignment_status({"graded": 1}, NOW), "bewertet")


class MoodleSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Settings(os.path.join(self.tmp.name, "s.json")), Store(os.path.join(self.tmp.name, "k.db")))
        self.fake = FakeMoodle()
        self.httpd, self.site = serve(self.fake)

    def tearDown(self):
        self.httpd.shutdown()
        self.app.store.db.close()
        if self.app._lernen is not None:  # Windows kann offene Dateien nicht löschen
            self.app._lernen.store.db.close()
        self.tmp.cleanup()

    def test_wrong_password(self):
        with self.assertRaises(moodle.LoginError):
            self.app.moodle_connect(self.site, "lucas", "falsch")
        self.assertFalse(self.app.moodle_state()["connected"])

    def test_connect_and_overview(self):
        res = self.app.moodle_connect(self.site, "lucas", "geheim")
        self.assertTrue(res["connected"])
        self.assertEqual(res["assignments"], 4)
        # Passwort wird nicht gespeichert, Schlüssel nur in einer privaten Datei
        secret = open(os.path.join(self.tmp.name, "moodle.json")).read()
        self.assertIn("tok123", secret)
        self.assertNotIn("geheim", secret)
        if os.name == "posix":
            self.assertEqual(os.stat(os.path.join(self.tmp.name, "moodle.json")).st_mode & 0o777, 0o600)
        # alter Kurs ohne Aufgabenabfrage
        self.assertEqual(self.fake.calls.count("mod_assign_get_submission_status"), 4)

        ov = self.app.modules_overview()
        mods = {m["shortname"]: m for m in ov["modules"]}
        self.assertTrue(mods["DT2"]["current"])
        self.assertFalse(mods["MA1"]["current"])
        self.assertEqual(mods["SV"]["name"], "Signalverarbeitung & Systeme")
        self.assertEqual(mods["DT2"]["teachers"], [{"name": "Prof. Dr. Muster", "email": "muster@htw-berlin.de", "role": "Lehrende", "moodle_id": 1}])
        self.assertEqual((mods["DT2"]["count_done"], mods["DT2"]["count_total"]), (1, 2))
        self.assertEqual(mods["DT2"]["next_due"]["name"], "Laborbericht 2")
        self.assertEqual([a["name"] for a in ov["open"]], ["Übungsblatt 7", "Laborbericht 2"])
        self.assertEqual(ov["open"][0]["status"], "überfällig")

        detail = self.app.module_detail(mods["DT2"]["id"])
        st = {a["name"]: (a["status"], a["grade"]) for a in detail["assignments"]}
        self.assertEqual(st["Laborbericht 1"], ("bewertet", "1,7"))
        self.assertEqual(st["Laborbericht 2"][0], "entwurf")

    def test_user_fields_survive_sync(self):
        self.app.moodle_connect(self.site, "lucas", "geheim")
        self.app.store.update_module("moodle:5", hidden=0, note="Wiederholer")
        self.app.store.set_assignment_done("moodle:201", 1)
        self.app.moodle_sync()
        m = self.app.store.module("moodle:5")
        self.assertEqual((m["hidden"], m["note"]), (0, "Wiederholer"))
        ov = self.app.modules_overview()
        self.assertNotIn("Übungsblatt 7", [a["name"] for a in ov["open"]])
        self.assertTrue({x["shortname"]: x for x in ov["modules"]}["MA1"]["current"])

    def test_removed_assignment_disappears(self):
        self.app.moodle_connect(self.site, "lucas", "geheim")
        self.fake.assign[11] = self.fake.assign[11][:1]
        self.app.moodle_sync()
        self.assertEqual([a["name"] for a in self.app.store.assignments("moodle:11")], ["Laborbericht 1"])

    def test_calendar_merge_and_reminders(self):
        self.app.moodle_connect(self.site, "lucas", "geheim")
        due = dt.datetime.fromtimestamp(self.fake.assign[12][1]["duedate"]).replace(second=0)
        # derselbe Termin kommt auch aus dem Moodle-iCal → darf nicht doppelt erscheinen
        utc = due.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:99@moodle\r\nDTSTAMP:20260101T000000Z\r\n"
               f"SUMMARY:Übungsblatt 8 ist fällig\r\nDTSTART:{utc}\r\nDTEND:{utc}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        self.app.add_source("Moodle", ics=ics, default_category="abgabe")
        evs = self.app.events_between(due - dt.timedelta(hours=1), due + dt.timedelta(hours=1))
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0]["assignment"])
        self.assertTrue(evs[0]["done"])  # Blatt 8 ist schon abgegeben
        # keine Erinnerung für Abgegebenes, aber für offenes Laborbericht 2 (5 Tage → Erinnerung 3 Tage vorher)
        lab_due = dt.datetime.fromtimestamp(self.fake.assign[11][1]["duedate"])
        at = lab_due - dt.timedelta(days=3) + dt.timedelta(minutes=1)
        keys = [k for k, *_ in self.app.due_reminders(at)]
        self.assertTrue(any("moodle:102" in k for k in keys))
        at8 = due - dt.timedelta(days=1) + dt.timedelta(minutes=1)
        self.assertFalse(any("moodle:202" in k for k, *_ in self.app.due_reminders(at8)))

    def test_disconnect(self):
        self.app.moodle_connect(self.site, "lucas", "geheim")
        self.app.moodle_disconnect(forget_data=True)
        self.assertFalse(self.app.moodle_state()["connected"])
        self.assertEqual(self.app.store.modules(), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "moodle.json")))


if __name__ == "__main__":
    unittest.main()
