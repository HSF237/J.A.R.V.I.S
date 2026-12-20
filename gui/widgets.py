"""gui/widgets.py — Small building blocks of the HUD: metric bars, the activity log, file drop, camera preview.

Split out of ui.py in Mark LVII; behaviour unchanged."""
from __future__ import annotations

import json
import math
import os
import platform
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QCursor, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

from gui.theme import (
    C,
    _OS,
    qcol,
)

from collections import deque

from PyQt6.QtGui import QPolygonF, QTextBlockFormat, QTextCharFormat

from gui.style import (blend, brand_font, chamfer, hud_font, num_font, px_font, scroll_css,
                       tech_font, with_alpha)


class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(38)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, pct))
        if v == self._value and text == self._text:
            return          # unchanged — skip the repaint
        self._value = v
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER_A), 1))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 4, 4)

        bar_h   = 4
        bar_y   = H - bar_h - 5
        bar_w   = W - 12
        bar_x   = 6
        fill_w  = int(bar_w * self._value / 100)

        p.setBrush(QBrush(qcol(C.BAR_BG)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)

        if self._value > 85:
            bar_col = qcol(C.RED)
        elif self._value > 65:
            bar_col = qcol(C.ACC)
        else:
            bar_col = qcol(self._color)

        if fill_w > 0:
            p.setBrush(QBrush(bar_col))
            p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2, 2)

        p.setFont(hud_font(7, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(8, 5, 50, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(hud_font(9, QFont.Weight.Bold))
        p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(0, 4, W - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        p.end()

class LogWidget(QTextEdit):
    """The activity log, laid out as a transcript.

    Every line still arrives as the plain "Speaker: text" string it always has
    — through append_log, from any thread — so nothing that writes to the log
    or listens to it changes. What changed is the reading: the speaker becomes
    a small label with the time beside it, and the words are typed out beneath
    in the speaker's colour."""

    _sig = pyqtSignal(str)
    # The short all-caps prefixes the app itself writes, shown as the label.
    _TAGS = {"sys": "SYS", "err": "ERR", "file": "FILE", "quiz": "QUIZ"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # Cap scrollback so an hours-long session can't grow the document
        # without bound. Each line is two blocks now (label, then words), so
        # the cap is twice the old one-block-per-line figure.
        self.document().setMaximumBlockCount(1200)
        self.document().setDocumentMargin(4)
        self.setFont(px_font(13))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                selection-background-color: {C.PRI_GHO};
            }}
        """ + scroll_css())
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._fmt     = QTextCharFormat()
        self._ai_name_lc = "jarvis"   # updated when assistant name changes
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def paintEvent(self, e):
        super().paintEvent(e)
        # A thin blue bar beside each of the assistant's messages.
        doc = self.document()
        lay = doc.documentLayout()
        off = self.verticalScrollBar().value()
        p = QPainter(self.viewport())
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(qcol(C.PRI), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        x = doc.documentMargin() + 3
        block = doc.begin()
        top = None
        bottom = 0.0
        vh = self.viewport().height()
        while block.isValid():
            r = lay.blockBoundingRect(block)
            st = block.userState()
            if top is not None and st != 3:          # the open bar ends here
                if bottom - off > 0 and top - off < vh:
                    p.setPen(pen)
                    p.drawLine(QPointF(x, top - off), QPointF(x, bottom - off))
                top = None
            if st == 1:
                top = r.top() + block.blockFormat().topMargin() + 3
            if st in (1, 3):
                bottom = r.bottom() - 2
            block = block.next()
        if top is not None and bottom - off > 0:
            p.setPen(pen)
            p.drawLine(QPointF(x, top - off), QPointF(x, bottom - off))
        p.end()

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _split(self, text: str) -> tuple[str, str, str]:
        """(tag, label, words) for one log line."""
        head, sep, rest = text.partition(":")
        tl = text.lower()
        if tl.startswith("you:"):
            return "you", "You", rest.strip()
        if sep and (tl.startswith(f"{self._ai_name_lc}:") or tl.startswith("jarvis:")):
            name = head.strip().upper()
            if name.replace(".", "") == "JARVIS":
                name = "J.A.R.V.I.S."
            return "ai", name, rest.strip()
        key = head.strip().lower()
        if sep and key in self._TAGS:
            tag = key if key in ("err", "file") else "sys"
            return tag, self._TAGS[key], rest.strip()
        # Anything else keeps the old rule: an error if it says so.
        return ("err" if "err" in tl else "sys"), "SYS", text.strip()

    @staticmethod
    def _colours(tag: str) -> tuple[QColor, QColor]:
        """(label colour, words colour) for a tag."""
        return {
            "you":  (qcol(C.WHITE), qcol(C.TEXT)),
            "ai":   (qcol(C.PRI), qcol(C.TEXT)),
            "err":  (qcol(C.RED), qcol(C.RED)),
            "file": (qcol(C.GREEN), qcol(C.TEXT)),
            # SYS lines are the bulk of the log, so they sit back. TEXT_MED
            # follows the theme and drops the contrast to a level you read past.
            "sys":  (qcol(C.TEXT_DIM), qcol(C.TEXT_MED)),
        }.get(tag, (qcol(C.TEXT_DIM), qcol(C.TEXT)))

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        tag, label, words = self._split(self._queue.pop(0))
        self._tag, self._text, self._pos = tag, words, 0
        label_col, text_col = self._colours(tag)

        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        convo = tag in ("ai", "you")
        mark = 1 if tag == "ai" else 0          # 1 = draw the accent bar
        indent = 14 if tag == "ai" else 2
        head = QTextBlockFormat()
        head.setLeftMargin(indent)
        if self.document().isEmpty():
            cur.setBlockFormat(head)
        else:
            head.setTopMargin(16 if convo else 9)
            cur.insertBlock(head)
        cur.block().setUserState(mark)
        lf = QTextCharFormat()
        if convo:
            lf.setFont(brand_font(12, spacing=2) if tag == "ai"
                       else tech_font(16, QFont.Weight.Bold, spacing=1))
        else:
            lf.setFont(tech_font(11.5, QFont.Weight.Bold, spacing=2))
        lf.setForeground(QBrush(label_col))
        cur.insertText(label, lf)
        sf = QTextCharFormat()
        sf.setFont(num_font(9.5 if convo else 9, QFont.Weight.Medium, spacing=0.5))
        sf.setForeground(QBrush(qcol(C.TEXT_DIM)))
        stamp = time.strftime("%I:%M %p").lstrip("0")
        cur.insertText("    " + stamp, sf)
        body = QTextBlockFormat()
        body.setLeftMargin(indent)
        body.setTopMargin(3 if convo else 1)
        if convo:
            body.setLineHeight(128, 1)          # ProportionalHeight
        cur.insertBlock(body)
        cur.block().setUserState(3 if mark else 0)
        self._fmt = QTextCharFormat()
        self._fmt.setFont(px_font(14.5 if convo else 12.5))
        self._fmt.setForeground(QBrush(text_col))
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        self._tmr.start(6)

    def _step(self):
        if self._pos < len(self._text):
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(self._text[self._pos], self._fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += 1
        else:
            self._tmr.stop()
            QTimer.singleShot(20, self._next)

_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
    "folder":  ("📁", "#ffcc00"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    if path.is_dir():
        return "folder"
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


# Folders nobody means when they say "this project": dependencies, build output,
# version control. The same list dev_agent skips, so the count on the card is
# the count of files the coding model will actually look at.
_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "env",
              "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
              ".idea", ".vscode", ".next", "target", ".jarvis_backup"}


def _count_files(folder: Path, cap: int = 5000) -> int:
    """Files in a project folder, stopping at `cap` — a whole drive dropped by
    mistake must not freeze the window while it is counted."""
    import os
    n = 0
    for _root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        n += len(files)
        if n >= cap:
            return cap
    return n


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)
    file_cleared = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(46)
        self._current_file: str | None = None
        self._folder_files = 0
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(40)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # The marching-ants dashed border is only meaningful while the user is
        # hovering or dragging a file over the zone. When idle, skip the repaint
        # entirely instead of redrawing the whole zone 25×/s forever — that idle
        # repaint held the GIL and stole time from the audio/response threads.
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file() or Path(path).is_dir():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()
        self.file_cleared.emit()

    def _browse(self):
        # Qt has no single dialog that picks "a file or a folder", so the click
        # asks which — a folder is what the coding model works on.
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {C.DARK}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER_B}; }}"
            f"QMenu::item {{ padding: 6px 18px; }}"
            f"QMenu::item:selected {{ background: {C.PRI_GHO}; }}")
        pick_file = menu.addAction("📄  Choose a file…")
        pick_dir = menu.addAction("📁  Choose a folder…  (for coding)")
        chosen = menu.exec(QCursor.pos())
        if chosen is pick_dir:
            path = QFileDialog.getExistingDirectory(
                self, "Select a project folder for JARVIS", str(Path.home()))
            if path:
                self._set_file(path)
            return
        if chosen is not pick_file:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for JARVIS", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._folder_files = _count_files(Path(path)) if Path(path).is_dir() else 0
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    """The drop zone as one slim row: an icon and a line of text — or, once a
    file is loaded, its name and size with a ✕ at the right end to clear it."""

    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z = self._z
        W, H = self.width(), self.height()

        if z._current_file:
            edge, fill = qcol(C.GREEN), blend(C.GREEN, 0.07)
        elif z._drag_over:
            edge, fill = qcol(C.PRI), blend(C.PRI, 0.14)
        elif z._hovering:
            edge, fill = blend(C.PRI, 0.75), blend(C.PRI, 0.08)
        else:
            edge, fill = blend(C.PRI, 0.38), blend(C.PRI, 0.04)
        p.setBrush(QBrush(fill))
        pen = QPen(edge, 1, Qt.PenStyle.SolidLine if z._current_file else Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen)
        p.drawPolygon(chamfer(QRectF(0.5, 0.5, W - 1, H - 1), 7))

        if z._current_file:
            self._paint_file(p, W, H)
        elif z._drag_over:
            self._paint_drag_over(p, W, H)
        else:
            self._paint_idle(p, W, H, z._hovering)
        p.end()

    def _paint_idle(self, p, W, H, hover):
        cy = H / 2
        p.setPen(QPen(qcol(C.PRI) if hover else blend(C.PRI, 0.8), 1.6))
        p.drawLine(QLineF(14, cy, 26, cy))
        p.drawLine(QLineF(20, cy - 6, 20, cy + 6))
        p.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.4))
        p.setPen(QPen(qcol(C.TEXT) if hover else qcol(C.TEXT_MED)))
        p.drawText(QRectF(36, 0, W - 44, H), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText("DROP A FILE OR FOLDER  ·  OR CLICK",
                                              Qt.TextElideMode.ElideRight, int(W - 44)))

    def _paint_drag_over(self, p, W, H):
        p.setFont(px_font(12, QFont.Weight.DemiBold, spacing=2))
        p.setPen(QPen(qcol(C.PRI)))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignCenter, "RELEASE TO LOAD")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except OSError:
            size_str = "?"
        ext_str = path.suffix.upper().lstrip(".") or "FILE"
        if cat == "folder":
            n = self._z._folder_files
            ext_str, size_str = "FOLDER", f"{n}{'+' if n >= 5000 else ''} files"

        p.setFont(QFont("Segoe UI Emoji", 13) if _OS == "Windows" else QFont("Arial", 13))
        p.setPen(QPen(qcol(icon_col)))
        p.drawText(QRectF(8, 0, 26, H), Qt.AlignmentFlag.AlignCenter, icon)

        tw = W - 40 - 34
        p.setFont(px_font(12, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE)))
        name = p.fontMetrics().elidedText(path.name, Qt.TextElideMode.ElideMiddle, int(tw))
        p.drawText(QRectF(40, 2, tw, H / 2 - 1),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, name)
        p.setFont(px_font(10, mono=True))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(40, H / 2 + 1, tw, H / 2 - 3),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, f"{ext_str}  ·  {size_str}")

        # the ✕ that clears it (mousePressEvent treats the last 34 px as this)
        p.setPen(QPen(with_alpha(C.RED, 0.8), 1.6))
        xc, yc = W - 17, H / 2
        p.drawLine(QLineF(xc - 5, yc - 5, xc + 5, yc + 5))
        p.drawLine(QLineF(xc + 5, yc - 5, xc - 5, yc + 5))

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class _CameraPreview(QWidget):
    """Floating overlay that briefly shows what the camera captured."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            _CameraPreview {{
                background: rgba(0, 6, 10, 242);
                border: 1px solid {C.PRI};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        title = QLabel("◈  VISUAL INPUT")
        title.setFont(hud_font(7, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(16, 16)
        close_btn.setFont(hud_font(8))
        close_btn.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent; border: none;"
        )
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # auto-dismiss after 6 s


# ═════════════════════════════════════════════════════════════════════════════
#  Mark LVII building blocks
# ═════════════════════════════════════════════════════════════════════════════
# All painted rather than styled: a stylesheet cannot cut a corner or light an
# edge, and painting reads the palette at paint time, so every one of these
# re-themes live with the accent picker at no cost.

class HoloPanel(QWidget):
    """A glass "screen": a translucent panel with two cut corners, lit edges and
    a header strip carrying a title and a short code. Children go in `body`;
    small buttons can sit at the right of the header (add_header_widget)."""

    HEADER = 40

    def __init__(self, title: str = "", code: str = "", parent=None, pad: int = 12):
        super().__init__(parent)
        self._title, self._code = str(title or ""), str(code or "")
        self._index = ""
        self._header_widgets: list[QWidget] = []
        # Each panel's light sweep is offset so they never fire together.
        self._phase = (sum(map(ord, self._title)) % 70) / 10.0
        self._sweep_tmr = QTimer(self)
        self._sweep_tmr.timeout.connect(self._sweep_tick)
        self._sweep_tmr.start(50)
        self.body = QVBoxLayout(self)
        top = self.HEADER + 8 if title else pad
        self.body.setContentsMargins(pad + 4, top, pad + 4, pad + 4)
        self.body.setSpacing(6)

    def set_title(self, text: str) -> None:
        self._title = str(text or "")
        self.update()

    def set_code(self, text: str) -> None:
        self._code = str(text or "")
        self.update()

    def add_header_widget(self, w: QWidget) -> None:
        w.setParent(self)
        self._header_widgets.append(w)
        w.show()
        self._place_header()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_header()

    def _header_right(self) -> float:
        x = self.width() - 14
        for w in self._header_widgets:
            if not w.isHidden():
                x -= w.width() + 6
        return x

    def _place_header(self) -> None:
        x = self.width() - 14
        for w in reversed(self._header_widgets):
            if w.isHidden():
                continue
            x -= w.width()
            w.move(int(x), int((self.HEADER - w.height()) / 2 + 1))
            x -= 6

    def set_index(self, text: str) -> None:
        """A small panel number drawn before the title, e.g. '01'."""
        self._index = str(text or "")
        self.update()

    def _texture(self, W: int, H: int) -> QPixmap:
        """Faint grid + dot lattice, cached per size and theme."""
        key = (W, H, C.PRI)
        if getattr(self, "_tex_key", None) == key:
            return self._tex
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        step = 22
        q.setPen(QPen(with_alpha(C.PRI, 0.035), 1))
        for x in range(step, W, step):
            q.drawLine(x, 0, x, H)
        for y in range(step, H, step):
            q.drawLine(0, y, W, y)
        q.setPen(QPen(with_alpha(C.PRI, 0.16), 1.6))
        for x in range(step, W, step * 2):
            for y in range(step, H, step * 2):
                q.drawPoint(x, y)
        q.end()
        self._tex, self._tex_key = pm, key
        return pm

    def _sweep_tick(self) -> None:
        # Only the strips that animate are repainted: the top edge while the
        # light travels, and the header's live dot. The body (and any text
        # widget inside it) is left alone.
        t = (time.monotonic() + self._phase) % 7.0
        if t < 1.75:
            self.update(0, 0, self.width(), 8)
        if self._code.startswith("● "):
            self.update(self.width() - 170, 6, 170, 30)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        rad = 12.0
        r = QRectF(1.5, 1.5, W - 3, H - 3)
        shape = QPainterPath()
        shape.addRoundedRect(r, rad, rad)

        # glass body + texture
        solid = 1.0 if self.objectName() == "QuickDrawer" else 0.0
        g = QLinearGradient(0, 0, W * 0.3, H)
        g.setColorAt(0.0, with_alpha(C.PANEL2, 0.95 + 0.05 * solid))
        g.setColorAt(1.0, with_alpha(C.BG, 0.92 + 0.08 * solid))
        p.fillPath(shape, QBrush(g))
        p.save()
        p.setClipPath(shape)
        p.drawPixmap(0, 0, self._texture(W, H))
        # soft inner light from the top
        tg = QLinearGradient(0, 0, 0, min(H, 120))
        tg.setColorAt(0.0, with_alpha(C.PRI, 0.07))
        tg.setColorAt(1.0, with_alpha(C.PRI, 0.0))
        p.fillRect(QRectF(0, 0, W, min(H, 120)), QBrush(tg))
        p.restore()

        # outline: dim, with an outer glow
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(with_alpha(C.PRI, 0.07), 6))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(with_alpha(C.PRI, 0.30), 1.0))
        p.drawRoundedRect(r, rad, rad)

        # bright corner brackets
        arm = min(26.0, W * 0.12, H * 0.2)
        pen = QPen(with_alpha(C.PRI, 0.95), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        x0, y0, x1, y1 = 1.5, 1.5, W - 1.5, H - 1.5
        for (cx, cy, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            path = QPainterPath(QPointF(cx, cy + sy * (rad + arm)))
            path.lineTo(cx, cy + sy * rad)
            path.quadTo(QPointF(cx, cy), QPointF(cx + sx * rad, cy))
            path.lineTo(cx + sx * (rad + arm), cy)
            p.setPen(QPen(with_alpha(C.PRI, 0.25), 5))
            p.drawPath(path)
            p.setPen(pen)
            p.drawPath(path)

        # travelling light along the top edge (every ~7 s)
        t = (time.monotonic() + self._phase) % 7.0
        if t < 1.6:
            u = t / 1.6
            x = rad + (W - 2 * rad) * u
            lg = QLinearGradient(x - 90, 0, x + 10, 0)
            lg.setColorAt(0.0, with_alpha(C.PRI, 0.0))
            lg.setColorAt(0.9, with_alpha(C.WHITE, 0.9))
            lg.setColorAt(1.0, with_alpha(C.WHITE, 0.0))
            p.setPen(QPen(QBrush(lg), 2))
            p.drawLine(QLineF(max(rad, x - 90), 1.5, min(W - rad, x + 10), 1.5))

        if self._title:
            hy = self.HEADER
            right = self._header_right()
            code_w = 0.0
            if self._code:
                code = self._code
                dot = code.startswith("● ")
                if dot:
                    code = code[2:]
                p.setFont(tech_font(12, QFont.Weight.DemiBold, spacing=2.2))
                code_w = p.fontMetrics().horizontalAdvance(code) + 8
                p.setPen(QPen(qcol(C.TEXT_MED)))
                p.drawText(QRectF(right - code_w, 8, code_w, 26),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, code)
                if dot:
                    pulse = 0.5 + 0.5 * math.sin(time.monotonic() * 3)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(with_alpha(C.GREEN, 0.15 + 0.25 * pulse)))
                    p.drawEllipse(QPointF(right - code_w - 4, 21), 7, 7)
                    p.setBrush(QBrush(qcol(C.GREEN)))
                    p.drawEllipse(QPointF(right - code_w - 4, 21), 3.5, 3.5)
                    code_w += 18
            x = 18.0
            if self._index:
                p.setFont(num_font(10, QFont.Weight.Bold, spacing=1))
                p.setPen(QPen(qcol(C.PRI)))
                iw = p.fontMetrics().horizontalAdvance(self._index)
                p.drawText(QRectF(x, 8, iw + 2, 26), Qt.AlignmentFlag.AlignVCenter, self._index)
                x += iw + 8
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(with_alpha(C.PRI, 0.8)))
                tri = QPolygonF([QPointF(x, 17), QPointF(x + 5, 21), QPointF(x, 25)])
                p.drawPolygon(tri)
                x += 13
            p.setFont(tech_font(15, QFont.Weight.DemiBold, spacing=4.2))
            p.setPen(QPen(qcol("#dcefff")))
            room = max(10.0, right - code_w - x - 10)
            p.drawText(QRectF(x, 8, room, 26), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self._title, Qt.TextElideMode.ElideRight, int(room)))
            # header rule: bright lead, dim run, three ticks at the end
            p.setPen(QPen(with_alpha(C.PRI, 0.14), 1))
            p.drawLine(QLineF(16, hy, W - 16, hy))
            p.setPen(QPen(qcol(C.PRI), 2))
            p.drawLine(QLineF(16, hy, 64, hy))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(with_alpha(C.PRI, 0.7)))
            for i in range(3):
                p.drawRect(QRectF(W - 22 - i * 7, hy - 1.5, 4, 3))
        p.end()


