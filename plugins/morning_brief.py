"""
plugins/morning_brief.py — Morning Command Briefing Card plugin.
"""
from __future__ import annotations

from core import briefing

PLUGIN = {
    "name": "morning_brief",
    "description": (
        "Generate a unified Morning Command Briefing Card combining today's "
        "calendar, focus/study stats, git repo status, and system diagnostics."
    ),
    "brief": "Unified morning briefing (calendar, focus, git, diagnostics).",
    "tier": "extra",
    "parameters": {"type": "OBJECT", "properties": {}},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        card = briefing.build_command_briefing()
        if player is not None:
            try:
                player.show_content(f"BRIEFING {card['date']}", card["markdown"])
            except Exception:
                pass
        return (
            f"Morning briefing ready: {card['events']} event(s) today, "
            f"{card['focus_minutes']} focus minutes logged, "
            f"diagnostics {card['diag_ok']} OK and {card['diag_fail']} failed."
        )
    except Exception as e:
        return f"Morning briefing failed: {e}"
