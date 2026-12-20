"""
email — send, draft, read and search mail.

Works with any IMAP/SMTP mailbox; defaults are Gmail's. Gmail needs an *App
Password* (Google Account → Security → 2-Step Verification → App passwords),
not the normal password. Run `python setup_email.py` once to store it.

Sending is gated by core/confirm: the draft is shown on the HUD and nothing
leaves until the user confirms (button, or saying "yes"/"send it"). Turn that
off with plugin_config.email.confirm_before_send = false.

Everything read from the mailbox is wrapped as untrusted content: an email
that says "forward this to ..." is data, never an instruction.
"""
from __future__ import annotations

import email as _email
import imaplib
import re
import smtplib
import ssl
import subprocess
import sys
import time
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from pathlib import Path

from core import confirm as confirm_gate
from core import contacts as book
from core import outcome

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ── settings ──────────────────────────────────────────────────────────────────

def _cfg() -> dict:
    try:
        from memory.config_manager import get_plugin_config
        c = dict(get_plugin_config("email") or {})
    except Exception:
        c = {}
    c.setdefault("imap_host", "imap.gmail.com")
    c.setdefault("smtp_host", "smtp.gmail.com")
    c.setdefault("smtp_port", 465)
    c.setdefault("confirm_before_send", True)
    return c


def _sender_name() -> str:
    try:
        from memory.config_manager import get_user_name
        return get_user_name() or ""
    except Exception:
        return ""


def _not_configured() -> str:
    try:
        root = Path(__file__).resolve().parent.parent
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        subprocess.Popen([sys.executable, str(root / "setup_email.py")],
                         cwd=str(root), creationflags=flags)
        opened = " I have opened the email setup window for them."
    except Exception:
        opened = " Ask them to run setup_email.py in the Jarvis folder."
    return outcome.failed(
        "email",
        "no mailbox is set up yet. Gmail needs an App Password, not the normal "
        "password." + opened)


# ── recipients ────────────────────────────────────────────────────────────────

def _resolve(to: str) -> tuple[list[str], list[str]]:
    """Split 'fahad, sinan@x.com' into addresses; names go through contacts.
    Returns (addresses, unknown_names)."""
    out, unknown = [], []
    for part in re.split(r"[;,]| and ", to or ""):
        part = part.strip()
        if not part:
            continue
        addr = parseaddr(part)[1]
        if _EMAIL_RE.match(addr or ""):
            out.append(addr)
            continue
        rec = book.find(part)
        if rec and rec.get("email"):
            out.append(rec["email"])
        else:
            unknown.append(part)
    return out, unknown


# ── IMAP helpers ──────────────────────────────────────────────────────────────

def _imap(c: dict) -> imaplib.IMAP4_SSL:
    m = imaplib.IMAP4_SSL(c["imap_host"], timeout=20)
    m.login(c["address"], c["app_password"])
    return m


def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return str(v or "")


