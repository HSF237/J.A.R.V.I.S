"""
skydive — fast, watchable computer control (Jarvis's answer to ChatGPT Skydive).

WHY IT IS FASTER THAN computer_control
    computer_control does one thing per tool call, so a ten-step task is ten
    round trips through the model. Here the model sends the whole plan in ONE
    call — "focus Chrome, click the address bar, type, press Enter, wait for
    'Sign in'" — and it runs locally against the accessibility tree, checking
    each step as it goes. The model only hears back when the plan finishes or
    a step cannot be done, and then it gets what IS on screen so it can re-plan.

WHY IT IS SAFE TO WATCH
    * Every click is shown first: a ring and label on the screen overlay.
    * Esc pressed twice stops the run at once.
    * Moving the mouse yourself takes over — the run stops, your input wins.
    * Clicks land on real controls found in the accessibility tree
      (core/screenact refuses anonymous coordinates, disabled and off-screen
      controls, and typing into password fields).
    * Sending messages, emails, deleting — those go through their own tools,
      which ask for confirmation. This tool will not press "Send" on a chat or
      mail window by name unless the user explicitly asked for that send.

LIVE VIEW
    mode='watch' streams the screen into the conversation (~1 frame/second,
    only when it changes) so Jarvis can see continuously, like Skydive's video
    feed. It switches itself off after 10 minutes.
"""
from __future__ import annotations

import platform
import threading
import time
from typing import Callable, Optional

from core import outcome

_IS_WIN = platform.system() == "Windows"

# Set by main.py: fn(on: bool) -> str. Starts/stops streaming the screen into
# the live session.
_stream_cb: Optional[Callable[[bool], str]] = None
_stream_on = False
_watch_on = False          # the user asked Skydive to watch (shows the banner)
_player = None             # last UI handle, for the global kill switch
_kill_thread: Optional[threading.Thread] = None
_abort = threading.Event()
_run_lock = threading.Lock()

# How long the ring is shown before a click lands (seconds). Long enough to
# follow, short enough to stay fast. plugin_config.skydive.show_ms overrides.
_SHOW_S = 0.28


def bind_stream(cb: Callable[[bool], str]) -> None:
    global _stream_cb
    _stream_cb = cb


def stream_state(on: bool) -> None:
    """main.py reports the real stream state back (e.g. auto-off)."""
    global _stream_on
    _stream_on = bool(on)


def _banner(player, on: bool) -> None:
    """The SKYDIVE pill: shown only while a run is going or watch mode is on."""
    if player:
        try:
            player.skydive_live(on)
            if not on:
                player.caption("")
        except Exception:
            pass


def stop_everything(reason: str = "stopped") -> None:
    """Esc×2 anywhere, or mode='stop': cancel the run, end watch mode, take
    the banner down."""
    global _watch_on
    _abort.set()
    was_watching = _watch_on
    _watch_on = False
    if was_watching and _stream_cb and _stream_on:
        try:
            _stream_cb(False)
        except Exception:
            pass
    _banner(_player, False)
    print(f"[Skydive] {reason}")


def _ensure_kill_switch() -> None:
    """One background thread, Windows only: Esc pressed twice within 0.7 s
    stops Skydive whenever its banner is up — not only mid-run."""
    global _kill_thread
    if not _IS_WIN or (_kill_thread and _kill_thread.is_alive()):
        return

    def loop():
        import ctypes
        user32 = ctypes.windll.user32
        last_down, last_at = False, 0.0
        while True:
            try:
                down = bool(user32.GetAsyncKeyState(0x1B) & 0x8000)
                if down and not last_down:
                    now = time.monotonic()
                    if now - last_at < 0.7 and (_watch_on or _run_lock.locked()):
                        stop_everything("Esc×2 — Skydive stopped")
                        last_at = 0.0
                    else:
                        last_at = now
                last_down = down
            except Exception:
                pass
            time.sleep(0.04)

    _kill_thread = threading.Thread(target=loop, daemon=True, name="skydive-kill")
    _kill_thread.start()


def _cfg(key, default):
    try:
        from memory.config_manager import get_plugin_setting
        return get_plugin_setting("skydive", key, default)
    except Exception:
        return default


