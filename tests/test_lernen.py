import datetime as dt
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
import urllib.error
import urllib.request

os.environ.setdefault("TZ", "Europe/Berlin")
if hasattr(time, "tzset"):
    time.tzset()

from studienmanager.app import App, lernset_matches
from studienmanager.lernen import coderunner
from studienmanager.lernen.lrnset import validate
from studienmanager.lernen.store import migrate_from_old_lernset
from studienmanager.store import Settings, Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_set(set_id, title, questions=None, subject=""):
    return {"format": "LRNSET", "version": 1, "id": set_id, "title": title, "subject": subject,
            "questions": questions or [{"id": "q1", "type": "mc", "question": "1+1?", "options": ["2", "3"], "correct": 0}]}


class MatchTest(unittest.TestCase):
    def test_title_and_code(self):
        t = "FPGA – Entwurf digitaler Systeme (CE30)"
        self.assertTrue(lernset_matches(t, "", "Klausur Entwurf digitaler Systeme"))
        self.assertTrue(lernset_matches(t, "", "Prüfung CE30"))
        self.assertTrue(lernset_matches("Signalverarbeitung", "", "Klausur: Signalverarbeitung & Systeme"))
        self.assertFalse(lernset_matches("Signalverarbeitung", "", "Klausur Analogelektronik"))
        self.assertFalse(lernset_matches(t, "", "Klausur Digitaltechnik 2"))
        self.assertFalse(lernset_matches("Embedded Systems", "", "CE300 Embedded Linux"))


class MigrationTest(unittest.TestCase):
    def test_copies_once_and_keeps_old(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new, sets = (os.path.join(tmp, x) for x in ("old", "new", "prog/Lernsets"))
            os.makedirs(old)
            os.makedirs(sets)
            db = sqlite3.connect(os.path.join(old, "fortschritt.db"))
            db.execute("CREATE TABLE t (x)")
            db.execute("INSERT INTO t VALUES (42)")
            db.commit()
            db.close()
            with open(os.path.join(old, "settings.json"), "w") as fh:
                json.dump({"new_per_day": 7, "sets_dir": "/gibt/es/nicht", "unbekannt": 1}, fh)
            with open(os.path.join(sets, "A.LRNSET"), "w") as fh:
                json.dump(make_set("a", "A"), fh)
            done = migrate_from_old_lernset(new, old_dir=old, old_sets_dirs=[sets])
            self.assertEqual(len(done), 3, done)
            self.assertTrue(os.path.isfile(os.path.join(new, "Lernsets", "A.LRNSET")))
            self.assertTrue(os.path.isfile(os.path.join(sets, "A.LRNSET")))
            con = sqlite3.connect(os.path.join(new, "lernen.db"))
            row = con.execute("SELECT x FROM t").fetchone()
            con.close()  # Windows kann offene Dateien nicht löschen
            self.assertEqual(row[0], 42)
            with open(os.path.join(new, "lernen-settings.json")) as fh:
                self.assertEqual(json.load(fh), {"new_per_day": 7})
            self.assertEqual(migrate_from_old_lernset(new, old_dir=old, old_sets_dirs=[sets]), [])


class LernenAppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = App(Settings(os.path.join(self.tmp, "settings.json")), Store(os.path.join(self.tmp, "termine.db")))
        sets = os.path.join(self.tmp, "Lernsets")
        os.makedirs(sets)
        with open(os.path.join(sets, "FPGA.LRNSET"), "w") as fh:
            json.dump(make_set("fpga", "FPGA – Entwurf digitaler Systeme (CE30)"), fh)
        shutil.copy(os.path.join(ROOT, "Vorlage.LRNSET"), sets)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_exam_from_calendar(self):
        day = (dt.date.today() + dt.timedelta(days=20)).isoformat()
        self.app.save_event({"title": "Klausur Entwurf digitaler Systeme", "category": "klausur",
                             "start": f"{day}T10:00", "end": f"{day}T11:30"})
        lib = {s["id"]: s for s in self.app.lernen.library()["sets"]}
        self.assertEqual(lib["fpga"]["exam_date"], day)
        self.assertTrue(lib["fpga"]["exam_source"].startswith("Kalender"))
        self.assertEqual(lib["fpga"]["exam_days_left"], 20)
        self.assertEqual(lib["mein-thema"]["exam_source"], "Lernset-Datei")
        # eigener Eintrag geht vor
        self.app.lernen.set_exam_date("fpga", (dt.date.today() + dt.timedelta(days=3)).isoformat())
        lib = {s["id"]: s for s in self.app.lernen.library()["sets"]}
        self.assertEqual(lib["fpga"]["exam_days_left"], 3)

    def test_sets_for_module(self):
        hits = self.app.lernsets_for_module("Entwurf digitaler Systeme", "CE30")
        self.assertEqual([h["id"] for h in hits], ["fpga"])
        self.assertEqual(self.app.lernsets_for_module("Analogelektronik"), [])

    def test_reminder_respects_switch(self):
        self.app.settings.update({"notifications": False})
        self.assertEqual(self.app.lernen_check(), [])

    def test_server_routes(self):
        from studienmanager.server import start_server
        httpd, url = start_server(self.app)
        try:
            page = urllib.request.urlopen(url + "lernen/").read().decode()
            self.assertNotIn("__APP_TOKEN__", page)
            token = page.split('name="app-token" content="')[1].split('"')[0]
            main = urllib.request.urlopen(url).read().decode()
            self.assertIn(token, main)

            def call(path, body=None, tok=token):
                req = urllib.request.Request(url + path.lstrip("/"), headers={"X-App-Token": tok, "Content-Type": "application/json"},
                                             data=json.dumps(body).encode() if body is not None else None)
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())

            st, lib = call("/lernen/api/library")
            self.assertEqual(st, 200)
            self.assertEqual({s["id"] for s in lib["sets"]}, {"fpga", "mein-thema"})
            self.assertEqual(call("/lernen/api/library", tok="falsch")[0], 403)
            self.assertEqual(call("/lernen/api/gibtsnicht")[0], 404)
            self.assertEqual(call("/lernen/api/set?id=nix")[0], 400)
            st, sess = call("/lernen/api/session/start", {"set_id": "mein-thema", "mode": "learn"})
            self.assertEqual(st, 200)
            q = next(q for q in sess["questions"] if q["type"] == "code" and q["language"] == "python")
            st, res = call("/lernen/api/grade", {"set_id": "mein-thema", "qid": q["id"], "answer": "def quadrat(x):\n    return x * x"})
            self.assertTrue(res["correct"], res)
            st, mod = call(f"/api/module?id=x")
            self.assertEqual(st, 400)
        finally:
            httpd.shutdown()


