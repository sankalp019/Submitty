"""Exercise grade summary generation against a local HTTP test server."""

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "sbin" / "generate_grade_summaries.py"
SUMMARY_PATH = "/api/courses/f26/example/reports/summaries"


class TestGenerateGradeSummaries(unittest.TestCase):
    def setUp(self):
        self.responses = {}
        self.paths = []
        responses = self.responses
        paths = self.paths

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                paths.append(self.path)
                status, body = responses.get(self.path, (404, {"message": "Unexpected request"}))
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "sbin").mkdir()
        (root / "config").mkdir()
        self.script = root / "sbin" / SCRIPT.name
        shutil.copyfile(SCRIPT, self.script)
        (root / "config" / "submitty.json").write_text(
            json.dumps(
                {
                    "submission_url": f"http://127.0.0.1:{server.server_port}",
                    "submitty_install_dir": str(root),
                    "submitty_data_dir": str(root),
                }
            ),
            encoding="utf-8",
        )
        (root / "config" / "submitty_admin.json").write_text(
            json.dumps({"token": "test-token"}), encoding="utf-8"
        )

    def invoke(self, source="submitty_gui"):
        return subprocess.run(
            [sys.executable, str(self.script), "f26", "example", source],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_http_failure_exits_nonzero(self):
        for status in (401, 500, 503):
            with self.subTest(status=status):
                self.responses[SUMMARY_PATH] = (status, {"message": "Service unavailable"})
                result = self.invoke()
                self.assertEqual(result.returncode, 1)
                self.assertIn("ERROR: Submitty Service Unavailable.", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_api_failure_preserves_message(self):
        self.responses[SUMMARY_PATH] = (200, {"status": "fail", "message": "Unknown course"})
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown course", result.stderr)
        self.assertNotIn("has no attribute", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_success(self):
        self.responses[SUMMARY_PATH] = (200, {"status": "success"})
        result = self.invoke()
        self.assertEqual(result.returncode, 0)
        self.assertIn("Successfully generated grade summaries", result.stdout)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.paths, [SUMMARY_PATH])

    def test_summary_failure_after_daemon_build(self):
        prefix = "/api/courses/f26/example/reports/"
        daemon_paths = [
            prefix + "rainbow_grades_customization_save",
            prefix + "rainbow_grades_customization/manual_or_gui",
            prefix + "build_form",
            prefix + "rainbow_grades_status",
        ]
        for path in daemon_paths:
            self.responses[path] = (200, {"status": "success"})
        self.responses[SUMMARY_PATH] = (503, {"message": "Unavailable"})
        result = self.invoke("submitty_daemon")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.paths, [*daemon_paths, SUMMARY_PATH])
        self.assertIn("ERROR: Submitty Service Unavailable.", result.stderr)
        self.assertNotIn("Successfully generated grade summaries", result.stdout)


if __name__ == "__main__":
    unittest.main()
