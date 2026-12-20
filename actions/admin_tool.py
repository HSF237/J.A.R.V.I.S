"""
run_as_admin — do the things Windows only allows an administrator to do.

Jarvis itself never runs elevated. When a task needs admin rights (system
settings, services, Program Files, drivers, firewall rules...), this tool:

  1. shows the exact PowerShell command on the HUD and waits for the user to
     confirm it (button, or "yes"), then
  2. runs ONLY that command elevated, through the normal Windows UAC prompt —
     the user approves it a second time there, and
  3. reads the output back so Jarvis can report what actually happened.

Commands that could wreck the machine (formatting disks, wiping system
folders, disabling security) are refused outright.
"""
from __future__ import annotations

import os
import platform
import re
import tempfile
import time
from pathlib import Path

from core import confirm as confirm_gate
from core import outcome

_BLOCK = [
    r"\bformat(-volume)?\b", r"\bdiskpart\b", r"\bclear-disk\b", r"\binitialize-disk\b",
    r"\bbcdedit\b", r"\bcipher\s+/w", r"\bvssadmin\s+delete\b",
    r"remove-item[^\n]*\s(c:\\?|\$env:windir|c:\\windows|c:\\program files)\b[^\n]*-recurse",
    r"\brd\s+/s[^\n]*c:\\(windows|program files)?\b", r"\bdel\s+/[sfq][^\n]*c:\\windows",
    r"set-mppreference[^\n]*-disable", r"\bnetsh\s+advfirewall\s+set\s+\w+\s+state\s+off\b",
    r"\breg\s+delete\s+hklm\\(system|software\\microsoft\\windows)\b",
    r"\btakeown\b[^\n]*c:\\windows", r"\bicacls\b[^\n]*c:\\windows",
    r"\bset-executionpolicy\s+unrestricted\b[^\n]*-scope\s+localmachine",
]


def _blocked(cmd: str) -> str:
    low = cmd.lower()
    for pat in _BLOCK:
        if re.search(pat, low):
            return pat
    return ""


def _run_elevated(command: str, timeout: float = 110.0) -> str:
    import ctypes
    from ctypes import wintypes

    work = Path(tempfile.mkdtemp(prefix="jarvis_admin_"))
    out = work / "out.txt"
    script = work / "task.ps1"
    script.write_text(
        "$ErrorActionPreference = 'Continue'\n"
        f"& {{\n{command}\n}} *>&1 | Out-File -Encoding utf8 -FilePath '{out}'\n"
        f"\"__EXIT__ $LASTEXITCODE\" | Out-File -Append -Encoding utf8 -FilePath '{out}'\n",
        encoding="utf-8-sig")

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040          # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = "powershell.exe"
    info.lpParameters = f'-NoProfile -ExecutionPolicy Bypass -File "{script}"'
    info.nShow = 0                   # SW_HIDE

    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.GetLastError()
        if err == 1223:
            return outcome.failed("run_as_admin", "the user declined the Windows admin prompt")
        return outcome.failed("run_as_admin", f"could not start elevated PowerShell (error {err})")

    kernel32 = ctypes.windll.kernel32
    res = kernel32.WaitForSingleObject(info.hProcess, int(timeout * 1000))
    kernel32.CloseHandle(info.hProcess)
    if res != 0:
        return outcome.unverified("run_as_admin",
                                  f"still running after {timeout:.0f}s; it may finish on its own")
    time.sleep(0.2)
    text = ""
    try:
        text = out.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        pass
    code = None
    m = re.search(r"__EXIT__\s*(-?\d*)", text)
    if m:
        code = m.group(1) or "0"
        text = text[:m.start()]
    text = text.strip()
    try:
        for f in work.iterdir():
            f.unlink()
        work.rmdir()
    except Exception:
        pass
    if code not in (None, "", "0"):
        return outcome.failed("run_as_admin", f"exit code {code}. Output: {text[:600] or 'none'}")
    return outcome.done("run_as_admin", output=(text[:600] or "no output"))


def admin_action(parameters: dict, player=None) -> str:
    if platform.system() != "Windows":
        return outcome.failed("run_as_admin", "this tool is for Windows")
    p = parameters or {}
    cmd = str(p.get("command") or "").strip()
    why = str(p.get("reason") or "").strip()
    if not cmd:
        return outcome.failed("run_as_admin", "no command was given")
    bad = _blocked(cmd)
    if bad:
        return outcome.failed("run_as_admin", "that command could damage Windows or turn off "
                              "its protection, so it is refused. Tell the user to do it "
                              "manually if they really mean it")
    if player:
        try:
            player.show_content("ADMIN COMMAND — REVIEW", f"{why}\n\n{cmd}")
        except Exception:
            pass
    return confirm_gate.request(
        key="admin", title=f"Run as administrator: {why or cmd[:50]}",
        detail=cmd[:280], run=lambda: _run_elevated(cmd))


TOOL = {
    "name": "run_as_admin",
    "description": (
        "Run a PowerShell command with administrator rights on Windows, for tasks that "
        "fail with 'access denied' or need admin: changing system settings, services, "
        "firewall rules, installing/uninstalling for all users, editing protected "
        "folders or HKLM registry. The command is shown to the user and needs their "
        "confirmation, then the Windows UAC prompt. Write one precise, minimal "
        "PowerShell command; never use it for things that work without admin. "
        "Destructive system-wide commands are refused."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "command": {"type": "STRING", "description": "The PowerShell command to run elevated"},
            "reason":  {"type": "STRING", "description": "Short plain-English description shown to the user"},
        },
        "required": ["command", "reason"],
    },
    "handler": admin_action,
}
