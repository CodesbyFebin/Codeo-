import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CODEO_DATA_DIR", tempfile.mkdtemp(prefix="codeo-test-"))

from renderer.render import make_srt, probe_duration, render_video, sha256_file  # noqa: E402
from server import app  # noqa: E402


class ValidationTests(unittest.TestCase):
    def test_valid_url(self):
        self.assertEqual(app.validate_github_url(
            "https://github.com/CodesbyFebin/Codeo-"), ("CodesbyFebin", "Codeo-"))

    def test_rejects_non_github_and_traversal(self):
        for bad in ["http://github.com/a/b", "https://evil.com/a/b",
                    "https://github.com/a", "https://github.com/a/b/c",
                    "https://user@github.com/a/b", "not a url", None]:
            with self.assertRaises(app.ApiError):
                app.validate_github_url(bad)

    def test_duration_bounds(self):
        with self.assertRaises(app.ApiError):
            app.build_storyboard(app.fixture_repo(), 9)
        with self.assertRaises(app.ApiError):
            app.build_storyboard(app.fixture_repo(), 301)


class StoryboardTests(unittest.TestCase):
    def test_deterministic_and_evidence_based(self):
        a = app.build_storyboard(app.fixture_repo(), 30)
        b = app.build_storyboard(app.fixture_repo(), 30)
        self.assertEqual(a, b)
        self.assertEqual(len(a["chapters"]), 12)
        self.assertEqual(a["evidence"]["present"],
                         sum(a["evidence"]["checks"].values()))
        self.assertNotIn("score", json.dumps(a).lower().replace(
            "not a quality score", "").replace("not quality scores", ""))

    def test_srt_timing(self):
        sb = app.build_storyboard(app.fixture_repo(), 30)
        srt = make_srt(sb["chapters"], 30)
        self.assertIn("00:00:00,000 --> 00:00:02,500", srt)
        self.assertIn("00:00:27,500 --> 00:00:30,000", srt)


class RenderTests(unittest.TestCase):
    def test_real_mp4_duration_and_hash(self):
        sb = app.build_storyboard(app.fixture_repo(), 30)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.mp4"
            result = render_video(sb, out, 2, Path(td) / "scenes")
            self.assertTrue(out.is_file() and out.stat().st_size > 10000)
            self.assertAlmostEqual(probe_duration(out), 2.0, delta=0.75)
            self.assertEqual(result["sha256"], sha256_file(out))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, method, path, payload=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_health_and_invalid_url(self):
        status, body = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")
        status, body = self.call("POST", "/api/scan", {"url": "https://evil.com/a/b"})
        self.assertEqual(status, 400)

    def test_fixture_scan_render_download(self):
        status, body = self.call("POST", "/api/scan", {"fixture": True, "duration": 30})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["chapters"]), 12)
        status, body = self.call("POST", "/api/render", {"fixture": True, "duration": 10})
        self.assertEqual(status, 202)
        job_id = json.loads(body)["id"]
        import time
        for _ in range(60):
            status, body = self.call("GET", f"/api/jobs/{job_id}")
            job = json.loads(body)
            if job["status"] in ("complete", "failed"):
                break
            time.sleep(1)
        self.assertEqual(job["status"], "complete", job.get("error"))
        self.assertAlmostEqual(job["result"]["duration_seconds"], 10.0, delta=0.75)
        status, body = self.call("GET", job["downloads"]["srt"])
        self.assertEqual(status, 200)
        self.assertIn(b"-->", body)


if __name__ == "__main__":
    unittest.main()
