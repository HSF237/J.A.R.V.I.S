"""
Schema & AGENTS.md compliance audit across EVERY action and plugin in the repo.

Catches broken declarations, name collisions, invalid parameter schemas, and
forbidden PyQt6.QtWidgets / PyQt6.QtGui imports inside worker-thread tools.
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import action_loader, plugin_loader

_FORBIDDEN_QT = ("PyQt6.QtWidgets", "PyQt6.QtGui")


def _forbidden_qt_imports(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(_FORBIDDEN_QT):
                    hits.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod.startswith(_FORBIDDEN_QT):
                hits.append(mod)
    return hits


class SchemaAndAgentsAuditTests(unittest.TestCase):
    def test_no_forbidden_qt_imports_in_actions_or_plugins(self):
        offenders = {}
        for folder in ("actions", "plugins"):
            for f in sorted((ROOT / folder).glob("*.py")):
                hits = _forbidden_qt_imports(f)
                if hits:
                    offenders[str(f.relative_to(ROOT))] = hits
        self.assertEqual(offenders, {}, f"AGENTS.md violation (Qt in tool thread): {offenders}")

    def test_all_actions_and_plugins_have_unique_valid_schemas(self):
        act_reg = action_loader.discover_actions(ROOT / "actions", logger=lambda _m: None)
        act_decls = act_reg.get_tool_declarations()
        act_names = [d["name"] for d in act_decls]
        self.assertEqual(len(act_names), len(set(act_names)), "Duplicate action tool names!")

        plug_reg = plugin_loader.discover_plugins(
            ROOT / "plugins", core_tool_names=set(act_names), logger=lambda _m: None
        )
        rows = plug_reg.list_for_ui()
        rejected = [r for r in rows if not r["valid"]]
        self.assertEqual(rejected, [], f"Rejected/colliding plugins: {rejected}")

        all_decls = act_decls + plug_reg.get_tool_declarations()
        all_names = [d["name"] for d in all_decls]
        self.assertEqual(len(all_names), len(set(all_names)), "Action/plugin name collision!")
        for decl in all_decls:
            self.assertTrue(decl.get("name"), f"Missing name: {decl}")
            self.assertTrue(str(decl.get("description") or "").strip(), f"Empty description: {decl['name']}")
            params = decl.get("parameters") or {}
            self.assertEqual(params.get("type"), "OBJECT", f"Bad parameters type on {decl['name']}")


if __name__ == "__main__":
    unittest.main()