# ── kill switch & takeover ────────────────────────────────────────────────────

class _Guard:
    """Watches for Esc-Esc and for the user grabbing the mouse."""

    def __init__(self):
        self.reason = ""
        self.acting = False
        self._expected: Optional[tuple[int, int]] = None
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True, name="skydive-guard")

    def start(self):
        self.sync_mouse()
        self._t.start()
        return self

    def stop(self):
        self._stop.set()

    def sync_mouse(self):
        try:
            import pyautogui
            self._expected = tuple(pyautogui.position())
        except Exception:
            self._expected = None

    def tripped(self) -> bool:
        return bool(self.reason) or _abort.is_set()

    def _loop(self):
        last_esc_down = False
        last_esc_at = 0.0
        user32 = None
        if _IS_WIN:
            try:
                import ctypes
                user32 = ctypes.windll.user32
            except Exception:
                user32 = None
        while not self._stop.is_set():
            # Esc twice within 0.7 s
            if user32 is not None:
                try:
                    down = bool(user32.GetAsyncKeyState(0x1B) & 0x8000)
                    if down and not last_esc_down:
                        now = time.monotonic()
                        if now - last_esc_at < 0.7:
                            self.reason = "you pressed Esc twice"
                            _abort.set()
                        last_esc_at = now
                    last_esc_down = down
                except Exception:
                    pass
            # user moved the mouse while we were not moving it
            if not self.acting and self._expected is not None:
                try:
                    import pyautogui
                    x, y = pyautogui.position()
                    ex, ey = self._expected
                    if abs(x - ex) + abs(y - ey) > 40:
                        self.reason = "you took over the mouse"
                        _abort.set()
                except Exception:
                    pass
            time.sleep(0.04)


# ── perception helpers ────────────────────────────────────────────────────────

def _look(budget: float = 1.2):
    from core import screenview
    return screenview.look(budget_s=budget)


def _visible_summary(view, limit: int = 30) -> str:
    try:
        els = view.find("", interactable_only=True, limit=limit)
        names = []
        for el in els:
            lab = (el.label or "").strip()
            if lab and lab not in names:
                names.append(lab[:40])
        where = f"{view.app} — {view.title[:60]}" if view.app else "unknown window"
        return f"On screen now ({where}): " + ("; ".join(names) if names else "no readable controls")
    except Exception:
        return ""


def _find(view, target: str, role: str = ""):
    if not target:
        return None
    kw = {"role": role} if role else {}
    return (view.first(target, interactable_only=True, **kw)
            or view.first(target, **kw))


# ── one step ──────────────────────────────────────────────────────────────────

def _show(player, el, kind: str, text: str):
    if not player or el is None:
        return
    try:
        x, y = el.center
        if el.width * el.height < 160_000:
            player.annotate(kind, x, y, 0, 0, text, 1400)
        else:
            player.annotate("box", el.left, el.top, el.width, el.height, text, 1400)
    except Exception:
        pass