class PanelText:
    """Stands in for a QLabel whose words a HoloPanel now paints in its header,
    so code written against the label — setText, text — keeps working."""

    def __init__(self, panel: HoloPanel, which: str = "title"):
        self._panel, self._which = panel, which

    def setText(self, text) -> None:
        (self._panel.set_title if self._which == "title" else self._panel.set_code)(text)

    def text(self) -> str:
        return self._panel._title if self._which == "title" else self._panel._code

    def setStyleSheet(self, *_a) -> None:
        pass

    def setFont(self, *_a) -> None:
        pass


class RingGauge(QWidget):
    """A HUD dial: an outer tick scale, a dim track with the value as a glowing
    arc and a bright head, a slowly turning inner ring, and the figure in
    Orbitron with its label beneath."""

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self._label = label
        self._v, self._text = 0.0, "--"
        self._shown = 0.0              # eased value, so the arc glides
        self._t0 = time.monotonic() + random.random() * 10
        self.setMinimumSize(130, 150)
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._tick)
        self._tmr.start(40)

    def _tick(self) -> None:
        self._shown += (self._v - self._shown) * 0.18
        self.update()

    def set_value(self, pct: float, text: str) -> None:
        v = max(0.0, min(100.0, float(pct)))
        self._v, self._text = v, text

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        t = time.monotonic() - self._t0
        R = min(W, H) / 2 - 4
        cx, cy = W / 2, H / 2
        na = self._text in ("N/A", "--")
        v = self._shown
        col = (blend(C.PRI, 0.5) if na else qcol(C.RED) if v > 85
               else qcol(C.ACC) if v > 70 else qcol(C.PRI))

        # outer tick scale (60), every 5th long; ticks under the value lit
        for i in range(60):
            a = math.radians(-90 + i * 6)
            lit = (i / 60.0) * 100 <= v and not na
            long_ = i % 5 == 0
            r1 = R
            r2 = R - (7 if long_ else 4)
            p.setPen(QPen(with_alpha(col if lit else C.PRI, 0.9 if lit else 0.22),
                          1.6 if long_ else 1.0))
            p.drawLine(QPointF(cx + math.cos(a) * r1, cy + math.sin(a) * r1),
                       QPointF(cx + math.cos(a) * r2, cy + math.sin(a) * r2))

        # track + value arc
        thick = max(5.0, R * 0.09)
        rt = R - 14 - thick / 2
        rect = QRectF(cx - rt, cy - rt, 2 * rt, 2 * rt)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(with_alpha(C.PRI, 0.12), thick))
        p.drawEllipse(rect)
        if not na and v > 0.3:
            span = -int(v / 100.0 * 360 * 16)
            for w, a in ((thick * 2.6, 0.08), (thick * 1.7, 0.16)):
                pen = QPen(with_alpha(col, a), w)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawArc(rect, 90 * 16, span)
            pen = QPen(col, thick)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, span)
            # bright head
            ha = math.radians(-90 + v / 100.0 * 360)
            hp = QPointF(cx + math.cos(ha) * rt, cy + math.sin(ha) * rt)
            g = QRadialGradient(hp, thick * 1.6)
            g.setColorAt(0, with_alpha(C.WHITE, 0.95))
            g.setColorAt(1, with_alpha(col, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(hp, thick * 1.6, thick * 1.6)

        # turning inner ring of dashes
        ri = rt - thick / 2 - 7
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(3):
            start = (t * 30 + k * 120) % 360
            p.setPen(QPen(with_alpha(C.PRI, 0.45), 1.4))
            p.drawArc(QRectF(cx - ri, cy - ri, 2 * ri, 2 * ri), int(start * 16), int(70 * 16))
        p.setPen(QPen(with_alpha(C.PRI, 0.12), 1))
        p.drawEllipse(QPointF(cx, cy), ri - 5, ri - 5)

        # figure + label
        fs = max(14.0, R * 0.30)
        p.setFont(num_font(fs, QFont.Weight.Medium))
        p.setPen(QPen(qcol(C.WHITE)))
        p.drawText(QRectF(cx - R, cy - fs * 0.92, 2 * R, fs * 1.4),
                   Qt.AlignmentFlag.AlignCenter, self._text)
        ls = max(10.0, R * 0.14)
        p.setFont(tech_font(ls, QFont.Weight.DemiBold, spacing=2.4))
        p.setPen(QPen(qcol(C.TEXT_MED)))
        p.drawText(QRectF(cx - R, cy + fs * 0.42, 2 * R, ls * 1.8),
                   Qt.AlignmentFlag.AlignCenter, self._label)
        p.end()


class Sparkline(QWidget):
    """Network graph: a faint grid, a smooth glowing line with a filled area,
    a scanning cursor, the live point and the session peak."""

    def __init__(self, samples: int = 60, floor: float = 0.25, parent=None):
        super().__init__(parent)
        self._vals: deque = deque(maxlen=samples)
        self._floor = floor
        self._peak = 0.0
        self.setMinimumHeight(48)
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self.update)
        self._tmr.start(50)

    def push(self, value: float) -> None:
        v = max(0.0, float(value))
        self._vals.append(v)
        self._peak = max(self._peak * 0.995, v)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setPen(QPen(with_alpha(C.PRI, 0.07), 1))
        for i in range(1, 4):
            p.drawLine(QLineF(0, H * i / 4, W, H * i / 4))
        for i in range(1, 10):
            p.drawLine(QLineF(W * i / 10, 0, W * i / 10, H))
        p.setPen(QPen(with_alpha(C.PRI, 0.25), 1))
        p.drawLine(QLineF(0, H - 1, W, H - 1))
        # scanning cursor
        sx = (time.monotonic() * 60) % (W + 40) - 20
        sg = QLinearGradient(sx - 30, 0, sx, 0)
        sg.setColorAt(0.0, with_alpha(C.PRI, 0.0))
        sg.setColorAt(1.0, with_alpha(C.PRI, 0.10))
        p.fillRect(QRectF(sx - 30, 0, 30, H), QBrush(sg))
        p.setPen(QPen(with_alpha(C.PRI, 0.35), 1))
        p.drawLine(QLineF(sx, 0, sx, H))
        vals = list(self._vals)
        if len(vals) >= 2:
            top = max(self._floor, max(vals)) * 1.25
            n = self._vals.maxlen or len(vals)
            x0 = W * (n - len(vals)) / max(1, n - 1)
            pts = [QPointF(x0 + (W - 8) * i / max(1, n - 1), H - 4 - (H - 14) * (v / top))
                   for i, v in enumerate(vals)]
            path = QPainterPath(pts[0])
            for a, b in zip(pts, pts[1:]):
                mx = (a.x() + b.x()) / 2
                path.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
            area = QPainterPath(path)
            area.lineTo(pts[-1].x(), H)
            area.lineTo(pts[0].x(), H)
            area.closeSubpath()
            g = QLinearGradient(0, 0, 0, H)
            g.setColorAt(0, with_alpha(C.PRI, 0.30))
            g.setColorAt(1, with_alpha(C.PRI, 0.0))
            p.fillPath(area, QBrush(g))
            p.setPen(QPen(with_alpha(C.PRI, 0.22), 5))
            p.drawPath(path)
            p.setPen(QPen(qcol(C.PRI), 1.6))
            p.drawPath(path)
            pulse = 0.5 + 0.5 * math.sin(time.monotonic() * 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(with_alpha(C.PRI, 0.2 + 0.25 * pulse)))
            p.drawEllipse(pts[-1], 7 + 2 * pulse, 7 + 2 * pulse)
            p.setBrush(QBrush(qcol(C.WHITE)))
            p.drawEllipse(pts[-1], 2.8, 2.8)
        # peak label
        pk = self._peak
        txt = (f"PEAK {pk * 8:.1f} Mbps" if pk >= 0.125 else f"PEAK {pk * 8 * 1000:.0f} Kbps")
        p.setFont(tech_font(10.5, QFont.Weight.DemiBold, spacing=1.6))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(0, 0, W - 2, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, txt)
        p.end()


class IdleRadar(QLabel):
    """Shown in TASKS when nothing is running: a small sweeping radar and a
    'STANDBY' line. Keeps QLabel's API so existing code (setText/setVisible)
    still works; the text becomes the caption."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setMinimumHeight(176)
        self.setWordWrap(True)
        self._t0 = time.monotonic()
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self.update)
        self._tmr.start(40)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        t = time.monotonic() - self._t0
        R = max(24.0, min(W * 0.2, (H - 96) / 2, 56))
        cx, cy = W / 2, 8 + R
        for k in (1.0, 0.66, 0.33):
            p.setPen(QPen(with_alpha(C.PRI, 0.22), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), R * k, R * k)
        p.drawLine(QLineF(cx - R, cy, cx + R, cy))
        p.drawLine(QLineF(cx, cy - R, cx, cy + R))
        ang = (t * 70) % 360
        cg = QConicalGradient(QPointF(cx, cy), -ang)
        cg.setColorAt(0.0, with_alpha(C.PRI, 0.55))
        cg.setColorAt(0.18, with_alpha(C.PRI, 0.0))
        cg.setColorAt(1.0, with_alpha(C.PRI, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(cg))
        p.drawEllipse(QPointF(cx, cy), R, R)
        a = math.radians(ang)
        p.setPen(QPen(qcol(C.PRI), 1.4))
        p.drawLine(QPointF(cx, cy), QPointF(cx + math.cos(a) * R, cy - math.sin(a) * R))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(C.WHITE)))
        p.drawEllipse(QPointF(cx, cy), 2.5, 2.5)
        y = cy + R + 14
        p.setFont(tech_font(13, QFont.Weight.Bold, spacing=4))
        p.setPen(QPen(qcol(C.PRI)))
        p.drawText(QRectF(0, y, W, 18), Qt.AlignmentFlag.AlignCenter, "STANDBY")
        p.setFont(tech_font(12, QFont.Weight.Medium, spacing=0.6))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(8, y + 20, W - 16, max(18, H - y - 20)),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                   | Qt.TextFlag.TextWordWrap, self.text())
        p.end()


class NetRates(QWidget):
    """'↓ 124.8 Mbps        ↑ 31.6 Mbps' under the network graph."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._down, self._up = "--", "--"
        self.setFixedHeight(22)

    def set_rates(self, down: str, up: str) -> None:
        if (down, up) != (self._down, self._up):
            self._down, self._up = down, up
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setFont(num_font(11.5, QFont.Weight.Medium))
        for text, arrow, align in ((self._down, "↓", Qt.AlignmentFlag.AlignLeft),
                                   (self._up, "↑", Qt.AlignmentFlag.AlignRight)):
            p.setPen(QPen(qcol(C.PRI)))
            full = f"{arrow}  {text}"
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(full)
            x = 2 if align == Qt.AlignmentFlag.AlignLeft else W - tw - 2
            p.drawText(QRectF(x, 0, fm.horizontalAdvance(arrow) + 2, H),
                       Qt.AlignmentFlag.AlignVCenter, arrow)
            p.setPen(QPen(qcol(C.TEXT)))
            p.drawText(QRectF(x + fm.horizontalAdvance(arrow + "  "), 0, tw, H),
                       Qt.AlignmentFlag.AlignVCenter, text)
        p.end()


class DataRow(QWidget):
    """KEY ........ value — one fact per row."""

    def __init__(self, key: str, value: str = "--", colour: str | None = None, parent=None):
        super().__init__(parent)
        self._key, self._value, self._colour = key, value, colour
        self.setFixedHeight(20)

    def set_value(self, value: str, colour: str | None = None) -> None:
        if value == self._value and colour == self._colour:
            return
        self._value, self._colour = value, colour
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = self.width(), self.height()
        p.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.2))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        kw = p.fontMetrics().horizontalAdvance(self._key) + 6
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignVCenter, self._key)
        p.setFont(px_font(11, QFont.Weight.Medium, mono=True))
        room = max(10, int(W - kw - 12))
        value = p.fontMetrics().elidedText(self._value, Qt.TextElideMode.ElideRight, room)
        vw = p.fontMetrics().horizontalAdvance(value) + 6
        p.setPen(QPen(qcol(_pal(self._colour) or C.TEXT)))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, value)
        p.setPen(QPen(blend(C.PRI, 0.22), 1, Qt.PenStyle.DotLine))
        if W - vw > kw:
            p.drawLine(QLineF(kw, H / 2 + 3, W - vw, H / 2 + 3))
        p.end()


