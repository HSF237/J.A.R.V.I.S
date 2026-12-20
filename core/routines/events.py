"""
core/routines/events.py — event trigger evaluator for RoutineEngine.

Supports lightweight local event triggers without extra dependencies:
  - battery_low      {"type": "event", "event": "battery_low", "threshold": 20, "cooldown": 900}
  - charging         {"type": "event", "event": "charging", "value": "plugged"|"unplugged"|"any"}
  - app_started      {"type": "event", "event": "app_started", "match": "code"}
  - folder_changed   {"type": "event", "event": "folder_changed", "path": "..."}
  - network_changed  {"type": "event", "event": "network_changed"}

Transition-based: the first observation records a baseline and never fires
spuriously. Each event routine enforces a cooldown (default 60 s, or 900 s for
battery_low). Pure helpers allow deterministic unit testing with a fake snapshot.
"""
from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path
from typing import Callable

EVENT_TYPES = ("battery_low", "charging", "app_started", "folder_changed", "network_changed")


def validate_trigger(trigger: dict) -> dict:
    """Validate and normalize an event trigger dict; raises ValueError on bad input."""
    ev = str(trigger.get("event") or "").strip().lower()
    if ev not in EVENT_TYPES:
        raise ValueError(f"event must be one of: {', '.join(EVENT_TYPES)}")
    default_cd = 900 if ev == "battery_low" else 60
    cd = max(10, int(trigger.get("cooldown") or default_cd))
    out: dict = {"type": "event", "event": ev, "cooldown": cd}
    if ev == "battery_low":
        thr = int(trigger.get("threshold") or 20)
        if not 5 <= thr <= 95:
            raise ValueError("battery_low threshold must be between 5 and 95")
        out["threshold"] = thr
    elif ev == "charging":
        val = str(trigger.get("value") or "any").strip().lower()
        if val not in ("plugged", "unplugged", "any"):
            raise ValueError("charging value must be 'plugged', 'unplugged', or 'any'")
        out["value"] = val
    elif ev == "app_started":
        match = str(trigger.get("match") or "").strip()
        if not match:
            raise ValueError("app_started requires 'match' (process name substring)")
        out["match"] = match[:80]
    elif ev == "folder_changed":
        raw_path = str(trigger.get("path") or "").strip()
        if not raw_path:
            raise ValueError("folder_changed requires 'path'")
        out["path"] = raw_path
    return out


def describe_trigger(trigger: dict) -> str:
    ev = trigger.get("event", "")
    if ev == "battery_low":
        return f"when battery drops to ≤{trigger.get('threshold', 20)}% unplugged"
    if ev == "charging":
        v = trigger.get("value", "any")
        if v == "any":
            return "when charger is plugged in or unplugged"
        return f"when charger is {v}"
    if ev == "app_started":
        return f"when app '{trigger.get('match', '')}' starts"
    if ev == "folder_changed":
        return f"when folder '{Path(trigger.get('path', '')).name or trigger.get('path', '')}' changes"
    if ev == "network_changed":
        return "when the local network/IP changes"
    return f"on event '{ev}'"


def _local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return ""


def _folder_sig(path_str: str) -> tuple[int, int]:
    """(entry_count, max_mtime_ns) for top-level entries — cheap & stdlib only."""
    p = Path(path_str).expanduser()
    if not p.exists() or not p.is_dir():
        return (0, 0)
    count = 0
    latest = 0
    try:
        with os.scandir(p) as it:
            for entry in it:
                count += 1
                try:
                    mt = entry.stat(follow_symlinks=False).st_mtime_ns
                    if mt > latest:
                        latest = mt
                except OSError:
                    pass
    except OSError:
        return (0, 0)
    return (count, latest)


def collect_snapshot(folder_paths: set[str] | None = None, need_procs: bool = False) -> dict:
    """Gather current system signals cheaply. Missing optional deps degrade cleanly."""
    snap: dict = {
        "battery_percent": None,
        "plugged": None,
        "procs": set(),
        "folders": {},
        "ip": _local_ip(),
    }
    try:
        import psutil
        batt = psutil.sensors_battery()
        if batt is not None:
            snap["battery_percent"] = float(batt.percent)
            snap["plugged"] = bool(batt.power_plugged)
        if need_procs:
            names = set()
            for proc in psutil.process_iter(["name"]):
                n = (proc.info.get("name") or "").strip().lower()
                if n:
                    names.add(n)
            snap["procs"] = names
    except Exception:
        pass
    for fp in (folder_paths or set()):
        snap["folders"][fp] = _folder_sig(fp)
    return snap


class EventMonitor:
    """Tracks previous observations and decides which event routines fired."""

    def __init__(self, snapshot_fn: Callable[..., dict] | None = None, mono=time.monotonic):
        self._snapshot_fn = snapshot_fn or collect_snapshot
        self._mono = mono
        self._lock = threading.Lock()
        self._state: dict[str, object] = {}
        self._last_fire: dict[str, float] = {}

    def _can_fire(self, rid: str, cooldown: float, now: float) -> bool:
        last = self._last_fire.get(rid)
        if last is not None and now - last < cooldown:
            return False
        self._last_fire[rid] = now
        return True

    def check(self, routines: list[dict]) -> list[dict]:
        """Return enabled event routines whose trigger transitioned since last call."""
        ev_routines = [
            r for r in routines
            if r.get("enabled") and (r.get("trigger") or {}).get("type") == "event"
        ]
        if not ev_routines:
            return []
        folder_paths = {
            r["trigger"]["path"]
            for r in ev_routines
            if r["trigger"].get("event") == "folder_changed" and r["trigger"].get("path")
        }
        need_procs = any(r["trigger"].get("event") == "app_started" for r in ev_routines)
        snap = self._snapshot_fn(folder_paths=folder_paths, need_procs=need_procs)
        now = self._mono()
        fired: list[dict] = []

        with self._lock:
            for r in ev_routines:
                rid = r["id"]
                trig = r["trigger"]
                ev = trig.get("event")
                cd = float(trig.get("cooldown") or 60)
                should = False

                if ev == "battery_low":
                    pct = snap.get("battery_percent")
                    plugged = snap.get("plugged")
                    if pct is None:
                        continue
                    is_low = (pct <= float(trig.get("threshold", 20))) and (not plugged)
                    prev = self._state.get(rid)
                    self._state[rid] = is_low
                    if prev is False and is_low:
                        should = True

                elif ev == "charging":
                    plugged = snap.get("plugged")
                    if plugged is None:
                        continue
                    prev = self._state.get(rid)
                    self._state[rid] = plugged
                    if prev is not None and prev != plugged:
                        want = trig.get("value", "any")
                        if (want == "any"
                                or (want == "plugged" and plugged)
                                or (want == "unplugged" and not plugged)):
                            should = True

                elif ev == "app_started":
                    needle = str(trig.get("match") or "").lower()
                    present = any(needle in p for p in (snap.get("procs") or set()))
                    prev = self._state.get(rid)
                    self._state[rid] = present
                    if prev is False and present:
                        should = True

                elif ev == "folder_changed":
                    path = trig.get("path", "")
                    sig = (snap.get("folders") or {}).get(path)
                    if sig is None:
                        continue
                    prev = self._state.get(rid)
                    self._state[rid] = sig
                    if prev is not None and prev != sig:
                        should = True

                elif ev == "network_changed":
                    ip = snap.get("ip", "")
                    prev = self._state.get(rid)
                    self._state[rid] = ip
                    if prev is not None and prev != ip and ip:
                        should = True

                if should and self._can_fire(rid, cd, now):
                    fired.append(r)

        return fired