def _step(i: int, st: dict, player, guard: _Guard) -> tuple[bool, str]:
    from core import screenact, screenview

    act = str(st.get("action") or "").lower().strip()
    target = str(st.get("target") or "").strip()
    text = str(st.get("text") or "")
    role = str(st.get("role") or "").strip()
    show_s = float(_cfg("show_ms", _SHOW_S * 1000)) / 1000.0
    label = {"click": "Click", "double_click": "Double-click", "right_click": "Right-click",
             "type": "Type", "key": "Press", "open": "Open", "focus": "Switch to",
             "scroll": "Scroll", "wait": "Wait", "wait_for": "Wait for",
             "point": "Look here", "hover": "Hover"}.get(act, act)
    if player:
        try:
            cap = f"{label} {target or text or st.get('keys') or st.get('app') or ''}".strip()
            player.caption(f"Step {i}: {cap}")
        except Exception:
            pass

    if act == "open":
        from actions.open_app import open_app
        r = open_app({"app_name": st.get("app") or target}, player=player)
        screenview.wait_stable(timeout_s=4.0)
        return (not outcome.is_problem(r)), str(r)[:160]

    if act == "focus":
        r = screenact.focus_app(st.get("app") or target)
        screenview.wait_stable(timeout_s=2.5)
        return bool(r), str(r)

    if act == "key":
        keys = str(st.get("keys") or target or text)
        guard.acting = True
        try:
            r = screenact.press(keys, presses=max(1, int(st.get("times") or 1)))
        finally:
            guard.sync_mouse()
            guard.acting = False
        screenview.wait_stable(timeout_s=2.5)
        return bool(r), str(r)

    if act == "scroll":
        guard.acting = True
        try:
            r = screenact.scroll(str(st.get("direction") or "down"),
                                 int(st.get("amount") or 3))
        finally:
            guard.sync_mouse()
            guard.acting = False
        return bool(r), str(r)

    if act == "wait":
        end = time.monotonic() + min(10.0, float(st.get("seconds") or 1))
        while time.monotonic() < end:
            if guard.tripped():
                return False, "stopped"
            time.sleep(0.05)
        return True, "waited"

    if act == "wait_for":
        limit = min(20.0, float(st.get("seconds") or 8))
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if guard.tripped():
                return False, "stopped"
            v = _look(0.8)
            el = _find(v, target, role)
            if el is not None:
                _show(player, el, "ring", target)
                return True, f"'{target}' appeared"
            time.sleep(0.25)
        return False, f"'{target}' did not appear within {limit:.0f}s"

    # Everything below targets an element.
    view = _look()
    el = _find(view, target, role) if target else None

    if act == "point":
        if el is None:
            return False, f"could not find '{target}' to point at"
        _show(player, el, "ring", str(st.get("text") or target))
        return True, f"pointed at '{el.label}'"

    if act == "type":
        if target and el is None:
            return False, f"could not find the field '{target}'"
        if el is not None:
            _show(player, el, "click", "type here")
            time.sleep(show_s)
        guard.acting = True
        try:
            r = screenact.type_text(text, target=el)
            if st.get("enter"):
                screenact.press("enter")
        finally:
            guard.sync_mouse()
            guard.acting = False
        screenview.wait_stable(timeout_s=2.0)
        return bool(r), str(r)

    if act in ("click", "double_click", "right_click", "hover"):
        if el is None:
            return False, f"could not find '{target}'"
        _show(player, el, "click", el.label[:40] if el.label else target)
        time.sleep(show_s)
        if guard.tripped():
            return False, "stopped"
        fn = {"click": screenact.click, "double_click": screenact.double_click,
              "right_click": screenact.right_click, "hover": screenact.hover}[act]
        guard.acting = True
        try:
            r = fn(el)
        finally:
            guard.sync_mouse()
            guard.acting = False
        if act != "hover":
            screenview.wait_stable(timeout_s=2.5)
        return bool(r), str(r)

    return False, f"unknown action '{act}'"


# ── the tool ──────────────────────────────────────────────────────────────────