def paint_icon(p: QPainter, kind: str, r: QRectF, col: QColor) -> None:
    """Line icons drawn with the painter, so they look the same on every OS —
    emoji do not, and a missing glyph is a box."""
    cx, cy = r.center().x(), r.center().y()
    s = min(r.width(), r.height()) / 2
    pen = QPen(col, 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "gear":
        pts = []
        for i in range(32):
            a = math.radians(i * 11.25 - 11.25)
            rad = s * (0.88 if (i % 4) in (1, 2) else 0.62)
            pts.append(QPointF(cx + math.cos(a) * rad, cy + math.sin(a) * rad))
        p.drawPolygon(QPolygonF(pts))
        p.drawEllipse(QPointF(cx, cy), s * 0.26, s * 0.26)
    elif kind == "sliders":
        for i, k in enumerate((0.3, 0.7, 0.45)):
            y = cy - s * 0.55 + i * s * 0.55
            p.drawLine(QLineF(cx - s * 0.8, y, cx + s * 0.8, y))
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(cx - s * 0.8 + k * s * 1.6, y), 2.4, 2.4)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "expand":
        a, b = s * 0.75, s * 0.32
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = cx + sx * a, cy + sy * a
            p.drawLine(QLineF(x, y, x - sx * b, y))
            p.drawLine(QLineF(x, y, x, y - sy * b))
    elif kind in ("mic", "mic_off"):
        path = QPainterPath()
        path.addRoundedRect(QRectF(cx - s * 0.28, cy - s * 0.85, s * 0.56, s * 1.05), s * 0.28, s * 0.28)
        p.drawPath(path)
        p.drawArc(QRectF(cx - s * 0.55, cy - s * 0.55, s * 1.1, s * 1.0), 200 * 16, 140 * 16)
        p.drawLine(QLineF(cx, cy + s * 0.45, cx, cy + s * 0.85))
        if kind == "mic_off":
            p.drawLine(QLineF(cx - s * 0.8, cy - s * 0.8, cx + s * 0.8, cy + s * 0.8))
    elif kind == "stop":
        p.drawRect(QRectF(cx - s * 0.45, cy - s * 0.45, s * 0.9, s * 0.9))
    elif kind == "send":
        p.drawPolygon(QPolygonF([QPointF(cx - s * 0.6, cy - s * 0.7), QPointF(cx + s * 0.75, cy),
                                 QPointF(cx - s * 0.6, cy + s * 0.7), QPointF(cx - s * 0.3, cy)]))
    elif kind == "plus":
        p.drawLine(QLineF(cx - s * 0.6, cy, cx + s * 0.6, cy))
        p.drawLine(QLineF(cx, cy - s * 0.6, cx, cy + s * 0.6))
    elif kind == "close":
        p.drawLine(QLineF(cx - s * 0.5, cy - s * 0.5, cx + s * 0.5, cy + s * 0.5))
        p.drawLine(QLineF(cx + s * 0.5, cy - s * 0.5, cx - s * 0.5, cy + s * 0.5))
    elif kind == "sound":
        p.drawPolygon(QPolygonF([QPointF(cx - s * 0.8, cy - s * 0.3), QPointF(cx - s * 0.4, cy - s * 0.3),
                                 QPointF(cx, cy - s * 0.7), QPointF(cx, cy + s * 0.7),
                                 QPointF(cx - s * 0.4, cy + s * 0.3), QPointF(cx - s * 0.8, cy + s * 0.3)]))
        p.drawArc(QRectF(cx - s * 0.3, cy - s * 0.5, s * 0.8, s * 1.0), -60 * 16, 120 * 16)


