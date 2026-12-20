"""Moodle-Webservice (dieselbe Schnittstelle, die auch die offizielle Moodle-App nutzt).

Anmeldung: Benutzername + Passwort werden einmalig gegen einen Schlüssel (Token) getauscht.
Gespeichert wird nur der Schlüssel, nie das Passwort.
"""
from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SITE = "https://moodle.htw-berlin.de"
SERVICE = "moodle_mobile_app"
TIMEOUT = 30

# Rollen, die als Lehrende gelten
TEACHER_ROLES = {"editingteacher", "teacher", "manager", "coursecreator"}


class MoodleError(Exception):
    pass


class LoginError(MoodleError):
    pass


def normalize_site(url: str) -> str:
    url = (url or DEFAULT_SITE).strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    for suffix in ("/my", "/login/index.php", "/login"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    if not url.startswith("https://") and not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", url):
        raise MoodleError("Die Moodle-Adresse muss mit https:// beginnen.")
    return url


def _post(url: str, data: dict) -> object:
    body = urllib.parse.urlencode(data, doseq=False).encode()
    req = urllib.request.Request(url, data=body, headers={
        "User-Agent": "StudiumsManager/0.2 (Moodle-Webservice)",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ssl.create_default_context()) as resp:
            raw = resp.read(30 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise MoodleError(f"Moodle antwortet mit Fehler {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MoodleError(f"Keine Verbindung zu Moodle: {getattr(exc, 'reason', exc)}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MoodleError("Moodle hat keine gültige Antwort geschickt (Webservice evtl. abgeschaltet).") from exc


def _flatten(prefix: str, value, out: dict) -> None:
    """Moodle erwartet Listen/Objekte als courseids[0]=1&options[0][name]=x."""
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}[{k}]", v, out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _flatten(f"{prefix}[{i}]", v, out)
    elif isinstance(value, bool):
        out[prefix] = "1" if value else "0"
    elif value is not None:
        out[prefix] = str(value)


def public_config(site: str) -> dict:
    """Öffentliche Einstellungen (ohne Anmeldung): Anmeldeart, Name der Seite."""
    url = f"{normalize_site(site)}/lib/ajax/service-nologin.php?info=tool_mobile_get_public_config"
    req = urllib.request.Request(url, data=json.dumps([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}]).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "StudiumsManager/0.2"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ssl.create_default_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise MoodleError(f"Moodle nicht erreichbar: {exc}") from exc
    if isinstance(data, list) and data and not data[0].get("error"):
        return data[0].get("data") or {}
    raise MoodleError("Moodle-App-Zugang scheint abgeschaltet zu sein.")


def get_token(site: str, username: str, password: str) -> str:
    data = _post(f"{normalize_site(site)}/login/token.php",
                 {"username": username, "password": password, "service": SERVICE})
    if isinstance(data, dict) and data.get("token"):
        return data["token"]
    code = (data or {}).get("errorcode", "") if isinstance(data, dict) else ""
    msg = (data or {}).get("error", "") if isinstance(data, dict) else ""
    if code == "invalidlogin":
        raise LoginError("Benutzername oder Passwort stimmt nicht.")
    if code in ("enablewsdescription", "servicenotavailable", "servicerequireslogin"):
        raise LoginError("Die Moodle-Schnittstelle ist für dein Konto nicht freigeschaltet.")
    if code == "sitepolicynotagreed":
        raise LoginError("Bitte zuerst einmal im Browser bei Moodle anmelden und die Nutzungsbedingungen bestätigen.")
    raise LoginError(msg or "Anmeldung bei Moodle fehlgeschlagen. Falls deine Hochschule Single Sign-on nutzt, "
                     "trage stattdessen den Schlüssel aus Moodle ein.")


class Client:
    def __init__(self, site: str, token: str):
        self.site = normalize_site(site)
        self.token = token

    def call(self, function: str, **params):
        data = {"wstoken": self.token, "wsfunction": function, "moodlewsrestformat": "json"}
        for k, v in params.items():
            _flatten(k, v, data)
        res = _post(f"{self.site}/webservice/rest/server.php", data)
        if isinstance(res, dict) and res.get("exception"):
            code = res.get("errorcode", "")
            if code in ("invalidtoken", "accessexception"):
                raise LoginError("Der Moodle-Zugang ist abgelaufen. Bitte neu verbinden.")
            raise MoodleError(res.get("message") or code or "Moodle-Fehler")
        return res

    # --- Abfragen -------------------------------------------------------------
    def site_info(self) -> dict:
        return self.call("core_webservice_get_site_info")

    def courses(self, userid: int) -> list[dict]:
        return self.call("core_enrol_get_users_courses", userid=userid) or []

    def assignments(self, course_ids: list[int]) -> list[dict]:
        if not course_ids:
            return []
        res = self.call("mod_assign_get_assignments", courseids=course_ids)
        return res.get("courses", []) if isinstance(res, dict) else []

    def submission_status(self, assign_id: int) -> dict:
        return self.call("mod_assign_get_submission_status", assignid=assign_id)

    def teachers(self, course_id: int) -> list[dict]:
        try:
            users = self.call("core_enrol_get_enrolled_users", courseid=course_id, options=[
                {"name": "onlyactive", "value": 1},
                {"name": "userfields", "value": "id,fullname,email,roles,profileimageurlsmall"},
            ]) or []
        except MoodleError:
            return []
        out = []
        for u in users:
            roles = {r.get("shortname") for r in u.get("roles") or []}
            if roles & TEACHER_ROLES:
                out.append({
                    "name": u.get("fullname") or "",
                    "email": u.get("email") or "",
                    "role": "Lehrende" if roles & {"editingteacher", "teacher"} else "Verwaltung",
                    "moodle_id": u.get("id"),
                })
        return out


def submission_summary(status: dict) -> dict:
    """Vereinfacht die Antwort von mod_assign_get_submission_status."""
    last = (status or {}).get("lastattempt") or {}
    sub = last.get("submission") or {}
    team = last.get("teamsubmission") or {}
    state = sub.get("status") or team.get("status") or "new"
    feedback = (status or {}).get("feedback") or {}
    grade = feedback.get("gradefordisplay") or ""
    if grade:
        # gradefordisplay kann HTML enthalten
        grade = re.sub(r"<[^>]+>", " ", grade)
        grade = re.sub(r"\s+", " ", grade).strip()
    return {
        "state": state,                               # new | draft | submitted | reopened
        "graded": last.get("gradingstatus") == "graded" or bool(grade),
        "grade": grade,
        "submitted_at": sub.get("timemodified") if state == "submitted" else None,
        "can_submit": bool(last.get("cansubmit")) or bool(last.get("caneditowner")),
        "nosubmissions": bool(last.get("submissionsenabled") is False),
    }
