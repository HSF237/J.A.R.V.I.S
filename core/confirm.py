"""
core/confirm.py — a confirmation the model cannot forge.

THE PROBLEM WITH THE OLD GATE
    computer_settings guarded shutdown and restart like this:

        confirmed = str(params.get("confirmed", "")).lower()
        if confirmed not in ("yes", "true", "1", "confirm"):
            return "Please confirm by calling again with confirmed=yes."

    `confirmed` is a tool parameter, which means the *model* writes it. Nothing
    stops it from sending confirmed=yes on the first call, and nothing checks
    that a human was ever involved. It is a convention, not a gate — and its
    coverage was two actions, so deleting files and switching off the WiFi the
    assistant is talking over went through with no gate at all.

THE DESIGN HERE
    The confirmation token is issued by the *interface*, never by the model:

      1. An action calls `request(...)` with a callable that does the real work.
      2. This module hands the UI a banner with CONFIRM / CANCEL and returns
         IMMEDIATELY with a sentence for the model to say out loud.
      3. If — and only if — the user presses CONFIRM, the UI calls `resolve()`,
         which runs the stored callable off the Qt thread.

    Nothing blocks. The model keeps talking while the banner is up, so this
    costs no latency at all; in fact it is cheaper than the old gate, which
    burned two tool round trips (reject, then re-call) on every shutdown.

WHAT BELONGS HERE AND WHAT DOES NOT
    Only genuinely irreversible things. Anything that can be reversed should be
    done at once and pushed onto core/undo.py instead — undo is faster than a
    question, and an assistant that asks before every action is one nobody uses.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

# A pending confirmation is abandoned after this long. Chosen to outlast a
# normal "hang on, let me look at the screen" pause without leaving a live
# shutdown button sitting on the HUD for the rest of the day.
TIMEOUT_SECONDS = 90.0


@dataclass
class _Pending:
    key:     str
    title:   str
    detail:  str
    run:     Callable[[], str]
    at:      float


_pending: Optional[_Pending] = None
_lock = threading.Lock()

# Set once at startup by main.py. Signature: (title, detail) -> None for show,
# and () -> None for hide. Both are marshalled onto the Qt thread by the UI.
_show_cb: Optional[Callable[[str, str], None]] = None
_hide_cb: Optional[Callable[[], None]] = None
_log_cb:  Optional[Callable[[str], None]] = None


_say_cb:  Optional[Callable[[str], None]] = None


def bind(show, hide, log=None, say=None) -> None:
    """Wire this module to the HUD. Called once from main.py at startup.
    `say(instruction)` lets a confirmed action report its real result back
    into the conversation, so the assistant can tell the user it went."""
    global _show_cb, _hide_cb, _log_cb, _say_cb
    _show_cb, _hide_cb, _log_cb, _say_cb = show, hide, log, say


# ── Voice answers ────────────────────────────────────────────────────────────
# The token still comes from the HUMAN, never the model: main.py passes the
# microphone transcript of the user's own turn here. A short reply that
# plainly says yes or no resolves the banner; anything longer or unclear is
# ignored and the button stays up.
_YES = re.compile(r"\b(yes|yeah|yep|yup|confirm(ed)?|send it|do it|go ahead|"
                  r"proceed|approved?|haan|han ji|sari|cheyyu)\b", re.I)
_NO = re.compile(r"\b(no|nope|cancel|stop|don'?t|abort|wait|hold on|venda|"
                 r"vendaa|nahi|mat)\b", re.I)
VOICE_MIN_AGE = 0.8      # seconds: ignore anything heard as the banner appeared


def voice_answer(text: str) -> Optional[bool]:
    """True/False if `text` (the user's spoken turn) answered the pending
    confirmation, None if it did not — or nothing is pending."""
    with _lock:
        p = _pending
    if p is None:
        return None
    age = time.monotonic() - p.at
    if age < VOICE_MIN_AGE or age > TIMEOUT_SECONDS:
        return None
    t = (text or "").strip()
    if not t or len(t.split()) > 8:
        return None
    if _NO.search(t):
        resolve(False)
        return False
    if _YES.search(t):
        resolve(True)
        return True
    return None


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


def request(key: str, title: str, detail: str, run: Callable[[], str]) -> str:
    """Park an irreversible action behind the on-screen gate.

    Returns the sentence the tool should hand back to the model — phrased as an
    instruction so the assistant asks the user out loud in their own language,
    rather than reading an English string verbatim."""
    global _pending

    if _show_cb is None:
        # No interface bound (headless, or a very early call). Refuse rather
        # than silently performing something irreversible.
        return (f"I cannot confirm '{title}' right now because the interface is "
                f"not available, so I have not done it.")

    with _lock:
        _pending = _Pending(key=key, title=title, detail=detail,
                            run=run, at=time.monotonic())

    try:
        _show_cb(title, detail)
    except Exception as e:
        with _lock:
            _pending = None
        return f"Could not ask for confirmation: {e}. Nothing was done."

    _log(f"SYS: Awaiting confirmation — {title}")
    try:
        from core import sound_cues as _sc
        _sc.play("confirm")
    except Exception:
        pass
    return (
        f"[CONFIRMATION_PENDING] I have put a confirmation on screen for: {title}. "
        f"Say ONE short sentence in English telling them you need "
        f"them to confirm it on the HUD before you do it. Do not claim it is done."
    )


HIGH_RISK_KEYS = frozenset({"admin", "run_as_admin", "shutdown", "restart", "git_commit", "process_kill"})


def resolve(accepted: bool, passphrase: str = "") -> None:
    """Called by the UI when the user presses CONFIRM or CANCEL.

    Runs the stored callable on a worker thread — this is invoked from the Qt
    thread, and shutting the machine down from inside a button handler would
    freeze the interface on its way out."""
    global _pending

    with _lock:
        p = _pending
    if accepted and p is not None and p.key in HIGH_RISK_KEYS:
        try:
            from core import security_gate as _sg
            if _sg.is_configured() and not _sg.check(passphrase):
                _log(f"SYS: Step-up passphrase required or invalid — {p.title}")
                return
        except Exception:
            pass

    with _lock:
        p, _pending = _pending, None

    if _hide_cb:
        try:
            _hide_cb()
        except Exception:
            pass

    if p is None:
        return

    if time.monotonic() - p.at > TIMEOUT_SECONDS:
        _log(f"SYS: Confirmation expired — {p.title}")
        return

    if not accepted:
        _log(f"SYS: Cancelled — {p.title}")
        return

    def _worker():
        try:
            result = p.run() or "Done."
            _log(f"SYS: Confirmed — {p.title}.")
            print(f"[Confirm] {p.title}: {result}")
            if _say_cb and result and "send attempted" not in result:
                _say_cb(f"[SYSTEM] The user confirmed '{p.title}'. Outcome: {result}. "
                        f"Tell them in one short sentence what happened. Do not "
                        f"read the status text aloud.")
        except Exception as e:
            _log(f"ERR: {p.title} failed — {e}")
            if _say_cb:
                _say_cb(f"[SYSTEM] '{p.title}' failed: {e}. Tell the user briefly.")

    threading.Thread(target=_worker, daemon=True,
                     name=f"confirm-{p.key}").start()


def pending_title() -> str:
    """'' when nothing is waiting. Lets an action avoid stacking two banners."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return ""
        return _pending.title


def pending_snapshot() -> Optional[dict]:
    """Read-only metadata for the waiting confirmation (never exposes `run`)."""
    with _lock:
        p = _pending
    if p is None:
        return None
    left = TIMEOUT_SECONDS - (time.monotonic() - p.at)
    if left <= 0:
        return None
    return {
        "key": p.key,
        "title": p.title,
        "detail": p.detail,
        "remaining_s": int(round(left)),
    }