class IconButton(QPushButton):
    """A painted button: chamfered frame, a line icon, and optional words.

    setText/text are kept so code that labels a button keeps working; the
    words are painted, never drawn by Qt's own button style."""

    def __init__(self, kind: str, size: int = 32, text: str = "", colour: str | None = None,
                 parent=None):
        super().__init__(parent)
        self._kind, self._label, self._colour = kind, str(text or ""), colour
        self._compact = not text
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if self._compact:
            self.setFixedSize(size, size)
        else:
            self.setFixedHeight(size)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_look(self, kind: str | None = None, text: str | None = None,
                 colour: str | None = None) -> None:
        if kind is not None:
            self._kind = kind
        if text is not None:
            self._label = str(text)
        self._colour = colour
        self.update()

    def setText(self, text) -> None:          # noqa: N802 - Qt naming
        self._label = str(text or "")
        self.update()

    def text(self) -> str:
        return self._label

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        col = qcol(_pal(self._colour) or C.PRI)
        if not self.isEnabled():
            col = qcol(C.TEXT_DIM)
        hot = self.underMouse() or self.isChecked() or self.isDown()
        p.setBrush(QBrush(blend(col, 0.20 if self.isDown() else 0.15 if hot else 0.06)))
        p.setPen(QPen(blend(col, 0.8 if hot else 0.42), 1))
        rad = (H - 1) / 2 if self._compact else 10.0
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), rad, rad)
        if self._compact:
            paint_icon(p, self._kind, QRectF(W * 0.26, H * 0.26, W * 0.48, H * 0.48), col)
        else:
            paint_icon(p, self._kind, QRectF(11, (H - 15) / 2, 15, 15), col)
            p.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.6))
            p.setPen(QPen(col))
            room = max(10, W - 44)
            p.drawText(QRectF(34, 0, room, H), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self._label, Qt.TextElideMode.ElideRight, room))
        p.end()


