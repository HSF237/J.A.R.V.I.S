"""
Unit tests for J.A.R.V.I.S. core modules (stdlib unittest — zero extra deps).

Run with:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import confirm, contacts, diagnostics, keypool
from core.routines import rules as R


class KeyPoolTests(unittest.TestCase):
    def setUp(self):
        keypool.forget_session_state()

    def tearDown(self):
        keypool.forget_session_state()

    def _mock_cfg(self, gemini_keys):
        return {"key_pool": {"gemini": gemini_keys}, "openai": []}

    def test_failover_and_recovery(self):
        cfg = self._mock_cfg([
            {"label": "Primary", "key": "test-key-1", "enabled": True},
            {"label": "Backup", "key": "test-key-2", "enabled": True},
        ])
        with mock.patch.object(keypool, "_cfg", return_value=cfg):
            self.assertEqual(keypool.active("gemini"), "test-key-1")
            nxt = keypool.note_quota("gemini", "test-key-1", "429 rate limit")
            self.assertEqual(nxt, "test-key-2")
            self.assertTrue(keypool.status("gemini", "test-key-1").startswith("RESTING"))
            self.assertEqual(keypool.status("gemini", "test-key-2"), "ACTIVE")
            # Invalidating backup leaves primary as soonest-returning fallback.
            keypool.note_invalid("gemini", "test-key-2")
            self.assertEqual(keypool.status("gemini", "test-key-2"), "INVALID")
            self.assertEqual(keypool.active("gemini"), "test-key-1")


class ContactsTests(unittest.TestCase):
    def test_normalise_phone(self):
        self.assertEqual(contacts.normalise_phone("98765 43210", "91"), "919876543210")
        self.assertEqual(contacts.normalise_phone("09876543210", "91"), "919876543210")
        self.assertEqual(contacts.normalise_phone("00447700900123", "91"), "447700900123")
        self.assertEqual(contacts.normalise_phone("", "91"), "")

    def test_upsert_find_remove_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "contacts.json"
            with mock.patch.object(contacts, "_path", return_value=db):
                contacts.upsert("Fahad Rahman", phone="9876543210",
                                email="fahad@example.com", alias="Fahu")
                self.assertEqual(contacts.find("fahad")["email"], "fahad@example.com")
                self.assertEqual(contacts.find("Fahu")["phone"], "919876543210")
                self.assertIsNone(contacts.find("Completely Unknown Person"))
                self.assertTrue(contacts.remove("Fahad Rahman"))
                self.assertIsNone(contacts.find("Fahad"))


class ConfirmGateTests(unittest.TestCase):
    def tearDown(self):
        confirm.resolve(False)
        confirm.bind(None, None, None, None)

    def test_requires_ui_and_resolves_once(self):
        confirm.bind(None, None, None, None)
        msg = confirm.request("k", "Test", "detail", lambda: "done")
        self.assertIn("not available", msg)

        shown = []
        hidden = []
        ran = []
        confirm.bind(
            show=lambda t, d: shown.append((t, d)),
            hide=lambda: hidden.append(True),
            log=lambda _m: None,
            say=None,
        )
        reply = confirm.request("k", "Send Email", "to bob@example.com",
                                lambda: (ran.append(True) or "sent"))
        self.assertIn("CONFIRMATION_PENDING", reply)
        self.assertEqual(confirm.pending_title(), "Send Email")
        self.assertEqual(len(shown), 1)
        # Cancel must NOT invoke callable.
        confirm.resolve(False)
        self.assertEqual(confirm.pending_title(), "")
        self.assertEqual(len(hidden), 1)
        self.assertEqual(ran, [])

    def test_voice_answer_respects_min_age(self):
        confirm.bind(show=lambda *_: None, hide=lambda: None, log=lambda _m: None)
        confirm.request("k", "Test", "detail", lambda: "ok")
        # Immediately after banner opens, spoken answer is ignored.
        self.assertIsNone(confirm.voice_answer("yes"))
        with confirm._lock:
            confirm._pending.at = time.monotonic() - (confirm.VOICE_MIN_AGE + 0.5)
        self.assertIs(confirm.voice_answer("no cancel"), False)
        self.assertEqual(confirm.pending_title(), "")


class RoutineRulesTests(unittest.TestCase):
    def test_weekly_next_fire(self):
        after = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)  # Sunday
        rule = {"type": "weekly", "time": "09:00", "days": [1]}     # Monday
        nxt = R.next_fire(rule, after)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt.year, nxt.month, nxt.day, nxt.hour), (2026, 12, 21, 9))

    def test_monthly_clamps_last_day(self):
        after = datetime(2026, 2, 1, 8, 0, tzinfo=timezone.utc)
        rule = {"type": "monthly", "day": 31, "time": "09:00"}
        nxt = R.next_fire(rule, after)
        self.assertEqual((nxt.month, nxt.day), (2, 28))

    def test_interval_next_fire(self):
        after = datetime(2026, 12, 20, 10, 12, tzinfo=timezone.utc)
        rule = {"type": "interval", "minutes": 30, "start": "08:00", "end": "20:00"}
        nxt = R.next_fire(rule, after)
        self.assertEqual((nxt.hour, nxt.minute), (10, 30))

    def test_invalid_hhmm_raises(self):
        with self.assertRaises(ValueError):
            R.parse_hhmm("25:99")


class DiagnosticsTests(unittest.TestCase):
    def test_report_structure_and_formatter(self):
        rep = diagnostics.run_diagnostics(live=False)
        for key in ("ok", "warn", "fail", "elapsed_ms", "checks"):
            self.assertIn(key, rep)
        self.assertGreaterEqual(len(rep["checks"]), 8)
        text = diagnostics.format_report(rep)
        self.assertIn("DIAGNOSTICS", text)
        speech = diagnostics.summary_speech(rep)
        self.assertIsInstance(speech, str)
        self.assertTrue(speech.strip())
        # Ensure diagnostic output never prints a real Gemini or OpenAI key prefix.
        self.assertNotIn("AIza", text)
        self.assertNotIn("sk-", text)


class GitIgnoreSecurityTests(unittest.TestCase):
    def test_secret_paths_are_ignored(self):
        if not (ROOT / ".git").exists():
            self.skipTest("no .git directory")
        sensitive = [
            "config/api_keys.json",
            "config/certs/jarvis.key",
            "config/whatsapp_web/session",
            "memory/long_term.json",
            "memory/contacts.json",
            "memory/routines.json",
            "memory/tasks/sample.json",
            "memory/focus_stats.json",
            "memory/study_stats.json",
            "memory/clipboard_history.json",
            "memory/calendar.ics",
            "memory/canvas/x.png",
            "memory/rag_index.json",
            "memory/journal/2026-12-20.md",
            "memory/episodic_log.jsonl",
            "memory/playbooks.json",
            "memory/meetings/sync.md",
            "memory/handoff.json",
            "memory/security_gate.json",
            "memory/backups/b.jbkp",
            "memory/clips/article.md",
            "memory/expenses.json",
            "memory/expenses.csv",
        ]
        for rel in sensitive:
            res = subprocess.run(
                ["git", "check-ignore", "-q", rel],
                cwd=str(ROOT),
                capture_output=True,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            self.assertEqual(res.returncode, 0, f"{rel} MUST be git-ignored!")


if __name__ == "__main__":
    unittest.main()
