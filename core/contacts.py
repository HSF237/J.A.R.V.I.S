"""
core/contacts.py — the address book email and messaging resolve names against.

"Send Fahad a message" needs a phone number and "mail Sinan the invoice" needs
an address. Guessing either is how a message reaches the wrong person, so
both tools look the name up here and REFUSE when it is not known, asking the
user to add the person instead.

Stored in memory/contacts.json (git-ignored, see .gitignore) as

    {"fahad": {"name": "Fahad", "phone": "+919876543210",
               "email": "fahad@example.com", "aliases": ["fahu"]}}

Thread-safe; every function returns plain data and never raises.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
import threading
from pathlib import Path
from typing import Optional

_lock = threading.Lock()


def _path() -> Path:
    base = (Path(sys.executable).parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent)
    return base / "memory" / "contacts.json"


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _load() -> dict:
    p = _path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[Contacts] could not read {p}: {e}")
        return {}


def _save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def normalise_phone(raw: str, default_cc: str = "91") -> str:
    """Digits only, with a country code. '98765 43210' → '919876543210'.

    A 10-digit number gets `default_cc` (India by default — change it in
    api_keys.json plugin_config.contacts.default_country_code)."""
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = default_cc + digits[1:]
    elif len(digits) == 10:
        digits = default_cc + digits
    return digits


def default_country_code() -> str:
    try:
        from memory.config_manager import get_plugin_setting
        return str(get_plugin_setting("contacts", "default_country_code", "91") or "91")
    except Exception:
        return "91"


def all_contacts() -> list[dict]:
    with _lock:
        return [dict(v) for v in _load().values()]


def find(name: str) -> Optional[dict]:
    """Exact name or alias first, then a close fuzzy match (≥ 0.85). None if
    nothing is close enough — callers must ask rather than guess."""
    q = _key(name)
    if not q:
        return None
    with _lock:
        data = _load()
    for rec in data.values():
        names = [_key(rec.get("name", ""))] + [_key(a) for a in rec.get("aliases", [])]
        if q in names:
            return dict(rec)
    # first-name match when it is unambiguous ("fahad" → "Fahad Rahman")
    firsts = [r for r in data.values()
              if _key(r.get("name", "")).split(" ")[0] == q]
    if len(firsts) == 1:
        return dict(firsts[0])
    pool = {}
    for rec in data.values():
        for n in [rec.get("name", "")] + list(rec.get("aliases", [])):
            pool[_key(n)] = rec
    best = difflib.get_close_matches(q, list(pool), n=1, cutoff=0.85)
    return dict(pool[best[0]]) if best else None


def upsert(name: str, phone: str = "", email: str = "",
           alias: str = "") -> dict:
    """Add or update a contact; only the fields given are changed."""
    k = _key(name)
    if not k:
        raise ValueError("a contact needs a name")
    with _lock:
        data = _load()
        rec = data.get(k) or {"name": name.strip(), "aliases": []}
        if phone:
            rec["phone"] = normalise_phone(phone, default_country_code())
        if email:
            rec["email"] = email.strip()
        if alias and _key(alias) not in [_key(a) for a in rec.get("aliases", [])]:
            rec.setdefault("aliases", []).append(alias.strip())
        data[k] = rec
        _save(data)
        return dict(rec)


def remove(name: str) -> bool:
    rec = find(name)
    if not rec:
        return False
    with _lock:
        data = _load()
        data.pop(_key(rec.get("name", "")), None)
        _save(data)
    return True
