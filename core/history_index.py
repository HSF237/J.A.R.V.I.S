"""
core/history_index.py — Append-only episodic conversation log & search.

Stores turns in `memory/episodic_log.jsonl` (git-ignored) so Jarvis can answer
"what did we discuss about Docker last week?". Pure stdlib, thread-safe.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG = _ROOT / "memory" / "episodic_log.jsonl"
_lock = threading.Lock()


class EpisodicLog:
    def __init__(self, path: Path | None = None):
        self.path = path or DEFAULT_LOG

    def record(self, speaker: str, text: str, topic: str = "") -> None:
        clean = " ".join(str(text or "").split())[:1500]
        if not clean:
            return
        entry = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "speaker": str(speaker or "user")[:20],
            "topic": str(topic or "")[:40],
            "text": clean,
        }
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q_terms = [t for t in str(query or "").lower().split() if len(t) >= 2]
        if not q_terms or not self.path.exists():
            return []
        hits: list[tuple[int, dict]] = []
        with _lock:
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                hay = f"{entry.get('topic', '')} {entry.get('text', '')}".lower()
                score = sum(1 for t in q_terms if t in hay)
                if score:
                    hits.append((score, entry))
        hits.sort(key=lambda pair: (pair[0], pair[1].get("at", "")), reverse=True)
        return [h[1] for h in hits[:limit]]
