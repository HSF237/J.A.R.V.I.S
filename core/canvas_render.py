"""
core/canvas_render.py — Live HUD Canvas / Whiteboard image renderer (Pillow).

Renders crisp dark-HUD diagrams and charts to PNG files in `memory/canvas/`
(git-ignored) so they can be shown directly inside `player.show_image(...)`.
No matplotlib or graphviz required — uses Pillow from `requirements.txt`.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
CANVAS_DIR = _ROOT / "memory" / "canvas"

_BG = (3, 10, 20)
_PANEL = (8, 22, 39)
_BORDER = (18, 58, 92)
_PRI = (65, 200, 255)
_ACC = (255, 159, 67)
_GREEN = (62, 224, 137)
_TEXT = (232, 244, 255)
_DIM = (95, 125, 150)


def _out_path(prefix: str, out_dir: Path | None = None) -> Path:
    d = out_dir or CANVAS_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{prefix}_{int(time.time() * 1000)}.png"


def render_bar_chart(title: str, bars: list[tuple[str, float]], unit: str = "",
                     out_dir: Path | None = None, size: tuple[int, int] = (960, 540)) -> Path:
    """Render a HUD-styled horizontal/vertical bar chart PNG and return its path."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), _BG)
    drw = ImageDraw.Draw(img)
    drw.rectangle([20, 20, w - 20, h - 20], outline=_BORDER, width=2)
    drw.text((44, 38), title.upper()[:56], fill=_PRI)
    drw.line([44, 68, w - 44, 68], fill=_BORDER, width=2)

    if not bars:
        drw.text((44, 120), "No data available yet.", fill=_DIM)
    else:
        max_val = max(max(float(v) for _, v in bars), 1.0)
        left, right, top, bottom = 60, w - 60, 105, h - 85
        chart_w = right - left
        chart_h = bottom - top
        count = len(bars)
        gap = max(12, min(32, chart_w // (count * 5)))
        bar_w = max(24, (chart_w - gap * (count + 1)) // count)

        for i in range(5):
            y = top + int(chart_h * i / 4)
            drw.line([left, y, right, y], fill=_PANEL, width=1)

        for i, (lbl, val) in enumerate(bars):
            v = max(0.0, float(val))
            bh = int(chart_h * (v / max_val))
            x1 = left + gap + i * (bar_w + gap)
            x2 = x1 + bar_w
            y1 = bottom - bh
            col = _PRI if i % 2 == 0 else _GREEN
            drw.rectangle([x1, y1, x2, bottom], fill=col, outline=_TEXT, width=1)
            val_txt = f"{v:.0f}{unit}" if abs(v - round(v)) < 0.05 else f"{v:.1f}{unit}"
            drw.text((x1 + 4, max(top - 18, y1 - 18)), val_txt[:10], fill=_TEXT)
            drw.text((x1 + 2, bottom + 12), str(lbl)[:12], fill=_DIM)

    out = _out_path("chart", out_dir)
    img.save(out, format="PNG")
    return out


def render_flow_diagram(title: str, nodes: list[str], out_dir: Path | None = None,
                        size: tuple[int, int] = (960, 540)) -> Path:
    """Render a clean connected architecture / pipeline diagram PNG."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), _BG)
    drw = ImageDraw.Draw(img)
    drw.rectangle([20, 20, w - 20, h - 20], outline=_BORDER, width=2)
    drw.text((44, 38), title.upper()[:56], fill=_PRI)
    drw.line([44, 68, w - 44, 68], fill=_BORDER, width=2)

    clean = [str(n).strip()[:28] for n in (nodes or []) if str(n).strip()][:8]
    if not clean:
        drw.text((44, 120), "No nodes provided.", fill=_DIM)
    else:
        cols = min(4, len(clean))
        rows = math.ceil(len(clean) / cols)
        pad_x, pad_y = 60, 120
        cell_w = (w - 2 * pad_x) // cols
        cell_h = (h - pad_y - 60) // max(rows, 1)
        bw = min(190, cell_w - 36)
        bh = min(92, cell_h - 36)
        centers = []
        for idx, label in enumerate(clean):
            r, c = divmod(idx, cols)
            cx = pad_x + c * cell_w + cell_w // 2
            cy = pad_y + r * cell_h + cell_h // 2
            centers.append((cx, cy))
            x1, y1, x2, y2 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2
            drw.rounded_rectangle([x1, y1, x2, y2], radius=12, fill=_PANEL, outline=_PRI, width=2)
            drw.text((x1 + 14, cy - 8), label, fill=_TEXT)
        for i in range(len(centers) - 1):
            x1, y1 = centers[i]
            x2, y2 = centers[i + 1]
            drw.line([x1, y1, x2, y2], fill=_ACC, width=3)
            drw.ellipse([x2 - 5, y2 - 5, x2 + 5, y2 + 5], fill=_ACC)

    out = _out_path("diagram", out_dir)
    img.save(out, format="PNG")
    return out


def render_focus_chart(out_dir: Path | None = None) -> Path:
    """Plot recent Focus / Deep Work sessions from `memory/focus_stats.json`."""
    stats_path = _ROOT / "memory" / "focus_stats.json"
    bars: list[tuple[str, float]] = []
    if stats_path.exists():
        try:
            data = json.loads(stats_path.read_text(encoding="utf-8"))
            by_day: dict[str, float] = {}
            for s in data.get("sessions", []):
                day = str(s.get("at", ""))[:10][5:] or "?"
                by_day[day] = by_day.get(day, 0.0) + float(s.get("minutes", 0))
            bars = list(by_day.items())[-7:]
        except Exception:
            bars = []
    return render_bar_chart("Focus Minutes (Last 7 Active Days)", bars, unit="m", out_dir=out_dir)
