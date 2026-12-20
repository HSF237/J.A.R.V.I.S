"""
core/macro_recorder.py — Skydive Macro Recorder (records steps into PlaybookStore).

Records explicit steps (`focus`, `click`, `type`, `key`, `wait`) in memory and
saves them cleanly through `core.playbooks.PlaybookStore` (which automatically
redacts secrets, tokens, and passwords).
"""
from __future__ import annotations

import threading
import time

from core.playbooks import PlaybookStore, sanitize_steps


class MacroRecorder:
    def __init__(self, store: PlaybookStore | None = None):
        self._store = store or PlaybookStore()
        self._lock = threading.Lock()
        self._recording = False
        self._name = ""
        self._steps: list[dict] = []
        self._started_at = 0.0

    def start(self, name: str) -> dict:
        clean = " ".join(str(name or "").split())[:50]
        if not clean:
            raise ValueError("macro needs a name")
        with self._lock:
            self._recording = True
            self._name = clean
            self._steps = []
            self._started_at = time.monotonic()
            return self._status_locked()

    def add_step(self, step: dict) -> dict:
        if not isinstance(step, dict) or not step:
            raise ValueError("step must be a non-empty object")
        with self._lock:
            if not self._recording:
                raise RuntimeError("no macro recording in progress")
            self._steps.append(sanitize_steps([step])[0])
            return self._status_locked()

    def stop_and_save(self, description: str = "") -> dict:
        with self._lock:
            if not self._recording:
                raise RuntimeError("no macro recording in progress")
            name = self._name
            steps = list(self._steps)
            self._recording = False
            self._name = ""
            self._steps = []
        if not steps:
            raise ValueError("cannot save an empty macro")
        return self._store.save(name, steps, description=description)

    def discard(self) -> None:
        with self._lock:
            self._recording = False
            self._name = ""
            self._steps = []

    def _status_locked(self) -> dict:
        return {
            "recording": self._recording,
            "name": self._name,
            "step_count": len(self._steps),
        }

    def status(self) -> dict:
        with self._lock:
            return self._status_locked()


_default = MacroRecorder()


def recorder() -> MacroRecorder:
    return _default
