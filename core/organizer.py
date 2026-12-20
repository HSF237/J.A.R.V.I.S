"""
core/organizer.py — Smart Downloads Organizer with dry-run & full Undo support.

Categorizes top-level files into subfolders (Documents, Images, Archives,
Installers, Code, Media, Other). Never overwrites existing files and pushes
every move onto `core.undo` so the user can reverse it in one step.
"""
from __future__ import annotations

import shutil
from pathlib import Path

CATEGORIES: dict[str, set[str]] = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"},
    "Images":    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic", ".ico"},
    "Archives":  {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Installers": {".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".apk"},
    "Code":      {".py", ".js", ".ts", ".json", ".html", ".css", ".java", ".c", ".cpp", ".go", ".rs", ".yml", ".yaml"},
    "Media":     {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".avi", ".webm"},
}


def category_for(path: Path) -> str:
    ext = path.suffix.lower()
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "Other"


def _unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    i = 1
    while True:
        cand = dest.with_name(f"{stem}_{i}{suffix}")
        if not cand.exists():
            return cand
        i += 1


def plan_organize(folder: Path) -> list[tuple[Path, Path]]:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Not a directory: {root}")
    moves: list[tuple[Path, Path]] = []
    for item in sorted(root.iterdir()):
        if not item.is_file():
            continue
        if item.name.startswith("."):
            continue
        cat = category_for(item)
        dest_dir = root / cat
        dest = _unique_dest(dest_dir / item.name)
        moves.append((item, dest))
    return moves


def organize(folder: Path, apply: bool = False) -> dict:
    moves = plan_organize(folder)
    if not apply:
        return {
            "applied": False,
            "count": len(moves),
            "preview": [f"{src.name} -> {dst.parent.name}/{dst.name}" for src, dst in moves[:25]],
        }
    completed: list[tuple[Path, Path]] = []
    for src, dst in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        completed.append((src, dst))

    if completed:
        try:
            from core import undo

            def _revert() -> str:
                restored = 0
                for orig, moved in reversed(completed):
                    if moved.exists() and not orig.exists():
                        orig.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(moved), str(orig))
                        restored += 1
                return f"Restored {restored} organized file(s)."

            undo.push_undo(f"Organize {Path(folder).name} ({len(completed)} files)", _revert)
        except Exception:
            pass

    return {
        "applied": True,
        "count": len(completed),
        "preview": [f"{src.name} -> {dst.parent.name}/{dst.name}" for src, dst in completed[:25]],
    }
