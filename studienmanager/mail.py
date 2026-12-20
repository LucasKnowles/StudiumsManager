"""E-Mail der Hochschule per IMAP (lesen) und SMTP (senden).

HTW Berlin: mail.htw-berlin.de, IMAP 993 (SSL), SMTP 465 (SSL), Benutzername = HTW-Account (z. B. s0123456).
Das Passwort liegt im Schlüsselbund des Betriebssystems (macOS-Schlüsselbund, Windows-Anmeldeinformationen,
Linux Secret Service). Gibt es keinen, in einer nur für dich lesbaren Datei im Datenordner.
"""
from __future__ import annotations

import email
import email.policy
import email.utils
import html
import imaplib
import re
import smtplib
import socket
import ssl
from email.header import decode_header, make_header
from email.message import EmailMessage

DEFAULT_HOST = "mail.htw-berlin.de"
IMAP_PORT = 993
SMTP_PORT = 465
TIMEOUT = 30
KEYRING_SERVICE = "StudiumsManager-Mail"


class MailError(Exception):
    pass


class MailLoginError(MailError):
    pass


# --- Passwort ------------------------------------------------------------------

def _keyring():
    try:
        import keyring  # noqa: PLC0415
        from keyring.errors import KeyringError  # noqa: F401
        backend = keyring.get_keyring()
        if "fail" in type(backend).__name__.lower() or "null" in type(backend).__module__.lower():
            return None
        return keyring
    except Exception:  # noqa: BLE001
        return None


def save_password(user: str, password: str, fallback: dict) -> str:
    """Speichert das Passwort. Gibt zurück, wo: 'keyring' oder 'file' (dann steht es in fallback)."""
    kr = _keyring()
    if kr:
        try:
            kr.set_password(KEYRING_SERVICE, user, password)
            fallback.pop("password", None)
            return "keyring"
        except Exception:  # noqa: BLE001
            pass
    fallback["password"] = password
    return "file"


def load_password(user: str, fallback: dict) -> str | None:
    if fallback.get("password"):
        return fallback["password"]
    kr = _keyring()
    if kr:
        try:
            return kr.get_password(KEYRING_SERVICE, user)
        except Exception:  # noqa: BLE001
            return None
    return None


def delete_password(user: str) -> None:
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(KEYRING_SERVICE, user)
        except Exception:  # noqa: BLE001
            pass


# --- Hilfen zum Lesen von Mails --------------------------------------------------

def decode_str(value) -> str:
    if value is None:
        return ""
    try:
        return str(make_header(decode_header(str(value))))
    except Exception:  # noqa: BLE001
        return str(value)


def parse_addr(value: str) -> tuple[str, str]:
    name, addr = email.utils.parseaddr(decode_str(value))
    return name, addr.lower()


def parse_date(value: str) -> float | None:
    try:
        return email.utils.parsedate_to_datetime(value).timestamp()
    except Exception:  # noqa: BLE001
        return None


_IMAP_LIST = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')


def _imap_utf7_decode(s: str) -> str:
    """Ordnernamen in IMAP sind modifiziertes UTF-7 (z. B. 'Entw&APw-rfe' = 'Entwürfe')."""
    import base64
    out, i = [], 0
    while i < len(s):
        if s[i] == "&":
            j = s.find("-", i)
            if j == i + 1:
                out.append("&")
            else:
                b = s[i + 1:j].replace(",", "/")
                b += "=" * (-len(b) % 4)
                out.append(base64.b64decode(b).decode("utf-16-be"))
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


FOLDER_NAMES = {"inbox": "Posteingang", "sent": "Gesendet", "drafts": "Entwürfe", "trash": "Papierkorb",
                "junk": "Spam", "spam": "Spam", "archive": "Archiv"}


def html_to_text(src: str) -> str:
    src = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", src)
    src = re.sub(r"(?i)<br\s*/?>", "\n", src)
    src = re.sub(r"(?i)</(p|div|tr|h\d|li|table)>", "\n", src)
    src = re.sub(r"(?i)<li[^>]*>", "• ", src)
    src = re.sub(r"<[^>]+>", "", src)
    src = html.unescape(src)
    src = re.sub(r"[ \t\xa0]+", " ", src)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", src).strip()


def sanitize_html(src: str) -> str:
    """Entfernt Skripte, Formulare, Ereignis-Attribute und externe Inhalte.

    Die Oberfläche zeigt das Ergebnis zusätzlich in einem abgeschotteten iframe ohne Skripte und ohne
    Nachladen aus dem Netz (Content-Security-Policy). Das hier ist die zweite Schutzschicht.
    """
    src = re.sub(r"(?is)<(script|style|iframe|object|embed|form|base|meta|link|svg|math)\b.*?(</\1>|/>|>)", "", src)
    src = re.sub(r"(?is)<(script|iframe|object|embed|form|base|meta|link)\b[^>]*>", "", src)
    src = re.sub(r"(?i)\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", src)
    src = re.sub(r"(?i)(href|src)\s*=\s*([\"'])\s*(javascript|vbscript|data):[^\"']*\2", r"\1=\2#\2", src)
    return src


