"""
plugins/expense_tracker.py — Local Expense & Subscription Tracker.

Persists entries in `memory/expenses.json` (git-ignored), summarizes monthly
totals by category, exports CSV, and plots category totals on the HUD via
`core/canvas_render.py`.
"""
from __future__ import annotations

import csv
import io
import json
import threading
from datetime import datetime
from pathlib import Path

_DATA_PATH = Path(__file__).resolve().parent.parent / "memory" / "expenses.json"
_lock = threading.Lock()

PLUGIN = {
    "name": "expense_tracker",
    "description": (
        "Track local expenses and recurring subscriptions. Actions: add (amount, "
        "category, note, recurring), summary (month YYYY-MM), chart, export_csv."
    ),
    "brief": "Track expenses/subscriptions, summarize monthly totals, and chart.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "summary", "chart", "export_csv"]},
            "amount": {"type": "NUMBER"},
            "category": {"type": "STRING"},
            "note": {"type": "STRING"},
            "recurring": {"type": "BOOLEAN"},
            "month": {"type": "STRING", "description": "Optional YYYY-MM filter."},
        },
        "required": ["action"],
    },
}


def _load(path: Path | None = None) -> list[dict]:
    p = path or _DATA_PATH
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: list[dict], path: Path | None = None) -> None:
    p = path or _DATA_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
    tmp.replace(p)


def summarize(items: list[dict], month: str = "") -> dict:
    prefix = month.strip() or datetime.now().strftime("%Y-%m")
    rows = [x for x in items if str(x.get("at", "")).startswith(prefix)]
    by_cat: dict[str, float] = {}
    total = 0.0
    for r in rows:
        amt = float(r.get("amount", 0))
        cat = str(r.get("category") or "Other")
        by_cat[cat] = round(by_cat.get(cat, 0.0) + amt, 2)
        total = round(total + amt, 2)
    return {"month": prefix, "count": len(rows), "total": total, "by_category": by_cat}


def to_csv(items: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["at", "amount", "category", "recurring", "note"])
    for r in items:
        w.writerow([r.get("at", ""), r.get("amount", 0), r.get("category", ""),
                    bool(r.get("recurring", False)), r.get("note", "")])
    return buf.getvalue()


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "summary").lower()
        with _lock:
            items = _load()
            if action == "add":
                amt = float(p.get("amount") or 0)
                if amt <= 0:
                    return "Please provide a positive amount."
                rec = {
                    "amount": round(amt, 2),
                    "category": " ".join(str(p.get("category") or "General").split())[:24],
                    "note": " ".join(str(p.get("note") or "").split())[:60],
                    "recurring": bool(p.get("recurring", False)),
                    "at": datetime.now().isoformat(timespec="seconds"),
                }
                items.append(rec)
                _save(items)
                return f"Logged {rec['amount']:.2f} under {rec['category']}."

            if action == "export_csv":
                out = _DATA_PATH.with_suffix(".csv")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(to_csv(items), encoding="utf-8")
                return f"Exported {len(items)} expense(s) to {out.name}."

            sm = summarize(items, month=str(p.get("month") or ""))
            if action == "chart":
                from core import canvas_render
                bars = sorted(sm["by_category"].items(), key=lambda kv: kv[1], reverse=True)
                img = canvas_render.render_bar_chart(f"Expenses {sm['month']}", bars)
                if player is not None:
                    try:
                        player.show_image(str(img), f"Expenses {sm['month']}")
                    except Exception:
                        pass
                return f"Plotted {len(bars)} expense categories for {sm['month']}."

            lines = [f"Total ({sm['month']}): {sm['total']:.2f} across {sm['count']} item(s)"]
            lines += [f"- {k}: {v:.2f}" for k, v in sorted(sm["by_category"].items())]
            if player is not None:
                try:
                    player.show_content(f"EXPENSES {sm['month']}", "\n".join(lines))
                except Exception:
                    pass
            return f"{sm['month']} total is {sm['total']:.2f} across {sm['count']} entry(s)."
    except Exception as e:
        return f"Expense tracker error: {e}"
