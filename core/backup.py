"""
core/backup.py — Password-encrypted backup & restore for personal J.A.R.V.I.S. state.

Uses PBKDF2-HMAC-SHA256 (200,000 rounds) + Fernet authenticated encryption over
an in-memory ZIP archive. Excludes `config/api_keys.json` by default so backups
never leak API credentials unintentionally. Enforces path-traversal protection
on restore.
"""
from __future__ import annotations

import base64
import hashlib
import io
import secrets
import zipfile
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BACKUP_DIR = _ROOT / "memory" / "backups"
_MAGIC = b"JRVBKP1\n"
_ROUNDS = 200_000
_FILES = (
    "memory/long_term.json",
    "memory/contacts.json",
    "memory/routines.json",
    "memory/focus_stats.json",
    "memory/study_stats.json",
    "memory/clipboard_history.json",
    "memory/calendar.ics",
    "memory/playbooks.json",
    "memory/handoff.json",
)
_DIRS = ("memory/journal", "memory/meetings")


def _fernet_for(password: str, salt: bytes):
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(
        hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ROUNDS, dklen=32)
    )
    return Fernet(key)


def create_backup(password: str, out_path: Path | None = None,
                  root: Path | None = None) -> dict:
    if len(str(password or "")) < 6:
        raise ValueError("backup password must be at least 6 characters")
    base = (root or _ROOT).resolve()
    buf = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in _FILES:
            p = base / rel
            if p.is_file():
                zf.write(p, arcname=rel)
                count += 1
        for drel in _DIRS:
            d = base / drel
            if d.is_dir():
                for f in sorted(d.rglob("*")):
                    if f.is_file():
                        zf.write(f, arcname=str(f.relative_to(base)).replace("\\", "/"))
                        count += 1
    salt = secrets.token_bytes(16)
    token = _fernet_for(password, salt).encrypt(buf.getvalue())
    target = out_path or (
        base / "memory" / "backups" / f"jarvis_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jbkp"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_MAGIC + salt + token)
    return {"path": str(target), "files": count, "bytes": target.stat().st_size}


def restore_backup(archive_path: Path, password: str, target_root: Path | None = None) -> dict:
    raw = Path(archive_path).read_bytes()
    if not raw.startswith(_MAGIC) or len(raw) <= len(_MAGIC) + 16:
        raise ValueError("not a valid J.A.R.V.I.S. encrypted backup")
    salt = raw[len(_MAGIC): len(_MAGIC) + 16]
    token = raw[len(_MAGIC) + 16:]
    payload = _fernet_for(password, salt).decrypt(token)
    dest = (target_root or _ROOT).resolve()
    restored = 0
    with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
        for info in zf.infolist():
            member = Path(info.filename)
            if member.is_absolute() or ".." in member.parts:
                raise ValueError(f"unsafe path in backup archive: {info.filename}")
            out = (dest / member).resolve()
            if not str(out).startswith(str(dest)):
                raise ValueError(f"path escape blocked: {info.filename}")
            if info.is_dir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(info))
            restored += 1
    return {"target": str(dest), "files_restored": restored}
