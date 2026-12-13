"""The Clerk's live path end to end through fake-op (the fixture URL is http://127.0.0.1:8765/...).

Nothing leaves the laptop. The test prints no value and checks only booleans and key names.
"""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from vocab import op  # noqa: E402

SHEET = "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE ONE\nEND\n"


def test_clerk_posts_through_fake_op_with_fixture_values(monkeypatch):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            auth = self.headers["Authorization"] or ""
            seen["bearer"] = auth.startswith("Bearer ") and len(auth) > 10
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    try:
        srv = HTTPServer(("127.0.0.1", 8765), H)
    except OSError:
        pytest.skip("port 8765 busy")
    threading.Thread(target=srv.handle_request, daemon=True).start()
    env = json.loads((ROOT / "config" / "environments.json").read_text())["elf-mouth"]
    monkeypatch.setenv("ELF_OP", str(ROOT / "scripts" / "fake-op"))
    cmd = [sys.executable, "-I", "-c",
           f"import sys;sys.path.insert(0,{str(ROOT)!r});from court.clerk.post import main;sys.exit(main(['--live']))"]
    p = subprocess.run(op.run_argv(env, cmd), input=SHEET.encode(), capture_output=True, timeout=30,
                       env={**os.environ})
    srv.server_close()
    assert p.returncode == 0, p.stderr.decode()[:200]
    assert seen["bearer"] and set(seen["body"]) == {"mode", "lines"}
    assert all(set(l) == {"place", "kind", "how", "band"} for l in seen["body"]["lines"])