class LanguageTest(unittest.TestCase):
    def q(self, lang, **kw):
        s, warn = validate(make_set("x", "X", [{"id": "c", "type": "code", "question": "?", "language": lang, **kw}]))
        return s["questions"][0], warn

    def test_aliases_and_selfgraded(self):
        self.assertEqual(self.q("js")[0]["language"], "javascript")
        q, warn = self.q("VHDL", tests=[{"stdin": "", "expected_stdout": "x"}])
        self.assertEqual(q["tests"], [])
        self.assertTrue(any("vhdl" in w for w in warn))
        self.assertIn("nicht ausgeführt", coderunner.run_code({**q, "tests": [{"expected_stdout": "1"}]}, "")["message"])

    @unittest.skipUnless(shutil.which("node"), "node fehlt")
    def test_javascript(self):
        q, _ = self.q("javascript", tests=[{"stdin": "3\n", "expected_stdout": "9"}])
        code = "const x = Number(require('fs').readFileSync(0, 'utf8')); console.log(x * x);"
        self.assertTrue(coderunner.run_code(q, code)["ok"])

    def test_bash(self):
        q, _ = self.q("bash", tests=[{"stdin": "a b c\n", "expected_stdout": "3"}])
        self.assertTrue(coderunner.run_code(q, "read line; set -- $line; echo $#")["ok"])

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "Java fehlt")
    def test_java(self):
        q, _ = self.q("java", tests=[{"stdin": "4\n", "expected_stdout": "16"}])
        code = ("import java.util.Scanner;\npublic class Quadrat { public static void main(String[] a) {"
                " int x = new Scanner(System.in).nextInt(); System.out.println(x * x); } }")
        res = coderunner.run_code(q, code)
        self.assertTrue(res["ok"], res)


if __name__ == "__main__":
    unittest.main()
