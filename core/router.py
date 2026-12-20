"""
core/router.py — Smart Multi-Model complexity router.

Classifies a prompt into `simple`, `tool`, `code`, or `deep`, recommends a tier
(`FAST` vs `SMART` vs `local` when offline), and tracks routing counts plus
estimated token savings compared to sending everything to a SMART model.
"""
from __future__ import annotations

import re
import threading
from dataclasses import asdict, dataclass

_CODE_RE = re.compile(
    r"\b(refactor|traceback|exception|debug|stack ?trace|diff|commit|pytest|unittest|"
    r"function|class |algorithm|sql|regex|docker|api endpoint|architecture)\b",
    re.I,
)
_DEEP_RE = re.compile(
    r"\b(compare|trade-?off|analyze|research|plan out|strategy|prove|derive|"
    r"multi-step|comprehensive|evaluate|audit)\b",
    re.I,
)
_TOOL_RE = re.compile(
    r"\b(open|launch|remind|schedule|calendar|email|message|whatsapp|timer|focus|"
    r"mute|volume|brightness|weather|search|clipboard|quiz)\b",
    re.I,
)

# Relative cost units (SMART = 10, FAST = 2, local = 0).
_COST = {"SMART": 10, "FAST": 2, "local": 0}


@dataclass(frozen=True)
class RouteDecision:
    complexity: str   # "simple" | "tool" | "code" | "deep"
    tier: str         # "FAST" | "SMART" | "local"
    reason: str


class ModelRouter:
    def __init__(self):
        self._lock = threading.Lock()
        self._counts = {"FAST": 0, "SMART": 0, "local": 0}
        self._saved_units = 0

    def classify(self, prompt: str, offline: bool = False) -> RouteDecision:
        text = (prompt or "").strip()
        if offline:
            return RouteDecision("simple" if len(text) < 120 else "deep", "local", "Offline Survival Mode active")
        words = len(text.split())
        if _CODE_RE.search(text):
            return RouteDecision("code", "SMART", "Code/debugging task benefits from stronger reasoning")
        if _DEEP_RE.search(text) or words >= 45:
            return RouteDecision("deep", "SMART", "Complex or multi-part request")
        if _TOOL_RE.search(text):
            return RouteDecision("tool", "FAST", "Direct tool dispatch")
        return RouteDecision("simple", "FAST", "Short/direct query")

    def route(self, prompt: str, offline: bool = False) -> dict:
        dec = self.classify(prompt, offline=offline)
        with self._lock:
            self._counts[dec.tier] = self._counts.get(dec.tier, 0) + 1
            self._saved_units += _COST["SMART"] - _COST[dec.tier]
        return asdict(dec)

    def stats(self) -> dict:
        with self._lock:
            total = sum(self._counts.values())
            max_cost = total * _COST["SMART"]
            pct = round((self._saved_units / max_cost) * 100.0, 1) if max_cost else 0.0
            return {
                "total": total,
                "counts": dict(self._counts),
                "estimated_savings_pct": pct,
            }


_default = ModelRouter()


def router() -> ModelRouter:
    return _default
