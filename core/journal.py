"""
core/journal.py — Auto-Journal & Daily Debrief generator.

Merges Focus sessions, Study Coach quizzes, local Calendar events, and manual
notes into Markdown files in `memory/journal/YYYY-MM-DD.md` (git-ignored).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
MEMORY_DIR = _ROOT / "memory"
JOURNAL_DIR = MEMORY_DIR / "journal"


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def build_daily_debrief(target_day: date | None = None, memory_dir: Path | None = None) -> dict:
    """Gather today's real local activity metrics without leaking secrets."""
    day = target_day or date.today()
    iso = day.isoformat()
    mem = memory_dir or MEMORY_DIR

    focus_data = _read_json(mem / "focus_stats.json", {})
    focus_sessions = [
        s for s in (focus_data.get("sessions") or [])
        if str(s.get("at", "")).startswith(iso)
    ]
    focus_mins = sum(int(s.get("minutes", 0)) for s in focus_sessions)

    study_data = _read_json(mem / "study_stats.json", {})
    quizzes = [
        q for q in (study_data.get("quizzes") or [])
        if str(q.get("at", "")).startswith(iso)
    ]
    quiz_qs = sum(int(q.get("count", 0)) for q in quizzes)

    clip_data = _read_json(mem / "clipboard_history.json", [])
    pinned_clips = sum(1 for x in clip_data if isinstance(x, dict) and x.get("pinned"))

    events_today = []
    ics_path = mem / "calendar.ics"
    if ics_path.exists():
        try:
            from plugins.calendar_ics import load_all_events
            events_today = [e["title"] for e in load_all_events([ics_path]) if e["start"].date() == day]
        except Exception:
            pass

    lines = [
        f"# Daily Debrief — {iso}",
        "",
        f"- **Focus blocks:** {len(focus_sessions)} session(s), **{focus_mins} min**",
        f"- **Study quizzes:** {len(quizzes)} quiz(zes), **{quiz_qs} question(s)**",
        f"- **Calendar events:** {len(events_today)}",
        f"- **Pinned clipboard snippets:** {pinned_clips}",
    ]
    if events_today:
        lines += ["", "## Events"] + [f"- {t}" for t in events_today]
    if focus_sessions:
        lines += ["", "## Focus Log"] + [f"- {s.get('label', 'Deep Work')} ({s.get('minutes', 0)} min)" for s in focus_sessions]
    if quizzes:
        lines += ["", "## Study Log"] + [f"- {q.get('topic', 'Quiz')} ({q.get('count', 0)} Qs)" for q in quizzes]

    return {
        "date": iso,
        "focus_sessions": len(focus_sessions),
        "focus_minutes": focus_mins,
        "quizzes": len(quizzes),
        "quiz_questions": quiz_qs,
        "events": events_today,
        "markdown": "\n".join(lines) + "\n",
    }


def write_debrief(target_day: date | None = None, note: str = "",
                  memory_dir: Path | None = None) -> Path:
    mem = memory_dir or MEMORY_DIR
    jdir = mem / "journal"
    jdir.mkdir(parents=True, exist_ok=True)
    info = build_daily_debrief(target_day=target_day, memory_dir=mem)
    out = jdir / f"{info['date']}.md"
    body = info["markdown"]
    if note.strip():
        stamp = datetime.now().strftime("%H:%M")
        body += f"\n## Notes\n- [{stamp}] {note.strip()}\n"
    if out.exists():
        # Preserve prior manual notes section when refreshing stats.
        old = out.read_text(encoding="utf-8", errors="replace")
        if "## Notes" in old and not note.strip():
            body += "\n" + old[old.index("## Notes"):]
        elif "## Notes" in old and note.strip():
            prior = old[old.index("## Notes"):].rstrip()
            stamp = datetime.now().strftime("%H:%M")
            body = info["markdown"] + "\n" + prior + f"\n- [{stamp}] {note.strip()}\n"
    out.write_text(body, encoding="utf-8")
    return out


def weekly_summary(days: int = 7, memory_dir: Path | None = None) -> dict:
    today = date.today()
    total_focus = 0
    total_quizzes = 0
    total_events = 0
    for i in range(max(1, min(31, days))):
        info = build_daily_debrief(today - timedelta(days=i), memory_dir=memory_dir)
        total_focus += info["focus_minutes"]
        total_quizzes += info["quizzes"]
        total_events += len(info["events"])
    return {
        "days": days,
        "focus_minutes": total_focus,
        "quizzes": total_quizzes,
        "events": total_events,
    }
