"""
core/meeting.py — Meeting Mode session tracker & action-item extractor.

Tracks timestamped notes during a meeting, extracts decisions and action items
(rule-based so it works offline; optional LLM enhancement by callers), and saves
clean Markdown summaries to `memory/meetings/` (git-ignored). Also maps common
desktop apps to suggested J.A.R.V.I.S. macro pairings.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
MEETINGS_DIR = _ROOT / "memory" / "meetings"

APP_MACRO_HINTS: dict[str, list[str]] = {
    "code": ["Switch to Architect mode", "Open Clipboard Vault", "Run Repo Pulse"],
    "zoom": ["Start Meeting Mode", "Mute non-critical alerts"],
    "teams": ["Start Meeting Mode", "Mute non-critical alerts"],
    "discord": ["Check mic mute status [F4]"],
    "obsidian": ["Index notes into Second Brain", "Open Daily Journal"],
}


def extract_action_items(notes: list[str]) -> tuple[list[str], list[str]]:
    """Return (decisions, action_items) using simple deterministic heuristics."""
    decisions: list[str] = []
    actions: list[str] = []
    for raw in notes:
        line = " ".join(str(raw or "").split())
        low = line.lower()
        if not line:
            continue
        if re.search(r"\b(decided|agreed|approved|decision:|finalized)\b", low):
            decisions.append(line)
        if re.search(r"\b(todo|action:|will |need to |follow up|send |email |schedule |fix )\b", low):
            actions.append(line)
    return decisions, actions


def macro_hints_for_app(process_name: str) -> list[str]:
    low = (process_name or "").lower()
    for key, hints in APP_MACRO_HINTS.items():
        if key in low:
            return list(hints)
    return []


class MeetingManager:
    def __init__(self, out_dir: Path | None = None):
        self.out_dir = out_dir or MEETINGS_DIR
        self._lock = threading.Lock()
        self._active = False
        self._title = ""
        self._started = ""
        self._notes: list[str] = []

    def start(self, title: str = "Meeting") -> dict:
        with self._lock:
            self._active = True
            self._title = " ".join(str(title or "Meeting").split())[:60]
            self._started = datetime.now().isoformat(timespec="seconds")
            self._notes = []
            return self._status_locked()

    def add_note(self, text: str) -> dict:
        clean = " ".join(str(text or "").split())
        if not clean:
            return self.status()
        with self._lock:
            if not self._active:
                self._active = True
                self._title = "Quick Meeting"
                self._started = datetime.now().isoformat(timespec="seconds")
                self._notes = []
            stamp = datetime.now().strftime("%H:%M")
            self._notes.append(f"[{stamp}] {clean}")
            return self._status_locked()

    def stop(self) -> dict:
        with self._lock:
            title = self._title or "Meeting"
            started = self._started or datetime.now().isoformat(timespec="seconds")
            notes = list(self._notes)
            self._active = False
            self._title = ""
            self._started = ""
            self._notes = []
        decisions, actions = extract_action_items(notes)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:32] or "meeting"
        fname = f"{started[:10]}_{slug}.md"
        out = self.out_dir / fname
        lines = [
            f"# {title}",
            f"_Started: {started}_",
            "",
            "## Notes",
        ] + ([f"- {n}" for n in notes] or ["- (none)"])
        lines += ["", "## Decisions"] + ([f"- {d}" for d in decisions] or ["- (none)"])
        lines += ["", "## Action Items"] + ([f"- [ ] {a}" for a in actions] or ["- (none)"])
        md = "\n".join(lines) + "\n"
        out.write_text(md, encoding="utf-8")
        return {
            "title": title,
            "file": str(out),
            "note_count": len(notes),
            "decisions": decisions,
            "action_items": actions,
            "markdown": md,
        }

    def _status_locked(self) -> dict:
        return {
            "active": self._active,
            "title": self._title,
            "started": self._started,
            "note_count": len(self._notes),
        }

    def status(self) -> dict:
        with self._lock:
            return self._status_locked()


_mgr = MeetingManager()


def manager() -> MeetingManager:
    return _mgr
