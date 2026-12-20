"""
plugins/second_brain.py — Local Second Brain / RAG folder search plugin.

Actions: index (path), ask/search (query, top_k), stats.
Returns exact file + line citations from `core/rag.py`.
"""
from __future__ import annotations

from pathlib import Path

from core.rag import LocalRagIndex

PLUGIN = {
    "name": "second_brain",
    "description": (
        "Index a local folder of notes, PDFs, Markdown, or code and search it with "
        "exact file/line citations. Actions: index (path), search (query, top_k), stats."
    ),
    "brief": "Local Second Brain RAG search across indexed docs and notes.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["index", "search", "stats"]},
            "path": {"type": "STRING", "description": "Folder path to index."},
            "query": {"type": "STRING", "description": "Question or keywords to search."},
            "top_k": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "stats").lower()
        rag = LocalRagIndex()

        if action == "index":
            raw = str(p.get("path") or "").strip()
            if not raw:
                return "Tell me which folder path to index into your Second Brain."
            res = rag.index_folder(Path(raw))
            return (f"Indexed {res['files_indexed']} file(s) "
                    f"({res['chunks_added']} chunks) from {res['folder']}.")

        if action == "search":
            q = str(p.get("query") or "").strip()
            if not q:
                return "Tell me what you want to search for."
            k = max(1, min(10, int(p.get("top_k") or 5)))
            hits = rag.search(q, top_k=k)
            if not hits:
                return "No matching passages found in your Second Brain."
            lines = [
                f"{i}. {h['name']}:{h['line']}  (score {h['score']})\n   {h['excerpt']}"
                for i, h in enumerate(hits, 1)
            ]
            if player is not None:
                try:
                    player.show_content(f"SECOND BRAIN: {q[:28]}", "\n\n".join(lines))
                except Exception:
                    pass
            return f"Found {len(hits)} cited passage(s); top match is {hits[0]['name']} line {hits[0]['line']}."

        st = rag.stats()
        return f"Second Brain has {st['chunk_count']} chunk(s) across {len(st['sources'])} folder(s)."
    except Exception as e:
        return f"Second Brain error: {e}"
