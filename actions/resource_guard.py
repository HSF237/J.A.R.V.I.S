"""
actions/resource_guard.py — Inspect RAM/CPU pressure & confirm-gated process close.
"""
from __future__ import annotations

from core import confirm, outcome, resource_guard


def run_guard(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "status").lower()
    try:
        if action == "kill":
            pid = int(p.get("pid") or 0)
            if pid <= 4:
                return outcome.failed("resource_guard", "refusing to terminate system PID")
            import psutil
            proc = psutil.Process(pid)
            name = proc.name()

            def _do_kill() -> str:
                proc.terminate()
                return f"Sent terminate signal to {name} (PID {pid})."

            return confirm.request(
                key="process_kill",
                title=f"Close process {name} (PID {pid})",
                detail=f"Terminate {name} to free memory/CPU.",
                run=_do_kill,
            )

        snap = resource_guard.snapshot(top_n=int(p.get("top_n") or 5))
        lines = [
            f"RAM: {snap['ram_percent']}%   CPU: {snap['cpu_percent']}%   Disk Free: {snap['disk_free_gb']} GB",
            f"Pressure: {'HIGH' if snap['pressure'] else 'normal'}",
            "",
            "Top memory processes:",
        ] + [f"  PID {r['pid']:<7}  {r['ram_mb']:>7.1f} MB  {r['name']}" for r in snap["top_processes"]]
        if player is not None:
            try:
                player.show_content("RESOURCE GUARD", "\n".join(lines))
            except Exception:
                pass
        return outcome.done("resource_guard", **snap)
    except Exception as e:
        return outcome.failed("resource_guard", str(e))


TOOL = {
    "name": "resource_guard",
    "description": (
        "Check RAM, CPU, disk headroom, and top memory-consuming processes. "
        "action='status' inspects safely; action='kill' with pid requests human confirmation."
    ),
    "brief": "RAM/CPU pressure monitor with confirm-gated process close.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "kill"]},
            "pid": {"type": "INTEGER"},
            "top_n": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
    "handler": run_guard,
}
