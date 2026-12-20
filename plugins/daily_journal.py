"""
plugins/daily_journal.py — Daily Debrief & Auto-Journal plugin.
"""
from __future__ import annotations

from core import journal

PLUGIN = {
    "name": "daily_journal",
    "description": (
        "Generate or append to today's Markdown daily debrief (merges Focus, Study "
        "Coach, Calendar, and notes). Actions: debrief, note (text), weekly."
    ),
    "brief": "Auto-journal daily debrief, quick notes, and weekly rollups.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["debrief", "note", "weekly"]},
            "text": {"type": "STRING", "description": "Note to append to today's journal."},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "debrief").lower()
        if action == "weekly":
            w = journal.weekly_summary(7)
            msg = (f"Last 7 days: {w['focus_minutes']} focus minutes, "
                   f"{w['quizzes']} quiz(zes), {w['events']} calendar event(s).")
            if player is not None:
                try:
                    player.show_content("WEEKLY DEBRIEF", msg)
                except Exception:
                    pass
            return msg

        note = str(p.get("text") or "").strip() if action == "note" else ""
        if action == "note" and not note:
            return "Tell me what note to add to today's journal."
        path = journal.write_debrief(note=note)
        info = journal.build_daily_debrief()
        if player is not None:
            try:
                player.show_content(f"JOURNAL {info['date']}", info["markdown"])
            except Exception:
                pass
        return (f"Saved note to {path.name}." if note
                else f"Today's debrief ready: {info['focus_minutes']} focus min, {info['quizzes']} quiz(zes).")
    except Exception as e:
        return f"Journal error: {e}"
