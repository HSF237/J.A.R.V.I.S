"""
plugins/_whatsapp_core.py — a WhatsApp Desktop driver that checks its own work.

actions/send_message.py has always tried to import this file and fell back to
typing blind because it did not exist. The contract it expects:

    transport, why = get()                       # (None, reason) if unusable
    sent, failure  = transport.send_message_to(receiver, text)

`sent` is True ONLY when the message was seen in the compose box and the box
then emptied after Enter — i.e. WhatsApp took it. Anything less is reported as
a failure with the reason, never as "sent".

Two ways to reach a person:
  1. A phone number (said directly, or from core/contacts.py). Opened with the
     whatsapp://send deep link, which lands in exactly that chat with the text
     pre-filled — no searching, no chance of the wrong person.
  2. A name with no saved number (also groups). Searched in the app, and the
     chat header must show that name before anything is typed. If it cannot be
     confirmed, nothing is sent and the user is asked to save the number.

Windows only (WhatsApp Desktop from the Microsoft Store / whatsapp.com) and
uses pywinauto, which is already in requirements.txt. Leading underscore: the
plugin loader skips this file; it is a helper, not a tool.
"""
from __future__ import annotations

import os
import platform
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import quote

from core import contacts as book

_lock = threading.Lock()


def _installed() -> tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "the WhatsApp driver is Windows-only"
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "whatsapp").Close()
    except Exception:
        return False, "WhatsApp Desktop does not appear to be installed (no whatsapp:// handler)"
    try:
        import pywinauto  # noqa: F401
    except Exception:
        return False, "pywinauto is not installed"
    return True, ""


# ── UI Automation helpers ─────────────────────────────────────────────────────

def _desktop():
    from pywinauto import Desktop
    return Desktop(backend="uia")