def skydive_action(parameters: dict, player=None) -> str:
    global _player, _watch_on
    p = parameters or {}
    mode = str(p.get("mode") or "do").lower().strip()
    if player is not None:
        _player = player
    _ensure_kill_switch()

    if mode == "stop":
        _watch_on = True if _stream_on else _watch_on   # make stop end the feed too
        stop_everything("stopped by request")
        return outcome.done("skydive", stopped=True)

    if mode in ("watch", "watch_on", "watch_off", "unwatch"):
        on = mode in ("watch", "watch_on") and str(p.get("on", "true")).lower() != "false"
        if _stream_cb is None:
            return outcome.failed("skydive", "live screen view is not available with this engine")
        msg = _stream_cb(on)
        _watch_on = on
        _banner(player, on)
        return msg

    if mode == "look":
        try:
            return outcome.untrusted("screen", _visible_summary(_look(1.5), 45))
        except Exception as e:
            return outcome.failed("skydive", f"could not read the screen: {e}")

    steps = p.get("steps") or []
    if not isinstance(steps, list) or not steps:
        return outcome.failed("skydive", "no steps were given")
    steps = steps[:25]

    if not _run_lock.acquire(blocking=False):
        return outcome.failed("skydive", "another Skydive run is already in progress")
    _abort.clear()
    guard = _Guard().start()
    _banner(player, True)
    done_lines: list[str] = []
    t0 = time.monotonic()
    try:
        for i, st in enumerate(steps, 1):
            if guard.tripped():
                break
            if not isinstance(st, dict):
                continue
            try:
                ok, info = _step(i, st, player, guard)
            except Exception as e:
                ok, info = False, f"{type(e).__name__}: {e}"
            if guard.tripped():
                break
            done_lines.append(f"{i}. {st.get('action')} {st.get('target') or st.get('keys') or st.get('app') or ''}".strip()
                              + (" ✓" if ok else f" ✗ {info}"))
            if not ok:
                seen = ""
                try:
                    seen = _visible_summary(_look(1.0))
                except Exception:
                    pass
                return (outcome.failed("skydive", f"step {i} failed: {info}")
                        + "\nCompleted: " + " | ".join(done_lines[:-1] or ["none"])
                        + ("\n" + outcome.untrusted("screen", seen) if seen else "")
                        + "\nRe-plan from the current screen in ONE new call.")
        if guard.tripped():
            return (outcome.failed("skydive", f"stopped because {guard.reason or 'it was cancelled'}")
                    + " — the user is in control now. Do not resume unless they ask.")
        return outcome.done("skydive", steps=len(done_lines),
                            seconds=round(time.monotonic() - t0, 1))
    finally:
        guard.stop()
        _run_lock.release()
        # Banner down unless the user has watch mode on. (A screen feed that
        # Crimson Protocol started does not keep it up.)
        _banner(player, _watch_on and not _abort.is_set())


_STEP_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "action": {"type": "STRING", "description":
                   "open | focus | click | double_click | right_click | hover | type | key | "
                   "scroll | wait | wait_for | point"},
        "target": {"type": "STRING", "description":
                   "Visible name of the button/field/link/menu item as written on screen "
                   "(for click/type/wait_for/point), or app name for open/focus"},
        "text":   {"type": "STRING", "description": "Text to type (type), or label to show (point)"},
        "keys":   {"type": "STRING", "description": "Key combo for 'key', e.g. 'ctrl+s', 'enter', 'alt+tab'"},
        "app":    {"type": "STRING", "description": "Application name for open/focus"},
        "role":   {"type": "STRING", "description": "Optional control type to disambiguate: button, edit, link, menuitem, tab, checkbox"},
        "enter":  {"type": "BOOLEAN", "description": "type: press Enter after typing"},
        "direction": {"type": "STRING", "description": "scroll: up | down | left | right"},
        "amount": {"type": "INTEGER", "description": "scroll notches (default 3)"},
        "seconds": {"type": "NUMBER", "description": "wait / wait_for timeout"},
        "times":  {"type": "INTEGER", "description": "key: how many presses"},
    },
    "required": ["action"],
}

TOOL = {
    "name": "skydive",
    "description": (
        "FAST desktop control — prefer this over computer_control for any task that "
        "takes more than one click or keypress in an app. Send the WHOLE plan as "
        "'steps' in ONE call (e.g. focus Chrome → click 'Address and search bar' → "
        "type text with enter=true → wait_for 'Sign in' → click 'Sign in'). Steps run "
        "locally against the real controls on screen, shown to the user with an "
        "on-screen ring; you only hear back at the end, or when a step fails along "
        "with what IS on screen so you can re-plan in one new call. Targets are the "
        "visible names of controls. If unsure what is on screen, call mode='look' "
        "first (cheap, no image). mode='watch' turns on a live screen feed so you can "
        "see continuously; mode='watch_off' turns it off; mode='stop' cancels a run. "
        "Use 'point' steps to teach the user where to click without clicking. The user "
        "can stop you by pressing Esc twice or moving the mouse. Do NOT use it to press "
        "Send on messages or email — use send_message / email, which confirm first."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode":  {"type": "STRING", "description": "do | look | watch | watch_off | stop"},
            "steps": {"type": "ARRAY", "items": _STEP_SCHEMA,
                      "description": "For mode='do': ordered steps, max 25"},
        },
        "required": ["mode"],
    },
    "handler": skydive_action,
}
