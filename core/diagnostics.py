"""
core/diagnostics.py — safe self-diagnostics for Mark-LVII / J.A.R.V.I.S.

Checks environment, packages, API key pool health (never exposing secret values),
config integrity, email configuration, audio devices, WhatsApp/Skydive readiness,
plugins, agents, contacts count, and system headroom.

Thread-safe, side-effect free, and never raises. Optional `live=True` pings
enabled API keys via `keypool.test()` (lists models — consumes no quota).
"""
from __future__ import annotations

import importlib.util
import json
import platform
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class CheckResult:
    name: str
    status: str   # "ok" | "warn" | "fail"
    detail: str


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _safe_run(name: str, fn: Callable[[], CheckResult]) -> CheckResult:
    try:
        return fn()
    except Exception as e:
        return CheckResult(name, "fail", f"{type(e).__name__}: {e}")


def _check_python() -> CheckResult:
    v = sys.version_info
    ver = f"{v.major}.{v.minor}.{v.micro}"
    if v >= (3, 10):
        return CheckResult("python_env", "ok", f"Python {ver} on {platform.system()} {platform.release()}")
    return CheckResult("python_env", "warn", f"Python {ver} (3.10+ recommended)")


def _check_packages() -> CheckResult:
    core_pkgs = ("PyQt6", "google.genai", "sounddevice", "numpy", "psutil", "httpx", "pyperclip")
    opt_pkgs = ("fastapi", "uvicorn", "cryptography", "requests", "bs4")
    missing_core = [p for p in core_pkgs if not _has_module(p)]
    missing_opt = [p for p in opt_pkgs if not _has_module(p)]
    if missing_core:
        return CheckResult(
            "packages",
            "fail",
            f"Missing core: {', '.join(missing_core)}"
            + (f" | optional: {', '.join(missing_opt)}" if missing_opt else ""),
        )
    if missing_opt:
        return CheckResult("packages", "warn", f"Core OK | missing optional: {', '.join(missing_opt)}")
    return CheckResult("packages", "ok", "All core and dashboard packages installed")


def _check_config() -> CheckResult:
    cfg_path = ROOT / "config" / "api_keys.json"
    if not cfg_path.exists():
        return CheckResult("config", "warn", "config/api_keys.json not created yet (setup will create it)")
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return CheckResult("config", "fail", "config/api_keys.json is not a JSON object")
        plugin_cfg = data.get("plugin_config") or {}
        email_cfg = plugin_cfg.get("email") or {}
        has_email = bool(email_cfg.get("address") and email_cfg.get("app_password"))
        https_on = bool(data.get("dashboard_https"))
        parts = [f"{len(data)} config keys", f"email={'configured' if has_email else 'not set'}",
                 f"dashboard_https={'on' if https_on else 'off'}"]
        return CheckResult("config", "ok", ", ".join(parts))
    except Exception as e:
        return CheckResult("config", "fail", f"Invalid JSON in config/api_keys.json ({type(e).__name__})")


def _check_keypool(live: bool = False) -> CheckResult:
    from core import keypool

    parts = []
    any_ok = False
    any_warn = False
    for provider in keypool.PROVIDERS:
        items = keypool.entries(provider)
        if not items:
            parts.append(f"{provider}: 0 keys")
            continue
        enabled = [e for e in items if e["enabled"]]
        statuses = [keypool.status(provider, e["key"]) for e in enabled]
        active = sum(1 for s in statuses if s == "ACTIVE")
        ready = sum(1 for s in statuses if s == "READY")
        resting = sum(1 for s in statuses if s.startswith("RESTING"))
        invalid = sum(1 for s in statuses if s == "INVALID")
        seg = f"{provider}: {len(enabled)}/{len(items)} enabled ({active} active, {ready} ready"
        if resting:
            seg += f", {resting} resting"
            any_warn = True
        if invalid:
            seg += f", {invalid} invalid"
            any_warn = True
        seg += ")"
        if active or ready:
            any_ok = True
        if live and enabled:
            ok, msg = keypool.test(provider, enabled[0]["key"], timeout=8.0)
            seg += f" [live: {'OK' if ok else msg}]"
            if not ok:
                any_warn = True
        parts.append(seg)
    status = "ok" if (any_ok and not any_warn) else ("warn" if any_ok else "fail")
    return CheckResult("key_pool", status, " | ".join(parts))


def _check_audio() -> CheckResult:
    if not _has_module("sounddevice"):
        return CheckResult("audio", "warn", "sounddevice not installed")
    import sounddevice as sd
    devices = sd.query_devices()
    ins = sum(1 for d in devices if d.get("max_input_channels", 0) > 0)
    outs = sum(1 for d in devices if d.get("max_output_channels", 0) > 0)
    if ins and outs:
        return CheckResult("audio", "ok", f"{ins} input(s), {outs} output(s) detected")
    return CheckResult("audio", "warn", f"{ins} input(s), {outs} output(s) detected")


def _check_whatsapp() -> CheckResult:
    wa_core = ROOT / "plugins" / "_whatsapp_core.py"
    if not wa_core.exists():
        return CheckResult("whatsapp", "warn", "plugins/_whatsapp_core.py missing")
    if platform.system() == "Windows" and not _has_module("pywinauto"):
        return CheckResult("whatsapp", "warn", "pywinauto missing (needed for verified WhatsApp sends)")
    return CheckResult("whatsapp", "ok", "Driver present; verify message box selector live when needed")


