"""Unit tests covering Waves A–F modules (pure stdlib + optional Pillow/cryptography)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    backup,
    clipboard_pipe,
    copilot,
    handoff,
    history_index,
    journal,
    latency,
    meeting,
    modes,
    offline,
    playbooks,
    rag,
    security_gate,
    sound_cues,
)
from plugins import commit_helper, git_pulse

try:
    import PIL  # noqa: F401
    _HAVE_PIL = True
except Exception:
    _HAVE_PIL = False

try:
    import cryptography  # noqa: F401
    _HAVE_CRYPTO = True
except Exception:
    _HAVE_CRYPTO = False


class WaveATests(unittest.TestCase):
    def tearDown(self):
        modes.set_mode("normal")
        sound_cues.set_muted(False)

    def test_modes_aliases_and_invalid(self):
        self.assertEqual(modes.set_mode("night").key, "stealth")
        self.assertEqual(modes.set_mode("review").key, "architect")
        with self.assertRaises(ValueError):
            modes.set_mode("nonexistent_mode")

    def test_sound_cue_synthesis_and_mute(self):
        samples = sound_cues.synthesize("wake", sample_rate=8000)
        self.assertIsNotNone(samples)
        self.assertGreater(len(samples), 100)
        sound_cues.set_muted(True)
        self.assertFalse(sound_cues.play("wake"))

    @unittest.skipUnless(_HAVE_PIL, "Pillow not installed")
    def test_canvas_renders_pngs(self):
        from core import canvas_render
        with tempfile.TemporaryDirectory() as tmp:
            p1 = canvas_render.render_bar_chart("Focus", [("Mon", 25), ("Tue", 50)], unit="m", out_dir=Path(tmp))
            p2 = canvas_render.render_flow_diagram("Arch", ["Mic", "Core", "HUD"], out_dir=Path(tmp))
            self.assertTrue(p1.exists() and p1.stat().st_size > 500)
            self.assertTrue(p2.exists() and p2.stat().st_size > 500)

    def test_copilot_classifier(self):
        err = copilot.classify_context("Terminal", "Traceback (most recent call last):\nValueError: boom")
        self.assertEqual(err.context, "code_error")
        self.assertEqual(len(err.actions), 3)
        ide = copilot.classify_context("main.py - Visual Studio Code")
        self.assertEqual(ide.context, "code_editor")


class WaveBTests(unittest.TestCase):
    def test_rag_index_and_cited_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            docs.mkdir()
            (docs / "docker.md").write_text("Docker compose orchestrates multi-container services.\n", encoding="utf-8")
            (docs / "recipe.txt").write_text("Mix flour and water for sourdough bread.\n", encoding="utf-8")
            idx = rag.LocalRagIndex(Path(tmp) / "rag.json")
            res = idx.index_folder(docs)
            self.assertEqual(res["files_indexed"], 2)
            hits = idx.search("docker container")
            self.assertTrue(hits)
            self.assertEqual(hits[0]["name"], "docker.md")

    def test_journal_and_weekly_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = Path(tmp)
            today = date.today().isoformat()
            (mem / "focus_stats.json").write_text(
                json.dumps({"sessions": [{"label": "Coding", "minutes": 45, "at": f"{today}T10:00:00"}]}),
                encoding="utf-8",
            )
            out = journal.write_debrief(note="Shipped Wave B", memory_dir=mem)
            txt = out.read_text(encoding="utf-8")
            self.assertIn("45 min", txt)
            self.assertIn("Shipped Wave B", txt)
            self.assertEqual(journal.weekly_summary(7, memory_dir=mem)["focus_minutes"], 45)

    def test_episodic_log_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = history_index.EpisodicLog(Path(tmp) / "hist.jsonl")
            log.record("user", "We fixed the Docker port conflict on 8001", topic="devops")
            log.record("user", "Grocery list: apples and oats", topic="personal")
            hits = log.search("docker 8001")
            self.assertEqual(len(hits), 1)
            self.assertIn("Docker", hits[0]["text"])


class WaveCTests(unittest.TestCase):
    def test_playbook_sanitizes_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = playbooks.PlaybookStore(Path(tmp) / "pb.json")
            rec = store.save("Login", [
                {"action": "type", "text": "hello", "password": "super-secret-value"},
                {"action": "paste", "text": "AIzaSyFAKEKEY12345678901234567890"},
            ])
            self.assertEqual(rec["steps"][0]["password"], "<REDACTED>")
            self.assertEqual(rec["steps"][1]["text"], "<REDACTED>")
            self.assertTrue(store.delete("Login"))

    def test_meeting_extracts_decisions_and_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = meeting.MeetingManager(Path(tmp))
            mgr.start("Sprint Sync")
            mgr.add_note("Decided to ship v2 on Friday")
            mgr.add_note("Action: email Sam the release notes")
            res = mgr.stop()
            self.assertEqual(len(res["decisions"]), 1)
            self.assertEqual(len(res["action_items"]), 1)
            self.assertTrue(Path(res["file"]).exists())
            self.assertTrue(meeting.macro_hints_for_app("code.exe"))

    def test_clipboard_pipe_detect_and_transform(self):
        self.assertEqual(clipboard_pipe.detect_kind('{"a":1}'), "json")
        self.assertIn('\n  "a": 1', clipboard_pipe.transform('{"a":1}', "format_json"))
        self.assertEqual(clipboard_pipe.detect_kind("a,b\n1,2"), "csv")
        self.assertIn("| a | b |", clipboard_pipe.transform("a,b\n1,2", "csv_to_markdown"))
        self.assertEqual(clipboard_pipe.transform("x\ny\nx", "dedupe_lines"), "x\ny")
        self.assertEqual(clipboard_pipe.transform("see https://example.com ok", "extract_urls"), "https://example.com")


class WaveDEFTTests(unittest.TestCase):
    def test_handoff_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = handoff.HandoffQueue(Path(tmp) / "ho.json")
            q.push("https://github.com/HSF237/J.A.R.V.I.S", source="pc", kind="link")
            self.assertEqual(len(q.list()), 1)
            q.clear()
            self.assertEqual(q.list(), [])

    def test_git_pulse_and_commit_secret_scan(self):
        info = git_pulse.inspect_repo(ROOT, limit=3)
        self.assertTrue(info["branch"])
        self.assertTrue(commit_helper.scan_staged_diff("+KEY = 'AIzaSyTEST123456789012345678901234'"))
        self.assertFalse(commit_helper.scan_staged_diff("+print('hello world')"))
        self.assertIn("app.py", commit_helper.suggest_message(["app.py"]))

    def test_latency_tracker(self):
        t = latency.LatencyTracker(max_samples=10)
        t.record("k1", 120.0, True)
        t.record("k2", 40.0, True)
        t.record("k3", 10.0, False)
        self.assertEqual(t.fastest(["k1", "k2", "k3"]), "k2")
        self.assertEqual(len(latency.safe_id("secret-key")), 8)

    def test_security_gate_and_offline_monitor(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "gate.json"
            self.assertTrue(security_gate.check("anything", path=p))
            security_gate.configure("9482", path=p)
            self.assertTrue(security_gate.check("9482", path=p))
            self.assertFalse(security_gate.check("0000", path=p))
            self.assertNotIn("9482", p.read_text(encoding="utf-8"))

        online_flag = [True]
        mon = offline.OfflineMonitor(probe_fn=lambda: online_flag[0])
        self.assertTrue(mon.check()["online"])
        online_flag[0] = False
        st = mon.check()
        self.assertFalse(st["online"])
        self.assertTrue(st["changed"])
        self.assertIn("local_pipeline", st["recommended_engine"])

    @unittest.skipUnless(_HAVE_CRYPTO, "cryptography not installed")
    def test_encrypted_backup_roundtrip_excludes_api_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            dst = Path(tmp) / "dst"
            (src / "memory").mkdir(parents=True)
            (src / "config").mkdir(parents=True)
            (src / "memory" / "contacts.json").write_text('{"alice":{"name":"Alice"}}', encoding="utf-8")
            (src / "config" / "api_keys.json").write_text('{"gemini_api_key":"SECRET"}', encoding="utf-8")
            arc = Path(tmp) / "test.jbkp"
            res = backup.create_backup("strongpass123", out_path=arc, root=src)
            self.assertEqual(res["files"], 1)
            with self.assertRaises(Exception):
                backup.restore_backup(arc, "wrongpassword", target_root=dst)
            rep = backup.restore_backup(arc, "strongpass123", target_root=dst)
            self.assertEqual(rep["files_restored"], 1)
            self.assertTrue((dst / "memory" / "contacts.json").exists())
            self.assertFalse((dst / "config" / "api_keys.json").exists())


if __name__ == "__main__":
    unittest.main()