def _wa_window(timeout: float = 8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            for w in _desktop().windows():
                try:
                    if "whatsapp" in (w.window_text() or "").lower():
                        return w
                except Exception:
                    continue
        except Exception:
            pass
        time.sleep(0.3)
    return None


def _text_of(el: Any) -> Optional[str]:
    """Best-effort read of an edit box's contents; None if unreadable."""
    for getter in (
        lambda: el.get_value(),
        lambda: el.iface_value.CurrentValue,
        lambda: el.iface_text.DocumentRange.GetText(-1),
        lambda: el.legacy_properties().get("Value"),
    ):
        try:
            v = getter()
            if v is not None:
                return str(v)
        except Exception:
            continue
    return None


def _edits(win) -> list:
    try:
        return list(win.descendants(control_type="Edit"))
    except Exception:
        return []


def _compose_box(win):
    """The message box: the lowest Edit in the right-hand pane that is not a
    search field."""
    try:
        wr = win.rectangle()
    except Exception:
        return None
    best, best_top = None, -1
    for e in _edits(win):
        try:
            name = (e.window_text() or e.element_info.name or "").lower()
            if "search" in name:
                continue
            r = e.rectangle()
            if r.left < wr.left + (wr.width() * 0.25):
                continue
            if r.top > best_top:
                best, best_top = e, r.top
        except Exception:
            continue
    return best


def _search_box(win):
    for e in _edits(win):
        try:
            name = (e.window_text() or e.element_info.name or "").lower()
            if "search" in name:
                return e
        except Exception:
            continue
    return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _chat_header_is(win, name: str) -> bool:
    """True if an element in the chat header area is named `name`."""
    want = _norm(name)
    try:
        wr = win.rectangle()
        top_limit = wr.top + max(140, int(wr.height() * 0.16))
        left_limit = wr.left + int(wr.width() * 0.25)
        for el in win.descendants():
            try:
                r = el.rectangle()
                if r.top > top_limit or r.left < left_limit:
                    continue
                txt = _norm(el.window_text() or el.element_info.name or "")
                if txt and (txt == want or txt.startswith(want + " ")
                            or txt.split(" ")[0] == want):
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _paste(text: str) -> None:
    import pyautogui
    try:
        import pyperclip
        pyperclip.copy(text)
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
    except Exception:
        pyautogui.write(text, interval=0.02)


def _press(key: str, *mods: str) -> None:
    import pyautogui
    if mods:
        pyautogui.hotkey(*mods, key)
    else:
        pyautogui.press(key)


def _wait_for(pred, timeout: float, step: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if pred():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


class _Transport:
    def send_message_to(self, receiver: str, text: str) -> tuple[bool, str]:
        receiver = (receiver or "").strip()
        if not receiver or not text:
            return False, "no recipient or no text"
        with _lock:
            digits = re.sub(r"\D", "", receiver)
            if len(digits) >= 10 and len(digits) >= len(receiver.replace(" ", "")) - 2:
                phone = book.normalise_phone(receiver, book.default_country_code())
                return self._by_phone(phone, text)
            rec = book.find(receiver)
            if rec and rec.get("phone"):
                return self._by_phone(rec["phone"], text)
            return self._by_name(receiver, text)

    # 1. deep link — exact chat, pre-filled text
    def _by_phone(self, phone: str, text: str) -> tuple[bool, str]:
        try:
            os.startfile(f"whatsapp://send?phone={phone}&text={quote(text)}")
        except Exception as e:
            return False, f"could not open WhatsApp ({e})"
        win = _wa_window(10.0)
        if win is None:
            return False, "WhatsApp did not open"
        try:
            win.set_focus()
        except Exception:
            pass
        probe = text.strip()[:20]
        box = None

        def _prefilled():
            nonlocal box
            box = _compose_box(win)
            if box is None:
                return False
            t = _text_of(box)
            return t is not None and probe[:10] in t

        if not _wait_for(_prefilled, 10.0):
            # Number not on WhatsApp shows a dialog and no compose box.
            return False, ("the chat did not open with the message filled in — the "
                           "number may not be on WhatsApp")
        return self._enter_and_verify(win, box)

    # 2. search by name — only after the header proves it is the right chat
    def _by_name(self, name: str, text: str) -> tuple[bool, str]:
        try:
            os.startfile("whatsapp:")
        except Exception:
            pass
        win = _wa_window(10.0)
        if win is None:
            return False, "WhatsApp did not open"
        try:
            win.set_focus()
        except Exception:
            pass
        sb = _search_box(win)
        if sb is None:
            _press("f", "ctrl")
            time.sleep(0.4)
            sb = _search_box(win)
        if sb is None:
            return False, "could not find WhatsApp's search box"
        try:
            sb.set_focus()
        except Exception:
            pass
        _press("a", "ctrl")
        _paste(name)
        time.sleep(1.4)
        _press("down")
        time.sleep(0.2)
        _press("enter")
        if not _wait_for(lambda: _chat_header_is(win, name), 4.0):
            _press("escape")
            return False, (f"could not confirm the chat with {name} opened, so nothing "
                           f"was typed. Save their number with the contacts tool and "
                           f"it will go straight to the right chat")
        box = _compose_box(win)
        if box is None:
            return False, "the chat opened but the message box was not found"
        try:
            box.set_focus()
        except Exception:
            pass
        _paste(text)
        probe = text.strip()[:10]
        if not _wait_for(lambda: probe in (_text_of(box) or ""), 3.0):
            return False, "the message did not appear in the message box; nothing was sent"
        return self._enter_and_verify(win, box)

    @staticmethod
    def _enter_and_verify(win, box) -> tuple[bool, str]:
        try:
            box.set_focus()
        except Exception:
            pass
        _press("enter")
        if _wait_for(lambda: (_text_of(box) or "").strip() == "", 4.0):
            return True, ""
        return False, ("pressed send but the message is still in the box — "
                       "WhatsApp may be offline")


_transport: Optional[_Transport] = None


def get() -> tuple[Optional[_Transport], str]:
    global _transport
    ok, why = _installed()
    if not ok:
        return None, why
    if _transport is None:
        _transport = _Transport()
    return _transport, ""