def message_summary(uid: int, header_bytes: bytes, flags: str, size: int = 0) -> dict:
    msg = email.message_from_bytes(header_bytes, policy=email.policy.compat32)
    name, addr = parse_addr(msg.get("From", ""))
    to = [a for _, a in email.utils.getaddresses([decode_str(msg.get("To", ""))]) if a]
    return {
        "uid": uid,
        "subject": decode_str(msg.get("Subject", "")) or "(kein Betreff)",
        "from_name": name or addr,
        "from": addr,
        "to": to,
        "date": parse_date(msg.get("Date", "")),
        "seen": "\\Seen" in flags,
        "flagged": "\\Flagged" in flags,
        "answered": "\\Answered" in flags,
        "has_attachments": "multipart/mixed" in (msg.get("Content-Type", "") or "").lower(),
        "size": size,
        "message_id": msg.get("Message-ID", ""),
    }


def parse_full(raw: bytes) -> dict:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    text, html_body = None, None
    attachments = []
    for i, part in enumerate(msg.walk()):
        if part.is_multipart():
            continue
        disp = (part.get_content_disposition() or "").lower()
        ctype = part.get_content_type()
        filename = part.get_filename()
        if disp == "attachment" or (filename and ctype not in ("text/plain", "text/html")):
            payload = part.get_payload(decode=True) or b""
            attachments.append({"index": i, "filename": decode_str(filename) or f"anhang-{i}",
                                "type": ctype, "size": len(payload)})
            continue
        try:
            content = part.get_content()
        except Exception:  # noqa: BLE001
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if ctype == "text/plain" and text is None:
            text = content
        elif ctype == "text/html" and html_body is None:
            html_body = content
    name, addr = parse_addr(msg.get("From", ""))
    return {
        "subject": decode_str(msg.get("Subject", "")) or "(kein Betreff)",
        "from_name": name or addr,
        "from": addr,
        "to": [a for _, a in email.utils.getaddresses([str(msg.get("To", ""))]) if a],
        "cc": [a for _, a in email.utils.getaddresses([str(msg.get("Cc", ""))]) if a],
        "reply_to": parse_addr(msg.get("Reply-To", ""))[1] if msg.get("Reply-To") else "",
        "date": parse_date(str(msg.get("Date", ""))),
        "message_id": str(msg.get("Message-ID", "")),
        "references": str(msg.get("References", "")),
        "text": text if text is not None else (html_to_text(html_body) if html_body else ""),
        "html": sanitize_html(html_body) if html_body else "",
        "attachments": attachments,
    }


def attachment_bytes(raw: bytes, index: int) -> tuple[str, str, bytes]:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    for i, part in enumerate(msg.walk()):
        if i == index and not part.is_multipart():
            name = decode_str(part.get_filename()) or f"anhang-{i}"
            return name, part.get_content_type(), part.get_payload(decode=True) or b""
    raise MailError("Anhang nicht gefunden.")


# --- IMAP ------------------------------------------------------------------------

