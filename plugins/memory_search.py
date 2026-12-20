"""
plugins/memory_search.py — Episodic conversation log & recall plugin.
"""
from __future__ import annotations

from core.history_index import EpisodicLog

PLUGIN = {
    "name": "memory_search",
    "description": (
        "Log or search past conversation notes and decisions stored locally. "
        "Actions: log (text, topic, speaker), search (query, limit)."
    ),
    "brief": "Search or save episodic conversation history locally.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["log", "search"]},
            "text": {"type": "STRING"},
            "topic": {"type": "STRING"},
            "speaker": {"type": "STRING"},
            "query": {"type": "STRING"},
            "limit": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "search").lower()
        log = EpisodicLog()
        if action == "log":
            txt = str(p.get("text") or "").strip()
            if not txt:
                return "Give me the note or decision to save."
            log.record(p.get("speaker") or "note", txt, topic=p.get("topic") or "")
            return "Saved to episodic history."
        q = str(p.get("query") or "").strip()
        if not q:
            return "Tell me what topic to search in your history."
        hits = log.search(q, limit=max(1, min(20, int(p.get("limit") or 6))))
        if not hits:
            return "No matching entries in episodic history."
        lines = [f"- [{h['at']}] ({h['speaker']}) {h['text'][:160]}" for h in hits]
        if player is not None:
            try:
                player.show_content(f"HISTORY: {q[:26]}", "\n".join(lines))
            except Exception:
                pass
        return f"Found {len(hits)} matching history note(s)."
    except Exception as e:
        return f"Memory search error: {e}"
