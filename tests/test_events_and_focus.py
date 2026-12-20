"""Tests for event-triggered routines and Focus / Deep Work Protocol."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.focus import FocusManager
from core.routines import events as E


class _FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class EventTriggerTests(unittest.TestCase):
    def test_validate_and_describe(self):
        trig = E.validate_trigger({"event": "battery_low", "threshold": 25})
        self.assertEqual(trig["threshold"], 25)
        self.assertIn("25%", E.describe_trigger(trig))

        with self.assertRaises(ValueError):
            E.validate_trigger({"event": "unknown_event"})
        with self.assertRaises(ValueError):
            E.validate_trigger({"event": "app_started"})
        with self.assertRaises(ValueError):
            E.validate_trigger({"event": "battery_low", "threshold": 99})

    def test_battery_and_app_transitions_with_cooldown(self):
        clock = _FakeClock(100.0)
        snaps = [
            {"battery_percent": 50.0, "plugged": False, "procs": set(), "folders": {}, "ip": "1.1.1.1"},
            {"battery_percent": 15.0, "plugged": False, "procs": {"code.exe"}, "folders": {}, "ip": "1.1.1.1"},
            {"battery_percent": 14.0, "plugged": False, "procs": {"code.exe"}, "folders": {}, "ip": "1.1.1.1"},
            {"battery_percent": 60.0, "plugged": True, "procs": set(), "folders": {}, "ip": "1.1.1.2"},
            {"battery_percent": 18.0, "plugged": False, "procs": {"code.exe"}, "folders": {}, "ip": "1.1.1.2"},
        ]
        idx = [0]

        def fake_snap(**_kw):
            s = snaps[idx[0]]
            idx[0] += 1
            return s

        mon = E.EventMonitor(snapshot_fn=fake_snap, mono=clock)
        routines = [
            {"id": "b1", "enabled": True, "trigger": E.validate_trigger({"event": "battery_low", "threshold": 20, "cooldown": 60})},
            {"id": "a1", "enabled": True, "trigger": E.validate_trigger({"event": "app_started", "match": "code", "cooldown": 60})},
            {"id": "n1", "enabled": True, "trigger": E.validate_trigger({"event": "network_changed", "cooldown": 60})},
        ]
        # 1st call: baseline only — nothing fires.
        self.assertEqual(mon.check(routines), [])
        # 2nd call: battery drops low & code.exe starts.
        fired = [r["id"] for r in mon.check(routines)]
        self.assertEqual(sorted(fired), ["a1", "b1"])
        # 3rd call: stays low & running — no transition, nothing fires.
        self.assertEqual(mon.check(routines), [])
        # 4th call: IP changes, battery charges, code exits.
        clock.now += 120.0
        self.assertEqual([r["id"] for r in mon.check(routines)], ["n1"])
        # 5th call: cooldown elapsed, battery low & code restarts.
        clock.now += 120.0
        self.assertEqual(sorted(r["id"] for r in mon.check(routines)), ["a1", "b1"])


class FocusManagerTests(unittest.TestCase):
    def test_focus_break_and_stats_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            stats_file = Path(tmp) / "focus_stats.json"
            mono = _FakeClock(0.0)
            wall = _FakeClock(1_760_000_000.0)
            phases = []
            mgr = FocusManager(stats_path=stats_file, mono=mono, clock=wall)
            mgr.on_phase_change(lambda ph, lbl: phases.append((ph, lbl)))

            st = mgr.start(minutes=2, break_minutes=1, label="Coding")
            self.assertTrue(st["active"])
            self.assertEqual(st["phase"], "focus")
            self.assertEqual(st["remaining"], "02:00")

            mono.now = 30.0
            st = mgr.pause()
            self.assertTrue(st["paused"])
            mono.now = 90.0  # time passes while paused — must not advance
            self.assertEqual(mgr.status()["remaining"], "01:30")

            mgr.resume()
            mono.now = 181.0  # 91s past resume -> focus ends, break begins
            self.assertEqual(mgr.tick(), "break")
            self.assertEqual(mgr.status()["phase"], "break")
            self.assertEqual(mgr.stats()["today_minutes"], 2)

            mono.now = 242.0  # break finishes
            self.assertEqual(mgr.tick(), "break_done")
            self.assertFalse(mgr.status()["active"])
            self.assertEqual(phases[0][0], "focus")
            self.assertEqual(phases[-1][0], "idle")


if __name__ == "__main__":
    unittest.main()
