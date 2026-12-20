"""
core/modes.py — Adaptive HUD & personality situation modes.

Expands Crimson Protocol into a small registry of modes with accent colors,
reply-style guidance, reactor speed multiplier, and notification policy.
Pure stdlib, thread-safe, never raises.
"""
from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from typing import Callable


@dataclass(frozen=True)
class HudMode:
    key: str
    title: str
    accent: str          # hex accent passed to apply_ui_accent ("" = user default)
    reactor_speed: float
    reply_style: str
    quiet_alerts: bool
    live_screen: bool


MODES: dict[str, HudMode] = {
    "normal": HudMode(
        key="normal",
        title="Standard",
        accent="",
        reactor_speed=1.0,
        reply_style="Warm, concise, natural Jarvis tone.",
        quiet_alerts=False,
        live_screen=False,
    ),
    "crimson": HudMode(
        key="crimson",
        title="Crimson Protocol",
        accent="#ff2a3a",
        reactor_speed=2.0,
        reply_style="Tactical one-line replies; act first, keep safety confirms.",
        quiet_alerts=False,
        live_screen=True,
    ),
    "stealth": HudMode(
        key="stealth",
        title="Stealth / Night",
        accent="#d97706",
        reactor_speed=0.55,
        reply_style="Whisper-brief replies, zero fluff, avoid unprompted alerts.",
        quiet_alerts=True,
        live_screen=False,
    ),
    "deep_work": HudMode(
        key="deep_work",
        title="Deep Work",
        accent="#6366f1",
        reactor_speed=0.75,
        reply_style="Minimal interruptions; batch non-urgent updates until break.",
        quiet_alerts=True,
        live_screen=False,
    ),
    "architect": HudMode(
        key="architect",
        title="Architect / Review",
        accent="#14b8a6",
        reactor_speed=1.1,
        reply_style="Structured engineering reasoning; flag tradeoffs, edge cases, and diffs.",
        quiet_alerts=False,
        live_screen=False,
    ),
}

_lock = threading.Lock()
_current = "normal"
_listeners: list[Callable[[HudMode], None]] = []


def on_change(cb: Callable[[HudMode], None]) -> None:
    with _lock:
        _listeners.append(cb)


def current() -> HudMode:
    with _lock:
        return MODES[_current]


def current_key() -> str:
    with _lock:
        return _current


def prompt_suffix() -> str:
    """Short instruction snippet reflecting the active situation mode."""
    m = current()
    if m.key == "normal":
        return ""
    return f"[ACTIVE MODE: {m.title}] {m.reply_style}"


def list_modes() -> list[dict]:
    return [asdict(m) for m in MODES.values()]


def set_mode(name: str) -> HudMode:
    """Switch active mode by key or fuzzy alias. Raises ValueError if unknown."""
    raw = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "standard": "normal",
        "default": "normal",
        "stand_down": "normal",
        "night": "stealth",
        "quiet": "stealth",
        "focus": "deep_work",
        "pomodoro": "deep_work",
        "review": "architect",
        "code": "architect",
        "red_alert": "crimson",
        "battle": "crimson",
    }
    key = aliases.get(raw, raw)
    if key not in MODES:
        raise ValueError(f"unknown mode '{name}'; choose one of: {', '.join(MODES)}")
    with _lock:
        global _current
        _current = key
        mode = MODES[key]
        cbs = list(_listeners)
    for cb in cbs:
        try:
            cb(mode)
        except Exception as e:
            print(f"[Modes] listener error: {e}")
    return mode
