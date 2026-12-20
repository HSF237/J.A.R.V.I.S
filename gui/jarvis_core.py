"""
gui/jarvis_core.py — the clean holographic reactor at the centre of the HUD.

Concentric rings of light: broken outer arcs, fine tick scales, chunky
segmented bands turning at different speeds, a bright core, and a voice
waveform running straight through it. Everything is driven by real state:
ring speed by what the assistant is doing, the waveform and core glow by the
live audio level.

Pure QPainter, no GPU — the same budget as the face and the 3-D core.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QRadialGradient


def _a(col: QColor, alpha: float) -> QColor:
    c = QColor(col)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def _arc(p: QPainter, cx, cy, r, start_deg, span_deg, pen: QPen) -> None:
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.drawArc(rect, int(start_deg * 16), int(span_deg * 16))


def _ticks(p: QPainter, cx, cy, r, count, length, major_every, col: QColor,
           rot: float = 0.0, gap: tuple[float, float] | None = None, width=1.2) -> None:
    for i in range(count):
        ang = rot + i * 360.0 / count
        if gap and gap[0] <= (ang % 360) <= gap[1]:
            continue
        major = major_every and i % major_every == 0
        ln = length * (1.9 if major else 1.0)
        a = math.radians(ang)
        ca, sa = math.cos(a), math.sin(a)
        p.setPen(QPen(_a(col, 0.95 if major else 0.55), width * (1.3 if major else 1.0)))
        p.drawLine(QPointF(cx + ca * r, cy + sa * r),
                   QPointF(cx + ca * (r - ln), cy + sa * (r - ln)))


def _glow_arc(p, cx, cy, r, start, span, col, width, glow=True):
    if glow:
        for w, al in ((width * 4.2, 0.06), (width * 2.4, 0.12)):
            pen = QPen(_a(col, al), w)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            _arc(p, cx, cy, r, start, span, pen)
    pen = QPen(col, width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    _arc(p, cx, cy, r, start, span, pen)


def paint_core(p: QPainter, cx: float, cy: float, R: float, t: float, amp: float,
               main: QColor, accent: QColor, white: QColor, state: str,
               muted: bool, boost: float = 1.0) -> None:
    """Draw the reactor centred on (cx, cy) with outer radius R at time t."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    busy = state in ("THINKING", "PROCESSING")
    speaking = state == "SPEAKING"
    speed = 0.0 if muted else (2.4 if busy else 1.4 if speaking else 0.6) * boost
    energy = 0.0 if muted else min(1.0, amp * 1.6)
    col = main
    # a lighter tint of the main colour (stays blue in blue, red in red)
    hot = QColor(int(col.red() + (255 - col.red()) * 0.45),
                 int(col.green() + (255 - col.green()) * 0.45),
                 int(col.blue() + (255 - col.blue()) * 0.45))

    # soft halo behind everything
    g = QRadialGradient(cx, cy, R * 1.25)
    g.setColorAt(0.0, _a(col, 0.20 + 0.15 * energy))
    g.setColorAt(0.35, _a(col, 0.07))
    g.setColorAt(1.0, _a(col, 0.0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), R * 1.25, R * 1.25)

    # 1. outer broken arcs (two layers, slow, counter-rotating)
    rot = t * 6 * speed
    for start, span in ((18, 70), (110, 38), (160, 62), (238, 30), (282, 58)):
        _glow_arc(p, cx, cy, R, start + rot, span, _a(col, 0.75), 1.6)
    for start, span in ((60, 42), (200, 52), (320, 26)):
        _glow_arc(p, cx, cy, R * 1.07, start - rot * 0.6, span, _a(col, 0.35), 1.0, glow=False)

    # 2. fine tick scale
    _ticks(p, cx, cy, R * 0.9, 120, R * 0.028, 10, col, rot=-t * 2 * speed, width=1.0)

    # 3. thin full ring
    p.setPen(QPen(_a(col, 0.35), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), R * 0.80, R * 0.80)

    # 4. chunky segmented band (bright), turning
    band_r, band_w = R * 0.70, R * 0.055
    rot2 = t * 14 * speed
    segs = ((0, 34), (40, 18), (64, 46), (122, 12), (140, 40), (190, 26),
            (222, 52), (282, 18), (306, 40))
    for start, span in segs:
        _glow_arc(p, cx, cy, band_r, start + rot2, span, _a(col, 0.85), band_w)

    # 5. thin ring with short bright marks
    p.setPen(QPen(_a(col, 0.45), 1.0))
    p.drawEllipse(QPointF(cx, cy), R * 0.60, R * 0.60)
    _ticks(p, cx, cy, R * 0.60, 72, R * 0.02, 0, col, rot=t * 4 * speed, width=0.9)

    # 6. inner chunky blocks (accent when busy/speaking)
    inner_col = accent if (busy or speaking) and not muted else hot
    rot3 = -t * 22 * speed
    for k in range(6):
        start = rot3 + k * 60
        _glow_arc(p, cx, cy, R * 0.47, start, 34, _a(inner_col, 0.9), R * 0.07)
    p.setPen(QPen(_a(col, 0.5), 1.0))
    p.drawEllipse(QPointF(cx, cy), R * 0.385, R * 0.385)
    _ticks(p, cx, cy, R * 0.36, 48, R * 0.03, 4, col, rot=t * 9 * speed, width=1.0)

    # 7. the core
    core_r = R * (0.22 + 0.05 * energy)
    cg = QRadialGradient(cx, cy, core_r * 1.9)
    cg.setColorAt(0.0, _a(white, 1.0))
    cg.setColorAt(0.18, _a(white, 0.95))
    cg.setColorAt(0.42, _a(hot, 0.85))
    cg.setColorAt(0.75, _a(col, 0.35))
    cg.setColorAt(1.0, _a(col, 0.0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(cg))
    p.drawEllipse(QPointF(cx, cy), core_r * 1.9, core_r * 1.9)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_a(white, 0.8), 1.6))
    p.drawEllipse(QPointF(cx, cy), core_r * 0.95, core_r * 0.95)
    p.setPen(QPen(_a(hot, 0.6), 1.0))
    p.drawEllipse(QPointF(cx, cy), core_r * 0.62, core_r * 0.62)


