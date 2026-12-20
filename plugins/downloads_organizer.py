"""
plugins/downloads_organizer.py — Organize Downloads (preview by default, undoable).
"""
from __future__ import annotations

from pathlib import Path

from core import organizer

PLUGIN = {
    "name": "downloads_organizer",
    "description": (
        "Categorize files in Downloads (or a chosen folder) into Documents, Images, "
        "Archives, Installers, Code, Media, Other. Defaults to preview (apply=false); "
        "set apply=true to move files safely with core.undo support."
    ),
    "brief": "Preview or organize Downloads into category folders (undoable).",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "path": {"type": "STRING", "description": "Folder to organize (defaults to ~/Downloads)."},
            "apply": {"type": "BOOLEAN", "description": "False = dry-run preview, True = move files."},
        },
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        target = Path(str(p.get("path") or (Path.home() / "Downloads")))
        apply_flag = bool(p.get("apply", False))
        res = organizer.organize(target, apply=apply_flag)
        if player is not None and res["preview"]:
            try:
                title = "ORGANIZED" if apply_flag else "ORGANIZE PREVIEW"
                player.show_content(title, "\n".join(res["preview"]))
            except Exception:
                pass
        if not res["count"]:
            return f"No top-level files to organize in {target.name}."
        return (
            f"Moved {res['count']} file(s) in {target.name} (undoable)."
            if apply_flag
            else f"Preview ready: {res['count']} file(s) would be sorted in {target.name}. Say apply to proceed."
        )
    except Exception as e:
        return f"Organizer error: {e}"
