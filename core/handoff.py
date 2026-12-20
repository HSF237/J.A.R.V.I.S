"""
core/handoff.py — Two-way PC <-> Phone handoff queue (links, snippets, notes).

Persisted in `memory/handoff.json` (git-ignored). Thread-safe, capped at 50 items.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = _ROOT / "memory" / "handoff.json"
_MAX_ITEMS = 50
_lock = threading.Lock()


class HandoffQueue:
    def __init__(self, path: Path | None = None):
        self.path = path or DEFAULT_PATH

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items[:_MAX_ITEMS], indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def push(self, text: str, source: str = "pc", kind: str = "snippet") -> dict:
        clean = str(text or "").strip()[:4000]
        if not clean:
            raise ValueError("handoff item cannot be empty")
        item = {
            "text": clean,
            "source": "phone" if source == "phone" else "pc",
            "kind": str(kind or "snippet")[:20],
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        with _lock:
            items = self._load()
            items.insert(0, item)
            self._save(items)
        return item

    def list(self, limit: int = 15) -> list[dict]:
        with _lock:
            return self._load()[: max(1, min(_MAX_ITEMS, int(limit)))]

    def clear(self) -> None:
        with _lock:
            self._save([])


_default = HandoffQueue()


def queue() -> HandoffQueue:
    return _default
