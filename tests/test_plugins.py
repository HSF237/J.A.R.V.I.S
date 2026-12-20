"""Tests for bundled plugins discovery and core plugin logic."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import plugin_loader
from plugins import calendar_ics, clipboard_vault, study_coach


class PluginDiscoveryTests(unittest.TestCase):
    def test_all_bundled_plugins_load_cleanly(self):
        reg = plugin_loader.discover_plugins(
            ROOT / "plugins", core_tool_names=set(), logger=lambda _m: None
        )
        rows = reg.list_for_ui()
        names = {r["name"] for r in rows if r["valid"]}
        rejected = [r for r in rows if not r["valid"]]
        self.assertEqual(rejected, [], f"Unexpected rejected plugins: {rejected}")
        self.assertTrue({"study_coach", "clipboard_vault", "calendar_ics"}.issubset(names))


class CalendarIcsTests(unittest.TestCase):
    def test_append_parse_and_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            ics = Path(tmp) / "cal.ics"
            t0 = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
            calendar_ics.append_event(ics, "Standup", t0, t0 + timedelta(minutes=30), "Room A")
            calendar_ics.append_event(ics, "Design Review", t0 + timedelta(minutes=15),
                                      t0 + timedelta(minutes=75), "Online")
            events = calendar_ics.load_all_events([ics])
            self.assertEqual(len(events), 2)
            conflicts = calendar_ics.find_conflicts(events)
            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0][0]["title"], "Standup")


class ClipboardVaultTests(unittest.TestCase):
    def test_save_search_pin_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault.json"
            with mock.patch.object(clipboard_vault, "_VAULT_PATH", vault):
                clipboard_vault.run({"action": "save", "text": "git status -sb", "label": "git"})
                clipboard_vault.run({"action": "save", "text": "temporary note"})
                # Pin index 2 (older entry: git status -sb)
                self.assertIn("pinned", clipboard_vault.run({"action": "pin", "index": 2}))
                self.assertIn("1 matching", clipboard_vault.run({"action": "search", "query": "git"}))
                res = clipboard_vault.run({"action": "clear"})
                self.assertIn("Cleared 1", res)
                self.assertIn("kept 1 pinned", res)


class StudyCoachTests(unittest.TestCase):
    def test_normalise_and_fallback_quiz(self):
        qs = study_coach._normalise_questions([
            {"question": "2+2?", "options": ["3", "4", "5", "6"], "answer": "4", "note": "Basic math."},
            {"bad": "entry"},
        ], count=5)
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0]["answer"], "4")
        # Fallback bank works even when gemini returns None / raises.
        with mock.patch("core.gemini.as_json", side_effect=RuntimeError("offline")):
            fb = study_coach._generate_questions("CS basics", 2, "easy")
            self.assertEqual(len(fb), 2)


if __name__ == "__main__":
    unittest.main()
