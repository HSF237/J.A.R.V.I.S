"""
gui/command_palette.py — HUD Command Palette (Ctrl+K) + live key pool telemetry.

Fuzzy/substring search across built-in HUD actions, modes, discovered plugins,
routines, and diagnostics. Never displays secret key values — only provider
status counts from `core.keypool`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from core import keypool
from gui.style import btn_css, num_font, scroll_css, tech_font
from gui.theme import C
from gui.widgets import HoloPanel, IconButton


@dataclass
class PaletteAction:
    category: str
    title: str
    subtitle: str
    callback: Callable[[], None]
    keywords: str = ""


def _pool_summary() -> str:
    """Short non-secret status strip summarizing API key pool health."""
    parts = []
    for provider in keypool.PROVIDERS:
        items = keypool.entries(provider)
        if not items:
            parts.append(f"{provider.upper()}: 0")
            continue
        enabled = [e for e in items if e["enabled"]]
        statuses = [keypool.status(provider, e["key"]) for e in enabled]
        active = sum(1 for s in statuses if s == "ACTIVE")
        resting = sum(1 for s in statuses if s.startswith("RESTING"))
        invalid = sum(1 for s in statuses if s == "INVALID")
        seg = f"{provider.upper()}: {len(enabled)} ON"
        if active:
            seg += f" · {active} ACT"
        if resting:
            seg += f" · {resting} REST"
        if invalid:
            seg += f" · {invalid} INV"
        parts.append(seg)
    try:
        from core import latency
        lat = latency.tracker().summary_line(limit=2)
        if lat and "No latency" not in lat:
            parts.append(f"LAT: {lat}")
    except Exception:
        pass
    return "   |   ".join(parts)


def score_match(query: str, action: PaletteAction) -> int:
    """Higher score = better match; 0 = no match. Pure function for easy testing."""
    q = (query or "").strip().lower()
    if not q:
        return 1
    hay = f"{action.category} {action.title} {action.subtitle} {action.keywords}".lower()
    if action.title.lower().startswith(q):
        return 100
    if q in action.title.lower():
        return 75
    if q in hay:
        return 45
    # Ordered subsequence fuzzy match.
    it = iter(hay)
    if all(ch in it for ch in q.replace(" ", "")):
        return 20
    return 0


class CommandPaletteOverlay(HoloPanel):
    closed = pyqtSignal()

    def __init__(self, actions: list[PaletteAction], parent=None):
        super().__init__("COMMAND PALETTE", "CTRL+K", parent=parent, pad=14)
        self.set_index("⌘")
        self.setObjectName("QuickDrawer")
        self._all_actions = list(actions)
        self._visible_actions: list[PaletteAction] = []

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._telemetry = QLabel(_pool_summary())
        self._telemetry.setFont(num_font(10.0, QFont.Weight.Bold))
        self._telemetry.setStyleSheet(
            f"color: {C.PRI}; background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            f" border-radius: 6px; padding: 5px 10px;"
        )
        hdr.addWidget(self._telemetry, 1)

        close_btn = IconButton("close", 28)
        close_btn.setToolTip("Close (Esc)")
        close_btn.clicked.connect(self.dismiss)
        hdr.addWidget(close_btn)
        self.body.addLayout(hdr)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Search actions, modes, plugins, routines…")
        self._search.setFixedHeight(38)
        self._search.setFont(tech_font(14, QFont.Weight.DemiBold, spacing=0.8))
        self._search.setStyleSheet(
            f"QLineEdit {{ background: {C.PANEL2}; color: {C.WHITE};"
            f" border: 1px solid {C.BORDER_B}; border-radius: 8px; padding: 0 12px; }}"
            f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}"
        )
        self._search.textChanged.connect(self._refilter)
        self._search.returnPressed.connect(self._run_selected)
        self._search.installEventFilter(self)
        self.body.addWidget(self._search)

        self._list = QListWidget()
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setStyleSheet(
            f"QListWidget {{ background: {C.PANEL}; color: {C.TEXT}; border: none;"
            f" outline: none; }}"
            f"QListWidget::item {{ padding: 8px 10px; border-radius: 7px;"
            f" margin: 2px 0px; }}"
            f"QListWidget::item:selected {{ background: {C.BORDER};"
            f" color: {C.WHITE}; border: 1px solid {C.PRI}; }}"
            f"QListWidget::item:hover {{ background: {C.PANEL2}; }}"
            + scroll_css()
        )
        self._list.itemActivated.connect(lambda _it: self._run_selected())
        self._list.itemClicked.connect(lambda _it: self._run_selected())
        self.body.addWidget(self._list, 1)

        hint = QLabel("↑↓ Navigate   ·   Enter Execute   ·   Esc Close")
        hint.setFont(num_font(9.5))
        hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(hint)

        self._refilter("")

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._telemetry.setText(_pool_summary())
        self._search.setFocus()
        self._search.selectAll()

    def eventFilter(self, obj, ev):
        if obj is self._search and ev.type() == ev.Type.KeyPress:
            key = ev.key()
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
            if key == Qt.Key.Key_Down:
                row = self._list.currentRow()
                if self._list.count() > 0:
                    self._list.setCurrentRow(min(row + 1, self._list.count() - 1))
                return True
            if key == Qt.Key.Key_Up:
                row = self._list.currentRow()
                if self._list.count() > 0:
                    self._list.setCurrentRow(max(row - 1, 0))
                return True
        return super().eventFilter(obj, ev)

    def _refilter(self, query: str) -> None:
        scored = []
        for idx, act in enumerate(self._all_actions):
            s = score_match(query, act)
            if s > 0:
                scored.append((-s, idx, act))
        scored.sort(key=lambda t: (t[0], t[1]))
        self._visible_actions = [t[2] for t in scored]
        self._list.clear()
        for act in self._visible_actions:
            label = f"[{act.category}]  {act.title}"
            if act.subtitle:
                label += f"  —  {act.subtitle}"
            item = QListWidgetItem(label)
            item.setFont(tech_font(12.5, QFont.Weight.DemiBold, spacing=0.5))
            self._list.addItem(item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _run_selected(self) -> None:
        row = self._list.currentRow()
        if row < 0 or row >= len(self._visible_actions):
            return
        act = self._visible_actions[row]
        self.dismiss()
        try:
            act.callback()
        except Exception as e:
            print(f"[Palette] action '{act.title}' failed: {e}")

    def dismiss(self) -> None:
        self.hide()
        self.closed.emit()
