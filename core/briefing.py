"""
core/briefing.py — Unified Morning Command Briefing Card generator.

Combines local Calendar events, Focus / Study debrief, Git Repo Pulse,
Diagnostics summary, and active HUD mode into one clean Markdown briefing card.
Zero network calls required; never leaks secrets.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from core import diagnostics, journal, modes

_ROOT = Path(__file__).resolve().parent.parent


def build_command_briefing(target_day: date | None = None, repo_path: Path | None = None,
                           memory_dir: Path | None = None) -> dict:
    day = target_day or date.today()
    debrief = journal.build_daily_debrief(target_day=day, memory_dir=memory_dir)
    week = journal.weekly_summary(7, memory_dir=memory_dir)
    diag = diagnostics.run_diagnostics(live=False)

    git_line = "unavailable"
    try:
        from plugins.git_pulse import inspect_repo
        info = inspect_repo(repo_path or _ROOT, limit=1)
        git_line = (f"branch `{info['branch']}` · {info['staged']} staged · "
                    f"{info['unstaged']} modified · {info['untracked']} untracked")
    except Exception:
        pass

    lines = [
        f"# Morning Command Briefing — {day.isoformat()}",
        f"**Mode:** {modes.current().title}",
        "",
        "## Today",
        f"- **Calendar events:** {len(debrief['events'])}",
        f"- **Focus today / 7d:** {debrief['focus_minutes']} min / {week['focus_minutes']} min",
        f"- **Study quizzes today / 7d:** {debrief['quizzes']} / {week['quizzes']}",
        "",
        "## System & Repo",
        f"- **Diagnostics:** {diag['ok']} OK · {diag['warn']} WARN · {diag['fail']} FAIL",
        f"- **Git:** {git_line}",
    ]
    if debrief["events"]:
        lines += ["", "## Schedule"] + [f"- {ev}" for ev in debrief["events"]]

    return {
        "date": day.isoformat(),
        "events": len(debrief["events"]),
        "focus_minutes": debrief["focus_minutes"],
        "diag_ok": diag["ok"],
        "diag_warn": diag["warn"],
        "diag_fail": diag["fail"],
        "markdown": "\n".join(lines) + "\n",
    }
