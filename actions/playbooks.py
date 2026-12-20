"""
actions/playbooks.py — Voice/tool interface for Skydive Playbook Library.
"""
from __future__ import annotations

import json

from core import outcome
from core.playbooks import PlaybookStore


def run_playbook(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "list").strip().lower()
    store = PlaybookStore()
    try:
        if action == "list":
            items = store.list()
            rows = [f"- {x['name']} ({len(x['steps'])} step(s))" for x in items]
            if player is not None and rows:
                try:
                    player.show_content("PLAYBOOKS", "\n".join(rows))
                except Exception:
                    pass
            return outcome.done("playbooks", count=len(items), names=[x["name"] for x in items])

        name = str(p.get("name") or "").strip()
        if not name:
            return outcome.failed("playbooks", "playbook name is required")

        if action == "save":
            raw_steps = p.get("steps") or []
            if isinstance(raw_steps, str):
                raw_steps = json.loads(raw_steps)
            rec = store.save(name, list(raw_steps), description=str(p.get("description") or ""))
            return outcome.done("playbooks", saved=rec["name"], steps=len(rec["steps"]))

        if action == "delete":
            return (outcome.done("playbooks", deleted=name)
                    if store.delete(name) else outcome.failed("playbooks", f"no playbook '{name}'"))

        if action == "run":
            rec = store.get(name)
            if rec is None:
                return outcome.failed("playbooks", f"no playbook '{name}'")
            # Replay through actions.skydive if available.
            try:
                from actions import skydive
                fn = getattr(skydive, "skydive_action", None) or getattr(skydive, "TOOL", {}).get("handler")
                if callable(fn):
                    return fn({"mode": "run", "steps": rec["steps"]}, player=player)
            except Exception as e:
                return outcome.failed("playbooks", f"skydive unavailable: {e}")
            return outcome.failed("playbooks", "skydive handler not available")

        return outcome.failed("playbooks", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("playbooks", str(e))


TOOL = {
    "name": "playbooks",
    "description": (
        "Save, list, delete, and replay named multi-step Skydive playbooks. "
        "Secrets/passwords in steps are automatically redacted before saving."
    ),
    "brief": "Skydive playbook library: save, list, run, delete.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["save", "list", "run", "delete"]},
            "name": {"type": "STRING"},
            "description": {"type": "STRING"},
            "steps": {"type": "ARRAY", "items": {"type": "OBJECT"}},
        },
        "required": ["action"],
    },
    "handler": run_playbook,
}
