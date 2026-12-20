"""
core/telegram_bridge.py — Opt-in out-of-home Telegram Bot bridge.

Disabled unless BOTH `telegram_bot_token` and `telegram_allowed_chat_id` are
configured in `config/api_keys.json` (via `memory.config_manager`). Strictly
rejects messages from any chat ID other than the allowlisted owner chat.
Uses `httpx` (already in requirements.txt).
"""
from __future__ import annotations

from typing import Callable, Optional


def is_authorized(chat_id: int | str, allowed_chat_id: int | str) -> bool:
    """Constant-logic exact chat ID match; empty allowlist rejects everything."""
    allowed = str(allowed_chat_id or "").strip()
    incoming = str(chat_id or "").strip()
    if not allowed or not incoming:
        return False
    return incoming == allowed


def handle_command(text: str, *, status_fn: Callable[[], str] | None = None,
                   crimson_fn: Callable[[bool], str] | None = None,
                   focus_fn: Callable[[str], str] | None = None,
                   cmd_fn: Callable[[str], None] | None = None) -> str:
    """Parse an authorized owner message and return a concise reply string."""
    raw = (text or "").strip()
    low = raw.lower()
    if low in ("/start", "/help"):
        return "Commands: /status · /focus · /crimson on|off · /cmd <text>"
    if low == "/status":
        return status_fn() if status_fn else "J.A.R.V.I.S. online."
    if low == "/focus":
        return focus_fn("start") if focus_fn else "Focus manager unavailable."
    if low.startswith("/crimson"):
        on = "off" not in low
        return crimson_fn(on) if crimson_fn else f"Crimson requested: {on}"
    if low.startswith("/cmd "):
        body = raw[5:].strip()
        if not body:
            return "Usage: /cmd <instruction>"
        if cmd_fn:
            cmd_fn(body)
        return f"Queued command: {body[:80]}"
    return "Unknown command. Send /help for options."


def poll_once(token: str, allowed_chat_id: str, offset: Optional[int] = None,
              timeout: float = 10.0, **handlers) -> Optional[int]:
    """Single non-blocking getUpdates cycle; returns next offset."""
    if not token or not allowed_chat_id:
        return offset
    import httpx
    base = f"https://api.telegram.org/bot{token}"
    params = {"timeout": int(timeout)}
    if offset is not None:
        params["offset"] = offset
    with httpx.Client(timeout=timeout + 5.0) as client:
        resp = client.get(f"{base}/getUpdates", params=params)
        data = resp.json()
        if not data.get("ok"):
            return offset
        next_off = offset
        for upd in data.get("result", []):
            uid = int(upd.get("update_id", 0))
            next_off = uid + 1
            msg = upd.get("message") or {}
            chat_id = (msg.get("chat") or {}).get("id", "")
            if not is_authorized(chat_id, allowed_chat_id):
                continue
            reply = handle_command(msg.get("text") or "", **handlers)
            client.post(f"{base}/sendMessage", json={"chat_id": chat_id, "text": reply})
        return next_off
