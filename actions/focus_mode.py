"""
actions/focus_mode.py — voice/tool control for the Focus / Deep Work Protocol.

Uses `core/focus.py` for Pomodoro session state and stats, and reports live
status through thread-safe `player` methods (`set_activity`, `write_log`).
"""
from __future__ import annotations

import threading
import time

from core import focus, outcome

_watcher_started = False
_watcher_lock = threading.Lock()


def _ensure_watcher(player=None) -> None:
    global _watcher_started
    with _watcher_lock:
        if _watcher_started:
            return
        _watcher_started = True

    def _loop():
        mgr = focus.manager()
        while True:
            ev = mgr.tick()
            st = mgr.status()
            if player is not None:
                try:
                    if st["active"]:
                        tag = "BREAK" if st["phase"] == "break" else "FOCUS"
                        suffix = " (PAUSED)" if st["paused"] else ""
                        player.set_activity(f"{tag} {st['remaining']}{suffix}")
                    elif ev is not None:
                        player.set_activity("")
                    if ev == "break":
                        player.write_log(f"SYS: Focus block complete — {st['remaining']} break started.")
                    elif ev in ("complete", "break_done"):
                        player.write_log("SYS: Focus session finished.")
                except Exception:
                    pass
            time.sleep(1.0)

    threading.Thread(target=_loop, daemon=True, name="focus-timer").start()


def run_focus(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "status").strip().lower()
    mgr = focus.manager()
    _ensure_watcher(player)
    try:
        if action == "start":
            mins = int(p.get("minutes") or 25)
            bmins = int(p["break_minutes"]) if p.get("break_minutes") is not None else 5
            label = str(p.get("label") or "Deep Work")
            st = mgr.start(minutes=mins, break_minutes=bmins, label=label)
            if player is not None:
                try:
                    player.set_activity(f"FOCUS {st['remaining']}")
                    player.write_log(f"SYS: Focus Protocol started — {st['label']} ({mins} min).")
                except Exception:
                    pass
            return outcome.done("focus_mode", **st)

        if action == "pause":
            st = mgr.pause()
            return outcome.done("focus_mode", **st)

        if action == "resume":
            st = mgr.resume()
            return outcome.done("focus_mode", **st)

        if action == "stop":
            st = mgr.stop()
            if player is not None:
                try:
                    player.set_activity("")
                    player.write_log("SYS: Focus Protocol stopped.")
                except Exception:
                    pass
            return outcome.done("focus_mode", **st)

        if action == "stats":
            return outcome.done("focus_mode", **mgr.stats())

        return outcome.done("focus_mode", **mgr.status())
    except Exception as e:
        return outcome.failed("focus_mode", str(e))


TOOL = {
    "name": "focus_mode",
    "description": (
        "Focus / Deep Work Protocol (Pomodoro timer with session stats). "
        "action='start' begins a focus timer (minutes, break_minutes, label); "
        "'pause', 'resume', 'stop' control it; 'status' reads remaining time; "
        "'stats' shows today's and total completed focus minutes."
    ),
    "brief": "Deep Work / Pomodoro focus timer with pause, resume, stop, and stats.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["start", "pause", "resume", "stop", "status", "stats"],
            },
            "minutes": {"type": "INTEGER", "description": "Focus block length (default 25)."},
            "break_minutes": {"type": "INTEGER", "description": "Break length (default 5, 0 for none)."},
            "label": {"type": "STRING", "description": "What you are focusing on."},
        },
        "required": ["action"],
    },
    "handler": run_focus,
}
