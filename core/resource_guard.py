"""
core/resource_guard.py — RAM/CPU Guard & Runaway Process Advisor.

Monitors system memory/CPU via `psutil`, flags pressure breaches, and lists the
top memory-consuming processes so users can inspect or confirm-terminate them.
"""
from __future__ import annotations

import shutil
from pathlib import Path


def snapshot(ram_warn_pct: float = 80.0, top_n: int = 5) -> dict:
    disk = shutil.disk_usage(Path.home())
    free_gb = round(disk.free / (1024 ** 3), 1)
    try:
        import psutil
        mem = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=0.1)
        procs = []
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                info = proc.info
                mi = info.get("memory_info")
                rss_mb = round((mi.rss / (1024 ** 2)), 1) if mi else 0.0
                procs.append({"pid": int(info["pid"]), "name": str(info.get("name") or "?"), "ram_mb": rss_mb})
            except Exception:
                continue
        procs.sort(key=lambda r: r["ram_mb"], reverse=True)
        return {
            "ram_percent": round(float(mem.percent), 1),
            "cpu_percent": round(float(cpu), 1),
            "disk_free_gb": free_gb,
            "pressure": mem.percent >= ram_warn_pct or free_gb < 2.0,
            "top_processes": procs[:max(1, min(15, top_n))],
        }
    except Exception:
        return {
            "ram_percent": None,
            "cpu_percent": None,
            "disk_free_gb": free_gb,
            "pressure": free_gb < 2.0,
            "top_processes": [],
        }
