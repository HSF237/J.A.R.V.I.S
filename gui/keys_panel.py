"""
gui/keys_panel.py — SETUP → API KEYS.

Add several Gemini and OpenAI keys, give each a name, test them, set their
order (top = used first) and see which one is in use right now. When the key
in use hits its limit Jarvis moves to the next one immediately
(core/keypool.py); a resting key shows RESTING with the time left.
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget, QFrame)

from core import keypool
from gui.style import btn_css, num_font, scroll_css, tech_font
from gui.theme import C
from gui.widgets import HoloPanel, IconButton, TechButton

_STATUS_COL = {"ACTIVE": "GREEN", "READY": "PRI", "INVALID": "RED", "OFF": "TEXT_DIM"}


def _mask(key: str) -> str:
    key = key or ""
    if len(key) <= 10:
        return "•" * len(key)
    return f"{key[:4]}••••••••{key[-4:]}"


def _field_css() -> str:
    return (f"QLineEdit {{ background: {C.PANEL}; color: {C.WHITE};"
            f" border: 1px solid {C.BORDER_B}; border-radius: 9px; padding: 0 12px; }}"
            f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")


def _small_btn(text: str, tip: str) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(30)
    b.setMinimumWidth(34)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFont(tech_font(12, QFont.Weight.Bold, spacing=1.2))
    b.setStyleSheet(btn_css("dim", align="center"))
    b.setToolTip(tip)
    return b


class _KeyRow(QFrame):
    def __init__(self, panel: "KeysOverlay", provider: str, idx: int, entry: dict):
        super().__init__()
        self._panel, self._provider, self._idx, self._entry = panel, provider, idx, entry
        self.setObjectName("KeyRow")
        self.setStyleSheet(f"QFrame#KeyRow {{ background: {C.PANEL2};"
                           f" border: 1px solid {C.BORDER}; border-radius: 10px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(10)

        num = QLabel(f"{idx + 1:02d}")
        num.setFont(num_font(12, QFont.Weight.Bold))
        num.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")
        lay.addWidget(num)

        col = QVBoxLayout()
        col.setSpacing(1)
        name = QLabel(entry["label"] or f"Key {idx + 1}")
        name.setFont(tech_font(15, QFont.Weight.Bold, spacing=1))
        name.setStyleSheet(f"color: {C.WHITE}; background: transparent; border: none;")
        col.addWidget(name)
        masked = QLabel(_mask(entry["key"]))
        masked.setFont(num_font(10.5))
        masked.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        col.addWidget(masked)
        lay.addLayout(col, 1)

        self._status = QLabel("")
        self._status.setFont(tech_font(12, QFont.Weight.Bold, spacing=1.6))
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setMinimumWidth(104)
        lay.addWidget(self._status)

        up = _small_btn("▲", "Use this key earlier")
        up.setEnabled(idx > 0)
        up.clicked.connect(lambda: panel._move(provider, idx, -1))
        lay.addWidget(up)
        onoff = _small_btn("ON" if entry["enabled"] else "OFF", "Turn this key on or off")
        onoff.setStyleSheet(btn_css("on" if entry["enabled"] else "off", align="center"))
        onoff.clicked.connect(lambda: panel._toggle(provider, idx))
        lay.addWidget(onoff)
        test = _small_btn("TEST", "Check this key (uses no quota)")
        test.clicked.connect(lambda: panel._test(provider, idx))
        lay.addWidget(test)
        rm = _small_btn("✕", "Remove this key")
        rm.clicked.connect(lambda: panel._remove(provider, idx))
        lay.addWidget(rm)
        self.refresh()

    def refresh(self, note: str = "") -> None:
        st = note or keypool.status(self._provider, self._entry["key"])
        if not note:
            try:
                lat = keypool.key_latency(self._provider, self._entry["key"])
                if lat and lat.get("count"):
                    st = f"{st} · {lat['avg_ms']:.0f}ms"
            except Exception:
                pass
        base_st = st.split(" · ")[0]
        key = "ACC" if base_st.startswith("RESTING") else _STATUS_COL.get(base_st, "PRI")
        if note:
            key = "GREEN" if note.startswith("✓") else "RED"
        col = getattr(C, key, C.PRI)
        self._status.setText(st)
        self._status.setStyleSheet(
            f"color: {col}; background: transparent; border: 1px solid {col};"
            f" border-radius: 8px; padding: 3px 8px;")


class KeysOverlay(HoloPanel):
    _tested = pyqtSignal(str, int, bool, str)

    def __init__(self, parent=None):
        super().__init__("API KEYS", "", parent=parent, pad=16)
        self.set_index("◆")
        self.setObjectName("QuickDrawer")       # solid background
        self._provider = "gemini"
        self._rows: list[_KeyRow] = []
        self._notes: dict[tuple, str] = {}

        close = IconButton("close", 28)
        close.clicked.connect(self.hide)
        self.add_header_widget(close)

        intro = QLabel("Add as many keys as you like. Top of the list is used first — "
                       "when it hits its limit, Jarvis switches to the next one instantly.")
        intro.setWordWrap(True)
        intro.setFont(tech_font(13.5, QFont.Weight.Medium, spacing=0.3))
        intro.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self.body.addWidget(intro)

        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        self._tab_g = TechButton("✦  GEMINI")
        self._tab_o = TechButton("✦  OPENAI")
        self._tab_g.clicked.connect(lambda: self._show("gemini"))
        self._tab_o.clicked.connect(lambda: self._show("openai"))
        tabs.addWidget(self._tab_g)
        tabs.addWidget(self._tab_o)
        self.body.addLayout(tabs)

        self._list_box = QWidget()
        self._list_box.setStyleSheet("background: transparent;")
        self._list = QVBoxLayout(self._list_box)
        self._list.setContentsMargins(0, 0, 6, 0)
        self._list.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidget(self._list_box)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        scroll.viewport().setStyleSheet("background: transparent;")
        self.body.addWidget(scroll, 1)

        add = QHBoxLayout()
        add.setSpacing(8)
        self._label_in = QLineEdit()
        self._label_in.setPlaceholderText("Name (e.g. Account 2)")
        self._key_in = QLineEdit()
        self._key_in.setPlaceholderText("Paste API key")
        self._key_in.setEchoMode(QLineEdit.EchoMode.Password)
        for f in (self._label_in, self._key_in):
            f.setFixedHeight(40)
            f.setFont(tech_font(14, QFont.Weight.Medium))
            f.setStyleSheet(_field_css())
        self._label_in.setFixedWidth(170)
        self._key_in.returnPressed.connect(self._add)
        add.addWidget(self._label_in)
        add.addWidget(self._key_in, 1)
        self._add_btn = TechButton("+  ADD KEY")
        self._add_btn.setStyleSheet(btn_css("primary"))
        self._add_btn.setFixedWidth(150)
        self._add_btn.clicked.connect(self._add)
        add.addWidget(self._add_btn)
        self.body.addLayout(add)

        self._msg = QLabel("")
        self._msg.setFont(tech_font(12.5, QFont.Weight.DemiBold, spacing=0.5))
        self._msg.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self.body.addWidget(self._msg)

        self._tested.connect(self._on_tested)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._refresh_status)
        self._tick.start(1000)
        self._show("gemini")

    # ── list ────────────────────────────────────────────────────────────────
    def _show(self, provider: str) -> None:
        self._provider = provider
        g, o = len(keypool.entries("gemini")), len(keypool.entries("openai"))
        self._tab_g.setText(f"✦  GEMINI  ({g})")
        self._tab_o.setText(f"✦  OPENAI  ({o})")
        self._tab_g.setStyleSheet(btn_css("primary" if provider == "gemini" else "dim"))
        self._tab_o.setStyleSheet(btn_css("primary" if provider == "openai" else "dim"))
        self._key_in.setPlaceholderText("Paste Gemini API key (AIza…)" if provider == "gemini"
                                        else "Paste OpenAI API key (sk-…)")
        while self._list.count():
            item = self._list.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        items = keypool.entries(provider)
        for i, e in enumerate(items):
            row = _KeyRow(self, provider, i, e)
            note = self._notes.get((provider, e["key"]))
            if note:
                row.refresh(note)
            self._list.addWidget(row)
            self._rows.append(row)
        if not items:
            empty = QLabel("No keys yet — add one below.")
            empty.setFont(tech_font(14, QFont.Weight.Medium))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 24px;")
            self._list.addWidget(empty)
        self._list.addStretch()

    def _refresh_status(self) -> None:
        if not self.isVisible():
            return
        for row in self._rows:
            if (row._provider, row._entry["key"]) not in self._notes:
                row.refresh()

    # ── actions ─────────────────────────────────────────────────────────────
    def _items(self, provider):
        return [dict(e) for e in keypool.entries(provider)]

    def _add(self) -> None:
        key = self._key_in.text().strip()
        if not key:
            self._say("Paste a key first.", "RED")
            return
        items = self._items(self._provider)
        if any(e["key"] == key for e in items):
            self._say("That key is already in the list.", "ACC")
            return
        label = self._label_in.text().strip() or f"Account {len(items) + 1}"
        items.append({"label": label, "key": key, "enabled": True})
        keypool.save(self._provider, items)
        self._key_in.clear()
        self._label_in.clear()
        self._say(f"Added '{label}'. Testing it…", "PRI")
        self._show(self._provider)
        self._test(self._provider, len(items) - 1)

    def _remove(self, provider, idx) -> None:
        items = self._items(provider)
        if 0 <= idx < len(items):
            gone = items.pop(idx)
            keypool.save(provider, items)
            self._say(f"Removed '{gone['label']}'.", "TEXT_MED")
        self._show(provider)

    def _move(self, provider, idx, d) -> None:
        items = self._items(provider)
        j = idx + d
        if 0 <= j < len(items):
            items[idx], items[j] = items[j], items[idx]
            keypool.save(provider, items)
        self._show(provider)

    def _toggle(self, provider, idx) -> None:
        items = self._items(provider)
        if 0 <= idx < len(items):
            items[idx]["enabled"] = not items[idx]["enabled"]
            keypool.save(provider, items)
        self._show(provider)

    def _test(self, provider, idx) -> None:
        items = self._items(provider)
        if not (0 <= idx < len(items)):
            return
        key = items[idx]["key"]
        if idx < len(self._rows):
            self._rows[idx].refresh("TESTING…")

        def work():
            ok, msg = keypool.test(provider, key)
            self._tested.emit(provider, idx, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _on_tested(self, provider, idx, ok, msg) -> None:
        items = self._items(provider)
        if 0 <= idx < len(items):
            note = ("✓ " if ok else "✗ ") + ("OK" if ok and msg == "Key works" else msg.upper()[:18])
            self._notes[(provider, items[idx]["key"])] = note
            QTimer.singleShot(8000, lambda k=(provider, items[idx]["key"]): self._notes.pop(k, None))
            self._say(f"{items[idx]['label']}: {msg}", "GREEN" if ok else "RED")
        if provider == self._provider:
            self._show(provider)

    def _say(self, text: str, colour: str = "TEXT_DIM") -> None:
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color: {getattr(C, colour, C.TEXT_DIM)}; background: transparent;")