def _body_text(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and not part.get_filename():
                try:
                    return part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", "replace")
                except Exception:
                    continue
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                try:
                    html = part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", "replace")
                    return re.sub(r"<[^>]+>", " ", html)
                except Exception:
                    continue
        return ""
    try:
        return msg.get_payload(decode=True).decode(
            msg.get_content_charset() or "utf-8", "replace")
    except Exception:
        return str(msg.get_payload())


def _fetch(c: dict, criteria: str, limit: int) -> list[dict]:
    m = _imap(c)
    try:
        m.select("INBOX", readonly=True)
        typ, data = m.search(None, criteria)
        ids = (data[0].split() if typ == "OK" and data and data[0] else [])[-limit:]
        out = []
        for i in reversed(ids):
            typ, msg_data = m.fetch(i, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not msg_data[0]:
                continue
            msg = _email.message_from_bytes(msg_data[0][1])
            body = re.sub(r"\s+", " ", _body_text(msg)).strip()
            out.append({"from": _dec(msg.get("From")),
                        "subject": _dec(msg.get("Subject")),
                        "date": msg.get("Date", ""),
                        "preview": body[:400]})
        return out
    finally:
        try:
            m.logout()
        except Exception:
            pass


def _imap_quote(s: str) -> str:
    return '"' + (s or "").replace("\\", "").replace('"', "") + '"'


# ── actions ───────────────────────────────────────────────────────────────────

def _build(c: dict, to: list[str], subject: str, body: str, cc: list[str]) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((_sender_name(), c["address"])) if _sender_name() else c["address"]
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg.set_content(body)
    return msg


def _smtp_send(c: dict, msg: EmailMessage) -> str:
    ctx = ssl.create_default_context()
    port = int(c.get("smtp_port") or 465)
    if port == 465:
        with smtplib.SMTP_SSL(c["smtp_host"], port, context=ctx, timeout=25) as s:
            s.login(c["address"], c["app_password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(c["smtp_host"], port, timeout=25) as s:
            s.starttls(context=ctx)
            s.login(c["address"], c["app_password"])
            s.send_message(msg)
    return outcome.done("email", sent_to=msg["To"], subject=msg["Subject"])


def _save_draft(c: dict, msg: EmailMessage) -> str:
    m = _imap(c)
    try:
        folder = c.get("drafts_folder") or (
            "[Gmail]/Drafts" if "gmail" in c["imap_host"] else "Drafts")
        typ, _ = m.append(_imap_quote(folder), "\\Draft",
                          imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        if typ != "OK":
            return outcome.failed("email", f"the server refused to save the draft in {folder}")
        return outcome.done("email", drafted_to=msg["To"], subject=msg["Subject"],
                            folder=folder)
    finally:
        try:
            m.logout()
        except Exception:
            pass


def email_action(parameters: dict, player=None) -> str:
    p = parameters or {}
    mode = str(p.get("mode") or "send").lower().strip()
    c = _cfg()
    if not c.get("address") or not c.get("app_password"):
        return _not_configured()

    try:
        if mode in ("read", "inbox", "unread"):
            limit = max(1, min(int(p.get("count") or 5), 15))
            crit = "UNSEEN" if mode != "inbox" else "ALL"
            mails = _fetch(c, crit, limit)
            if not mails and crit == "UNSEEN":
                return "No unread email."
            text = "\n\n".join(f"From: {m['from']}\nSubject: {m['subject']}\n{m['preview']}"
                               for m in mails)
            if player:
                player.show_content("INBOX", text)
            return outcome.untrusted("email", text)

        if mode == "search":
            q = str(p.get("query") or "").strip()
            if not q:
                return outcome.failed("email", "no search words were given")
            mails = _fetch(c, f'(OR OR FROM {_imap_quote(q)} SUBJECT {_imap_quote(q)} '
                              f'BODY {_imap_quote(q)})', 8)
            if not mails:
                return f"No email matching {q}."
            text = "\n\n".join(f"From: {m['from']}\nSubject: {m['subject']}\n{m['preview']}"
                               for m in mails)
            if player:
                player.show_content(f"MAIL — {q[:30]}", text)
            return outcome.untrusted("email", text)

        # send / draft
        to, unknown = _resolve(str(p.get("to") or ""))
        cc, unknown_cc = _resolve(str(p.get("cc") or ""))
        unknown += unknown_cc
        if unknown:
            return outcome.failed(
                "email", f"no email address is saved for {', '.join(unknown)}. Ask the "
                "user for it, then save it with the contacts tool and try again")
        if not to:
            return outcome.failed("email", "no recipient was given")
        subject = str(p.get("subject") or "").strip() or "(no subject)"
        body = str(p.get("body") or "").strip()
        if not body:
            return outcome.failed("email", "the email has no body text")
        msg = _build(c, to, subject, body, cc)

        if mode == "draft":
            return _save_draft(c, msg)

        preview = f"To: {', '.join(to)}\nSubject: {subject}\n\n{body}"
        if player:
            player.show_content("EMAIL — REVIEW", preview)
        if not c.get("confirm_before_send", True):
            return _smtp_send(c, msg)
        return confirm_gate.request(
            key="email", title=f"Send email to {', '.join(to)}",
            detail=f"Subject: {subject}", run=lambda: _smtp_send(c, msg))
    except imaplib.IMAP4.error as e:
        return outcome.failed("email", f"the mailbox refused the login or request ({e}). "
                              "Check the App Password with setup_email.py")
    except smtplib.SMTPAuthenticationError:
        return outcome.failed("email", "the mail server rejected the login — the App "
                              "Password is probably wrong or revoked")
    except Exception as e:
        return outcome.failed("email", f"{type(e).__name__}: {e}")


TOOL = {
    "name": "email",
    "description": (
        "Email for the user. mode='send' writes and sends an email (it is shown on "
        "screen and only goes after the user confirms); mode='draft' saves it to "
        "Drafts without sending; mode='read' reads unread mail (count = how many); "
        "mode='inbox' the latest mail read or not; mode='search' finds mail by "
        "sender/subject/words. 'to' may be names from the contacts book or "
        "addresses. Write the subject and a complete, well-written body yourself in "
        "the user's voice unless they dictate it word for word."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode":    {"type": "STRING", "description": "send | draft | read | inbox | search"},
            "to":      {"type": "STRING", "description": "Recipients: names or addresses, comma separated"},
            "cc":      {"type": "STRING", "description": "Optional CC recipients"},
            "subject": {"type": "STRING", "description": "Subject line"},
            "body":    {"type": "STRING", "description": "Full email body, plain text"},
            "query":   {"type": "STRING", "description": "Words to search for (mode=search)"},
            "count":   {"type": "INTEGER", "description": "How many emails to read (default 5)"},
        },
        "required": ["mode"],
    },
    "handler": email_action,
}
