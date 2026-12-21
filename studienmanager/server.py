"""Lokaler HTTP-Server (nur 127.0.0.1): liefert die Oberfläche und die JSON-API."""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__, mail, moodle, notify
from .app import App
from .store import CATEGORIES, data_dir
from .termine import CATEGORY_LABELS, IcsError

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
MAX_BODY = 25 * 1024 * 1024


def open_path(path: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        os.startfile(path)  # noqa: S606 – nur eigene Ordner
    else:
        subprocess.Popen(["xdg-open", path])


def make_handler(app: App, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"StudiumsManager/{__version__}"

        def log_message(self, *_args):
            pass

        def _json(self, obj, status: int = 200):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("Die Datei ist zu groß.")
            if not n:
                return {}
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def _authorized(self) -> bool:
            self.server.last_request = time.time()
            # Schützt die API vor fremden Webseiten, die 127.0.0.1 ansprechen.
            return self.headers.get("X-App-Token") == token

        def _static(self, path: str):
            if path in ("", "/"):
                path = "/index.html"
            elif path.endswith("/"):
                path += "index.html"
            full = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
            if not full.startswith(WEB_DIR + os.sep) or not os.path.isfile(full):
                self.send_error(404)
                return
            with open(full, "rb") as fh:
                data = fh.read()
            if full.endswith("index.html"):
                data = data.replace(b"__APP_TOKEN__", token.encode())
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                ctype += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _lernen(self, method: str, url):
            from .lernen import app as lern_app
            from .lernen.lrnset import LrnsetError
            if not self._authorized():
                return self._json({"error": "Nicht erlaubt"}, 403)
            path = url.path[len("/lernen"):]
            try:
                if method == "GET":
                    q = {k: v[0] for k, v in parse_qs(url.query).items()}
                    return self._json(lern_app.api_get(app.lernen, path, q))
                return self._json(lern_app.api_post(app.lernen, path, self._body(), notify.send))
            except LookupError as exc:
                if isinstance(exc, KeyError):
                    return self._json({"error": f"Fehlt oder unbekannt: {exc}"}, 400)
                return self._json({"error": "Unbekannte Anfrage"}, 404)
            except (ValueError, LrnsetError) as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/lernen":
                self.send_response(302)
                self.send_header("Location", "/lernen/")
                self.end_headers()
                return None
            if url.path.startswith("/lernen/api/"):
                return self._lernen("GET", url)
            if not url.path.startswith("/api/"):
                return self._static(url.path)
            if not self._authorized():
                return self._json({"error": "Nicht erlaubt"}, 403)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/api/events":
                    return self._json(app.range_query(q["start"], q["end"]))
                if url.path == "/api/upcoming":
                    return self._json(app.upcoming())
                if url.path == "/api/sources":
                    return self._json({"sources": app.store.sources()})
                if url.path == "/api/meta":
                    return self._json({
                        "version": __version__,
                        "categories": [{"id": c, "label": CATEGORY_LABELS[c]} for c in CATEGORIES],
                        "settings": app.settings.values,
                        "background": notify.background_installed(),
                        "platform": sys.platform,
                        "data_dir": data_dir(),
                    })
                if url.path == "/api/modules":
                    return self._json({"modules": app.modules()})
                if url.path == "/api/modules/overview":
                    return self._json(app.modules_overview())
                if url.path == "/api/module":
                    return self._json(app.module_detail(q["id"]))
                if url.path == "/api/moodle/state":
                    return self._json(app.moodle_state())
                if url.path == "/api/mail/state":
                    return self._json(app.mail_state())
                if url.path == "/api/mail/folders":
                    return self._json({"folders": app.mail_folders()})
                if url.path == "/api/mail/list":
                    return self._json(app.mail_list(q.get("folder", "INBOX"), q.get("q", ""), q.get("unseen") == "1",
                                                     min(200, int(q.get("limit", 50))), int(q["before"]) if q.get("before") else None))
                if url.path == "/api/mail/message":
                    return self._json(app.mail_get(q.get("folder", "INBOX"), int(q["uid"]), q.get("peek") != "1"))
                return self._json({"error": "Unbekannte Anfrage"}, 404)
            except KeyError as exc:
                return self._json({"error": f"Fehlt oder unbekannt: {exc}"}, 400)
            except (ValueError, IcsError, moodle.MoodleError, mail.MailError) as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def do_POST(self):
            url = urlparse(self.path)
            if url.path.startswith("/lernen/api/"):
                return self._lernen("POST", url)
            if not self._authorized():
                return self._json({"error": "Nicht erlaubt"}, 403)
            try:
                b = self._body()
                p = url.path
                if p == "/api/event/save":
                    return self._json({"id": app.save_event(b["event"])})
                if p == "/api/event/delete":
                    app.store.delete_event(b["id"])
                    return self._json({"ok": True})
                if p == "/api/override":
                    fields = {k: b[k] for k in ("category", "module", "hidden", "reminders", "note") if k in b}
                    if fields.get("category") and fields["category"] not in CATEGORIES:
                        raise ValueError("Unbekannte Kategorie")
                    app.store.set_override(b["source_id"], b["uid"], **fields)
                    return self._json({"ok": True})
                if p == "/api/override/reset":
                    app.store.clear_override(b["source_id"], b["uid"])
                    return self._json({"ok": True})
                if p == "/api/source/add":
                    src = app.add_source(b.get("name", ""), b.get("url", ""), b.get("ics", ""),
                                         b.get("default_category", "sonstiges"))
                    src.pop("ics", None)
                    return self._json({"ok": True, "source": src})
                if p == "/api/source/update":
                    fields = {k: b[k] for k in ("name", "default_category", "color", "enabled") if k in b}
                    if "enabled" in fields:
                        fields["enabled"] = 1 if fields["enabled"] else 0
                    app.store.update_source(b["id"], **fields)
                    if b.get("ics"):
                        app.replace_source_file(b["id"], b["ics"])
                    return self._json({"ok": True})
                if p == "/api/source/delete":
                    app.store.delete_source(b["id"])
                    return self._json({"ok": True})
                if p == "/api/source/sync":
                    if b.get("id"):
                        return self._json(app.sync_source(b["id"]))
                    return self._json({"results": app.sync_all()})
                if p == "/api/moodle/connect":
                    return self._json(app.moodle_connect(b.get("site", ""), b.get("username", ""),
                                                         b.get("password", ""), b.get("token", "")))
                if p == "/api/moodle/disconnect":
                    app.moodle_disconnect(bool(b.get("forget")))
                    return self._json({"ok": True})
                if p == "/api/moodle/sync":
                    return self._json(app.moodle_sync())
                if p == "/api/moodle/check":
                    cfg = moodle.public_config(b.get("site", ""))
                    return self._json({"typeoflogin": cfg.get("typeoflogin"), "sitename": cfg.get("sitename"),
                                       "launchurl": cfg.get("launchurl")})
                if p == "/api/mail/connect":
                    return self._json(app.mail_connect(b.get("user", ""), b.get("password", ""), b.get("address", ""),
                                                       b.get("name", ""), b.get("host", "")))
                if p == "/api/mail/disconnect":
                    app.mail_disconnect()
                    return self._json({"ok": True})
                if p == "/api/mail/profile":
                    app.mail_update_profile(b.get("address", ""), b.get("name", ""))
                    return self._json({"ok": True})
                if p == "/api/mail/flag":
                    app.mail_flag(b.get("folder", "INBOX"), int(b["uid"]), b.get("seen"), b.get("flagged"))
                    return self._json({"ok": True, "unread": app.mail_state()["unread"]})
                if p == "/api/mail/attachment":
                    path = app.mail_attachment(b.get("folder", "INBOX"), int(b["uid"]), int(b["index"]))
                    return self._json({"ok": True, "path": path})
                if p == "/api/mail/reveal":
                    open_path(os.path.dirname(b["path"]) if os.path.isfile(b.get("path", "")) else os.path.expanduser("~/Downloads"))
                    return self._json({"ok": True})
                if p == "/api/mail/send":
                    return self._json(app.mail_send(b.get("to") or [], b.get("cc") or [], b.get("subject", ""),
                                                     b.get("body", ""), b.get("reply_to")))
                if p == "/api/mail/check":
                    app.mail_check_new(notify_new=False)
                    return self._json(app.mail_state())
                if p == "/api/module/update":
                    fields = {k: b[k] for k in ("hidden", "note") if k in b}
                    if "hidden" in fields and fields["hidden"] is not None:
                        fields["hidden"] = 1 if fields["hidden"] else 0
                    app.store.update_module(b["id"], **fields)
                    return self._json({"ok": True})
                if p == "/api/assignment/done":
                    app.store.set_assignment_done(b["id"], b.get("done"))
                    return self._json({"ok": True})
                if p == "/api/settings":
                    return self._json({"settings": app.settings.update(b.get("settings", {}))})
                if p == "/api/background":
                    ok, msg = notify.install_background() if b.get("enabled") else notify.uninstall_background()
                    return self._json({"ok": ok, "message": msg, "installed": notify.background_installed()})
                if p == "/api/notify/test":
                    ok = notify.send("Studiums-Manager", "Benachrichtigungen funktionieren.", subtitle="Test")
                    return self._json({"ok": ok})
                if p == "/api/open-data":
                    open_path(data_dir())
                    return self._json({"ok": True})
                return self._json({"error": "Unbekannte Anfrage"}, 404)
            except KeyError as exc:
                return self._json({"error": f"Fehlt oder unbekannt: {exc}"}, 400)
            except (ValueError, IcsError, moodle.MoodleError, mail.MailError) as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    return Handler


class LocalServer(ThreadingHTTPServer):
    """Wie ThreadingHTTPServer, aber ohne Namensauflösung beim Start.

    HTTPServer.server_bind fragt socket.getfqdn() – auf manchen Rechnern (oft macOS oder
    Windows ohne passenden DNS-Eintrag für den eigenen Rechnernamen) dauert das 30 s und mehr.
    """
    def server_bind(self):
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def start_server(app: App, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)
    httpd = LocalServer(("127.0.0.1", port), make_handler(app, token))
    httpd.daemon_threads = True
    httpd.last_request = time.time()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"
