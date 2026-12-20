"""
gui/annotator.py — Jarvis drawing on top of your screen.

A frameless, click-through, always-on-top layer over the whole desktop. It
shows what the assistant is doing while it drives the computer (Skydive
mode): a pulsing ring where it is about to click, a caption naming the step,
and a "SKYDIVE ● Esc Esc to stop" pill while a run is live. It can also point
at things for the user ("circle the export button").

It never takes input (Qt.WindowTransparentForInput → WS_EX_TRANSPARENT), so
clicks fall straight through to the app underneath, and on Windows 10 2004+
it is excluded from screen capture so the model never sees its own drawings.

Created on the Qt thread by JarvisUI; other threads reach it only through
the signals on AnnotatorBridge.
"""
from __future__ import annotations

import math
import platform
import time

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from gui.theme import C


class _Mark:
    __slots__ = ("kind", "x", "y", "w", "h", "text", "born", "life")

    def __init__(self, kind, x, y, w, h, text, life):
        self.kind, self.x, self.y, self.w, self.h = kind, x, y, w, h
        self.text, self.born, self.life = text, time.monotonic(), life


class ScreenAnnotator(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle(" ")   # blank: window listings skip it
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._marks: list[_Mark] = []
        self._caption = ""
        self._caption_at = 0.0
        self._live = False
        self._live_since = 0.0
        self._flash_text = ""
        self._flash_at = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.setInterval(16)
        self._cover_desktop()

    # ── geometry ────────────────────────────────────────────────────────────
    def _cover_desktop(self) -> None:
        geo = None
        for s in QGuiApplication.screens():
            g = s.geometry()
            geo = g if geo is None else geo.united(g)
        if geo is not None:
            self.setGeometry(geo)

    def _exclude_from_capture(self) -> None:
        if platform.system() != "Windows":
            return
        try:
            import ctypes
            WDA_EXCLUDEFROMCAPTURE = 0x11
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()),
                                                          WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass

    def _ensure_shown(self) -> None:
        if not self.isVisible():
            self._cover_desktop()
            self.show()
            self._exclude_from_capture()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()

    def _to_local(self, x: float, y: float) -> QPointF:
        # Incoming coordinates are logical screen coordinates (screenact's
        # space); the widget's origin is the virtual desktop's top-left.
        g = self.geometry()
        return QPointF(x - g.x(), y - g.y())

    # ── public slots (Qt thread) ────────────────────────────────────────────
    def add_mark(self, kind: str, x: int, y: int, w: int, h: int,
                 text: str, ms: int) -> None:
        self._marks.append(_Mark(kind, x, y, w, h, text, max(0.3, ms / 1000.0)))
        self._marks = self._marks[-12:]
        self._ensure_shown()

    def set_caption(self, text: str) -> None:
        self._caption, self._caption_at = text or "", time.monotonic()
        if text:
            self._ensure_shown()

    def set_live(self, on: bool) -> None:
        self._live = bool(on)
        self._live_since = time.monotonic() if on else 0.0
        if on:
            self._ensure_shown()

    def flash(self, text: str) -> None:
        """Crimson Protocol engage: the whole desktop's edges pulse red and
        the protocol name sweeps across the top, for about three seconds."""
        if not text:
            return
        self._flash_text, self._flash_at = text, time.monotonic()
        self._ensure_shown()

    def clear(self) -> None:
        self._marks.clear()
        self._caption = ""
        self.update()

    # ── animation ───────────────────────────────────────────────────────────
    def _tick(self) -> None:
        now = time.monotonic()
        self._marks = [m for m in self._marks if now - m.born < m.life]
        if self._caption and now - self._caption_at > 6.0:
            self._caption = ""
        flashing = self._flash_text and now - self._flash_at < 3.2
        if self._flash_text and not flashing:
            self._flash_text = ""
        if not (self._marks or self._caption or self._live or flashing):
            self._timer.stop()
            self.hide()
            return
        self.update()

    # ── painting ────────────────────────────────────────────────────────────
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        pri = QColor(C.PRI)
        acc = QColor(C.ACC2)

        for m in self._marks:
            age = now - m.born
            fade = 1.0 - max(0.0, (age - (m.life - 0.35)) / 0.35)   # fade last 350 ms
            fade = max(0.0, min(1.0, fade))
            c = self._to_local(m.x, m.y)
            if m.kind == "box":
                r = QRectF(self._to_local(m.x, m.y), self._to_local(m.x + m.w, m.y + m.h))
                col = QColor(pri)
                col.setAlphaF(0.9 * fade)
                p.setPen(QPen(col, 2.5))
                fill = QColor(pri)
                fill.setAlphaF(0.08 * fade)
                p.setBrush(fill)
                p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 8, 8)
                anchor = r.topLeft() + QPointF(0, -10)
            else:  # ring / click
                pulse = (math.sin(age * 9.0) + 1) / 2
                base = 18 + 6 * pulse
                for i, rad in enumerate((base, base + 14 + 18 * min(1.0, age * 2.5))):
                    col = QColor(acc if m.kind == "click" else pri)
                    col.setAlphaF((0.95 if i == 0 else 0.45 * (1 - min(1.0, age * 1.2))) * fade)
                    p.setPen(QPen(col, 3 if i == 0 else 2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(c, rad, rad)
                dot = QColor(acc if m.kind == "click" else pri)
                dot.setAlphaF(fade)
                p.setBrush(dot)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(c, 4, 4)
                anchor = c + QPointF(base + 10, -base - 6)
            if m.text:
                self._label(p, anchor, m.text, fade)

        if self._caption:
            self._caption_bar(p, self._caption)
        if self._live:
            self._live_pill(p, now)
        if self._flash_text and now - self._flash_at < 3.2:
            self._paint_flash(p, now - self._flash_at)
        p.end()

    def _paint_flash(self, p: QPainter, t: float) -> None:
        W, H = self.width(), self.height()
        red = QColor("#ff2a3a")
        # two heartbeat pulses, then fade
        beat = max(math.exp(-((t - 0.15) / 0.18) ** 2), 0.8 * math.exp(-((t - 0.75) / 0.2) ** 2))
        fade = 1.0 - max(0.0, (t - 2.4) / 0.8)
        level = max(0.25 * fade, beat) * fade
        from PyQt6.QtGui import QLinearGradient, QBrush
        depth = 110.0
        edges = (
            (QRectF(0, 0, W, depth), (0, 0, 0, depth)),
            (QRectF(0, H - depth, W, depth), (0, H, 0, H - depth)),
            (QRectF(0, 0, depth, H), (0, 0, depth, 0)),
            (QRectF(W - depth, 0, depth, H), (W, 0, W - depth, 0)),
        )
        for rect, (x1, y1, x2, y2) in edges:
            g = QLinearGradient(x1, y1, x2, y2)
            c0 = QColor(red); c0.setAlphaF(min(1.0, 0.55 * level))
            c1 = QColor(red); c1.setAlphaF(min(1.0, 0.16 * level))
            c2 = QColor(red); c2.setAlphaF(0.0)
            g.setColorAt(0.0, c0)
            g.setColorAt(0.25, c1)
            g.setColorAt(1.0, c2)
            p.fillRect(rect, QBrush(g))
        edge = QColor(red); edge.setAlphaF(min(1.0, 0.95 * level))
        p.setPen(QPen(edge, 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5))
        scr = QGuiApplication.primaryScreen().geometry()
        cx = scr.x() + scr.width() / 2 - self.geometry().x()
        top = scr.y() + scr.height() * 0.12 - self.geometry().y()
        appear = min(1.0, max(0.0, (t - 0.25) / 0.4)) * fade
        if appear <= 0:
            return
        pt = max(14.0, min(30.0, scr.width() / 48))
        spacing = pt * (0.6 - 0.33 * min(1.0, t / 1.2))
        f = QFont("Segoe UI", int(pt), QFont.Weight.Light)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(self._flash_text)
        r = QRectF(cx - tw / 2 - 40, top, tw + 80, fm.height() + 24)
        bg = QColor(8, 0, 2)
        bg.setAlphaF(0.72 * appear)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 12, 12)
        c = QColor(red)
        c.setAlphaF(appear)
        p.setPen(QPen(c, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 12, 12)
        wc = QColor("#ffe9ea")
        wc.setAlphaF(appear)
        p.setPen(wc)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._flash_text)

    def _label(self, p: QPainter, at: QPointF, text: str, alpha: float) -> None:
        f = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        p.setFont(f)
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text) + 18
        h = fm.height() + 8
        r = QRectF(at.x(), at.y() - h, w, h)
        bg = QColor(C.PANEL)
        bg.setAlphaF(0.88 * alpha)
        bd = QColor(C.PRI)
        bd.setAlphaF(0.9 * alpha)
        p.setPen(QPen(bd, 1.2))
        p.setBrush(bg)
        p.drawRoundedRect(r, 6, 6)
        tc = QColor(C.WHITE)
        tc.setAlphaF(alpha)
        p.setPen(tc)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _caption_bar(self, p: QPainter, text: str) -> None:
        scr = QGuiApplication.primaryScreen().geometry()
        f = QFont("Segoe UI", 13, QFont.Weight.Medium)
        p.setFont(f)
        fm = p.fontMetrics()
        w = min(scr.width() - 80, fm.horizontalAdvance(text) + 66)
        h = fm.height() + 22
        x = scr.x() + (scr.width() - w) / 2 - self.geometry().x()
        y = scr.y() + scr.height() - h - 70 - self.geometry().y()
        r = QRectF(x, y, w, h)
        bg = QColor(C.BG)
        bg.setAlphaF(0.82)
        p.setPen(QPen(QColor(C.BORDER_B), 1.2))
        p.setBrush(bg)
        p.drawRoundedRect(r, h / 2, h / 2)
        dot = QColor(C.PRI)
        p.setBrush(dot)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(r.x() + 22, r.center().y()), 5, 5)
        p.setPen(QColor(C.WHITE))
        p.drawText(r.adjusted(36, 0, -16, 0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(text, Qt.TextElideMode.ElideRight, int(w - 50)))

    def _live_pill(self, p: QPainter, now: float) -> None:
        scr = QGuiApplication.primaryScreen().geometry()
        f = QFont("Segoe UI", 9, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
        p.setFont(f)
        text = "SKYDIVE   ·   ESC ESC TO STOP"
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(text) + 44, fm.height() + 14
        x = scr.x() + (scr.width() - w) / 2 - self.geometry().x()
        y = scr.y() + 14 - self.geometry().y()
        r = QRectF(x, y, w, h)
        bg = QColor(C.BG)
        bg.setAlphaF(0.85)
        glow = QColor(C.PRI)
        glow.setAlphaF(0.35 + 0.25 * (math.sin(now * 3) + 1) / 2)
        p.setPen(QPen(glow, 1.6))
        p.setBrush(bg)
        p.drawRoundedRect(r, h / 2, h / 2)
        red = QColor(C.RED)
        red.setAlphaF(0.55 + 0.45 * (math.sin(now * 5) + 1) / 2)
        p.setBrush(red)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(r.x() + 18, r.center().y()), 4.5, 4.5)
        p.setPen(QColor(C.TEXT))
        p.drawText(r.adjusted(30, 0, -12, 0), Qt.AlignmentFlag.AlignCenter, text)
        # thin frame around the whole desktop while the agent is in control
        edge = QColor(C.PRI)
        edge.setAlphaF(0.22 + 0.12 * (math.sin(now * 2) + 1) / 2)
        p.setPen(QPen(edge, 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5))


class AnnotatorBridge(QObject):
    """Thread-safe front door: emit from any thread, runs on the Qt thread."""
    mark_sig = pyqtSignal(str, int, int, int, int, str, int)
    caption_sig = pyqtSignal(str)
    live_sig = pyqtSignal(bool)
    clear_sig = pyqtSignal()
    flash_sig = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.view = ScreenAnnotator()
        self.mark_sig.connect(self.view.add_mark)
        self.caption_sig.connect(self.view.set_caption)
        self.live_sig.connect(self.view.set_live)
        self.clear_sig.connect(self.view.clear)
        self.flash_sig.connect(self.view.flash)
