"""
plugins/commit_helper.py — Safe Voice-to-Commit Helper.

Inspects the staged git diff, blocks commits containing secret patterns,
suggests a clean commit message, and always gates `git commit` behind
`core.confirm` human approval.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from core import confirm

_DEFAULT_REPO = Path(__file__).resolve().parent.parent
_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9_-]{20,}|ghp_[0-9A-Za-z]{20,}|"
    r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)"
)

PLUGIN = {
    "name": "commit_helper",
    "description": (
        "Inspect staged git changes, check for accidentally staged secrets, suggest "
        "a concise commit message, or request human confirmation to commit."
    ),
    "brief": "Scan staged diff for secrets, suggest message, confirm-gated commit.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["check", "commit"]},
            "message": {"type": "STRING", "description": "Commit message (for action='commit')."},
            "repo_path": {"type": "STRING"},
        },
        "required": ["action"],
    },
}


def scan_staged_diff(diff_text: str) -> bool:
    """Return True if added lines appear to contain a secret."""
    added = "\n".join(ln[1:] for ln in (diff_text or "").splitlines()
                      if ln.startswith("+") and not ln.startswith("+++"))
    return bool(_SECRET_RE.search(added))


def suggest_message(files: list[str]) -> str:
    if not files:
        return "Update project files"
    if len(files) == 1:
        return f"Update {Path(files[0]).name}"
    top = sorted({Path(f).parts[0] for f in files if Path(f).parts})
    return f"Update {', '.join(top[:3])} ({len(files)} files)"


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action") or "check").lower()
        repo = Path(str(p.get("repo_path") or _DEFAULT_REPO)).expanduser().resolve()

        names_res = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=str(repo), capture_output=True, text=True, timeout=10,
        )
        files = [ln.strip() for ln in (names_res.stdout or "").splitlines() if ln.strip()]
        if not files:
            return "No staged files found. Stage changes with git add first."

        diff_res = subprocess.run(
            ["git", "diff", "--cached", "-U0"],
            cwd=str(repo), capture_output=True, text=True, timeout=10,
        )
        if scan_staged_diff(diff_res.stdout or ""):
            return "Blocked: staged diff appears to contain a secret or private key."

        suggested = suggest_message(files)
        if action == "check":
            return f"{len(files)} staged file(s), no secrets detected. Suggested: '{suggested}'."

        msg = " ".join(str(p.get("message") or suggested).split())[:100]

        def _do_commit() -> str:
            res = subprocess.run(
                ["git", "commit", "-m", msg],
                cwd=str(repo), capture_output=True, text=True, timeout=15,
            )
            if res.returncode == 0:
                return f"Committed: {msg}"
            return f"Commit failed: {(res.stderr or res.stdout).strip()[:160]}"

        return confirm.request(
            key="git_commit",
            title=f"Git commit: {msg}",
            detail=f"{len(files)} file(s): {', '.join(files[:5])}",
            run=_do_commit,
        )
    except Exception as e:
        return f"Commit helper error: {e}"