class TechButton(QPushButton):
    """A drawer button drawn as a HUD control: icon tile, spaced lettering, a
    chevron, and a lit edge that says its state.

    Code that styles buttons with btn_css(kind) keeps working: btn_css tags its
    stylesheet with the kind, and this class reads that tag instead of letting
    Qt draw the button. Leading emoji/glyphs in the label are replaced by a
    matching line icon so the set looks like one family."""

    _ICONS = (
        ("api key", "key"), ("remote", "remote"), ("shortcut", "desktop"), ("desktop", "desktop"),
        ("auto-start", "power"), ("autostart", "power"), ("customi", "person"),
        ("audio", "headphones"), ("memory", "chip"), ("plugin settings", "sliders"),
        ("plugin", "puzzle"), ("engine", "bolt"), ("provider", "bolt"),
        ("fullscreen", "expand"), ("brief", "sun"), ("wake", "wave"),
        ("push-to-talk", "mic"), ("hud", "target"), ("crimson", "diamond"),
        ("sleep", "moon"), ("voice", "wave"), ("api key", "key"),
    )

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._kind = "dim"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(40)
        super().setStyleSheet("QPushButton { background: transparent; border: none; }")

    def setStyleSheet(self, css: str) -> None:          # noqa: N802 - Qt naming
        m = re.search(r"/\*kind:(\w+)\*/", css or "")
        self._kind = m.group(1) if m else "dim"
        super().setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.update()

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def _label(self) -> str:
        t = (self.text() or "").replace("&&", "&").strip()
        # drop a leading glyph/emoji token
        while t and not t[0].isalnum():
            t = t[1:].lstrip()
        return t

    def _icon_kind(self, label: str) -> str:
        low = label.lower()
        for key, kind in self._ICONS:
            if key in low:
                return kind
        return "diamond"

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        hot = self.underMouse() or self.isDown()
        kind = self._kind
        acc = qcol({"on": C.GREEN, "primary": C.PRI, "choice": C.PRI}.get(kind, C.PRI))
        r = QRectF(1, 1, W - 2, H - 2)
        rad = 10.0
        g = QLinearGradient(0, 0, W, 0)
        g.setColorAt(0.0, with_alpha(acc, 0.16 if hot else 0.09 if kind in ("on", "primary") else 0.05))
        g.setColorAt(1.0, with_alpha(C.PANEL, 0.6))
        p.setBrush(QBrush(g))
        edge = 0.85 if hot else 0.55 if kind in ("on", "primary", "choice") else 0.22
        p.setPen(QPen(with_alpha(acc, edge), 1.1))
        p.drawRoundedRect(r, rad, rad)
        if hot:
            p.setPen(QPen(with_alpha(acc, 0.18), 5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, rad, rad)
        # lit left edge for active states
        if kind in ("on", "primary") or hot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(acc))
            p.drawRoundedRect(QRectF(1, H * 0.28, 3, H * 0.44), 1.5, 1.5)
        # icon tile
        tile = QRectF(10, (H - 26) / 2, 26, 26)
        p.setBrush(QBrush(with_alpha(acc, 0.12 if kind != "off" else 0.05)))
        p.setPen(QPen(with_alpha(acc, 0.45 if kind != "off" else 0.2), 1))
        p.drawRoundedRect(tile, 7, 7)
        label = self._label()
        icol = acc if kind != "off" else qcol(C.TEXT_DIM)
        self._draw_icon(p, self._icon_kind(label), tile.adjusted(6, 6, -6, -6), icol)
        # text
        tcol = (qcol(C.WHITE) if hot else qcol(C.TEXT_DIM) if kind == "off"
                else acc if kind in ("on", "primary") else qcol("#cfe3f3"))
        if not self.isEnabled():
            tcol = qcol(C.TEXT_DIM)
        p.setFont(tech_font(14, QFont.Weight.Bold, spacing=1.8))
        p.setPen(QPen(tcol))
        room = int(W - 46 - 26)
        p.drawText(QRectF(46, 0, room, H), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(label.upper(), Qt.TextElideMode.ElideRight, room))
        # chevron
        cx = W - 16
        p.setPen(QPen(with_alpha(acc, 0.9 if hot else 0.4), 1.6))
        p.drawLine(QPointF(cx - 3, H / 2 - 4), QPointF(cx + 1, H / 2))
        p.drawLine(QPointF(cx + 1, H / 2), QPointF(cx - 3, H / 2 + 4))
        p.end()

    @staticmethod
    def _draw_icon(p: QPainter, kind: str, r: QRectF, col: QColor) -> None:
        pen = QPen(col, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = r.center().x(), r.center().y()
        s = r.width() / 2
        if kind in ("gear", "sliders", "expand", "mic", "send", "plus", "sound"):
            paint_icon(p, kind, r, col)
        elif kind == "remote":
            p.drawEllipse(QPointF(cx, cy + s * 0.55), 1.6, 1.6)
            for k in (0.55, 1.0):
                p.drawArc(QRectF(cx - s * k, cy + s * 0.55 - s * k, 2 * s * k, 2 * s * k),
                          45 * 16, 90 * 16)
        elif kind == "desktop":
            p.drawRoundedRect(QRectF(r.left(), r.top() + 1, r.width(), r.height() * 0.62), 2, 2)
            p.drawLine(QPointF(cx, r.top() + r.height() * 0.66), QPointF(cx, r.bottom() - 1))
            p.drawLine(QPointF(cx - s * 0.5, r.bottom()), QPointF(cx + s * 0.5, r.bottom()))
        elif kind == "power":
            p.drawArc(QRectF(cx - s * 0.85, cy - s * 0.7, s * 1.7, s * 1.7), 120 * 16, 300 * 16)
            p.drawLine(QPointF(cx, cy - s), QPointF(cx, cy))
        elif kind == "person":
            p.drawEllipse(QPointF(cx, cy - s * 0.4), s * 0.38, s * 0.38)
            p.drawArc(QRectF(cx - s * 0.8, cy + s * 0.1, s * 1.6, s * 1.6), 0, 180 * 16)
        elif kind == "headphones":
            p.drawArc(QRectF(cx - s * 0.85, cy - s * 0.85, s * 1.7, s * 1.7), 0, 180 * 16)
            p.drawRoundedRect(QRectF(cx - s * 0.95, cy, s * 0.45, s * 0.8), 1.5, 1.5)
            p.drawRoundedRect(QRectF(cx + s * 0.5, cy, s * 0.45, s * 0.8), 1.5, 1.5)
        elif kind == "chip":
            p.drawRoundedRect(QRectF(cx - s * 0.6, cy - s * 0.6, s * 1.2, s * 1.2), 2, 2)
            for d in (-0.3, 0.3):
                for x1, y1, x2, y2 in ((cx + d * s, cy - s * 0.6, cx + d * s, cy - s),
                                       (cx + d * s, cy + s * 0.6, cx + d * s, cy + s),
                                       (cx - s * 0.6, cy + d * s, cx - s, cy + d * s),
                                       (cx + s * 0.6, cy + d * s, cx + s, cy + d * s)):
                    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        elif kind == "puzzle":
            p.drawRoundedRect(QRectF(cx - s * 0.75, cy - s * 0.45, s * 1.3, s * 1.3), 2, 2)
            p.drawEllipse(QPointF(cx - s * 0.1, cy - s * 0.65), s * 0.25, s * 0.25)
            p.drawEllipse(QPointF(cx + s * 0.75, cy + s * 0.2), s * 0.25, s * 0.25)
        elif kind == "bolt":
            path = QPainterPath(QPointF(cx + s * 0.2, cy - s))
            path.lineTo(cx - s * 0.5, cy + s * 0.1)
            path.lineTo(cx + s * 0.05, cy + s * 0.1)
            path.lineTo(cx - s * 0.2, cy + s)
            path.lineTo(cx + s * 0.55, cy - s * 0.15)
            path.lineTo(cx, cy - s * 0.15)
            path.closeSubpath()
            p.drawPath(path)
        elif kind == "sun":
            p.drawEllipse(QPointF(cx, cy), s * 0.4, s * 0.4)
            for i in range(8):
                a = math.radians(i * 45)
                p.drawLine(QPointF(cx + math.cos(a) * s * 0.65, cy + math.sin(a) * s * 0.65),
                           QPointF(cx + math.cos(a) * s * 0.95, cy + math.sin(a) * s * 0.95))
        elif kind == "wave":
            for i, h in enumerate((0.3, 0.7, 1.0, 0.6, 0.35)):
                x = r.left() + i * r.width() / 4
                p.drawLine(QPointF(x, cy - s * h), QPointF(x, cy + s * h))
        elif kind == "target":
            p.drawEllipse(QPointF(cx, cy), s * 0.9, s * 0.9)
            p.drawEllipse(QPointF(cx, cy), s * 0.4, s * 0.4)
            p.drawLine(QPointF(cx - s, cy), QPointF(cx - s * 0.55, cy))
            p.drawLine(QPointF(cx + s * 0.55, cy), QPointF(cx + s, cy))
        elif kind == "key":
            p.drawEllipse(QPointF(cx - s * 0.45, cy), s * 0.42, s * 0.42)
            p.drawLine(QPointF(cx - s * 0.03, cy), QPointF(cx + s, cy))
            p.drawLine(QPointF(cx + s * 0.65, cy), QPointF(cx + s * 0.65, cy + s * 0.38))
            p.drawLine(QPointF(cx + s * 0.95, cy), QPointF(cx + s * 0.95, cy + s * 0.32))
        elif kind == "moon":
            p.drawArc(QRectF(cx - s * 0.8, cy - s * 0.8, s * 1.6, s * 1.6), 60 * 16, 240 * 16)
        else:  # diamond
            path = QPainterPath(QPointF(cx, cy - s))
            path.lineTo(cx + s * 0.8, cy)
            path.lineTo(cx, cy + s)
            path.lineTo(cx - s * 0.8, cy)
            path.closeSubpath()
            p.drawPath(path)
            p.drawEllipse(QPointF(cx, cy), 1.4, 1.4)


class ArcLogo(QWidget):
    """The small arc-reactor mark at the left of the header."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 34)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx = cy = 17
        g = QRadialGradient(cx, cy, 16)
        g.setColorAt(0, with_alpha(C.PRI, 0.55))
        g.setColorAt(1, with_alpha(C.PRI, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(cx, cy), 16, 16)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(C.PRI), 1.6))
        p.drawEllipse(QPointF(cx, cy), 13, 13)
        p.setPen(QPen(blend(C.PRI, 0.7), 2.2))
        for i in range(10):
            a = math.radians(i * 36 + 90)
            p.drawLine(QLineF(cx + math.cos(a) * 7.5, cy + math.sin(a) * 7.5,
                              cx + math.cos(a) * 10.5, cy + math.sin(a) * 10.5))
        p.setBrush(QBrush(qcol(C.WHITE)))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawEllipse(QPointF(cx, cy), 4, 4)
        p.end()


class StateChip(QWidget):
    """What the assistant is doing, as a rounded pill in the header:
    "Listening", or "Processing · Drafting Email 4s" while a tool runs, with a
    status light and a sweep along the bottom edge while busy."""

    _DOT = {"LISTENING": "GREEN", "SPEAKING": "PRI", "THINKING": "ACC2",
            "PROCESSING": "ACC2", "MUTED": "MUTED_C"}
    _WORD = {"LISTENING": "Listening", "SPEAKING": "Speaking", "THINKING": "Processing",
             "PROCESSING": "Processing", "MUTED": "Muted", "SLEEPING": "Sleeping",
             "INITIALISING": "Starting up"}
    _TOOLS = {
        "email": "Drafting Email", "send_message": "Sending Message",
        "web_search": "Searching the Web", "skydive": "Operating Computer",
        "computer_control": "Operating Computer", "open_app": "Opening App",
        "browser_control": "Using Browser", "screen_process": "Looking at Screen",
        "dev_agent": "Writing Code", "code_helper": "Writing Code",
        "file_processor": "Reading File", "file_controller": "Managing Files",
        "weather_report": "Checking Weather", "reminder": "Setting Reminder",
        "youtube_video": "Finding Video", "run_as_admin": "Admin Task",
        "contacts": "Contacts", "flight_finder": "Finding Flights",
        "background_tasks": "Background Task", "computer_settings": "Changing Settings",
    }
    _BUSY = ("THINKING", "PROCESSING", "SPEAKING")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "INITIALISING"
        self._activity = ""
        self._act_since = 0.0
        self._t0 = time.monotonic()
        self.crimson = False
        self.setFixedSize(360, 44)
        self._anim = QTimer(self)
        self._anim.setInterval(33)
        self._anim.timeout.connect(self.update)
        self._anim.start()

    def set_state(self, state: str) -> None:
        state = str(state or "").upper()
        if state != self._state:
            self._state = state
            self.update()

    def set_activity(self, text: str) -> None:
        text = str(text or "").strip().lower()
        if text != self._activity:
            self._activity = text
            self._act_since = time.monotonic()
            self.update()

    def _text(self) -> str:
        word = self._WORD.get(self._state, self._state.title())
        if self.crimson and self._state == "LISTENING" and not self._activity:
            return "Crimson Protocol · Engaged"
        if not self._activity:
            return word
        act = self._TOOLS.get(self._activity, self._activity.replace("_", " ").title())
        secs = time.monotonic() - self._act_since
        return f"{'Processing' if self._state != 'SPEAKING' else word} · {act}" + (
            f"  {secs:.0f}s" if secs >= 3 else "")

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        now = time.monotonic() - self._t0
        busy = self._state in self._BUSY or bool(self._activity)
        dot = qcol(getattr(C, self._DOT.get(self._state, "PRI")))
        if self._activity:
            dot = qcol(C.GREEN)
        if self.crimson:
            dot = qcol(C.PRI)
            busy = True
        r = QRectF(1.5, 1.5, W - 3, H - 3)
        rad = r.height() / 2
        p.setBrush(QBrush(with_alpha(C.PANEL2, 0.9)))
        p.setPen(QPen(with_alpha(C.PRI, 0.14), 5))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(with_alpha(C.PRI, 0.75), 1.3))
        p.drawRoundedRect(r, rad, rad)

        pulse = (math.sin(now * (5.0 if busy else 2.0)) + 1) / 2
        dc = QPointF(26, H / 2)
        g = QRadialGradient(dc, 11)
        g.setColorAt(0, with_alpha(dot, 0.5 + 0.4 * pulse))
        g.setColorAt(1, with_alpha(dot, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(dc, 11, 11)
        p.setBrush(QBrush(dot))
        p.drawEllipse(dc, 5, 5)

        p.setFont(tech_font(17, QFont.Weight.DemiBold, spacing=1.0))
        p.setPen(QPen(qcol(C.WHITE)))
        text = self._text()
        room = int(W - 50 - 18)
        p.drawText(QRectF(46, 0, room, H), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room))

        # bright underline beneath the pill, sweeping while busy
        if busy:
            span = W * 0.3
            pos = ((now * 0.8) % 1.0) * (W + span) - span
            lg = QLinearGradient(pos, 0, pos + span, 0)
        else:
            lg = QLinearGradient(W * 0.25, 0, W * 0.75, 0)
        lg.setColorAt(0.0, with_alpha(C.PRI, 0.0))
        lg.setColorAt(0.5, with_alpha(C.PRI, 0.95))
        lg.setColorAt(1.0, with_alpha(C.PRI, 0.0))
        p.setPen(QPen(QBrush(lg), 2))
        p.drawLine(QLineF(rad, H - 1.5, W - rad, H - 1.5))
        p.end()


class HeaderBar(QWidget):
    """The header's ground: a stepped hairline that runs under the wordmark,
    climbs to meet the status pill, and steps back down under the clock."""

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        chip = self.findChild(StateChip)
        title = getattr(self, "title_widget", None)
        clock = getattr(self, "clock_widget", None)
        mid_y = chip.geometry().center().y() + 2 if chip else H * 0.55
        low_y = H - 3
        t_end = (title.geometry().right() + 40) if title else W * 0.25
        c_beg = (clock.geometry().left() - 30) if clock else W * 0.8
        c_l = chip.geometry().left() - 18 if chip else W * 0.4
        c_r = chip.geometry().right() + 18 if chip else W * 0.6
        path = QPainterPath(QPointF(0, low_y))
        path.lineTo(t_end, low_y)
        path.lineTo(t_end + (low_y - mid_y), mid_y)
        path.lineTo(c_l, mid_y)
        right = QPainterPath(QPointF(c_r, mid_y))
        right.lineTo(c_beg - (low_y - mid_y), mid_y)
        right.lineTo(c_beg, low_y)
        right.lineTo(W, low_y)
        for pth in (path, right):
            p.setPen(QPen(with_alpha(C.PRI, 0.18), 4))
            p.drawPath(pth)
            p.setPen(QPen(with_alpha(C.PRI, 0.75), 1.2))
            p.drawPath(pth)
        p.end()


class StatusStrip(QWidget):
    """The footer: status dots with labels on the left, one line on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self._items: list[tuple[str, str]] = []
        self._right = ""

    def set_items(self, items) -> None:
        items = [(str(a), str(b)) for a, b in items]
        if items != self._items:
            self._items = items
            self.update()

    def set_right(self, text: str) -> None:
        self._right = str(text or "")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), blend(C.PRI, 0.03))
        p.setPen(QPen(blend(C.PRI, 0.2), 1))
        p.drawLine(QLineF(0, 0.5, W, 0.5))
        p.setFont(px_font(9.5, QFont.Weight.DemiBold, spacing=1.4))
        fm = p.fontMetrics()
        right_w = fm.horizontalAdvance(self._right) + 14
        x = 14.0
        for label, colour in self._items:
            w = fm.horizontalAdvance(label)
            if x + w + 11 > W - right_w - 10:
                break
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(_pal(colour) or C.PRI)))
            p.drawEllipse(QPointF(x + 3, H / 2), 2.6, 2.6)
            p.setPen(QPen(qcol(C.TEXT_MED)))
            p.drawText(QRectF(x + 11, 0, w + 4, H), Qt.AlignmentFlag.AlignVCenter, label)
            x += w + 34
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(0, 0, W - 14, H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   self._right)
        p.end()


