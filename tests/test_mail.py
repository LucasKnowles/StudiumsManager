import email.utils
import imaplib
import os
import re
import tempfile
import time
import unittest
from email.message import EmailMessage

from studienmanager import mail
from studienmanager.app import App
from studienmanager.store import Settings, Store

mail._keyring = lambda: None  # Tests nutzen nie den echten Schlüsselbund


def make_mail(frm, subject, body="Hallo", html=None, attach=None, date=None):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = "s0123456@htw-berlin.de"
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(date or time.time(), localtime=True)
    m["Message-ID"] = email.utils.make_msgid(domain="example.org")  # ohne getfqdn(), das ist auf macOS oft langsam
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    if attach:
        m.add_attachment(attach[1], maintype="application", subtype="pdf", filename=attach[0])
    return m.as_bytes()


class FakeIMAP:
    """Gerade genug IMAP für den Studiums-Manager."""
    password = "geheim"

    def __init__(self, folders):
        self.folders = folders           # name -> list of [uid, flags:set, raw]
        self.selected = None
        self.appended = []

    def login(self, user, pw):
        if pw != self.password:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"ok"]

    def logout(self):
        return "BYE", [b""]

    def list(self):
        lines = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "Sent"',
                 b'(\\HasNoChildren) "/" "Entw&APw-rfe"', b'(\\Noselect \\HasChildren) "/" "Archiv"']
        return "OK", lines

    def select(self, name, readonly=True):
        name = name.strip('"')
        if name not in self.folders:
            return "NO", [b"no such folder"]
        self.selected = name
        return "OK", [str(len(self.folders[name])).encode()]

    def response(self, code):
        return ("OK", [b"42"]) if code == "UIDVALIDITY" else ("OK", [None])

    def status(self, name, what):
        n = sum(1 for _, f, _ in self.folders[name.strip('"')] if "\\Seen" not in f)
        return "OK", [f'"{name}" (UNSEEN {n})'.encode()]

    def append(self, name, flags, date, raw):
        self.appended.append((name, raw))
        return "OK", [b""]

    def uid(self, cmd, *args):
        box = self.folders[self.selected]
        if cmd == "SEARCH":
            uids = [u for u, f, _ in box if args[0] == "ALL" or "\\Seen" not in f]
            return "OK", [" ".join(map(str, uids)).encode()]
        if cmd == "FETCH":
            wanted = {int(x) for x in args[0].split(",")}
            out = []
            for u, f, raw in box:
                if u in wanted:
                    data = raw.split(b"\n\n")[0] + b"\n\n" if "HEADER" in args[1] else raw
                    out.append((f"{u} (UID {u} RFC822.SIZE {len(raw)} FLAGS ({' '.join(sorted(f))}) BODY[] {{{len(data)}}}".encode(), data))
                    out.append(b")")
            return "OK", out
        if cmd == "STORE":
            u, op, flag = int(args[0]), args[1], args[2].strip("()")
            for uu, f, _ in box:
                if uu == u:
                    (f.add if op.startswith("+") else f.discard)(flag)
            return "OK", [b""]
        return "NO", [b"unsupported"]


class FakeSMTP:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def login(self, user, pw):
        self.store["login"] = (user, pw)

    def send_message(self, msg):
        self.store["msg"] = msg


class MailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Settings(os.path.join(self.tmp.name, "s.json")), Store(os.path.join(self.tmp.name, "k.db")))
        now = time.time()
        self.imap = FakeIMAP({
            "INBOX": [
                [1, {"\\Seen"}, make_mail("Prüfungsamt <pa@htw-berlin.de>", "Anmeldung Prüfungen", date=now - 9000)],
                [2, set(), make_mail("Prof. Dr. Muster <muster@htw-berlin.de>", "Laborbericht: Hinweise", date=now - 5000)],
                [3, set(), make_mail("=?utf-8?q?J=C3=BCrgen?= <j@example.org>", "Lerngruppe DT2 morgen?",
                                     html='<p onclick="x()">Hi <b>du</b></p><script>alert(1)</script><a href="javascript:x">l</a>',
                                     attach=("blatt.pdf", b"%PDF-1.4 test"), date=now - 100)],
            ],
            "Sent": [],
        })
        self.app.imap_factory = lambda: self.imap
        self.smtp = {}
        self.app.smtp_factory = lambda: FakeSMTP(self.smtp)
        self.app.store.upsert_module({"id": "moodle:11", "name": "Digitaltechnik 2", "shortname": "DT2",
                                      "start": now - 30 * 86400, "end": now + 60 * 86400,
                                      "teachers": [{"name": "Prof. Dr. Muster", "email": "muster@htw-berlin.de", "role": "Lehrende"}]})

    def tearDown(self):
        self.app.store.db.close()
        self.tmp.cleanup()

    def connect(self):
        return self.app.mail_connect("s0123456", "geheim")

    def test_wrong_password(self):
        with self.assertRaises(mail.MailLoginError):
            self.app.mail_connect("s0123456", "falsch")
        self.assertFalse(self.app.mail_state()["connected"])

    def test_connect_stores_password_privately(self):
        st = self.connect()
        self.assertTrue(st["connected"])
        self.assertEqual(st["address"], "s0123456@htw-berlin.de")
        self.assertEqual(st["unread"], 2)
        path = os.path.join(self.tmp.name, "mail.json")
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.app.mail_disconnect()
        self.assertFalse(os.path.exists(path))

    def test_folders(self):
        self.connect()
        names = [(f["id"], f["name"]) for f in self.app.mail_folders()]
        self.assertEqual(names, [("INBOX", "Posteingang"), ("Sent", "Gesendet"), ("Entw&APw-rfe", "Entwürfe")])

    def test_list_tags_modules(self):
        self.connect()
        res = self.app.mail_list("INBOX")
        msgs = res["messages"]
        self.assertEqual([m["uid"] for m in msgs], [3, 2, 1])
        self.assertEqual(msgs[0]["from_name"], "Jürgen")
        self.assertEqual(msgs[0]["module"]["name"], "Digitaltechnik 2")   # über Kürzel im Betreff
        self.assertFalse(msgs[0]["from_teacher"])
        self.assertTrue(msgs[1]["from_teacher"])                          # Absender ist Lehrender
        self.assertIsNone(msgs[2]["module"])
        self.assertFalse(msgs[1]["seen"])
        self.assertTrue(msgs[2]["seen"])

    def test_search_and_paging(self):
        self.connect()
        self.assertEqual([m["uid"] for m in self.app.mail_list("INBOX", query="prüfung")["messages"]], [1])
        self.assertEqual([m["uid"] for m in self.app.mail_list("INBOX", query="muster")["messages"]], [2])
        page = self.app.mail_list("INBOX", limit=2)
        self.assertTrue(page["has_more"])
        self.assertEqual([m["uid"] for m in self.app.mail_list("INBOX", limit=2, before=2)["messages"]], [1])
        self.assertEqual([m["uid"] for m in self.app.mail_list("INBOX", unseen=True)["messages"]], [3, 2])

    def test_read_marks_seen_and_sanitizes(self):
        self.connect()
        msg = self.app.mail_get("INBOX", 3)
        self.assertIn("\\Seen", self.imap.folders["INBOX"][2][1])
        self.assertEqual(msg["text"].strip(), "Hallo")
        self.assertNotIn("<script", msg["html"])
        self.assertNotIn("onclick", msg["html"])
        self.assertNotIn("javascript:", msg["html"])
        self.assertEqual(msg["attachments"][0]["filename"], "blatt.pdf")
        self.assertEqual(self.app.mail_state()["unread"], 1)
        self.app.mail_flag("INBOX", 3, seen=False)
        self.assertNotIn("\\Seen", self.imap.folders["INBOX"][2][1])

    def test_attachment_saved_to_downloads(self):
        self.connect()
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(home, "Downloads"))
        old = os.environ.get("HOME")
        os.environ["HOME"] = home
        try:
            p1 = self.app.mail_attachment("INBOX", 3, self.app.mail_get("INBOX", 3)["attachments"][0]["index"])
            p2 = self.app.mail_attachment("INBOX", 3, self.app.mail_get("INBOX", 3)["attachments"][0]["index"])
        finally:
            if old is not None:
                os.environ["HOME"] = old
        self.assertEqual(os.path.basename(p1), "blatt.pdf")
        self.assertEqual(os.path.basename(p2), "blatt (2).pdf")
        self.assertEqual(open(p1, "rb").read(), b"%PDF-1.4 test")

    def test_send_reply(self):
        self.connect()
        orig = self.app.mail_get("INBOX", 2)
        with self.assertRaises(ValueError):
            self.app.mail_send(["kaputt"], [], "x", "y")
        res = self.app.mail_send([orig["from"]], [], "Re: " + orig["subject"], "Danke!",
                                 {"message_id": orig["message_id"], "uid": 2, "folder": "INBOX"})
        self.assertTrue(res["saved_to_sent"])
        sent = self.smtp["msg"]
        self.assertEqual(sent["To"], "muster@htw-berlin.de")
        self.assertEqual(sent["In-Reply-To"], orig["message_id"])
        self.assertEqual(self.smtp["login"], ("s0123456", "geheim"))
        self.assertIn("\\Answered", self.imap.folders["INBOX"][1][1])

    def test_new_mail_notifications(self):
        import studienmanager.notify as n
        sent = []
        orig = n.send
        n.send = lambda t, m, subtitle="": sent.append((t, m, subtitle)) or True
        try:
            self.connect()                     # merkt sich den Stand, keine Benachrichtigung
            self.assertEqual(sent, [])
            self.imap.folders["INBOX"].append([4, set(), make_mail("Prof. Dr. Muster <muster@htw-berlin.de>", "Klausurtermin")])
            self.imap.folders["INBOX"].append([5, set(), make_mail("news@example.org", "Newsletter")])
            self.app.settings.update({"mail_notify": "important"})
            self.app.mail_check_new()
            self.assertEqual([s[1] for s in sent], ["Klausurtermin"])
            self.assertEqual(sent[0][2], "Digitaltechnik 2")
            self.assertEqual(self.app.mail_check_new(), [])   # nichts doppelt
        finally:
            n.send = orig


class SanitizeTest(unittest.TestCase):
    def test_html_to_text(self):
        self.assertEqual(mail.html_to_text("<p>Hallo&nbsp;<b>Welt</b></p><ul><li>a</li></ul>"), "Hallo Welt\n• a")

    def test_utf7(self):
        self.assertEqual(mail._imap_utf7_decode("Entw&APw-rfe"), "Entwürfe")
        self.assertEqual(mail._imap_utf7_decode("A&-B"), "A&B")


if __name__ == "__main__":
    unittest.main()
