"""
plugins/live_canvas.py — Draw diagrams & charts right onto the HUD display.

Uses `core/canvas_render.py` (Pillow) and `player.show_image(path, title)`.
Actions: diagram (nodes), chart (bars JSON/list), focus_chart.
"""
from __future__ import annotations

import json

from core import canvas_render

PLUGIN = {
    "name": "live_canvas",
    "description": (
        "Draw architecture/flow diagrams or bar charts on the HUD whiteboard using "
        "player.show_image(). action='diagram' (title, nodes list) | "
        "'chart' (title, labels list, values list, unit) | 'focus_chart'."
    ),
    "brief": "Render diagrams, bar charts, and focus graphs onto the HUD.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["diagram", "chart", "focus_chart"]},
            "title": {"type": "STRING"},
            "nodes": {"type": "ARRAY", "items": {"type": "STRING"}},
            "labels": {"type": "ARRAY", "items": {"type": "STRING"}},
            "values": {"type": "ARRAY", "items": {"type": "NUMBER"}},
            "unit": {"type": "STRING"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "focus_chart").lower()
        title = str(p.get("title") or "J.A.R.V.I.S. Canvas")

        if action == "diagram":
            nodes = p.get("nodes") or []
            if isinstance(nodes, str):
                nodes = [s.strip() for s in nodes.split(",") if s.strip()]
            path = canvas_render.render_flow_diagram(title, list(nodes))
        elif action == "chart":
            labels = list(p.get("labels") or [])
            values = list(p.get("values") or [])
            if isinstance(labels, str):
                labels = json.loads(labels)
            pairs = [(str(l), float(v)) for l, v in zip(labels, values)]
            path = canvas_render.render_bar_chart(title, pairs, unit=str(p.get("unit") or ""))
        else:
            title = "Focus Minutes"
            path = canvas_render.render_focus_chart()

        if player is not None:
            try:
                player.show_image(str(path), title)
            except Exception:
                pass
        return f"Rendered '{title}' to the HUD canvas."
    except Exception as e:
        return f"Canvas render failed: {e}"
