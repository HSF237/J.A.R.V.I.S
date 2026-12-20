"""
plugins/phone_handoff.py — Push links/snippets to Phone Dashboard 3.0 or pull them.
"""
from __future__ import annotations

from core import handoff

PLUGIN = {
    "name": "phone_handoff",
    "description": (
        "Send a link, snippet, or note straight to the Phone Dashboard handoff feed, "
        "or read items sent from your phone. Actions: send (text, kind), list."
    ),
    "brief": "Push or read links/snippets between PC and Phone Dashboard.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["send", "list"]},
            "text": {"type": "STRING"},
            "kind": {"type": "STRING", "enum": ["snippet", "link", "note"]},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "list").lower()
        q = handoff.queue()
        if action == "send":
            txt = str(p.get("text") or "").strip()
            if not txt:
                try:
                    import pyperclip
                    txt = str(pyperclip.paste() or "").strip()
                except Exception:
                    txt = ""
            if not txt:
                return "Give me text or copy something first to send to your phone."
            kind = str(p.get("kind") or ("link" if txt.startswith(("http://", "https://")) else "snippet"))
            q.push(txt, source="pc", kind=kind)
            return f"Sent {kind} to your Phone Dashboard handoff feed."
        items = q.list(10)
        if not items:
            return "Your handoff feed is empty."
        lines = [f"- [{x['source']}] {x['text'][:120]}" for x in items]
        if player is not None:
            try:
                player.show_content("HANDOFF FEED", "\n".join(lines))
            except Exception:
                pass
        return f"{len(items)} item(s) in your handoff feed."
    except Exception as e:
        return f"Handoff error: {e}"
