"""
core/keypool.py — several API keys per provider, with instant failover.

Keys live in config/api_keys.json under "key_pool":

    {"gemini": [{"label": "Main", "key": "AIza…", "enabled": true}, …],
     "openai": [{"label": "Work", "key": "sk-…",  "enabled": true}, …]}

`active(p)` is the key to use right now. When a call comes back "out of
quota", the caller reports it with `note_quota(p, key)`: that key is rested
and the next usable key is returned AT ONCE, so the same request is retried
on it without the user noticing. A refused key (`note_invalid`) is set aside
for the session. Resting keys come back by themselves when their time is up.

Rest times: a first 429 rests the key ~65 s (per-minute limits); a key that
429s again within 10 minutes is rested for an hour (daily limits). An OpenAI
"insufficient_quota" (no credit) rests it for 12 hours.

For Gemini, the first enabled key is also mirrored into "gemini_api_key" so
everything that reads the single key keeps working.

Thread-safe; nothing here raises.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

PROVIDERS = ("gemini", "openai")
_lock = threading.Lock()
_rest: dict[str, float] = {}         # key -> monotonic time it may be used again
_strikes: dict[str, float] = {}      # key -> time of its last quota error
_bad: set[str] = set()               # refused keys (this session)
_cursor: dict[str, str] = {}         # provider -> key currently in use
_listeners: list[Callable[[str, str, str], None]] = []   # (provider, old_label, new_label)


# ── storage ──────────────────────────────────────────────────────────────────

def _cfg() -> dict:
    try:
        from memory.config_manager import load_api_keys
        return load_api_keys() or {}
    except Exception:
        return {}


def entries(provider: str) -> list[dict]:
    """All stored keys for a provider (enabled or not), in priority order."""
    pool = _cfg().get("key_pool") or {}
    out = []
    for e in pool.get(provider) or []:
        if isinstance(e, dict) and str(e.get("key") or "").strip():
            out.append({"label": str(e.get("label") or "").strip(),
                        "key": str(e["key"]).strip(),
                        "enabled": bool(e.get("enabled", True))})
    if provider == "gemini" and not out:
        legacy = str(_cfg().get("gemini_api_key") or "").strip()
        if legacy:
            out.append({"label": "Main", "key": legacy, "enabled": True})
    return out


def save(provider: str, items: list[dict]) -> None:
    """Replace a provider's list (order = priority)."""
    try:
        from memory.config_manager import update_config
        pool = dict(_cfg().get("key_pool") or {})
        clean = [{"label": str(i.get("label") or f"Key {n + 1}")[:40],
                  "key": str(i.get("key") or "").strip(),
                  "enabled": bool(i.get("enabled", True))}
                 for n, i in enumerate(items) if str(i.get("key") or "").strip()]
        pool[provider] = clean
        fields = {"key_pool": pool}
        if provider == "gemini":
            first = next((i["key"] for i in clean if i["enabled"]), "")
            if first:
                fields["gemini_api_key"] = first
                # Adding Gemini keys undoes an earlier "run without a key".
                fields["local_only"] = False
        update_config(**fields)
        with _lock:
            _cursor.pop(provider, None)
        if provider == "gemini":
            try:
                from core import gemini as _g
                _g.api_key(refresh=True)
            except Exception:
                pass
    except Exception as e:
        print(f"[KeyPool] could not save: {e}")


def has_pool(provider: str) -> bool:
    return len([e for e in entries(provider) if e["enabled"]]) > 1 or \
        bool((_cfg().get("key_pool") or {}).get(provider))


# ── selection ────────────────────────────────────────────────────────────────

def _usable(keys: list[dict]) -> list[str]:
    now = time.monotonic()
    return [e["key"] for e in keys
            if e["enabled"] and e["key"] not in _bad and _rest.get(e["key"], 0) <= now]


def active(provider: str) -> str:
    """The key to use now: current usable key, or fastest healthy key when
    latency telemetry exists (falling back to priority order). If every key is
    resting, return the one that comes back soonest."""
    keys = entries(provider)
    if not keys:
        return ""
    with _lock:
        usable = _usable(keys)
        cur = _cursor.get(provider)
        if cur in usable:
            return cur
        if usable:
            pick = _pick_fastest(provider, usable)
            _cursor[provider] = pick
            return pick
        pool = [e["key"] for e in keys if e["enabled"] and e["key"] not in _bad] or \
               [e["key"] for e in keys if e["enabled"]]
        if not pool:
            return ""
        best = min(pool, key=lambda k: _rest.get(k, 0))
        _cursor[provider] = best
        return best


def _latency_bucket(provider: str, key: str) -> str:
    from core import latency
    return f"{provider}:{latency.safe_id(key)}"


