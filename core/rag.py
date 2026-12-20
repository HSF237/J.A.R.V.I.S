"""
core/rag.py — Lightweight local Second Brain / RAG index (zero external deps).

Chunks `.md`, `.txt`, `.py`, `.json`, `.csv`, and (when PyPDF2 is installed)
`.pdf` files from chosen directories into `memory/rag_index.json` (git-ignored).
Scores queries using BM25-inspired term frequency + inverse document frequency
and returns exact file/line citations.
"""
from __future__ import annotations

import json
import math
import re
import threading
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = _ROOT / "memory" / "rag_index.json"
_EXTS = {".md", ".txt", ".py", ".json", ".csv", ".pdf"}
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOP = {
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "when", "where", "which", "who",
    "how", "can", "will", "into", "your", "about", "there", "their", "then",
}
_lock = threading.Lock()


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall((text or "").lower()) if t not in _STOP]


def _read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        try:
            import PyPDF2
            reader = PyPDF2.PdfReader(str(path))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages[:60])
        except Exception:
            return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _chunk_text(text: str, size: int = 800, overlap: int = 120) -> list[tuple[int, str]]:
    """Return list of (approx_start_line, chunk_text)."""
    lines = text.splitlines()
    chunks: list[tuple[int, str]] = []
    buf: list[str] = []
    buf_len = 0
    start_line = 1
    for i, line in enumerate(lines, 1):
        if not buf:
            start_line = i
        buf.append(line)
        buf_len += len(line) + 1
        if buf_len >= size:
            chunks.append((start_line, "\n".join(buf)[:size + 200]))
            keep = "\n".join(buf)[-overlap:] if overlap else ""
            buf = [keep] if keep else []
            buf_len = len(keep)
            start_line = max(1, i - 2)
    if buf:
        joined = "\n".join(buf).strip()
        if joined:
            chunks.append((start_line, joined))
    return chunks


class LocalRagIndex:
    def __init__(self, index_path: Path | None = None):
        self.index_path = index_path or DEFAULT_INDEX

    def _load(self) -> dict:
        if not self.index_path.exists():
            return {"sources": [], "chunks": []}
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("sources", [])
                data.setdefault("chunks", [])
                return data
        except Exception:
            pass
        return {"sources": [], "chunks": []}

    def _save(self, data: dict) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.index_path)

    def index_folder(self, folder: Path, max_files: int = 200) -> dict:
        root = Path(folder).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise ValueError(f"Folder not found: {root}")
        files = [
            p for p in sorted(root.rglob("*"))
            if p.is_file() and p.suffix.lower() in _EXTS
            and not any(part in {".git", "__pycache__", ".venv", "node_modules"} for part in p.parts)
            and p.stat().st_size <= 2_000_000
        ][:max_files]

        new_chunks: list[dict] = []
        indexed_files = 0
        for p in files:
            txt = _read_text(p)
            if not txt.strip():
                continue
            indexed_files += 1
            for line_no, body in _chunk_text(txt):
                new_chunks.append({
                    "file": str(p),
                    "name": p.name,
                    "line": line_no,
                    "text": body,
                })

        with _lock:
            data = self._load()
            prefix = str(root)
            kept = [c for c in data["chunks"] if not str(c.get("file", "")).startswith(prefix)]
            data["chunks"] = kept + new_chunks
            if prefix not in data["sources"]:
                data["sources"].append(prefix)
            self._save(data)

        return {"folder": prefix, "files_indexed": indexed_files, "chunks_added": len(new_chunks)}

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        with _lock:
            chunks = self._load().get("chunks", [])
        if not chunks:
            return []

        df: Counter[str] = Counter()
        doc_tfs: list[tuple[Counter[str], int]] = []
        for c in chunks:
            toks = _tokenize(c.get("text", ""))
            tf = Counter(toks)
            doc_tfs.append((tf, len(toks) or 1))
            for t in set(q_tokens):
                if t in tf:
                    df[t] += 1

        n_docs = len(chunks)
        avg_dl = sum(dl for _, dl in doc_tfs) / max(n_docs, 1)
        k1, b = 1.5, 0.75
        scored = []
        for c, (tf, dl) in zip(chunks, doc_tfs):
            score = 0.0
            for t in q_tokens:
                f = tf.get(t, 0)
                if not f:
                    continue
                idf = math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * ((f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avg_dl)))
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda item: item[0], reverse=True)
        out = []
        for score, c in scored[:top_k]:
            out.append({
                "score": round(score, 3),
                "file": c["file"],
                "name": c["name"],
                "line": c["line"],
                "excerpt": " ".join(c["text"].split())[:260],
            })
        return out

    def stats(self) -> dict:
        with _lock:
            data = self._load()
        return {"sources": list(data["sources"]), "chunk_count": len(data["chunks"])}