def _pal(colour):
    """A palette name ("GREEN") or a hex value ("#00ff88") -> a hex value.
    Names are resolved at paint time, so they follow a live re-theme."""
    if isinstance(colour, str) and colour and not colour.startswith("#"):
        return getattr(C, colour, None)
    return colour


class CommandFrame(QWidget):
    """The rounded field the command line sits in. Lights up while the line
    has focus, and accepts a dropped file or folder (handed to `on_drop`)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(56)
        self.setAcceptDrops(True)
        self.on_drop = None
        self._drag = False
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus)

    def _on_focus(self, *_a):
        try:
            self.update()
        except RuntimeError:        # the C++ object is already gone at shutdown
            pass

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag = True
            self.update()

    def dragLeaveEvent(self, e):
        self._drag = False
        self.update()

    def dropEvent(self, e):
        self._drag = False
        self.update()
        urls = e.mimeData().urls()
        if urls and self.on_drop:
            self.on_drop(urls[0].toLocalFile())

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        fw = QApplication.focusWidget()
        focus = (fw is not None and self.isAncestorOf(fw)) or self._drag
        r = QRectF(1.5, 1.5, W - 3, H - 3)
        rad = 14.0
        p.setBrush(QBrush(with_alpha(C.PANEL2, 0.92)))
        if focus:
            p.setPen(QPen(with_alpha(C.PRI, 0.18), 5))
            p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(with_alpha(C.PRI, 0.85 if focus else 0.35), 1.1))
        p.drawRoundedRect(r, rad, rad)
        pen = QPen(qcol(C.PRI), 2)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        arm = 16.0
        x0, y0, x1, y1 = 1.5, 1.5, W - 1.5, H - 1.5
        for (cx, cy, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            path = QPainterPath(QPointF(cx, cy + sy * (rad + arm * 0.5)))
            path.lineTo(cx, cy + sy * rad)
            path.quadTo(QPointF(cx, cy), QPointF(cx + sx * rad, cy))
            path.lineTo(cx + sx * (rad + arm), cy)
            p.setPen(pen)
            p.drawPath(path)
        p.end()


class MicOrb(IconButton):
    """The big round microphone button: a glowing ring that breathes while the
    mic is live and turns red with a slash when muted."""

    def __init__(self, size: int = 64, parent=None):
        super().__init__("mic", size, "", None, parent)
        self._t0 = time.monotonic()
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self.update)
        self._tmr.start(50)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        muted = self._kind == "mic_off"
        col = qcol(C.MUTED_C if muted else C.PRI)
        t = time.monotonic() - self._t0
        pulse = 0.5 + 0.5 * math.sin(t * 2.4)
        hot = self.underMouse() or self.isDown()
        c = QPointF(W / 2, H / 2)
        r = min(W, H) / 2 - 5
        g = QRadialGradient(c, r + 5)
        g.setColorAt(0.6, with_alpha(col, 0.0))
        g.setColorAt(0.85, with_alpha(col, 0.22 + (0 if muted else 0.18 * pulse)))
        g.setColorAt(1.0, with_alpha(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, r + 5, r + 5)
        p.setBrush(QBrush(with_alpha(C.PANEL2, 0.95)))
        p.setPen(QPen(with_alpha(col, 0.35 if not hot else 0.6), 1.2))
        p.drawEllipse(c, r, r)
        p.setPen(QPen(with_alpha(col, 0.25), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, r - 5, r - 5)
        # orbiting arcs and a tick ring
        rr = r + 1
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(2):
            start = (t * (70 if not muted else 0) + k * 180) % 360
            pen = QPen(with_alpha(col, 0.95), 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr),
                      int(start * 16), int(55 * 16))
        for i in range(24):
            a = math.radians(i * 15 - t * 12)
            r1, r2 = r - 9, r - 12
            p.setPen(QPen(with_alpha(col, 0.35), 1))
            p.drawLine(QPointF(c.x() + math.cos(a) * r1, c.y() + math.sin(a) * r1),
                       QPointF(c.x() + math.cos(a) * r2, c.y() + math.sin(a) * r2))
        icon_col = qcol(C.WHITE) if not muted else col
        paint_icon(p, "mic_off" if muted else "mic",
                   QRectF(W * 0.32, H * 0.30, W * 0.36, H * 0.40), icon_col)
        p.end()


class RoutineRow(QWidget):
    """One routine in the ROUTINES list: the name, when it next happens, and an
    on/off switch at the right. The switch turns it on or off; anywhere else on
    the row shows the routine in the content panel."""

    clicked = pyqtSignal(str)
    toggled = pyqtSignal(str, bool)
    SWITCH_W = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._routine: dict | None = None

    def set_routine(self, routine: dict | None) -> None:
        self._routine = routine
        self.update()

    def mousePressEvent(self, e):
        r = self._routine
        if not r or e.button() != Qt.MouseButton.LeftButton:
            return
        if e.position().x() >= self.width() - self.SWITCH_W - 6:
            self.toggled.emit(r["id"], not r.get("enabled"))
        else:
            self.clicked.emit(r["id"])

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        r = self._routine
        p = QPainter(self)
        if not p.isActive() or not r:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W = self.width()
        on = bool(r.get("enabled"))
        col = qcol(C.GREEN if on else C.TEXT_DIM)
        if self.underMouse():
            p.fillRect(self.rect(), blend(C.PRI, 0.08))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(5, 11), 3, 3)

        sx = W - self.SWITCH_W
        p.setPen(QPen(blend(col, 0.75 if on else 0.45), 1))
        p.setBrush(QBrush(blend(col, 0.22 if on else 0.05)))
        p.drawRoundedRect(QRectF(sx + 0.5, 4.5, self.SWITCH_W - 1, 13), 6.5, 6.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QRectF(sx + self.SWITCH_W - 12 if on else sx + 3, 7, 9, 8))

        p.setFont(px_font(11, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE if on else C.TEXT_DIM)))
        room = max(10, int(W - 14 - self.SWITCH_W - 8))
        p.drawText(QRectF(14, 1, room, 20), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(r.get("name") or "", Qt.TextElideMode.ElideRight, room))

        p.setFont(px_font(10))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(14, 21, W - 14, 16), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(r.get("_when") or "", Qt.TextElideMode.ElideRight, int(W - 14)))
        p.end()


class TaskRow(QWidget):
    """One background task in the TASKS panel: a status dot, the title, how much
    of its budget it has used, and the last thing it reported. Click to see it."""

    clicked = pyqtSignal(str)
    _COLOURS = {"running": "PRI", "queued": "TEXT_DIM", "scheduled": "ACC2",
                "waiting_quota": "ACC", "done": "GREEN", "failed": "RED", "cancelled": "TEXT_DIM"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._task: dict | None = None

    def set_task(self, task: dict | None) -> None:
        self._task = task
        self.update()

    def mousePressEvent(self, e):
        if self._task and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._task["id"])

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def _state_text(self, t: dict) -> str:
        s = t["status"]
        used = t["used"]["seconds"] / 60
        if s == "running":
            return f"{used:.0f}/{t['budget']['minutes']}m"
        if s == "scheduled":
            return time.strftime("%H:%M", time.localtime(t.get("not_before") or 0))
        return {"waiting_quota": "WAIT", "queued": "QUEUED", "done": "DONE",
                "failed": "FAILED", "cancelled": "STOPPED"}.get(s, s.upper())

    def paintEvent(self, _):
        t = self._task
        p = QPainter(self)
        if not p.isActive() or not t:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        col = qcol(getattr(C, self._COLOURS.get(t["status"], "PRI")))
        if self.underMouse():
            p.fillRect(self.rect(), blend(C.PRI, 0.08))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(5, 10), 3, 3)

        p.setFont(px_font(10, mono=True))
        state = self._state_text(t)
        sw = p.fontMetrics().horizontalAdvance(state) + 4
        p.setPen(QPen(col))
        p.drawText(QRectF(W - sw, 1, sw, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, state)

        p.setFont(px_font(11, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE)))
        room = max(10, int(W - 16 - sw - 6))
        p.drawText(QRectF(14, 1, room, 18), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(t.get("title") or "", Qt.TextElideMode.ElideRight, room))

        budget = max(1.0, t["budget"]["minutes"] * 60.0)
        frac = 1.0 if t["status"] == "done" else min(1.0, t["used"]["seconds"] / budget)
        p.fillRect(QRectF(14, 22, W - 14, 3), blend(C.PRI, 0.12))
        if frac > 0:
            p.fillRect(QRectF(14, 22, (W - 14) * frac, 3), col)

        last = ""
        for ev in reversed(t.get("events") or []):
            if ev.get("kind") in ("progress", "tool", "note", "finding") or t["status"] in ("failed", "waiting_quota"):
                last = ev.get("text") or ""
                break
        p.setFont(px_font(10))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(14, 27, W - 14, 16), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(last, Qt.TextElideMode.ElideRight, int(W - 14)))
        p.end()
