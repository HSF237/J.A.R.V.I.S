"""
core/offline.py — Connectivity probe & Offline Survival Mode advisor.

Uses a lightweight TCP probe (no HTTP bloat, no data sent) to track online vs
offline transitions and recommends switching `providers/` to local Whisper,
Ollama/LM Studio, and Piper when offline.
"""
from __future__ import annotations

import socket
import threading
from typing import Callable


def probe_internet(hosts: tuple[tuple[str, int], ...] = (("1.1.1.1", 53), ("8.8.8.8", 53)),
                   timeout: float = 2.0) -> bool:
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class OfflineMonitor:
    def __init__(self, probe_fn: Callable[[], bool] | None = None):
        self._probe = probe_fn or probe_internet
        self._lock = threading.Lock()
        self._online: bool | None = None
        self._manual_offline = False

    def set_manual_offline(self, on: bool) -> None:
        with self._lock:
            self._manual_offline = bool(on)

    def check(self) -> dict:
        with self._lock:
            manual = self._manual_offline
        online = False if manual else bool(self._probe())
        with self._lock:
            prev = self._online
            self._online = online
            changed = (prev is not None and prev != online)
        return {
            "online": online,
            "manual_offline": manual,
            "changed": changed,
            "recommended_engine": "gemini_live" if online else "local_pipeline (Whisper + Ollama + Piper)",
        }
