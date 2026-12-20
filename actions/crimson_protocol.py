"""
crimson_protocol — Jarvis's all-hands mode.

"Activate Crimson Protocol" / "go crimson" → the interface turns red with an
engage sequence, the live screen feed comes on (Jarvis watches continuously and
calls out problems), Skydive runs at full speed, heavy tools get more time, and
the assistant switches to a clipped, act-first tactical style.
"Stand down" turns it all back off. F9 or CONTROLS → CRIMSON PROTOCOL does the
same from the keyboard.

Safety gates stay on in every mode: sending messages or email, deleting,
admin commands and shutdown still need the user's yes (one word by voice).
"""
from __future__ import annotations

from typing import Callable, Optional

from core import outcome

# Set by main.py: fn(on: bool, by_user: bool) -> str
_cb: Optional[Callable[[bool, bool], str]] = None
_state_cb: Optional[Callable[[], bool]] = None


def bind(cb: Callable[[bool, bool], str], state: Callable[[], bool]) -> None:
    global _cb, _state_cb
    _cb, _state_cb = cb, state


def crimson_action(parameters: dict, player=None) -> str:
    mode = str((parameters or {}).get("mode") or "engage").lower().strip()
    if _cb is None:
        return outcome.failed("crimson_protocol", "not available in this session")
    if mode in ("status", "state"):
        on = bool(_state_cb and _state_cb())
        return f"Crimson Protocol is {'ENGAGED' if on else 'not active'}."
    on = mode not in ("stand_down", "standdown", "disengage", "off", "deactivate")
    return _cb(on, False)


TOOL = {
    "name": "crimson_protocol",
    "description": (
        "Jarvis's all-hands combat-ready mode. mode='engage' when the user says "
        "activate/engage Crimson Protocol, go crimson, red alert, battle mode, "
        "'it's go time' or similar; mode='stand_down' when they say stand down, "
        "deactivate, back to normal; mode='status' to check. Engaging turns the "
        "interface red, starts the live screen feed and switches you to tactical "
        "behaviour (the result tells you the rules)."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "description": "engage | stand_down | status"},
        },
        "required": ["mode"],
    },
    "handler": crimson_action,
}
