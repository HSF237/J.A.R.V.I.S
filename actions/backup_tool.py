"""
actions/backup_tool.py — Encrypted Backup & Restore tool (password required).
"""
from __future__ import annotations

from pathlib import Path

from core import backup, outcome


def run_backup(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "create").lower()
    pw = str(p.get("password") or "")
    try:
        if action == "create":
            res = backup.create_backup(pw)
            if player is not None:
                try:
                    player.write_log(f"SYS: Encrypted backup created ({res['files']} files).")
                except Exception:
                    pass
            return outcome.done("backup", **res)
        if action == "restore":
            raw_path = str(p.get("path") or "").strip()
            if not raw_path:
                return outcome.failed("backup", "archive path is required")
            res = backup.restore_backup(Path(raw_path), pw)
            return outcome.done("backup", **res)
        return outcome.failed("backup", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("backup", str(e))


TOOL = {
    "name": "backup",
    "description": (
        "Create or restore a password-encrypted archive of personal J.A.R.V.I.S. "
        "state (contacts, routines, calendar, notes, playbooks, stats — excludes "
        "api_keys.json). Actions: create (password), restore (path, password)."
    ),
    "brief": "Password-encrypted backup and restore of personal state.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["create", "restore"]},
            "password": {"type": "STRING"},
            "path": {"type": "STRING"},
        },
        "required": ["action", "password"],
    },
    "handler": run_backup,
}
