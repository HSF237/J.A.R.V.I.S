"""
core/copilot.py — Screen-Aware Co-Pilot context classifier & action suggester.

Detects what the user is working on from the active window title (cross-platform,
Windows `user32` native or safe empty fallback) and clipboard hint, then returns
3 tailored one-click action suggestions. Never uploads screenshots anywhere.
"""
from __future__ import annotations

import platform
import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ContextSuggestion:
    context: str
    window_title: str
    actions: list[str]
    tip: str


def active_window_title() -> str:
    """Return the foreground window title on Windows, or '' elsewhere."""
    if platform.system() != "Windows":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def classify_context(window_title: str, snippet: str = "") -> ContextSuggestion:
    """Pure context classifier so tests stay deterministic."""
    title = (window_title or "").strip()
    low_t = title.lower()
    low_s = (snippet or "").lower()

    if re.search(r"traceback \(most recent call last\)|exception:|syntaxerror|typeerror|error:", low_s):
        return ContextSuggestion(
            context="code_error",
            window_title=title,
            actions=["Explain traceback root cause", "Propose minimal fix & test", "Save snippet to Clipboard Vault"],
            tip="Detected error output in context — ready to diagnose.",
        )
    if any(k in low_t for k in ("visual studio code", "vs code", "pycharm", "intellij", "cursor", "neovim", "github desktop")):
        return ContextSuggestion(
            context="code_editor",
            window_title=title,
            actions=["Run Repo Pulse review", "Draft atomic commit message", "Start 25m Deep Work block"],
            tip="Coding session detected — Architect mode pairs well here.",
        )
    if any(k in low_t for k in ("powershell", "windows terminal", "command prompt", "bash", "wsl", "terminal")):
        return ContextSuggestion(
            context="terminal",
            window_title=title,
            actions=["Check J.A.R.V.I.S. diagnostics", "Run Repo Pulse status", "Save command to Clipboard Vault"],
            tip="Terminal active — keep risky commands behind confirmation.",
        )
    if any(k in low_t for k in ("youtube", "vlc", "netflix", "spotify", "mpv")):
        return ContextSuggestion(
            context="media_lecture",
            window_title=title,
            actions=["Turn topic into HUD quiz", "Take quick study notes", "Start Focus timer afterwards"],
            tip="Media window active — switch to Study Coach for active recall.",
        )
    if any(k in low_t for k in (".pdf", "acrobat", "sumatrapdf", "notion", "obsidian", "word", "docs")):
        return ContextSuggestion(
            context="document",
            window_title=title,
            actions=["Index folder into Second Brain", "Generate 5-question quiz", "Add summary to Daily Journal"],
            tip="Reading/notes detected — great moment for Second Brain indexing.",
        )
    if any(k in low_t for k in ("gmail", "outlook", "thunderbird", "mail", "whatsapp", "slack", "teams", "discord")):
        return ContextSuggestion(
            context="messaging",
            window_title=title,
            actions=["Draft concise reply", "Log follow-up in Calendar", "Start Meeting Mode notes"],
            tip="Comms window active — outgoing sends stay confirmation-gated.",
        )
    return ContextSuggestion(
        context="general",
        window_title=title,
        actions=["Check today's Calendar", "Run Self-Diagnostics", "Open Command Palette (Ctrl+K)"],
        tip="General workspace active.",
    )


def inspect_now() -> dict:
    title = active_window_title()
    clip = ""
    try:
        import pyperclip
        clip = str(pyperclip.paste() or "")[:600]
    except Exception:
        pass
    return asdict(classify_context(title, clip))
