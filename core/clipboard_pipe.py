"""
core/clipboard_pipe.py — Smart Clipboard content detector & pure text transforms.

Detects JSON, URLs, tracebacks, CSV/TSV, SQL, code, and plain text, and runs
instant deterministic transforms with zero network calls.
"""
from __future__ import annotations

import csv
import io
import json
import re

_URL_RE = re.compile(r"https?://[^\s<>\"']+")


def detect_kind(text: str) -> str:
    s = (text or "").strip()
    if not s:
        return "empty"
    if s[0] in "{[":
        try:
            json.loads(s)
            return "json"
        except Exception:
            pass
    if "Traceback (most recent call last):" in s or re.search(r"^\w*(Error|Exception):", s, re.M):
        return "traceback"
    if re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE TABLE)\b", s, re.I):
        return "sql"
    if _URL_RE.fullmatch(s):
        return "url"
    lines = [ln for ln in s.splitlines() if ln.strip()]
    if len(lines) >= 2 and all("\t" in ln for ln in lines[:4]):
        return "tsv"
    if len(lines) >= 2 and all("," in ln for ln in lines[:4]):
        return "csv"
    if re.search(r"\b(def |class |import |function |const |let )\b", s):
        return "code"
    return "text"


def suggest_transforms(kind: str) -> list[str]:
    mapping = {
        "json": ["format_json", "word_stats"],
        "csv": ["csv_to_markdown", "dedupe_lines"],
        "tsv": ["tsv_to_csv", "dedupe_lines"],
        "traceback": ["extract_error_line", "clean_whitespace"],
        "url": ["extract_urls"],
        "text": ["clean_whitespace", "dedupe_lines", "extract_urls", "word_stats"],
    }
    return mapping.get(kind, ["clean_whitespace", "word_stats"])


def transform(text: str, op: str) -> str:
    """Apply transform `op` to `text`. Raises ValueError for invalid op/input."""
    s = text or ""
    if op == "format_json":
        obj = json.loads(s)
        return json.dumps(obj, indent=2, ensure_ascii=False)
    if op == "extract_urls":
        urls = list(dict.fromkeys(_URL_RE.findall(s)))
        return "\n".join(urls)
    if op == "extract_error_line":
        lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
        for ln in reversed(lines):
            if re.search(r"(Error|Exception|FATAL|Failed):", ln):
                return ln
        return lines[-1] if lines else ""
    if op == "clean_whitespace":
        return "\n".join(" ".join(ln.split()) for ln in s.splitlines() if ln.strip())
    if op == "dedupe_lines":
        seen: set[str] = set()
        out = []
        for ln in s.splitlines():
            if ln not in seen:
                seen.add(ln)
                out.append(ln)
        return "\n".join(out)
    if op == "tsv_to_csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        for row in csv.reader(io.StringIO(s), delimiter="\t"):
            writer.writerow(row)
        return buf.getvalue().strip()
    if op == "csv_to_markdown":
        rows = list(csv.reader(io.StringIO(s.strip())))
        if not rows:
            return ""
        hdr = "| " + " | ".join(rows[0]) + " |"
        sep = "| " + " | ".join("---" for _ in rows[0]) + " |"
        body = ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join([hdr, sep] + body)
    if op == "word_stats":
        words = len(s.split())
        lines = len(s.splitlines())
        return f"chars={len(s)}, words={words}, lines={lines}"
    raise ValueError(f"unknown transform '{op}'")
