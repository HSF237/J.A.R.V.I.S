"""
core/focus.py — Focus / Deep Work Protocol session engine (Pomodoro timer).

Tracks focus & break phases, persists completed sessions to
`memory/focus_stats.json` (git-ignored), and exposes thread-safe snapshots for
the HUD, Command Palette, voice tool, and Phone Dashboard.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STATS = _ROOT / "memory" / "focus_stats.json"


def _fmt_mmss(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60:02d}:{s % 60:02d}"


class FocusManager:
    def __init__(self, stats_path: Path | None = None, mono=time.monotonic, clock=time.time):
        self._stats_path = stats_path or _DEFAULT_STATS
        self._mono = mono
        self._clock = clock
        self._lock = threading.Lock()
        self._phase = "idle"          # "idle" | "focus" | "break"
        self._label = ""
        self._focus_secs = 25 * 60.0
        self._break_secs = 5 * 60.0
        self._end_mono = 0.0
        self._paused_left: Optional[float] = None
        self._listeners: list[Callable[[str, str], None]] = []

    def on_phase_change(self, cb: Callable[[str, str], None]) -> None:
        with self._lock:
            self._listeners.append(cb)

    def _emit(self, phase: str, label: str) -> None:
        with self._lock:
            cbs = list(self._listeners)
        for cb in cbs:
            try:
                cb(phase, label)
            except Exception as e:
                print(f"[Focus] listener error: {e}")

    def _load_stats(self) -> dict:
        if not self._stats_path.exists():
            return {"sessions": [], "total_minutes": 0}
        try:
            data = json.loads(self._stats_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("sessions", [])
                data.setdefault("total_minutes", 0)
                return data
        except Exception:
            pass
        return {"sessions": [], "total_minutes": 0}

    def _record_session(self, label: str, minutes: int) -> None:
        try:
            stats = self._load_stats()
            stats["sessions"].append({
                "label": label,
                "minutes": minutes,
                "at": datetime.fromtimestamp(self._clock()).isoformat(timespec="seconds"),
            })
            stats["sessions"] = stats["sessions"][-200:]
            stats["total_minutes"] = int(stats.get("total_minutes", 0)) + int(minutes)
            self._stats_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._stats_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(stats, indent=2), encoding="utf-8")
            tmp.replace(self._stats_path)
        except Exception as e:
            print(f"[Focus] could not save stats: {e}")

    def start(self, minutes: int = 25, break_minutes: int = 5, label: str = "Deep Work") -> dict:
        mins = max(1, min(180, int(minutes or 25)))
        bmins = max(0, min(60, int(break_minutes if break_minutes is not None else 5)))
        clean_label = " ".join(str(label or "Deep Work").split())[:50]
        with self._lock:
            self._phase = "focus"
            self._label = clean_label
            self._focus_secs = mins * 60.0
            self._break_secs = bmins * 60.0
            self._paused_left = None
            self._end_mono = self._mono() + self._focus_secs
        self._emit("focus", clean_label)
        return self.status()

    def pause(self) -> dict:
        with self._lock:
            if self._phase == "idle" or self._paused_left is not None:
                return self._status_locked()
            self._paused_left = max(0.0, self._end_mono - self._mono())
            return self._status_locked()

    def resume(self) -> dict:
        with self._lock:
            if self._phase == "idle" or self._paused_left is None:
                return self._status_locked()
            self._end_mono = self._mono() + self._paused_left
            self._paused_left = None
            return self._status_locked()

    def stop(self) -> dict:
        with self._lock:
            label = self._label
            self._phase = "idle"
            self._label = ""
            self._paused_left = None
            self._end_mono = 0.0
        self._emit("idle", label)
        return self.status()

    def tick(self) -> Optional[str]:
        """Advance timer if a phase ended. Returns transition event name or None."""
        transition = None
        record: Optional[tuple[str, int]] = None
        label = ""
        with self._lock:
            if self._phase == "idle" or self._paused_left is not None:
                return None
            if self._mono() < self._end_mono:
                return None
            label = self._label
            if self._phase == "focus":
                record = (label, max(1, int(round(self._focus_secs / 60.0))))
                if self._break_secs > 0:
                    self._phase = "break"
                    self._end_mono = self._mono() + self._break_secs
                    transition = "break"
                else:
                    self._phase = "idle"
                    self._label = ""
                    transition = "complete"
            elif self._phase == "break":
                self._phase = "idle"
                self._label = ""
                transition = "break_done"
        if record:
            self._record_session(*record)
        if transition:
            self._emit(self._phase, label)
        return transition

    def _status_locked(self) -> dict:
        if self._phase == "idle":
            return {"active": False, "phase": "idle", "paused": False,
                    "label": "", "remaining_s": 0, "remaining": "00:00"}
        rem = (self._paused_left if self._paused_left is not None
               else max(0.0, self._end_mono - self._mono()))
        return {
            "active": True,
            "phase": self._phase,
            "paused": self._paused_left is not None,
            "label": self._label,
            "remaining_s": int(round(rem)),
            "remaining": _fmt_mmss(rem),
        }

    def status(self) -> dict:
        self.tick()
        with self._lock:
            return self._status_locked()

    def stats(self) -> dict:
        s = self._load_stats()
        today = datetime.fromtimestamp(self._clock()).strftime("%Y-%m-%d")
        sessions = s.get("sessions", [])
        today_mins = sum(int(x.get("minutes", 0)) for x in sessions if str(x.get("at", "")).startswith(today))
        return {
            "total_sessions": len(sessions),
            "total_minutes": int(s.get("total_minutes", 0)),
            "today_minutes": today_mins,
            "recent": sessions[-5:],
        }


_singleton: Optional[FocusManager] = None
_singleton_lock = threading.Lock()


def manager() -> FocusManager:
    global _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = FocusManager()
        return _singleton
