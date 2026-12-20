"""
actions/meeting_mode.py — Voice/tool control for Meeting Mode & action items.
"""
from __future__ import annotations

from core import meeting, outcome


def run_meeting(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "status").lower()
    mgr = meeting.manager()
    try:
        if action == "start":
            st = mgr.start(str(p.get("title") or "Meeting"))
            if player is not None:
                try:
                    player.write_log(f"SYS: Meeting Mode started — {st['title']}")
                except Exception:
                    pass
            return outcome.done("meeting_mode", **st)
        if action == "note":
            st = mgr.add_note(str(p.get("text") or ""))
            return outcome.done("meeting_mode", **st)
        if action == "stop":
            res = mgr.stop()
            if player is not None:
                try:
                    player.show_content(f"MEETING: {res['title'][:32]}", res["markdown"])
                except Exception:
                    pass
            return outcome.done("meeting_mode", title=res["title"], file=res["file"],
                                note_count=res["note_count"],
                                action_items=res["action_items"])
        return outcome.done("meeting_mode", **mgr.status())
    except Exception as e:
        return outcome.failed("meeting_mode", str(e))


TOOL = {
    "name": "meeting_mode",
    "description": (
        "Capture timestamped meeting notes, extract decisions & action items, and "
        "save a Markdown summary. Actions: start (title), note (text), stop, status."
    ),
    "brief": "Meeting Mode notes, decisions, and action-item summary.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["start", "note", "stop", "status"]},
            "title": {"type": "STRING"},
            "text": {"type": "STRING"},
        },
        "required": ["action"],
    },
    "handler": run_meeting,
}
