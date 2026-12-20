"""
core/sound_cues.py — synthesized sci-fi UI chimes (numpy + optional sounddevice).

Zero external audio files; generates short sine-harmonic envelopes on demand and
plays them on a daemon thread. Respects an in-memory mute flag and silently
no-ops when numpy/sounddevice or an audio output is unavailable.
"""
from __future__ import annotations

import threading
from typing import Optional

# (frequencies_hz, duration_s, gain)
CUES: dict[str, list[tuple[float, float, float]]] = {
    "wake":       [(520.0, 0.06, 0.10), (780.0, 0.09, 0.10)],
    "confirm":    [(660.0, 0.07, 0.12), (880.0, 0.07, 0.10)],
    "focus_done": [(523.25, 0.12, 0.12), (659.25, 0.12, 0.12), (783.99, 0.22, 0.12)],
    "crimson":    [(220.0, 0.12, 0.14), (185.0, 0.16, 0.14), (146.8, 0.22, 0.14)],
    "failover":   [(440.0, 0.06, 0.10), (330.0, 0.08, 0.10)],
    "mode":       [(480.0, 0.06, 0.09), (640.0, 0.08, 0.09)],
    "error":      [(240.0, 0.12, 0.12), (190.0, 0.15, 0.12)],
}

_muted = False
_lock = threading.Lock()


def set_muted(muted: bool) -> None:
    global _muted
    with _lock:
        _muted = bool(muted)


def is_muted() -> bool:
    with _lock:
        return _muted


def synthesize(name: str, sample_rate: int = 24000) -> Optional[list[float]]:
    """Return mono float samples in [-1, 1] for `name`, or None if unknown."""
    spec = CUES.get(name)
    if not spec:
        return None
    try:
        import numpy as np
        chunks = []
        for freq, dur, gain in spec:
            n = max(1, int(sample_rate * dur))
            t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
            # Soft attack/decay envelope eliminates speaker clicks.
            env = np.minimum(1.0, t / 0.01) * np.exp(-3.2 * (t / max(dur, 1e-3)))
            wave = (np.sin(2.0 * np.pi * freq * t) + 0.25 * np.sin(4.0 * np.pi * freq * t))
            chunks.append((wave * env * gain).astype(np.float32))
        return np.concatenate(chunks)
    except Exception:
        import math
        out: list[float] = []
        for freq, dur, gain in spec:
            n = max(1, int(sample_rate * dur))
            for i in range(n):
                t = i / sample_rate
                env = min(1.0, t / 0.01) * math.exp(-3.2 * (t / max(dur, 1e-3)))
                val = math.sin(2.0 * math.pi * freq * t) + 0.25 * math.sin(4.0 * math.pi * freq * t)
                out.append(float(val * env * gain))
        return out


def play(name: str, sample_rate: int = 24000) -> bool:
    """Fire-and-forget cue playback. Returns True if queued."""
    if is_muted() or name not in CUES:
        return False

    def _run():
        try:
            import sounddevice as sd
            samples = synthesize(name, sample_rate=sample_rate)
            if samples is None:
                return
            sd.play(samples, samplerate=sample_rate, blocking=True)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name=f"cue-{name}").start()
    return True
