"""
core/latency.py — Lightweight latency & reliability telemetry ring buffer.

Tracks durations and success/error counts by provider/key label (NEVER raw API
keys!) or tool name. Thread-safe, zero external dependencies.
"""
from __future__ import annotations

import hashlib
import threading
import time
from collections import deque
from typing import Optional


def safe_id(label_or_secret: str) -> str:
    """Short non-reversible hash for grouping API keys without storing secrets."""
    raw = (label_or_secret or "").encode("utf-8", errors="ignore")
    return hashlib.sha256(raw).hexdigest()[:8]


class LatencyTracker:
    def __init__(self, max_samples: int = 50):
        self._max = max(5, int(max_samples))
        self._lock = threading.Lock()
        self._samples: dict[str, deque[tuple[float, bool]]] = {}

    def record(self, bucket: str, ms: float, ok: bool = True) -> None:
        key = str(bucket or "unknown")[:64]
        val = max(0.0, float(ms))
        with self._lock:
            dq = self._samples.get(key)
            if dq is None:
                dq = deque(maxlen=self._max)
                self._samples[key] = dq
            dq.append((val, bool(ok)))

    def stats(self, bucket: str | None = None) -> dict:
        with self._lock:
            keys = [bucket] if bucket is not None else list(self._samples.keys())
            out = {}
            for k in keys:
                dq = self._samples.get(k)
                if not dq:
                    continue
                vals = [v for v, _ in dq]
                ok_count = sum(1 for _, ok in dq if ok)
                out[k] = {
                    "count": len(vals),
                    "avg_ms": round(sum(vals) / len(vals), 1),
                    "min_ms": round(min(vals), 1),
                    "max_ms": round(max(vals), 1),
                    "ok_rate": round(ok_count / len(vals), 3),
                }
            return out

    def fastest(self, candidates: list[str]) -> Optional[str]:
        """Return candidate with lowest avg_ms (prefers >=50% ok_rate)."""
        st = self.stats()
        scored = []
        for c in candidates:
            row = st.get(c)
            if row and row["ok_rate"] >= 0.5:
                scored.append((row["avg_ms"], c))
        if not scored:
            return candidates[0] if candidates else None
        scored.sort()
        return scored[0][1]

    def summary_line(self, limit: int = 3) -> str:
        st = self.stats()
        if not st:
            return "No latency samples yet"
        ordered = sorted(st.items(), key=lambda kv: kv[1]["avg_ms"])[:limit]
        return " · ".join(f"{k}: {v['avg_ms']:.0f}ms" for k, v in ordered)


_global = LatencyTracker()


def tracker() -> LatencyTracker:
    return _global


def measure(bucket: str):
    """Context manager recording elapsed wall time in ms for `bucket`."""
    class _Timer:
        def __enter__(self):
            self._t0 = time.monotonic()
            return self

        def __exit__(self, exc_type, _exc, _tb):
            ms = (time.monotonic() - self._t0) * 1000.0
            _global.record(bucket, ms, ok=(exc_type is None))
            return False

    return _Timer()
