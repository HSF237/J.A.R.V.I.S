"""
gui/mini_orb.py — Floating Mini-Orb widget & optional System Tray menu.

Qt main thread only (per AGENTS.md). Styled strictly with `C` palette colors
from `gui/theme.py` and fonts from `gui/style.py`.
"""
from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from gui.style import hud_font
from gui.theme import C


class MiniOrbWidget(QWidget):
    """Compact translucent always-on-top orb that restores the main HUD on double-click."""
    restore_requested = pyqtSignal()

    def __init__(self, size: int = 72, parent=None):
        super().__init__(parent)
        self._size = size
        self._drag_off: QPoint | None = None
        self._phase = 0.0
        self.setFixedSize(size, size)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Double-click to restore J.A.R.V.I.S.")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(80)

    def _tick(self) -> None:
        self._phase = (self._phase + 6.0) % 360.0
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._size / 2.0
        bg = QColor(C.BG)
        bg.setAlpha(215)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(QColor(C.BORDER_B), 2))
        p.drawEllipse(4, 4, self._size - 8, self._size - 8)

        arc_pen = QPen(QColor(C.PRI), 3)
        p.setPen(arc_pen)
        p.drawArc(10, 10, self._size - 20, self._size - 20, int(self._phase * 16), 110 * 16)
        p.drawArc(10, 10, self._size - 20, self._size - 20, int((self._phase + 180) * 16), 110 * 16)

        p.setPen(QColor(C.WHITE))
        p.setFont(hud_font(8, ))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "J")

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag_off = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev) -> None:
        if self._drag_off is not None and (ev.buttons() & Qt.MouseButton.LeftButton):
            self.move(ev.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag_off = None

    def mouseDoubleClickEvent(self, _ev) -> None:
        self.restore_requested.emit()


def build_tray_icon(
    parent,
    *,
    on_restore: Callable[[], None],
    on_mute: Callable[[], None],
    on_crimson: Callable[[], None],
    on_focus: Callable[[], None],
    on_copilot: Callable[[], None],
    on_quit: Callable[[], None],
    icon_path: str = "",
) -> QSystemTrayIcon:
    """Create a configured QSystemTrayIcon with J.A.R.V.I.S. quick actions."""
    if icon_path:
        icon = QIcon(icon_path)
    else:
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(C.BG))
        p.setPen(QPen(QColor(C.PRI), 3))
        p.drawEllipse(3, 3, 26, 26)
        p.end()
        icon = QIcon(pm)

    tray = QSystemTrayIcon(icon, parent)
    menu = QMenu(parent)
    for label, slot in (
        ("Restore HUD", on_restore),
        ("Toggle Mute [F4]", on_mute),
        ("Crimson Protocol [F9]", on_crimson),
        ("Focus 25m", on_focus),
        ("Co-Pilot", on_copilot),
        ("Quit", on_quit),
    ):
        act = QAction(label, menu)
        act.triggered.connect(slot)
        menu.addAction(act)
    tray.setContextMenu(menu)
    tray.setToolTip("J.A.R.V.I.S.")
    return tray
