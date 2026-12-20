"""
actions/macro_recorder.py — Voice/tool control for recording Skydive macros.
"""
from __future__ import annotations

import json

from core import macro_recorder, outcome


def run_recorder(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "status").lower()
    rec = macro_recorder.recorder()
    try:
        if action == "start":
            st = rec.start(str(p.get("name") or ""))
            return outcome.done("macro_recorder", **st)
        if action == "step":
            step = p.get("step") or {}
            if isinstance(step, str):
                step = json.loads(step)
            st = rec.add_step(dict(step))
            return outcome.done("macro_recorder", **st)
        if action == "stop":
            saved = rec.stop_and_save(str(p.get("description") or ""))
            return outcome.done("macro_recorder", saved=saved["name"], steps=len(saved["steps"]))
        if action == "discard":
            rec.discard()
            return outcome.done("macro_recorder", recording=False)
        return outcome.done("macro_recorder", **rec.status())
    except Exception as e:
        return outcome.failed("macro_recorder", str(e))


TOOL = {
    "name": "macro_recorder",
    "description": (
        "Record multi-step Skydive macros and save them into the playbook library "
        "(secrets auto-redacted). Actions: start (name), step (step object), "
        "stop (description), discard, status."
    ),
    "brief": "Record and save sanitized Skydive macro playbooks.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["start", "step", "stop", "discard", "status"]},
            "name": {"type": "STRING"},
            "description": {"type": "STRING"},
            "step": {"type": "OBJECT"},
        },
        "required": ["action"],
    },
    "handler": run_recorder,
}
