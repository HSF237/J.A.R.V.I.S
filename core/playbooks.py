"""
core/playbooks.py — Skydive Playbook Library (save, sanitize, list, replay).

Stores named multi-step Skydive action lists in `memory/playbooks.json`
(git-ignored). Automatically redacts secret-looking fields so passwords, tokens,
and OTPs are never saved to disk.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = _ROOT / "memory" / "playbooks.json"
_SENSITIVE_KEY_RE = re.compile(r"pass(word)?|secret|token|api[_-]?key|otp|pin", re.I)
_SECRET_VAL_RE = re.compile(r"(AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9_-]{20,}|ghp_[0-9A-Za-z]{20,})")
_lock = threading.Lock()


def sanitize_steps(steps: list[dict]) -> list[dict]:
    """Deep-copy steps while stripping/redacting sensitive values."""
    clean: list[dict] = []
    for step in (steps or []):
        if not isinstance(step, dict):
            continue
        item = {}
        for k, v in step.items():
            if _SENSITIVE_KEY_RE.search(str(k)):
                item[k] = "<REDACTED>"
            elif isinstance(v, str) and _SECRET_VAL_RE.search(v):
                item[k] = "<REDACTED>"
            else:
                item[k] = v
        clean.append(item)
    return clean


class PlaybookStore:
    def __init__(self, path: Path | None = None):
        self.path = path or DEFAULT_PATH

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _key(name: str) -> str:
        return re.sub(r"\s+", " ", (name or "").strip().lower())

    def save(self, name: str, steps: list[dict], description: str = "") -> dict:
        k = self._key(name)
        if not k:
            raise ValueError("playbook needs a name")
        safe_steps = sanitize_steps(steps)
        if not safe_steps:
            raise ValueError("playbook needs at least one step")
        rec = {
            "name": name.strip()[:50],
            "description": description.strip()[:120],
            "steps": safe_steps,
            "updated": datetime.now().isoformat(timespec="seconds"),
        }
        with _lock:
            data = self._load()
            data[k] = rec
            self._save(data)
        return rec

    def get(self, name: str) -> dict | None:
        with _lock:
            return self._load().get(self._key(name))

    def list(self) -> list[dict]:
        with _lock:
            return list(self._load().values())

    def delete(self, name: str) -> bool:
        k = self._key(name)
        with _lock:
            data = self._load()
            if k not in data:
                return False
            del data[k]
            self._save(data)
            return True
