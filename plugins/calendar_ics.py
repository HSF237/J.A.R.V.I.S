"""
plugins/calendar_ics.py — Zero-OAuth local `.ics` Calendar reader/writer.

Pure stdlib iCalendar (RFC 5545) parser and writer backed by
`memory/calendar.ics` (git-ignored), plus optional read access to an extra
`.ics` path configured under `plugin_config.calendar_ics.path`.
Actions: today, upcoming, add, conflicts.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_DEFAULT_ICS = Path(__file__).resolve().parent.parent / "memory" / "calendar.ics"

PLUGIN = {
    "name": "calendar_ics",
    "description": (
        "Read and manage your local .ics calendar (no Google OAuth required). "
        "Actions: today, upcoming (days=7), conflicts (days=7), "
        "add (title, start 'YYYY-MM-DD HH:MM', duration_minutes=60, location)."
    ),
    "brief": "Local .ics calendar: today, upcoming, conflicts, and add events.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["today", "upcoming", "add", "conflicts"]},
            "title": {"type": "STRING"},
            "start": {"type": "STRING", "description": "YYYY-MM-DD HH:MM"},
            "duration_minutes": {"type": "INTEGER"},
            "location": {"type": "STRING"},
            "days": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
}


def _ics_paths() -> list[Path]:
    paths = [_DEFAULT_ICS]
    try:
        from memory.config_manager import get_plugin_setting
        extra = str(get_plugin_setting("calendar_ics", "path", "") or "").strip()
        if extra:
            p = Path(extra).expanduser()
            if p.exists() and p != _DEFAULT_ICS:
                paths.append(p)
    except Exception:
        pass
    return paths


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_dt(value: str) -> datetime | None:
    v = (value or "").strip()
    try:
        if len(v) == 8 and v.isdigit():
            d = datetime.strptime(v, "%Y%m%d")
            return d.replace(tzinfo=datetime.now().astimezone().tzinfo)
        if v.endswith("Z"):
            return datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone()
        if "T" in v:
            return datetime.strptime(v[:15], "%Y%m%dT%H%M%S").replace(
                tzinfo=datetime.now().astimezone().tzinfo
            )
    except ValueError:
        return None
    return None


def parse_events(text: str) -> list[dict]:
    """Parse VEVENT blocks from iCalendar text into normalized dicts."""
    events: list[dict] = []
    cur: dict | None = None
    for line in _unfold(text):
        up = line.upper()
        if up == "BEGIN:VEVENT":
            cur = {}
            continue
        if up == "END:VEVENT" and cur is not None:
            if cur.get("start") and cur.get("title"):
                if not cur.get("end"):
                    cur["end"] = cur["start"] + timedelta(hours=1)
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        key_part, val = line.split(":", 1)
        key = key_part.split(";", 1)[0].upper()
        val = val.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
        if key == "SUMMARY":
            cur["title"] = val
        elif key == "LOCATION":
            cur["location"] = val
        elif key == "DTSTART":
            dt = _parse_dt(val)
            if dt:
                cur["start"] = dt
        elif key == "DTEND":
            dt = _parse_dt(val)
            if dt:
                cur["end"] = dt
    return events


def load_all_events(paths: list[Path] | None = None) -> list[dict]:
    out: list[dict] = []
    for p in (paths if paths is not None else _ics_paths()):
        if p.exists():
            try:
                out.extend(parse_events(p.read_text(encoding="utf-8", errors="replace")))
            except Exception:
                pass
    out.sort(key=lambda e: e["start"])
    return out


def find_conflicts(events: list[dict]) -> list[tuple[dict, dict]]:
    ordered = sorted(events, key=lambda e: e["start"])
    hits = []
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        if a["end"] > b["start"]:
            hits.append((a, b))
    return hits


def append_event(ics_path: Path, title: str, start: datetime, end: datetime, location: str = "") -> None:
    ics_path.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda s: str(s).replace(",", "\\,").replace(";", "\\;").replace("\n", " ")
    uid = f"{uuid.uuid4()}@jarvis.local"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dt_s = start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dt_e = end.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    block = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{dt_s}",
        f"DTEND:{dt_e}",
        f"SUMMARY:{esc(title)}",
    ]
    if location:
        block.append(f"LOCATION:{esc(location)}")
    block.append("END:VEVENT")

    if ics_path.exists():
        raw = ics_path.read_text(encoding="utf-8", errors="replace")
        if "END:VCALENDAR" in raw:
            updated = raw.replace("END:VCALENDAR", "\r\n".join(block) + "\r\nEND:VCALENDAR", 1)
        else:
            updated = raw.rstrip() + "\r\n" + "\r\n".join(block) + "\r\nEND:VCALENDAR\r\n"
    else:
        updated = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//JARVIS//Calendar//EN\r\n"
            + "\r\n".join(block)
            + "\r\nEND:VCALENDAR\r\n"
        )
    ics_path.write_text(updated, encoding="utf-8")


def _fmt_events(events: list[dict]) -> str:
    if not events:
        return "No events scheduled."
    lines = []
    for e in events:
        when = e["start"].strftime("%a %d %b · %H:%M")
        loc = f" @ {e['location']}" if e.get("location") else ""
        lines.append(f"- {when}  {e['title']}{loc}")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "today").strip().lower()
        now = datetime.now().astimezone()

        if action == "add":
            title = " ".join(str(p.get("title") or "").split())[:80]
            start_raw = str(p.get("start") or "").strip().replace("T", " ")
            if not title or not start_raw:
                return "I need both a title and a start time (YYYY-MM-DD HH:MM)."
            try:
                start = datetime.strptime(start_raw[:16], "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
            except ValueError:
                return "Please provide the start time as YYYY-MM-DD HH:MM."
            dur = max(5, min(24 * 60, int(p.get("duration_minutes") or 60)))
            end = start + timedelta(minutes=dur)
            loc = " ".join(str(p.get("location") or "").split())[:60]
            append_event(_DEFAULT_ICS, title, start, end, loc)
            return f"Added '{title}' on {start.strftime('%a %d %b at %H:%M')}."

        days = max(1, min(90, int(p.get("days") or 7)))
        events = load_all_events()

        if action == "today":
            today: date = now.date()
            hits = [e for e in events if e["start"].date() == today]
            if player is not None and hits:
                try:
                    player.show_content("TODAY'S CALENDAR", _fmt_events(hits))
                except Exception:
                    pass
            return (f"You have {len(hits)} event(s) today." if hits
                    else "Your calendar is clear today.")

        window_end = now + timedelta(days=days)
        upcoming = [e for e in events if now - timedelta(hours=1) <= e["start"] <= window_end]

        if action == "conflicts":
            hits = find_conflicts(upcoming)
            if not hits:
                return f"No scheduling conflicts in the next {days} days."
            lines = [
                f"- {a['title']} ({a['start'].strftime('%d %b %H:%M')}) overlaps "
                f"{b['title']} ({b['start'].strftime('%d %b %H:%M')})"
                for a, b in hits
            ]
            if player is not None:
                try:
                    player.show_content("CALENDAR CONFLICTS", "\n".join(lines))
                except Exception:
                    pass
            return f"Found {len(hits)} calendar conflict(s) in the next {days} days."

        if player is not None:
            try:
                player.show_content(f"UPCOMING ({days}D)", _fmt_events(upcoming))
            except Exception:
                pass
        return f"You have {len(upcoming)} event(s) in the next {days} days."
    except Exception as e:
        return f"Calendar error: {e}"
