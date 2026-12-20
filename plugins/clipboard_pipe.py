"""
plugins/clipboard_pipe.py — Smart Clipboard pipeline plugin (detect & transform).
"""
from __future__ import annotations

from core import clipboard_pipe

PLUGIN = {
    "name": "clipboard_pipe",
    "description": (
        "Detect what is on the clipboard (JSON, CSV, TSV, traceback, URL, SQL, code) "
        "and run instant transforms: format_json, csv_to_markdown, tsv_to_csv, "
        "extract_urls, extract_error_line, clean_whitespace, dedupe_lines, word_stats."
    ),
    "brief": "Detect clipboard format and run instant text transforms.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["detect", "transform"]},
            "op": {"type": "STRING"},
            "text": {"type": "STRING", "description": "Optional text (defaults to clipboard)."},
            "copy_back": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "detect").lower()
        text = str(p.get("text") or "")
        if not text:
            try:
                import pyperclip
                text = str(pyperclip.paste() or "")
            except Exception as e:
                return f"Could not read clipboard: {e}"
        if action == "detect":
            kind = clipboard_pipe.detect_kind(text)
            sug = clipboard_pipe.suggest_transforms(kind)
            return f"Clipboard looks like {kind}. Suggested transforms: {', '.join(sug)}."
        op = str(p.get("op") or "").strip()
        out = clipboard_pipe.transform(text, op)
        if p.get("copy_back", False):
            try:
                import pyperclip
                pyperclip.copy(out)
            except Exception:
                pass
        if player is not None:
            try:
                player.show_content(f"PIPE: {op}", out[:4000])
            except Exception:
                pass
        return f"Ran {op} ({len(out)} chars)."
    except Exception as e:
        return f"Clipboard pipe error: {e}"
