"""Unit tests for Batch 2 features and live integration wiring."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    briefing,
    confirm,
    keypool,
    latency,
    macro_recorder,
    modes,
    organizer,
    playbooks,
    resource_guard,
    router,
    security_gate,
    telegram_bridge,
    undo,
)
from plugins import expense_tracker, web_clipper


class Batch2Tests(unittest.TestCase):
    def tearDown(self):
        confirm.resolve(False)
        confirm.bind(None, None, None, None)
        keypool.forget_session_state()
        modes.set_mode("normal")
        undo.clear()

    def test_router_and_savings(self):
        r = router.ModelRouter()
        self.assertEqual(r.route("refactor this python traceback")["tier"], "SMART")
        self.assertEqual(r.route("what time is it")["tier"], "FAST")
        self.assertEqual(r.route("anything", offline=True)["tier"], "local")
        st = r.stats()
        self.assertEqual(st["total"], 3)
        self.assertGreater(st["estimated_savings_pct"], 0)

    def test_latency_aware_keypool_routing(self):
        cfg = {"key_pool": {"gemini": [
            {"label": "Slow", "key": "slow-key-1", "enabled": True},
            {"label": "Fast", "key": "fast-key-2", "enabled": True},
        ]}}
        with mock.patch.object(keypool, "_cfg", return_value=cfg):
            keypool.record_latency("gemini", "slow-key-1", 400.0, ok=True)
            keypool.record_latency("gemini", "fast-key-2", 65.0, ok=True)
            self.assertEqual(keypool.active("gemini"), "fast-key-2")
            self.assertAlmostEqual(keypool.key_latency("gemini", "fast-key-2")["avg_ms"], 65.0)

    def test_confirm_step_up_passphrase_for_high_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate_path = Path(tmp) / "gate.json"
            security_gate.configure("7391", path=gate_path)
            ran = []
            confirm.bind(show=lambda *_: None, hide=lambda: None, log=lambda _m: None)
            with mock.patch.object(security_gate, "DEFAULT_FILE", gate_path):
                confirm.request("admin", "Run Admin", "cmd", lambda: ran.append(True) or "ok")
                confirm.resolve(True, passphrase="wrong")
                self.assertEqual(ran, [])
                self.assertEqual(confirm.pending_title(), "Run Admin")
                confirm.resolve(False)

    def test_modes_prompt_suffix(self):
        self.assertEqual(modes.prompt_suffix(), "")
        modes.set_mode("stealth")
        self.assertIn("Stealth", modes.prompt_suffix())

    def test_briefing_card(self):
        card = briefing.build_command_briefing()
        self.assertIn("Morning Command Briefing", card["markdown"])
        self.assertGreaterEqual(card["diag_ok"], 1)

    def test_organizer_preview_apply_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl = Path(tmp)
            (dl / "report.pdf").write_text("hi", encoding="utf-8")
            (dl / "photo.png").write_bytes(b"png")
            prev = organizer.organize(dl, apply=False)
            self.assertFalse(prev["applied"])
            self.assertEqual(prev["count"], 2)
            self.assertTrue((dl / "report.pdf").exists())

            done = organizer.organize(dl, apply=True)
            self.assertTrue(done["applied"])
            self.assertTrue((dl / "Documents" / "report.pdf").exists())
            self.assertTrue((dl / "Images" / "photo.png").exists())
            self.assertTrue(undo.can_undo())
            undo.undo_last()
            self.assertTrue((dl / "report.pdf").exists())

    def test_web_clipper_blocks_ssrf_targets(self):
        self.assertFalse(web_clipper.is_safe_public_url("file:///etc/passwd"))
        self.assertFalse(web_clipper.is_safe_public_url("http://127.0.0.1:8001/api/state"))
        self.assertFalse(web_clipper.is_safe_public_url("http://localhost:8000"))
        self.assertFalse(web_clipper.is_safe_public_url("http://192.168.1.1"))
        title, text = web_clipper.extract_readable_html("<html><title>Test</title><body><p>Hello world</p></body></html>")
        self.assertEqual(title, "Test")
        self.assertIn("Hello world", text)

    def test_macro_recorder_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = playbooks.PlaybookStore(Path(tmp) / "pb.json")
            rec = macro_recorder.MacroRecorder(store)
            rec.start("Daily Login")
            rec.add_step({"action": "type", "password": "my-password"})
            saved = rec.stop_and_save()
            self.assertEqual(saved["steps"][0]["password"], "<REDACTED>")

    def test_resource_guard_snapshot(self):
        snap = resource_guard.snapshot(top_n=3)
        self.assertIn("disk_free_gb", snap)
        self.assertIn("pressure", snap)

    def test_expense_tracker_summary_and_csv(self):
        items = [
            {"at": "2026-12-01T10:00:00", "amount": 12.5, "category": "Cloud", "recurring": True, "note": "Hosting"},
            {"at": "2026-12-05T12:00:00", "amount": 7.5, "category": "Food", "recurring": False, "note": "Lunch"},
        ]
        sm = expense_tracker.summarize(items, month="2026-12")
        self.assertEqual(sm["total"], 20.0)
        self.assertEqual(sm["by_category"]["Cloud"], 12.5)
        self.assertIn("Hosting", expense_tracker.to_csv(items))

    def test_telegram_allowlist_security(self):
        self.assertFalse(telegram_bridge.is_authorized("123", ""))
        self.assertFalse(telegram_bridge.is_authorized("999", "123"))
        self.assertTrue(telegram_bridge.is_authorized("123", "123"))
        queued = []
        reply = telegram_bridge.handle_command("/cmd check diagnostics", cmd_fn=queued.append)
        self.assertEqual(queued, ["check diagnostics"])
        self.assertIn("Queued", reply)


if __name__ == "__main__":
    unittest.main()
