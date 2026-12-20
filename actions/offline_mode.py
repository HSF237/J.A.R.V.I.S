"""
actions/offline_mode.py — Check connectivity & toggle Offline Survival Mode.
"""
from __future__ import annotations

from core import offline, outcome

_mon = offline.OfflineMonitor()


def run_offline(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "status").lower()
    if action == "enable":
        _mon.set_manual_offline(True)
    elif action == "disable":
        _mon.set_manual_offline(False)
    st = _mon.check()
    if player is not None and (action in ("enable", "disable") or st["changed"]):
        try:
            player.write_log(
                f"SYS: Connectivity — {'ONLINE' if st['online'] else 'OFFLINE SURVIVAL MODE'} "
                f"({st['recommended_engine']})"
            )
        except Exception:
            pass
    return outcome.done("offline_mode", **st)


TOOL = {
    "name": "offline_mode",
    "description": (
        "Check internet connectivity or toggle Offline Survival Mode (recommends "
        "local Whisper + Ollama + Piper pipeline). Actions: status, enable, disable."
    ),
    "brief": "Check connectivity and toggle Offline Survival Mode.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "enable", "disable"]},
        },
        "required": ["action"],
    },
    "handler": run_offline,
}