class Mailbox:
    """Kurze IMAP-Sitzung: with Mailbox(...) as mb: mb.list_messages(...)."""

    def __init__(self, host: str, user: str, password: str, port: int = IMAP_PORT, imap_factory=None):
        self.host, self.user, self.password, self.port = host, user, password, port
        self._factory = imap_factory
        self.conn = None

    def __enter__(self):
        try:
            if self._factory:
                self.conn = self._factory()
            else:
                self.conn = imaplib.IMAP4_SSL(self.host, self.port, ssl_context=ssl.create_default_context(),
                                              timeout=TIMEOUT)
        except (OSError, socket.timeout, imaplib.IMAP4.error) as exc:
            raise MailError(f"Mailserver {self.host} nicht erreichbar: {exc}") from exc
        try:
            self.conn.login(self.user, self.password)
        except imaplib.IMAP4.error as exc:
            self._close()
            raise MailLoginError("Benutzername oder Passwort stimmt nicht.") from exc
        return self

    def __exit__(self, *exc):
        self._close()

    def _close(self):
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:  # noqa: BLE001
                pass
            self.conn = None

    def _ok(self, res, what: str):
        typ, data = res
        if typ != "OK":
            raise MailError(f"{what} fehlgeschlagen: {data[0].decode(errors='replace') if data and data[0] else typ}")
        return data

    def folders(self) -> list[dict]:
        data = self._ok(self.conn.list(), "Ordnerliste")
        out = []
        for line in data:
            if not line:
                continue
            m = _IMAP_LIST.match(line.decode("utf-8", "replace") if isinstance(line, bytes) else line)
            if not m:
                continue
            flags = m.group("flags")
            if "\\Noselect" in flags or "\\NonExistent" in flags:
                continue
            raw = m.group("name").strip()
            if raw.startswith('"') and raw.endswith('"'):
                raw = raw[1:-1].replace('\\"', '"')
            delim = m.group("delim").strip('"')
            name = _imap_utf7_decode(raw)
            leaf = name.split(delim)[-1] if delim and delim != "NIL" else name
            special = next((s.lower()[1:] for s in ("\\Sent", "\\Drafts", "\\Trash", "\\Junk", "\\Archive") if s in flags), "")
            if raw.upper() == "INBOX":
                special = "inbox"
            label = FOLDER_NAMES.get(special) or FOLDER_NAMES.get(leaf.lower()) or leaf
            out.append({"id": raw, "name": label, "special": special, "path": name})
        order = {"inbox": 0, "drafts": 1, "sent": 2, "archive": 3, "junk": 4, "trash": 5}
        out.sort(key=lambda f: (order.get(f["special"], 9) if f["special"] else 9, f["path"].lower()))
        return out

    def select(self, folder: str, readonly: bool = True) -> int:
        quoted = '"' + folder.replace('"', '\\"') + '"'
        data = self._ok(self.conn.select(quoted, readonly=readonly), "Ordner öffnen")
        return int(data[0] or 0)

    def uidvalidity(self) -> str:
        typ, data = self.conn.response("UIDVALIDITY")
        return (data[0].decode() if data and data[0] else "") if typ == "OK" else ""

    def search(self, unseen_only: bool = False) -> list[int]:
        """UIDs im gewählten Ordner, aufsteigend. Die Textsuche passiert im Programm (siehe App)."""
        data = self._ok(self.conn.uid("SEARCH", "UNSEEN" if unseen_only else "ALL"), "Suche")
        return sorted(int(x) for x in (data[0] or b"").split())

    def headers(self, uids: list[int]) -> list[dict]:
        if not uids:
            return []
        seq = ",".join(str(u) for u in uids)
        data = self._ok(self.conn.uid("FETCH", seq, "(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID CONTENT-TYPE)])"), "Abrufen")
        out = []
        for item in data:
            if not isinstance(item, tuple):
                continue
            meta = item[0].decode("utf-8", "replace")
            m_uid = re.search(r"UID (\d+)", meta)
            if not m_uid:
                continue
            m_flags = re.search(r"FLAGS \(([^)]*)\)", meta)
            m_size = re.search(r"RFC822\.SIZE (\d+)", meta)
            out.append(message_summary(int(m_uid.group(1)), item[1], m_flags.group(1) if m_flags else "",
                                       int(m_size.group(1)) if m_size else 0))
        out.sort(key=lambda m: m["uid"], reverse=True)
        return out

    def fetch_raw(self, uid: int) -> bytes:
        data = self._ok(self.conn.uid("FETCH", str(uid), "(BODY.PEEK[])"), "Mail laden")
        for item in data:
            if isinstance(item, tuple):
                return item[1]
        raise MailError("Mail nicht gefunden (vielleicht gelöscht oder verschoben).")

    def set_flag(self, uid: int, flag: str, on: bool) -> None:
        self._ok(self.conn.uid("STORE", str(uid), "+FLAGS" if on else "-FLAGS", f"({flag})"), "Markieren")

    def unseen_count(self, folder: str = "INBOX") -> int:
        quoted = '"' + folder.replace('"', '\\"') + '"'
        data = self._ok(self.conn.status(quoted, "(UNSEEN)"), "Status")
        m = re.search(rb"UNSEEN (\d+)", data[0] or b"")
        return int(m.group(1)) if m else 0


# --- SMTP ------------------------------------------------------------------------

def build_message(from_addr: str, from_name: str, to: list[str], cc: list[str], subject: str, body: str,
                  in_reply_to: str = "", references: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((from_name, from_addr)) if from_name else from_addr
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=from_addr.split("@")[-1] if "@" in from_addr else None)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = (references + " " + in_reply_to).strip()
    msg.set_content(body)
    return msg


def send(host: str, user: str, password: str, msg: EmailMessage, port: int = SMTP_PORT, smtp_factory=None) -> None:
    try:
        if smtp_factory:
            server = smtp_factory()
        else:
            server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=TIMEOUT)
        with server:
            server.login(user, password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailLoginError("Anmeldung am Mailserver zum Senden fehlgeschlagen.") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailError("Der Mailserver hat mindestens einen Empfänger abgelehnt.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"Senden fehlgeschlagen: {exc}") from exc


def valid_address(addr: str) -> bool:
    return bool(re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", addr or ""))
