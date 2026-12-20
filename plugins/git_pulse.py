"""
plugins/git_pulse.py — Repo Pulse health inspector for git repositories.

Reads branch, dirty/staged counts, recent commits, and diffstat (read-only),
and displays structured findings on the HUD via `player.show_review(...)`.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

_DEFAULT_REPO = Path(__file__).resolve().parent.parent

PLUGIN = {
    "name": "git_pulse",
    "description": (
        "Inspect git repository status, branch, uncommitted changes, and recent "
        "commits, rendering structured findings via player.show_review()."
    ),
    "brief": "Read-only git repo health check (branch, status, recent commits).",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "repo_path": {"type": "STRING", "description": "Optional repo path (defaults to J.A.R.V.I.S.)."},
            "limit": {"type": "INTEGER", "description": "Recent commits to show (default 5)."},
        },
    },
}


def _git(repo: Path, *args: str) -> tuple[int, str]:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=10,
    )
    return res.returncode, (res.stdout or res.stderr or "").strip()


def inspect_repo(repo: Path, limit: int = 5) -> dict:
    rc, branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        raise ValueError(f"Not a git repository: {repo}")
    _, status_out = _git(repo, "status", "--short")
    lines = [ln for ln in status_out.splitlines() if ln.strip()]
    staged = sum(1 for ln in lines if len(ln) >= 2 and ln[0] not in (" ", "?"))
    unstaged = sum(1 for ln in lines if len(ln) >= 2 and ln[1] != " " and ln[0] != "?")
    untracked = sum(1 for ln in lines if ln.startswith("??"))
    _, log_out = _git(repo, "log", f"-n{max(1, min(15, limit))}", "--oneline")
    commits = [ln for ln in log_out.splitlines() if ln.strip()]
    _, diffstat = _git(repo, "diff", "--stat")
    return {
        "branch": branch,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "commits": commits,
        "diffstat": diffstat,
    }


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        repo = Path(str(p.get("repo_path") or _DEFAULT_REPO)).expanduser().resolve()
        info = inspect_repo(repo, limit=int(p.get("limit") or 5))
        findings = []
        if info["staged"] or info["unstaged"]:
            findings.append({
                "heading": "Uncommitted changes",
                "severity": "caution",
                "detail": f"{info['staged']} staged, {info['unstaged']} modified, {info['untracked']} untracked.",
                "quote": info["diffstat"][:300],
                "suggestion": "Review diff and commit in clean atomic slices.",
            })
        else:
            findings.append({
                "heading": "Working tree clean",
                "severity": "note",
                "detail": f"Branch '{info['branch']}' has no modified tracked files.",
                "quote": "",
                "suggestion": "",
            })
        if info["commits"]:
            findings.append({
                "heading": "Recent commits",
                "severity": "note",
                "detail": "\n".join(info["commits"]),
                "quote": "",
                "suggestion": "",
            })
        summary = (f"Branch '{info['branch']}' — {info['staged']} staged, "
                   f"{info['unstaged']} modified, {info['untracked']} untracked.")
        if player is not None:
            try:
                player.show_review(f"REPO PULSE: {repo.name}", summary, findings)
            except Exception:
                pass
        return summary
    except Exception as e:
        return f"Repo Pulse error: {e}"