def paint_wave(p: QPainter, cx: float, cy: float, half_w: float, R: float, t: float,
               amp: float, col: QColor, white: QColor, muted: bool) -> None:
    """Horizontal voice waveform through the core: several interleaved strands
    whose height follows the live audio level, fading out at both ends."""
    if muted:
        p.setPen(QPen(_a(col, 0.4), 1.2))
        p.drawLine(QPointF(cx - half_w, cy), QPointF(cx + half_w, cy))
        return
    level = 0.55 + min(1.0, amp * 1.6)
    strands = 7
    steps = 140
    for s in range(strands):
        ph = s * 0.9
        freq = 2.2 + s * 0.35
        k = 1.0 - s / strands
        path = QPainterPath()
        for i in range(steps + 1):
            u = i / steps * 2 - 1               # -1..1
            x = cx + u * half_w
            env = math.exp(-(u * 1.55) ** 2) * (1 - abs(u) ** 6)
            # quiet near the core so it sits "behind" the reactor
            hole = 1.0 - 0.55 * math.exp(-(u / 0.18) ** 2)
            y = cy + math.sin(u * freq * math.pi + t * (2.0 + s * 0.4) + ph) * R * 0.26 * level * env * hole * (0.55 + 0.45 * k)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        a = 0.18 + 0.5 * k
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_a(col, a * 0.35), 3.0))
        p.drawPath(path)
        p.setPen(QPen(_a(white if s == 0 else col, a), 1.1))
        p.drawPath(path)