def _check_skydive() -> CheckResult:
    if not (ROOT / "actions" / "skydive.py").exists():
        return CheckResult("skydive", "fail", "actions/skydive.py missing")
    if platform.system() == "Windows":
        has_uia = _has_module("pywinauto")
        has_mss = _has_module("mss")
        if has_uia and has_mss:
            return CheckResult("skydive", "ok", "Accessibility backend (pywinauto) and mss capture ready")
        missing = [n for n, ok in (("pywinauto", has_uia), ("mss", has_mss)) if not ok]
        return CheckResult("skydive", "warn", f"Missing: {', '.join(missing)}")
    return CheckResult("skydive", "ok", "Skydive module present")


def _check_plugins() -> CheckResult:
    from core.plugin_loader import discover_plugins
    plugins_dir = ROOT / "plugins"
    if not plugins_dir.exists():
        return CheckResult("plugins", "warn", "plugins/ directory missing")
    # Collect active files without printing discovery chatter.
    reg = discover_plugins(plugins_dir, core_tool_names=set(), logger=lambda _m: None)
    rows = reg.list_for_ui()
    valid = sum(1 for r in rows if r["valid"])
    rejected = len(rows) - valid
    if rejected:
        names = ", ".join(r["file"] for r in rows if not r["valid"])
        return CheckResult("plugins", "warn", f"{valid} active, {rejected} rejected ({names})")
    return CheckResult("plugins", "ok", f"{valid} active plugin(s), 0 errors")


def _check_agents() -> CheckResult:
    agents_dir = ROOT / "agents"
    if not agents_dir.exists():
        return CheckResult("agents", "warn", "agents/ directory missing")
    names = sorted(p.stem for p in agents_dir.glob("*.md"))
    if not names:
        return CheckResult("agents", "warn", "No agent definitions found in agents/")
    return CheckResult("agents", "ok", f"{len(names)} agent(s): {', '.join(names)}")


def _check_contacts() -> CheckResult:
    p = ROOT / "memory" / "contacts.json"
    if not p.exists():
        return CheckResult("contacts", "warn", "No contacts saved yet (say 'save X's number ...')")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        count = len(data) if isinstance(data, dict) else 0
        return CheckResult("contacts", "ok", f"{count} contact(s) in address book")
    except Exception as e:
        return CheckResult("contacts", "fail", f"Unreadable contacts.json ({type(e).__name__})")


def _check_resources() -> CheckResult:
    usage = shutil.disk_usage(ROOT)
    free_gb = usage.free / (1024 ** 3)
    if _has_module("psutil"):
        import psutil
        mem = psutil.virtual_memory()
        status = "warn" if (mem.percent >= 92 or free_gb < 2.0) else "ok"
        return CheckResult(
            "resources",
            status,
            f"RAM {mem.percent:.0f}% used, disk {free_gb:.1f} GB free",
        )
    status = "warn" if free_gb < 2.0 else "ok"
    return CheckResult("resources", status, f"Disk {free_gb:.1f} GB free (psutil not installed)")


def run_diagnostics(live: bool = False) -> dict:
    """Run all safe health checks and return a structured report dict."""
    t0 = time.monotonic()
    checks = [
        _safe_run("python_env", _check_python),
        _safe_run("packages", _check_packages),
        _safe_run("config", _check_config),
        _safe_run("key_pool", lambda: _check_keypool(live=live)),
        _safe_run("audio", _check_audio),
        _safe_run("whatsapp", _check_whatsapp),
        _safe_run("skydive", _check_skydive),
        _safe_run("plugins", _check_plugins),
        _safe_run("agents", _check_agents),
        _safe_run("contacts", _check_contacts),
        _safe_run("resources", _check_resources),
    ]
    counts = {"ok": 0, "warn": 0, "fail": 0}
    for c in checks:
        counts[c.status] = counts.get(c.status, 0) + 1
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    return {
        "ok": counts["ok"],
        "warn": counts["warn"],
        "fail": counts["fail"],
        "elapsed_ms": elapsed_ms,
        "live": bool(live),
        "checks": [asdict(c) for c in checks],
    }


def format_report(report: dict) -> str:
    """Plain-text report suitable for `player.show_content` or CLI output."""
    icon = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}
    lines = [
        f"J.A.R.V.I.S. DIAGNOSTICS — {report['ok']} OK · {report['warn']} WARN · "
        f"{report['fail']} FAIL ({report['elapsed_ms']} ms)",
        "",
    ]
    for c in report.get("checks", []):
        tag = icon.get(c["status"], "[?]")
        lines.append(f"{tag}  {c['name']:<12}  {c['detail']}")
    return "\n".join(lines)


def summary_speech(report: dict) -> str:
    """One short spoken sentence summarizing the diagnostic result."""
    ok, warn, fail = report.get("ok", 0), report.get("warn", 0), report.get("fail", 0)
    if fail == 0 and warn == 0:
        return f"All {ok} diagnostic checks passed in {report.get('elapsed_ms', 0)} milliseconds."
    issues = [c["name"] for c in report.get("checks", []) if c["status"] != "ok"]
    shown = ", ".join(issues[:3])
    return (f"Diagnostics complete: {ok} OK, {warn} warning, {fail} failed. "
            f"Check: {shown}.")


if __name__ == "__main__":
    live_flag = "--live" in sys.argv
    rep = run_diagnostics(live=live_flag)
    print(format_report(rep))
    sys.exit(1 if rep["fail"] else 0)