def record_latency(provider: str, key: str, ms: float, ok: bool = True) -> None:
    """Record a non-secret latency sample for `key` (uses short SHA-256 id)."""
    if not key:
        return
    try:
        from core import latency
        latency.tracker().record(_latency_bucket(provider, key), ms, ok=ok)
    except Exception:
        pass


def key_latency(provider: str, key: str) -> dict | None:
    """Return {count, avg_ms, min_ms, max_ms, ok_rate} for `key`, or None."""
    if not key:
        return None
    try:
        from core import latency
        return latency.tracker().stats(_latency_bucket(provider, key)).get(
            _latency_bucket(provider, key)
        )
    except Exception:
        return None


def _pick_fastest(provider: str, usable: list[str]) -> str:
    """Prefer lowest avg_ms among healthy keys; keep priority order if unmeasured."""
    if len(usable) <= 1:
        return usable[0]
    try:
        from core import latency
        tr = latency.tracker()
        buckets = {_latency_bucket(provider, k): k for k in usable}
        st = tr.stats()
        if not any(b in st for b in buckets):
            return usable[0]
        # Fall back to priority order for unmeasured keys only when none are fast & healthy.
        best_bucket = tr.fastest(list(buckets.keys()))
        return buckets.get(best_bucket, usable[0])
    except Exception:
        return usable[0]


def label_of(provider: str, key: str) -> str:
    for n, e in enumerate(entries(provider)):
        if e["key"] == key:
            return e["label"] or f"Key {n + 1}"
    return "key"


def _switch(provider: str, old: str) -> str:
    new = active(provider)
    if new and new != old:
        ol, nl = label_of(provider, old), label_of(provider, new)
        print(f"[KeyPool] {provider}: '{ol}' resting — switched to '{nl}'")
        for cb in list(_listeners):
            try:
                cb(provider, ol, nl)
            except Exception:
                pass
    return new


def note_quota(provider: str, key: str, err: str = "") -> str:
    """`key` hit a limit. Rest it and return the key to retry with now
    ('' or the same key when there is no other usable key)."""
    if not key:
        return ""
    now = time.monotonic()
    low = (err or "").lower()
    with _lock:
        if "insufficient_quota" in low or "billing" in low:
            secs = 12 * 3600
        elif now - _strikes.get(key, -1e9) < 600:
            secs = 3600                              # again soon: a daily cap
        else:
            secs = 65                                # per-minute cap
        _strikes[key] = now
        _rest[key] = now + secs
        if _cursor.get(provider) == key:
            _cursor.pop(provider, None)
    return _switch(provider, key)


def note_invalid(provider: str, key: str) -> str:
    """`key` was refused outright. Set it aside and return the next one."""
    if not key:
        return ""
    with _lock:
        _bad.add(key)
        if _cursor.get(provider) == key:
            _cursor.pop(provider, None)
    return _switch(provider, key)


def status(provider: str, key: str) -> str:
    """'ACTIVE', 'READY', 'RESTING 42s', 'INVALID' or 'OFF' — for the panel."""
    now = time.monotonic()
    with _lock:
        if key in _bad:
            return "INVALID"
        until = _rest.get(key, 0)
        cur = _cursor.get(provider)
    for e in entries(provider):
        if e["key"] == key and not e["enabled"]:
            return "OFF"
    if until > now:
        left = int(until - now)
        return f"RESTING {left // 60}m" if left >= 120 else f"RESTING {left}s"
    if key == (cur or active(provider)):
        return "ACTIVE"
    return "READY"


def on_switch(cb: Callable[[str, str, str], None]) -> None:
    _listeners.append(cb)


def forget_session_state(key: Optional[str] = None) -> None:
    with _lock:
        if key is None:
            _rest.clear(); _strikes.clear(); _bad.clear(); _cursor.clear()
        else:
            _rest.pop(key, None); _strikes.pop(key, None); _bad.discard(key)


# ── testing a key (for the panel) ────────────────────────────────────────────

def test(provider: str, key: str, timeout: float = 12.0) -> tuple[bool, str]:
    """(ok, short message). Lists models — costs no quota."""
    try:
        import httpx
        if provider == "gemini":
            r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models",
                          params={"key": key, "pageSize": 5}, timeout=timeout)
        else:
            r = httpx.get("https://api.openai.com/v1/models",
                          headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        if r.status_code == 200:
            forget_session_state(key)
            return True, "Key works"
        if r.status_code in (400, 401, 403):
            return False, "Key refused"
        if r.status_code == 429:
            return True, "Valid, but at its limit right now"
        return False, f"HTTP {r.status_code}"
    except Exception as e:
        return False, f"No connection ({type(e).__name__})"
