"""
actions/hud_mode.py — voice/tool switcher for adaptive HUD situation modes.
"""
from __future__ import annotations

from core import modes, outcome, sound_cues


def run_mode(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "set").strip().lower()
    try:
        if action == "list":
            return outcome.done("hud_mode", active=modes.current_key(), modes=modes.list_modes())
        if action == "status":
            m = modes.current()
            return outcome.done("hud_mode", mode=m.key, title=m.title, style=m.reply_style)
        target = str(p.get("mode") or "normal")
        m = modes.set_mode(target)
        # Keep Crimson Protocol UI in sync when toggling into/out of crimson.
        if player is not None:
            try:
                if hasattr(player, "set_mode"):
                    player.set_mode(m.key)
                else:
                    player.set_crimson(m.key == "crimson")
                player.write_log(f"SYS: Mode switched to {m.title}.")
            except Exception:
                pass
        if m.key == "crimson":
            sound_cues.play("crimson")
        else:
            sound_cues.play("mode")
        return outcome.done("hud_mode", mode=m.key, title=m.title,
                            reply_style=m.reply_style, quiet_alerts=m.quiet_alerts)
    except ValueError as e:
        return outcome.failed("hud_mode", str(e))


TOOL = {
    "name": "hud_mode",
    "description": (
        "Switch J.A.R.V.I.S. situation/personality mode: normal, crimson, stealth (night), "
        "deep_work (focus), or architect (code review). action='set'|'status'|'list'."
    ),
    "brief": "Switch HUD mode (normal, crimson, stealth, deep_work, architect).",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "status", "list"]},
            "mode": {
                "type": "STRING",
                "enum": ["normal", "crimson", "stealth", "deep_work", "architect"],
            },
        },
        "required": ["action"],
    },
    "handler": run_mode,
}
