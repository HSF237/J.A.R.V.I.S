"""
actions/copilot.py — Screen-Aware Co-Pilot ("What am I looking at?").
"""
from __future__ import annotations

from core import copilot, outcome


def run_copilot(parameters: dict, player=None) -> str:
    try:
        info = copilot.inspect_now()
        lines = [
            f"CONTEXT: {info['context']}",
            f"WINDOW:  {info['window_title'] or '(unavailable)'}",
            "",
            info["tip"],
            "",
            "SUGGESTED ACTIONS:",
        ] + [f"  {i}. {a}" for i, a in enumerate(info["actions"], 1)]
        if player is not None:
            try:
                player.show_content("CO-PILOT", "\n".join(lines))
                player.caption(f"Co-Pilot [{info['context']}]: {info['actions'][0]}")
            except Exception:
                pass
        return outcome.done("copilot", **info)
    except Exception as e:
        return outcome.failed("copilot", str(e))


TOOL = {
    "name": "copilot",
    "description": (
        "Inspect the active window context and clipboard locally (no screenshot upload) "
        "and suggest 3 tailored quick actions on the HUD."
    ),
    "brief": "Detect current window context and suggest 3 quick actions.",
    "tier": "extra",
    "parameters": {"type": "OBJECT", "properties": {}},
    "handler": run_copilot,
}
