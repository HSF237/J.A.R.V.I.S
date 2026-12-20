"""
actions/diagnostics.py — voice/tool wrapper for core/diagnostics.py.

Auto-discovered by core/action_loader.py via the module-level TOOL dict.
Runs safely on a worker thread; never touches Qt widgets directly.
"""
from __future__ import annotations

from core import diagnostics, outcome


def run_check(parameters: dict, player=None) -> str:
    live = bool((parameters or {}).get("live", False))
    try:
        report = diagnostics.run_diagnostics(live=live)
        text = diagnostics.format_report(report)
        if player is not None:
            try:
                player.show_content("DIAGNOSTICS", text)
                player.write_log(
                    f"SYS: Diagnostics — {report['ok']} OK, "
                    f"{report['warn']} warn, {report['fail']} fail"
                )
            except Exception:
                pass
        return outcome.done(
            "diagnostics",
            summary=diagnostics.summary_speech(report),
            ok=report["ok"],
            warn=report["warn"],
            fail=report["fail"],
        )
    except Exception as e:
        return outcome.failed("diagnostics", str(e))


TOOL = {
    "name": "diagnostics",
    "description": (
        "Run a self-diagnostic health check on JARVIS: Python environment, packages, "
        "API key pool health, config integrity, audio devices, WhatsApp/Skydive "
        "readiness, plugins, agents, contacts count, and RAM/disk headroom. "
        "Set live=true to also ping enabled API keys (consumes no quota)."
    ),
    "brief": "Self-diagnostic health check for keys, audio, plugins, and system readiness.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "live": {
                "type": "BOOLEAN",
                "description": "If true, also test enabled API keys online (uses no quota).",
            }
        },
    },
    "handler": run_check,
}
