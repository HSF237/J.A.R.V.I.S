"""
plugins/study_coach.py — Interactive Study & Quiz Coach plugin.

Generates multiple-choice or short-answer quizzes on a background thread using
`core.gemini` (with a built-in offline fallback) and displays them directly on
the HUD board via `player.show_quiz(...)`. Tracks completed quiz requests in
`memory/study_stats.json` (git-ignored).
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

_STATS_PATH = Path(__file__).resolve().parent.parent / "memory" / "study_stats.json"

_FALLBACK_BANK = [
    {
        "question": "Which data structure operates in FIFO (first-in, first-out) order?",
        "options": ["Stack", "Queue", "Binary Heap", "Hash Table"],
        "answer": "Queue",
        "note": "Items leave a queue in the same order they were added.",
    },
    {
        "question": "What HTTP status code indicates Unauthorized (missing/invalid credentials)?",
        "options": ["400", "401", "403", "404"],
        "answer": "401",
        "note": "401 = authentication required; 403 = authenticated but forbidden.",
    },
    {
        "question": "In Git, which command creates a new branch and switches to it immediately?",
        "options": ["git branch new", "git switch -c new", "git merge new", "git init new"],
        "answer": "git switch -c new",
        "note": "Equivalent to the older `git checkout -b new`.",
    },
]

PLUGIN = {
    "name": "study_coach",
    "description": (
        "Launch an interactive quiz on any topic directly on the HUD board "
        "using player.show_quiz(). Supports count (1-10) and difficulty "
        "(easy, medium, hard)."
    ),
    "brief": "Interactive HUD quizzes on any topic with offline fallback.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {"type": "STRING", "description": "Subject or topic to quiz on."},
            "count": {"type": "INTEGER", "description": "Number of questions (1-10, default 5)."},
            "difficulty": {"type": "STRING", "enum": ["easy", "medium", "hard"]},
        },
        "required": ["topic"],
    },
}


def _record_quiz(topic: str, count: int) -> None:
    try:
        data = {"quizzes": [], "total_questions": 0}
        if _STATS_PATH.exists():
            loaded = json.loads(_STATS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
                data.setdefault("quizzes", [])
                data.setdefault("total_questions", 0)
        data["quizzes"].append({
            "topic": topic[:60],
            "count": count,
            "at": datetime.now().isoformat(timespec="seconds"),
        })
        data["quizzes"] = data["quizzes"][-100:]
        data["total_questions"] = int(data.get("total_questions", 0)) + count
        _STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STATS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(_STATS_PATH)
    except Exception:
        pass


def _normalise_questions(raw, count: int) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        q = str(item.get("question") or "").strip()
        ans = str(item.get("answer") or "").strip()
        opts = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
        note = str(item.get("note") or "").strip()
        if q and ans:
            out.append({"question": q, "options": opts[:4], "answer": ans, "note": note})
        if len(out) >= count:
            break
    return out


def _generate_questions(topic: str, count: int, difficulty: str) -> list[dict]:
    try:
        from core import gemini
        prompt = (
            f"Create exactly {count} {difficulty}-level quiz questions about '{topic}'. "
            "Return ONLY a JSON array of objects, each with keys: "
            '"question" (string), "options" (array of 4 short strings), '
            '"answer" (exact string matching one option), "note" (one-sentence explanation).'
        )
        data = gemini.as_json(prompt, tier=gemini.FAST)
        qs = _normalise_questions(data, count)
        if qs:
            return qs
    except Exception:
        pass
    return list(_FALLBACK_BANK[: min(count, len(_FALLBACK_BANK))])


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        topic = " ".join(str(p.get("topic") or "").split())[:60]
        if not topic:
            return "Tell me which topic you want a quiz on."
        count = max(1, min(10, int(p.get("count") or 5)))
        difficulty = str(p.get("difficulty") or "medium").lower()
        if difficulty not in ("easy", "medium", "hard"):
            difficulty = "medium"

        def _worker():
            qs = _generate_questions(topic, count, difficulty)
            _record_quiz(topic, len(qs))
            if player is not None:
                try:
                    player.show_quiz(topic, qs)
                    player.write_log(f"SYS: Study Coach — {len(qs)} question(s) on {topic}.")
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True, name="study-coach").start()
        return f"Preparing a {count}-question {difficulty} quiz on {topic} for your HUD."
    except Exception as e:
        return f"Could not start quiz: {e}"
