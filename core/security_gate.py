"""
core/security_gate.py — Step-up passphrase / PIN verification for high-risk actions.

Prevents accidental voice confirmations (e.g., TV/YouTube audio) on high-risk
operations by hashing an optional user passphrase with PBKDF2-HMAC-SHA256
(200,000 rounds, per-user random salt) and checking with constant-time compare.
Never stores plaintext passphrases.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FILE = _ROOT / "memory" / "security_gate.json"
_ROUNDS = 200_000


def hash_passphrase(passphrase: str, salt: bytes | None = None) -> dict:
    raw = str(passphrase or "")
    if len(raw) < 4:
        raise ValueError("passphrase must be at least 4 characters")
    s = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), s, _ROUNDS, dklen=32)
    return {
        "algo": "pbkdf2_sha256",
        "rounds": _ROUNDS,
        "salt": base64.b64encode(s).decode("ascii"),
        "hash": base64.b64encode(digest).decode("ascii"),
    }


def verify_passphrase(passphrase: str, record: dict) -> bool:
    try:
        salt = base64.b64decode(record["salt"])
        expected = base64.b64decode(record["hash"])
        rounds = int(record.get("rounds") or _ROUNDS)
        actual = hashlib.pbkdf2_hmac(
            "sha256", str(passphrase or "").encode("utf-8"), salt, rounds, dklen=32
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def configure(passphrase: str, path: Path | None = None) -> None:
    p = path or DEFAULT_FILE
    rec = hash_passphrase(passphrase)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    tmp.replace(p)


def is_configured(path: Path | None = None) -> bool:
    return (path or DEFAULT_FILE).exists()


def check(passphrase: str, path: Path | None = None) -> bool:
    """Returns True if configured and passphrase matches; True if not configured."""
    p = path or DEFAULT_FILE
    if not p.exists():
        return True
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
        return verify_passphrase(passphrase, rec)
    except Exception:
        return False
