"""
plugins/clipboard_vault.py — Searchable Clipboard History & Snippets Vault.

Stores saved or copied snippets in `memory/clipboard_history.json` (git-ignored).
Actions: save, recent, search, pin, copy, clear. Pure stdlib + optional pyperclip.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

_VAULT_PATH = Path(__file__).resolve().parent.parent / "memory" / "clipboard_history.json"
_MAX_ITEMS = 100
_lock = threading.Lock()

PLUGIN = {
    "name": "clipboard_vault",
    "description": (
        "Save, search, pin, list, or re-copy clipboard snippets in a local vault. "
        "Actions: save (reads clipboard if text omitted), recent, search (query), "
        "pin (index), copy (index), clear (keeps pinned items)."
    ),
    "brief": "Local clipboard snippet vault: save, search, pin, recent, copy, clear.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["save", "recent", "search", "pin", "copy", "clear"],
            },
            "text": {"type": "STRING", "description": "Optional text to save (defaults to clipboard)."},
            "label": {"type": "STRING", "description": "Optional short tag/label."},
            "query": {"type": "STRING", "description": "Search text."},
            "index": {"type": "INTEGER", "description": "1-based index from recent/search list."},
            "limit": {"type": "INTEGER", "description": "Max items to display (default 10)."},
        },
        "required": ["action"],
    },
}


def _load() -> list[dict]:
    if not _VAULT_PATH.exists():
        return []
    try:
        data = json.loads(_VAULT_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: list[dict]) -> None:
    _VAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _VAULT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_VAULT_PATH)


def _trim(items: list[dict]) -> list[dict]:
    pinned = [x for x in items if x.get("pinned")]
    normal = [x for x in items if not x.get("pinned")]
    return pinned + normal[: max(0, _MAX_ITEMS - len(pinned))]


def _format(items: list[dict]) -> str:
    lines = []
    for i, item in enumerate(items, 1):
        pin = "[PIN] " if item.get("pinned") else ""
        lbl = f"({item['label']}) " if item.get("label") else ""
        preview = " ".join(str(item.get("text", "")).split())[:100]
        lines.append(f"{i}. {pin}{lbl}{preview}")
    return "\n".join(lines) if lines else "Clipboard vault is empty."


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "recent").strip().lower()
        limit = max(1, min(30, int(p.get("limit") or 10)))

        with _lock:
            items = _load()

            if action == "save":
                text = str(p.get("text") or "").strip()
                if not text:
                    try:
                        import pyperclip
                        text = str(pyperclip.paste() or "").strip()
                    except Exception:
                        text = ""
                if not text:
                    return "Nothing on the clipboard to save."
                label = " ".join(str(p.get("label") or "").split())[:30]
                entry = {
                    "text": text[:4000],
                    "label": label,
                    "pinned": False,
                    "at": datetime.now().isoformat(timespec="seconds"),
                }
                items.insert(0, entry)
                items = _trim(items)
                _save(items)
                return f"Saved snippet #{1} ({len(text)} chars) to your clipboard vault."

            if action == "recent":
                shown = items[:limit]
                if player is not None:
                    try:
                        player.show_content("CLIPBOARD VAULT", _format(shown))
                    except Exception:
                        pass
                return f"Showing {len(shown)} saved snippet(s)." if shown else "Your clipboard vault is empty."

            if action == "search":
                q = str(p.get("query") or "").strip().lower()
                if not q:
                    return "Give me a search term to look for."
                hits = [x for x in items if q in x.get("text", "").lower() or q in x.get("label", "").lower()]
                shown = hits[:limit]
                if player is not None:
                    try:
                        player.show_content(f"VAULT: {q}", _format(shown))
                    except Exception:
                        pass
                return f"Found {len(hits)} matching snippet(s)."

            if action == "pin":
                idx = int(p.get("index") or 1) - 1
                if not 0 <= idx < len(items):
                    return "That snippet index does not exist."
                items[idx]["pinned"] = not bool(items[idx].get("pinned"))
                state = "pinned" if items[idx]["pinned"] else "unpinned"
                _save(items)
                return f"Snippet {idx + 1} {state}."

            if action == "copy":
                idx = int(p.get("index") or 1) - 1
                if not 0 <= idx < len(items):
                    return "That snippet index does not exist."
                try:
                    import pyperclip
                    pyperclip.copy(items[idx]["text"])
                    return f"Copied snippet {idx + 1} back to your clipboard."
                except Exception as e:
                    return f"Could not access clipboard: {e}"

            if action == "clear":
                kept = [x for x in items if x.get("pinned")]
                removed = len(items) - len(kept)
                _save(kept)
                return f"Cleared {removed} unpinned snippet(s); kept {len(kept)} pinned."

            return f"Unknown clipboard vault action '{action}'."
    except Exception as e:
        return f"Clipboard vault error: {e}"
