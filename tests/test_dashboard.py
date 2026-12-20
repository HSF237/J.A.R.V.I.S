"""Tests for Phone Dashboard 2.0 endpoints, auth gating, and PWA manifest."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer
    _HAVE_FASTAPI = True
except Exception:
    _HAVE_FASTAPI = False

from core import confirm


@unittest.skipUnless(_HAVE_FASTAPI, "fastapi/httpx not installed in this environment")
class Dashboard2Tests(unittest.TestCase):
    def setUp(self):
        self.srv = DashboardServer()
        self.token = "test-session-token-123"
        self.srv._tokens[self.token] = time.time()
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.client = TestClient(self.srv.app)

    def tearDown(self):
        confirm.resolve(False)
        confirm.bind(None, None, None, None)

    def test_pwa_manifest_and_icon_are_public(self):
        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["short_name"], "JARVIS")

        r2 = self.client.get("/api/icon.svg")
        self.assertEqual(r2.status_code, 200)
        self.assertIn("<svg", r2.text)

    def test_new_endpoints_require_auth(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.client.post("/api/confirm", json={"accepted": True}).status_code, 401)
        self.assertEqual(self.client.post("/api/crimson", json={"on": True}).status_code, 401)
        self.assertEqual(self.client.post("/api/skydive/stop").status_code, 401)
        self.assertEqual(self.client.post("/api/focus", json={"action": "status"}).status_code, 401)
        self.assertEqual(self.client.post("/api/routine/r1/toggle", json={"enabled": False}).status_code, 401)
        self.assertEqual(self.client.post("/api/routine/r1/run").status_code, 401)
        self.assertEqual(self.client.get("/api/screen-peek").status_code, 401)
        self.assertEqual(self.client.post("/api/pc/action", json={"action": "lock"}).status_code, 401)
        self.assertEqual(self.client.get("/api/handoff").status_code, 401)
        self.assertEqual(self.client.post("/api/handoff", json={"text": "hi"}).status_code, 401)
        self.assertEqual(self.client.get("/api/flashcards").status_code, 401)

    def test_dashboard_3_flashcards_and_handoff(self):
        r = self.client.get("/api/flashcards", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(len(r.json()["cards"]) >= 1)
        r_bad = self.client.post("/api/pc/action", headers=self.headers, json={"action": "format_disk"})
        self.assertEqual(r_bad.status_code, 400)

    def test_state_contains_no_secrets_and_remote_controls_work(self):
        crimson_state = [False]
        stopped = []
        self.srv.set_crimson_callbacks(
            lambda on: (crimson_state.__setitem__(0, bool(on)) or "ok"),
            lambda: crimson_state[0],
        )
        self.srv.set_skydive_stop_callback(lambda: stopped.append(True))

        r = self.client.get("/api/state", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        for k in ("crimson", "pending_confirm", "focus", "routines", "tasks", "key_pool"):
            self.assertIn(k, body)
        self.assertNotIn("AIza", r.text)
        self.assertNotIn("sk-", r.text)

        r_crim = self.client.post("/api/crimson", headers=self.headers, json={"on": True})
        self.assertEqual(r_crim.status_code, 200)
        self.assertTrue(crimson_state[0])

        r_sky = self.client.post("/api/skydive/stop", headers=self.headers)
        self.assertEqual(r_sky.status_code, 200)
        self.assertEqual(stopped, [True])

    def test_remote_confirm_cancel(self):
        confirm.bind(show=lambda *_: None, hide=lambda: None, log=lambda _m: None)
        ran = []
        confirm.request("mail", "Send mail", "to alice@example.com", lambda: ran.append(True) or "sent")
        st = self.client.get("/api/state", headers=self.headers).json()
        self.assertIsNotNone(st["pending_confirm"])
        self.assertEqual(st["pending_confirm"]["title"], "Send mail")

        r = self.client.post("/api/confirm", headers=self.headers, json={"accepted": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ran, [])
        self.assertIsNone(confirm.pending_snapshot())

        r2 = self.client.post("/api/confirm", headers=self.headers, json={"accepted": True})
        self.assertEqual(r2.status_code, 409)


if __name__ == "__main__":
    unittest.main()
